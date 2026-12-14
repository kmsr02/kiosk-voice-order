import { fileURLToPath } from 'node:url';
import path from 'node:path';

export const projectRoot = fileURLToPath(new URL('../', import.meta.url));

function integer(env, name, fallback, max) {
  const value = Number(env[name] || fallback);
  if (!Number.isSafeInteger(value) || value < 1 || value > max) throw new Error(`${name} must be 1..${max}`);
  return value;
}

export function readSpeechConfig(env = process.env) {
  return {
    speechPython: path.resolve(projectRoot, env.SPEECH_PYTHON || (process.platform === 'win32' ? '.venv-speech/Scripts/python.exe' : '.venv-speech/bin/python')),
    sttModelPath: path.resolve(projectRoot, env.LOCAL_STT_MODEL_PATH || '.models/whisper-small'),
    ttsModelPath: path.resolve(projectRoot, env.LOCAL_TTS_MODEL_PATH || '.models/piper/ko_KR-kss-medium.onnx'),
    ttsProfilePath: path.resolve(projectRoot, env.LOCAL_TTS_PROFILE || 'server/tts_profiles/default.json'),
    speechThreads: integer(env, 'SPEECH_CPU_THREADS', 4, 128),
    speechTimeoutMs: integer(env, 'SPEECH_TIMEOUT_MS', 120000, 300000),
  };
}

export function readConfig(env = process.env) {
  const provider = env.AI_PROVIDER === 'claude' ? 'anthropic' : env.AI_PROVIDER || 'anthropic';
  if (!['anthropic', 'mock'].includes(provider)) throw new Error('AI_PROVIDER must be anthropic or mock; OpenAI API is no longer used');
  const host = env.HOST || '127.0.0.1';
  let tokens;
  try { tokens = JSON.parse(env.KIOSK_TOKENS_JSON || '{}'); }
  catch { throw new Error('KIOSK_TOKENS_JSON must be valid JSON (values are not logged)'); }
  if (!tokens || Array.isArray(tokens) || typeof tokens !== 'object') throw new Error('KIOSK_TOKENS_JSON must be an object');
  if (provider === 'mock' && ['127.0.0.1', 'localhost', '::1'].includes(host) && !Object.keys(tokens).length) {
    tokens['demo-kiosk'] = 'local-demo-token';
  }
  if (!Object.keys(tokens).length || Object.entries(tokens).some(([id, token]) => !id || typeof token !== 'string' || token.length < 16)) {
    throw new Error('KIOSK_TOKENS_JSON must contain a token (16+ characters) for each kiosk');
  }
  if (provider === 'anthropic' && !env.ANTHROPIC_API_KEY) throw new Error('Set ANTHROPIC_API_KEY using python scripts/configure-local.py --provider anthropic');
  if (provider === 'anthropic' && !env.ANTHROPIC_API_KEY.startsWith('sk-ant-')) throw new Error('ANTHROPIC_API_KEY must be a Claude Console API key');
  const anthropicTimeoutMs = integer(env, 'ANTHROPIC_TIMEOUT_MS', 45000, 120000);
  const config = {
    provider, host, port: Number(env.PORT || 8787),
    menuPath: path.resolve(projectRoot, env.MENU_DATA_PATH || './docs/menu-data.js'),
    ...readSpeechConfig(env),
    anthropicIntentModel: env.ANTHROPIC_INTENT_MODEL || 'claude-haiku-5-5',
    anthropicWorkspaceId: env.ANTHROPIC_WORKSPACE_ID || undefined,
    anthropicTimeoutMs,
    sessionTtlMs: Number(env.SESSION_TTL_MS || 3600000),
    maxSessions: Number(env.MAX_SESSIONS || 100),
  };
  // Configuration serialization must not accidentally turn credentials into logs or API data.
  Object.defineProperties(config, {
    anthropicApiKey: {value:env.ANTHROPIC_API_KEY,enumerable:false},
    tokens: {value:tokens,enumerable:false},
  });
  return config;
}
