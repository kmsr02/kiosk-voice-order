import assert from 'node:assert/strict';
import { readConfig } from '../server/config.js';
import { loadCatalog } from '../server/catalog.js';
import { createProvider } from '../server/providers.js';
import { newOrder } from '../server/order.js';
import { safeError } from '../server/redaction.js';

// Local TTS/STT plus one paid Claude request. No microphone or saved recording.
let provider;
try {
const config=readConfig();
assert.equal(config.provider,'anthropic','Claude mode is required');
const catalog=await loadCatalog(config.menuPath);
provider=createProvider(config);
console.log('연결 확인: 서버 로컬 TTS');
const audio=await provider.speak('포장으로 주문할게요.');
assert.ok(audio.base64.length>100);
console.log('연결 확인: 서버 로컬 STT');
const text=await provider.transcribe(audio,catalog);
console.log('연결 확인: Claude 주문 해석');
const intent=await provider.interpret(text,{...newOrder(),currentQuestion:'포장하시겠어요, 매장에서 드시겠어요?'},catalog);
assert.equal(intent.orderType,'takeout');
console.log('실제 TTS → STT → 주문 의도 해석 연결 확인 완료. 실물 수화기 검증은 별도입니다.');
} catch (error) {
  console.error(safeError(error));
  process.exitCode=1;
} finally { provider?.close(); }
