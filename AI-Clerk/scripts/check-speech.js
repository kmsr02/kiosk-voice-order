import assert from 'node:assert/strict';
import { readSpeechConfig } from '../server/config.js';
import { LocalSpeechProvider } from '../server/local-speech.js';
import { loadCatalog } from '../server/catalog.js';

const speech = new LocalSpeechProvider(readSpeechConfig());
try {
  const catalog = await loadCatalog(new URL('../docs/menu-data.js', import.meta.url));
  const start = Date.now();
  const audio = await speech.speak('포장 주문입니다. 아메리카노 1잔, 3,000원입니다.');
  assert.ok(audio.base64.length > 100);
  console.log('로컬 한국어 WAV 음성 생성 완료.');
  const text = await speech.transcribe(audio, catalog);
  assert.match(text, /포장/);
  assert.match(text, /아메리카노/);
  assert.match(text, /(?:한|1)\s*잔/);
  assert.match(text, /(?:삼천|3천|3,?000)\s*원/);
  console.log(`로컬 TTS → STT 확인 완료 (${Math.round((Date.now() - start) / 1000)}초). 외부 AI API 호출과 녹음 저장 없음.`);
} catch {
  console.error('로컬 음성 검사 실패. Python 환경·모델 설치·한국어 인식 결과를 확인해 주세요.');
  process.exitCode = 1;
} finally { speech.close(); }
