import { intentSchema, intentJsonSchema, instructions } from './intent.js';
import { AppError } from './errors.js';

// Keep size/range constraints in local validation rather than the tool schema.
// Keep the original schema for local validation, including safe integers.
const toolSchema = JSON.parse(JSON.stringify(intentJsonSchema, (key, value) =>
  ['minimum', 'maximum', 'maxItems'].includes(key) ? undefined : value));
const invalidIntent = () => new AppError(502, 'intent_unavailable', '주문 해석 결과를 받지 못했습니다. 다시 말씀해 주세요.');

export class AnthropicIntentProvider {
  #apiKey;
  #fetch;
  #timeout;
  constructor(config, fetchImpl = fetch) {
    this.model = config.anthropicIntentModel;
    this.workspaceId = config.anthropicWorkspaceId;
    this.#apiKey = config.anthropicApiKey;
    this.#timeout = config.anthropicTimeoutMs;
    this.#fetch = fetchImpl;
  }

  async interpret(text, context, catalog, signal) {
    const timeout = AbortSignal.timeout(this.#timeout);
    const requestSignal = signal ? AbortSignal.any([signal, timeout]) : timeout;
    requestSignal.throwIfAborted();
    let response;
    try {
      response = await this.#fetch('https://api.anthropic.com/v1/messages', {
        method: 'POST', redirect: 'error', signal: requestSignal,
        headers: {
          'Content-Type': 'application/json', 'anthropic-version': '2023-06-01',
          'x-api-key': this.#apiKey,
          ...(this.workspaceId ? {'anthropic-workspace-id': this.workspaceId} : {}),
        },
        body: JSON.stringify({
          model: this.model, max_tokens: 4096, system: instructions,
          messages: [{role: 'user', content: JSON.stringify({catalog: catalog.categories, context, utterance: text})}],
          tools: [{name: 'interpret_order', strict: true, input_schema: toolSchema,
            description: '현재 카페 주문 질문에 대한 의도를 제안합니다. 선택지에 있는 ID만 사용하고 말하지 않은 옵션은 null로 둡니다. 단일 답변과 한 문장 주문 모두에서 메뉴·온도·크기·요청의 가벼운 발음 오류를 복원합니다. 각 값이 명확하면 확인 없이 함께 추출하고 경쟁 후보, 불확실한 수량이나 적용 대상에만 needsConfirmation을 표시합니다. 여러 상품은 orderItems에 모두 담습니다. 주문 실행은 서버가 검증 후 수행합니다.'}],
          // Some current Claude models reject forced tool choice. Accept only one validated tool result below.
          tool_choice: {type: 'auto', disable_parallel_tool_use: true},
        }),
      });
    } catch {
      signal?.throwIfAborted();
      const error = new Error('Claude API connection failed');
      error.name = timeout.aborted ? 'APIConnectionTimeoutError' : 'APIConnectionError';
      throw error;
    }
    if (!response.ok) {
      // Do not retain or log provider error bodies, which may echo credentials.
      await response.body?.cancel();
      const error = new Error('Claude API request failed');
      error.status = response.status;
      throw error;
    }
    let result;
    try { result = await response.json(); }
    catch { signal?.throwIfAborted(); throw invalidIntent(); }
    signal?.throwIfAborted();
    const calls = Array.isArray(result?.content) ? result.content.filter(block => block?.type === 'tool_use') : [];
    if (result?.stop_reason !== 'tool_use' || calls.length !== 1 || calls[0].name !== 'interpret_order') throw invalidIntent();
    const parsed = intentSchema.safeParse(calls[0].input);
    if (!parsed.success) throw invalidIntent();
    return parsed.data;
  }
}
