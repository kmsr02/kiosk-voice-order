import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { AppError } from './errors.js';

const unavailable = () => new AppError(503, 'local_speech_unavailable', '서버의 로컬 음성 엔진을 확인해 주세요. 설치와 모델 준비가 필요합니다.');

// Only operating-system necessities and explicit model settings reach the worker.
// Neither Claude/kiosk keys nor legacy OpenAI credentials are inherited.
export function speechEnvironment(config, env = process.env) {
  const allow = new Set(['path','systemroot','windir','temp','tmp','tmpdir','home','userprofile','localappdata','appdata','lang','lc_all','ld_library_path']);
  return {
    ...Object.fromEntries(Object.entries(env).filter(([key]) => allow.has(key.toLowerCase()))),
    PYTHONUTF8: '1', PYTHONUNBUFFERED: '1', HF_HUB_OFFLINE: '1', HF_HUB_DISABLE_TELEMETRY: '1',
    HF_HUB_DISABLE_PROGRESS_BARS: '1', DO_NOT_TRACK: '1',
    LOCAL_STT_MODEL_PATH: config.sttModelPath, LOCAL_TTS_MODEL_PATH: config.ttsModelPath,
    LOCAL_TTS_PROFILE: config.ttsProfilePath,
    SPEECH_CPU_THREADS: String(config.speechThreads),
  };
}

export class LocalSpeechProvider {
  #config;
  #spawn;
  #child;
  #pending;
  #queue = Promise.resolve();
  #waiting = 0;
  #closed = false;
  constructor(config, spawnImpl = spawn) {
    this.#config = {speechPython: config.speechPython, sttModelPath: config.sttModelPath,
      ttsModelPath: config.ttsModelPath, ttsProfilePath: config.ttsProfilePath,
      speechThreads: config.speechThreads, speechTimeoutMs: config.speechTimeoutMs};
    this.#spawn = spawnImpl;
  }
  #worker() {
    if (this.#child) return this.#child;
    const child = this.#spawn(this.#config.speechPython, ['-u', fileURLToPath(new URL('./speech_worker.py', import.meta.url))],
      {windowsHide: true, stdio: ['pipe','pipe','ignore'], env: speechEnvironment(this.#config)});
    this.#child = child;
    let buffered = '';
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', chunk => {
      if (child !== this.#child) return;
      buffered += chunk;
      if (buffered.length > 24 * 1024 * 1024) { this.#stop(unavailable()); return; }
      let newline;
      while ((newline = buffered.indexOf('\n')) >= 0) {
        const line = buffered.slice(0, newline); buffered = buffered.slice(newline + 1);
        let reply;
        try { reply = JSON.parse(line); } catch { this.#stop(unavailable()); return; }
        const pending = this.#pending;
        if (!pending || reply?.id !== pending.id) { this.#stop(unavailable()); return; }
        pending.finish(reply.ok === true ? null : unavailable(), reply.result);
      }
    });
    const failed = () => { if (child === this.#child) this.#stop(unavailable()); };
    child.on('error', failed); child.on('exit', failed); child.stdin.on('error', failed);
    return child;
  }
  #stop(error) {
    const child = this.#child; this.#child = null;
    this.#pending?.finish(error);
    child?.kill();
  }
  async #call(op, payload, signal) {
    if (this.#closed) throw unavailable();
    signal?.throwIfAborted();
    if (this.#waiting >= 64) throw new AppError(503, 'speech_busy', '음성 서버가 사용 중입니다. 잠시 후 다시 시도해 주세요.');
    this.#waiting++;
    const previous = this.#queue;
    let release;
    this.#queue = new Promise(resolve => {release = resolve;});
    try {
      await previous;
      signal?.throwIfAborted();
      if (this.#closed) throw unavailable();
      return await new Promise((resolve, reject) => {
        const id = randomUUID();
        const abort = () => this.#stop(signal.reason);
        const timer = setTimeout(() => this.#stop(unavailable()), this.#config.speechTimeoutMs);
        const finish = (error, result) => {
          clearTimeout(timer); signal?.removeEventListener('abort', abort); this.#pending = null;
          error ? reject(error) : resolve(result);
        };
        this.#pending = {id, finish};
        signal?.addEventListener('abort', abort, {once: true});
        try { this.#worker().stdin.write(JSON.stringify({id, op, ...payload}) + '\n'); }
        catch { this.#stop(unavailable()); }
      });
    } finally { this.#waiting--; release(); }
  }
  async transcribe(audio, catalog, signal) {
    if (!['audio/wav','audio/webm','audio/mpeg','audio/mp4','audio/ogg'].includes(audio.mimeType)) throw new AppError(400, 'audio_format', '지원하지 않는 오디오 형식입니다.');
    const result = await this.#call('transcribe', {audio, menuNames: catalog.categories.flatMap(c => c.items.map(i => i.name))}, signal);
    if (typeof result?.text !== 'string') throw unavailable();
    return result.text.trim();
  }
  async speak(text, signal, {inputPrefix = null} = {}) {
    const result = await this.#call('speak', {text, inputPrefix}, signal);
    if (result?.mimeType !== 'audio/wav' || typeof result.base64 !== 'string' || !result.base64.startsWith('UklGR')) throw unavailable();
    return result;
  }
  close() { this.#closed = true; this.#stop(unavailable()); }
}
