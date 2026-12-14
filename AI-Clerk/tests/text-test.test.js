import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import http from 'node:http';
import { loadCatalog } from '../server/catalog.js';
import { MockProvider } from '../server/providers.js';
import { TextTestHarness, createTextTestServer } from '../scripts/text-test-server.js';

const catalog = await loadCatalog(new URL('../docs/menu-data.js', import.meta.url));
async function setup(t, provider = new MockProvider()) {
  let now=0;const harness = new TextTestHarness(catalog, provider,{now:()=>now});
  const secret = ['sk','ant','api03','a'.repeat(48)].join('-');
  const server = await createTextTestServer(harness, {mock: true, secrets: [secret]});
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  t.after(() => {harness.close();server.closeAllConnections();return new Promise(resolve => server.close(resolve));});
  const response = await fetch(base); const html = await response.text();
  const token = html.match(/name="test-token" content="([^"]+)"/)[1];
  const call = async (path, body, headers = {}) => {
    const response = await fetch(base + path, {method: 'POST', headers: {'Content-Type': 'application/json', Origin: base, 'X-Test-Token': token, ...headers}, body: JSON.stringify(body)});
    return {status: response.status, data: await response.json()};
  };
  return {harness, base, token, call, html, secret, advance(ms){now+=ms;}};
}

test('text browser traverses the complete order and simulates signals only after confirmation', async t => {
  const {call,advance,html} = await setup(t);
  assert.match(html,/restart-complete/);
  let reply = (await call('/api/start', {})).data;
  const say = async text => {
    const result = await call('/api/message', {requestId: randomUUID(), questionId: reply.questionId, text});
    assert.equal(result.status, 200);reply = result.data;
  };
  for (const text of ['포장','커피요','아이스 아메리카노 두 잔','없어요']) await say(text);
  assert.equal(reply.phase, 'more_order');assert.equal(reply.cart.length, 1);
  assert.equal(reply.cart[0].quantity, 2);assert.equal(reply.total, 6000);
  for (const text of ['그래','아니요']) await say(text);
  assert.equal(reply.phase, 'payment_wait');assert.equal(reply.ended, false);
  assert.ok(reply.messages.some(entry => /포인트 선택/.test(entry.text)));
  advance(9999);reply=(await call('/api/state',{})).data;assert.equal(reply.phase,'payment_wait');
  advance(1);reply=(await call('/api/state',{})).data;assert.equal(reply.phase, 'complete');assert.equal(reply.ended, true);
  assert.ok(reply.messages.some(entry => /결제가 완료되었습니다/.test(entry.text)));
  assert.equal(reply.orderNumber,1);const next=(await call('/api/start',{})).data;assert.equal(next.phase,'service');assert.equal(next.cart.length,0);assert.equal(next.orderNumber,null);
  reply=next;
  for(const text of ['포장','커피요','아이스 아메리카노 한 잔','없어요','그래','네']) await say(text);
  assert.equal(reply.phase,'payment_wait');advance(10000);
  reply=(await call('/api/state',{})).data;
  assert.equal(reply.orderNumber,2);assert.equal(reply.cart[0].quantity,1);
});

test('restarting during the payment delay cannot complete the next session', async t => {
  const {call,advance}=await setup(t);
  let reply=(await call('/api/start',{})).data;
  for(const text of ['포장','아이스 아메리카노','없어요','그래','아니요']) {
    reply=(await call('/api/message',{requestId:randomUUID(),questionId:reply.questionId,text})).data;
  }
  assert.equal(reply.phase,'payment_wait');
  reply=(await call('/api/start',{})).data;advance(10000);
  reply=(await call('/api/state',{})).data;
  assert.equal(reply.phase,'service');assert.equal(reply.orderNumber,null);assert.equal(reply.cart.length,0);
});

test('text browser rejects other origins, missing tokens, wrong hosts and invalid messages', async t => {
  const {call, base, html, secret} = await setup(t);
  assert.ok(!html.includes(secret));
  assert.equal((await call('/api/start', {}, {Origin: 'https://example.invalid'})).status, 403);
  assert.equal((await call('/api/start', {}, {'X-Test-Token': ''})).status, 403);
  const wrongHost = await new Promise((resolve, reject) => {
    const request = http.get(base, {headers: {Host: 'example.invalid'}}, response => {response.resume();resolve(response.statusCode);});
    request.on('error', reject);
  });
  assert.equal(wrongHost, 403);
  const start = (await call('/api/start', {})).data;
  assert.equal((await call('/api/message', {requestId: randomUUID(), questionId: start.questionId, text: ''})).status, 400);
  assert.equal((await call('/api/message', {requestId: randomUUID(), questionId: start.questionId, text: 'a'.repeat(3001)})).status, 400);
  assert.equal((await fetch(base + '/.env')).status, 404);
  assert.equal((await fetch(base + '/app.js')).status, 200);
});

test('separate browser tabs have isolated orders and a new order aborts pending interpretation', async t => {
  const provider = new MockProvider();
  let reached, aborted = false;
  const ready = new Promise(resolve => {reached = resolve;});
  provider.interpret = async (_text, _context, _catalog, signal) => {
    reached();
    await new Promise((resolve, reject) => signal.addEventListener('abort', () => {aborted = true;reject(signal.reason);}, {once: true}));
  };
  const {harness, token, call} = await setup(t, provider);
  const first = (await call('/api/start', {})).data;
  const secondToken = harness.browser();
  const second = await harness.start(secondToken);
  assert.notEqual(first.questionId, second.questionId);
  const pending = call('/api/message', {requestId: randomUUID(), questionId: first.questionId, text: '가져갈게요'});
  await ready;
  const restarted = (await call('/api/start', {})).data;
  assert.equal(restarted.stage, 1);assert.notEqual(restarted.questionId, first.questionId);
  await pending;assert.equal(aborted, true);
  assert.notEqual(harness.client(token).sessionId, harness.client(secondToken).sessionId);
});

test('staff requests remain at the same order step and do not contact employees', async t => {
  const {call} = await setup(t);
  const start = (await call('/api/start', {})).data;
  const result = await call('/api/message', {requestId: randomUUID(), questionId: start.questionId, text: '직원 불러주세요'});
  assert.equal(result.status, 200);assert.equal(result.data.phase, 'service');
  assert.ok(result.data.messages.some(entry => entry.kind === 'signal' && /실제 실행 없음/.test(entry.text)));
});
