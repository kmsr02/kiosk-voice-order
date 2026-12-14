import { randomBytes } from 'node:crypto';
import { readConfig } from '../server/config.js';
import { loadCatalog } from '../server/catalog.js';
import { createProvider } from '../server/providers.js';
import { TextTestHarness, createTextTestServer } from './text-test-server.js';
import { redact } from '../server/redaction.js';

try {
  const mock = process.argv.includes('--mock');
  if (!mock && !process.env.ANTHROPIC_API_KEY) throw new Error('Claude 키를 먼저 등록하세요: python scripts/configure-local.py (키 없이 시험하려면 npm run test:chat:mock)');
  const config = readConfig({...process.env, AI_PROVIDER: mock ? 'mock' : 'anthropic', HOST: '127.0.0.1',
    KIOSK_TOKENS_JSON: JSON.stringify({test: randomBytes(32).toString('base64url')})});
  const port = Number(process.env.TEXT_TEST_PORT || 8788);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('TEXT_TEST_PORT는 1~65535여야 합니다.');
  const catalog = await loadCatalog(config.menuPath);
  const provider = createProvider(config, {localSpeech: {
    async speak() {return null;},
    async transcribe() {throw new Error('Text test does not accept microphone input');},
  }});
  const harness = new TextTestHarness(catalog, provider);
  const server = await createTextTestServer(harness, {mock, secrets: [config.anthropicApiKey]});
  server.on('error', () => {console.error('테스트 서버를 시작할 수 없습니다. 이미 실행 중인 테스트 서버와 8788 포트를 확인해 주세요.'); harness.close(); process.exitCode = 1;});
  server.listen(port, '127.0.0.1', () => {
    console.log(`텍스트 주문 테스트: http://127.0.0.1:${port}`);
    console.log(mock ? '모의 모드: 외부 AI API 호출 없음. 정해진 표현으로 주문 흐름을 확인합니다.' : 'Claude 모드: AI로 문장을 해석할 때 API 사용료가 발생합니다. 마이크·TTS는 사용하지 않습니다.');
    console.log('종료: Ctrl+C');
  });
  const close = () => {harness.close();server.closeAllConnections();server.close();};
  process.once('SIGINT', close); process.once('SIGTERM', close);
} catch (error) {
  console.error(redact(error.message, [process.env.ANTHROPIC_API_KEY])); process.exitCode = 1;
}
