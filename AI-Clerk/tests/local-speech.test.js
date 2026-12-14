import test from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { PassThrough, Writable } from 'node:stream';
import { LocalSpeechProvider } from '../server/local-speech.js';
import { readSpeechConfig } from '../server/config.js';

const config = {...readSpeechConfig({}), speechTimeoutMs: 1000};
const catalog = {categories: [{items: [{name: '아메리카노'}]}]};
function fixture(handler, options = {}) {
  const children = [];
  const provider = new LocalSpeechProvider({...config, ...options}, (_program, _args, spawnOptions) => {
    const child = new EventEmitter();
    child.stdout = new PassThrough(); child.killed = false;
    child.kill = () => {child.killed = true; queueMicrotask(() => child.emit('exit'));};
    child.stdin = new Writable({write(chunk, encoding, done) {
      const request = JSON.parse(chunk.toString());
      queueMicrotask(() => handler(request, reply => child.stdout.write(JSON.stringify({id: request.id, ...reply}) + '\n'), child));
      done();
    }});
    child.options = spawnOptions; children.push(child);
    return child;
  });
  return {provider, children};
}

test('speech worker is reused, serializes turns and produces WAV with no shell', async t => {
  const operations = [];
  const {provider, children} = fixture((request, respond) => {
    operations.push(request.op);
    respond({ok: true, result: request.op === 'speak' ? {mimeType: 'audio/wav', base64: 'UklGRg=='} : {text: ' 포장 '}});
  });
  t.after(() => provider.close());
  const [audio, text] = await Promise.all([provider.speak('포장'), provider.transcribe({mimeType: 'audio/wav', base64: 'UklGRg=='}, catalog)]);
  assert.equal(text, '포장'); assert.equal(audio.mimeType, 'audio/wav');
  assert.deepEqual(operations, ['speak','transcribe']); assert.equal(children.length, 1);
  assert.equal(children[0].options.windowsHide, true); assert.ok(!children[0].options.shell);
  assert.equal(children[0].options.env.LOCAL_TTS_PROFILE, config.ttsProfilePath);
});

test('TTS profile is selected independently from legacy model path', () => {
  const current = readSpeechConfig({LOCAL_TTS_MODEL_PATH: './old.onnx'});
  assert.match(current.ttsProfilePath.replaceAll('\\', '/'), /server\/tts_profiles\/default.json$/);
  const custom = readSpeechConfig({LOCAL_TTS_PROFILE: './server/tts_profiles/piper-legacy.json'});
  assert.match(custom.ttsProfilePath.replaceAll('\\', '/'), /piper-legacy.json$/);
});

test('reset stops active local inference and the next request gets a fresh worker', async t => {
  let reached;
  const started = new Promise(resolve => {reached = resolve;});
  const {provider, children} = fixture((request, respond) => {
    if (request.text === 'cancel') reached();
    else respond({ok: true, result: {mimeType: 'audio/wav', base64: 'UklGRg=='}});
  });
  t.after(() => provider.close());
  const controller = new AbortController();
  const pending = provider.speak('cancel', controller.signal);
  await started; controller.abort();
  await assert.rejects(pending, error => error.name === 'AbortError');
  assert.equal(children[0].killed, true);
  assert.ok(await provider.speak('새 주문'));assert.equal(children.length, 2);
});

test('worker timeouts and failures return fixed messages without echoed speech', async t => {
  const {provider, children} = fixture(() => {}, {speechTimeoutMs: 15});
  t.after(() => provider.close());
  await assert.rejects(provider.speak('private utterance'), error => error.code === 'local_speech_unavailable' && !error.message.includes('private'));
  assert.equal(children[0].killed, true);
});

test('cancelled queued speech never executes and closing rejects further work', async t => {
  let respondFirst;
  const operations = [];
  const {provider} = fixture((request, respond) => {operations.push(request.text);respondFirst = respond;});
  t.after(() => provider.close());
  const first = provider.speak('first');
  const controller = new AbortController();
  const second = provider.speak('cancelled', controller.signal);
  await new Promise(resolve => setImmediate(resolve));
  controller.abort();respondFirst({ok: true, result: {mimeType: 'audio/wav', base64: 'UklGRg=='}});
  await first;await assert.rejects(second, error => error.name === 'AbortError');
  assert.deepEqual(operations, ['first']);provider.close();
  await assert.rejects(provider.speak('closed'), /로컬 음성 엔진/);
});
