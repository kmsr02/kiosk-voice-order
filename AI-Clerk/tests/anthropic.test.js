import test from 'node:test';
import assert from 'node:assert/strict';
import { AnthropicIntentProvider } from '../server/anthropic.js';
import { emptyIntent } from '../server/intent.js';
import { loadCatalog } from '../server/catalog.js';

const catalog = await loadCatalog(new URL('../docs/menu-data.js', import.meta.url));
const key = ['sk', 'ant', 'api03', 'fixture'.repeat(8)].join('-');
const config = {anthropicApiKey: key, anthropicIntentModel: 'claude-haiku-5-5', anthropicTimeoutMs: 1000};
const tool = input => ({type: 'tool_use', name: 'interpret_order', input});
const response = content => Response.json({stop_reason: 'tool_use', content});

test('Claude uses its own authentication and validates the proposed order intent', async () => {
  let request, endpoint;
  const provider = new AnthropicIntentProvider(config, async (url, options) => {
    endpoint = url; request = options;
    return response([tool(emptyIntent({action: 'answer', orderType: 'takeout'}))]);
  });
  const result = await provider.interpret('포장이요', {phase: 'service'}, catalog);
  assert.equal(result.orderType, 'takeout');
  assert.equal(endpoint, 'https://api.anthropic.com/v1/messages');
  assert.equal(request.redirect, 'error');
  assert.equal(request.headers['x-api-key'], key);
  assert.equal(request.headers['anthropic-version'], '2023-06-01');
  assert.ok(!request.body.includes(key));
  assert.ok(!JSON.stringify(provider).includes(key));
  const body = JSON.parse(request.body);
  assert.equal(JSON.parse(body.messages[0].content).catalog.length, 7);
  assert.equal(body.tools[0].strict, true);
  assert.equal(body.tools[0].input_schema.additionalProperties, false);
  assert.equal(body.tools[0].input_schema.properties.quantity.anyOf[0].minimum, undefined);
  assert.ok(body.tools[0].input_schema.properties.requests.anyOf.find(s=>s.type==='array').items.enum.includes('빨대 제외'));
  assert.ok(!body.tools[0].input_schema.properties.requests.anyOf.find(s=>s.type==='array').items.enum.includes('빨대 없이'));
  assert.equal(body.tool_choice.disable_parallel_tool_use, true);
  // Adding nullable fields beyond this API limit fails before any interpretation.
  const countUnions = value => !value || typeof value!=='object' ? 0 :
    (Array.isArray(value.anyOf) || Array.isArray(value.type) ? 1 : 0) + Object.values(value).reduce((sum,child)=>sum+countUnions(child),0);
  assert.ok(countUnions(body.tools[0].input_schema)<=16);
});

test('Claude refuses missing, duplicate, truncated, unknown or malformed tool results', async () => {
  const valid = tool(emptyIntent({action: 'confirm'}));
  const cases = [
    {stop_reason: 'end_turn', content: [{type: 'text', text: '네'}]},
    {stop_reason: 'max_tokens', content: [valid]},
    {stop_reason: 'tool_use', content: [valid, valid]},
    {stop_reason: 'tool_use', content: [{...valid, name: 'pay_now'}]},
    {stop_reason: 'tool_use', content: [tool({action: 'confirm'})]},
    {stop_reason: 'tool_use', content: [tool({...valid.input, quantity: '2'})]},
    {stop_reason: 'tool_use', content: [tool({...valid.input, quantity: Number.MAX_SAFE_INTEGER + 1})]},
    {stop_reason: 'tool_use', content: [tool({...valid.input, apiKey: key})]},
    null,
  ];
  for (const body of cases) {
    const provider = new AnthropicIntentProvider(config, async () => Response.json(body));
    await assert.rejects(provider.interpret('네', {}, catalog), error =>
      error.code === 'intent_unavailable' && error.status === 502 && !error.message.includes(key));
  }
});

test('Claude API errors and network errors never expose provider bodies or keys', async () => {
  const provider = new AnthropicIntentProvider(config, async () => Response.json({error: key}, {status: 401}));
  await assert.rejects(provider.interpret('네', {}, catalog), error => error.status === 401 && !error.message.includes(key));
  const disconnected = new AnthropicIntentProvider(config, async () => {throw new Error(key);});
  await assert.rejects(disconnected.interpret('네', {}, catalog), error => error.name === 'APIConnectionError' && !error.message.includes(key));
});

test('reset aborts a pending Claude request and prevents a late result', async () => {
  const controller = new AbortController();
  let reached;
  const started = new Promise(resolve => {reached = resolve;});
  const provider = new AnthropicIntentProvider(config, async (_url, {signal}) => {
    reached();
    await new Promise((resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), {once: true}));
  });
  const pending = provider.interpret('네', {}, catalog, controller.signal);
  await started; controller.abort();
  await assert.rejects(pending, error => error.name === 'AbortError');
});
