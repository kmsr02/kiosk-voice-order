// Test launcher for the REAL AI-Clerk modules. No changes to that repository.
// stdin EOF / {"command":"stop"} owns graceful shutdown of this child only.
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import readline from 'node:readline';

const root = path.resolve(process.argv[2]);
const load = name => import(pathToFileURL(path.join(root, 'server', name)).href);
let server, provider, service, cleanup, speech, closing = false;
let secrets = Object.entries(process.env).filter(([k]) => /KEY|TOKEN|SECRET/i.test(k)).map(([,v]) => v);
let redact = value => String(value).replace(/\bsk-[\w-]+/g, '[REDACTED]');
const send = event => console.log(JSON.stringify(redact(event, secrets)));
const stop = () => {
  if (closing) return;
  closing = true;
  clearInterval(cleanup);
  for (const session of service?.sessions.values() || []) session.controller.abort();
  provider?.close?.();
  speech?.close?.();
  server?.closeAllConnections();
  if (server?.listening) server.close(() => process.exit(process.exitCode || 0));
  else process.exit(process.exitCode || 0);
};
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
const input = readline.createInterface({input:process.stdin});
let launch;
const assigned = new Promise(resolve => { launch = resolve; });
input.on('line', line => {
  try {
    const command = JSON.parse(line).command;
    if (command === 'stop') stop();
    else if (command === 'launch') launch();
  } catch {}
});
input.on('close', stop);
process.stdout.on('error', stop);
if (process.env.CLERK_TEST_MANAGED === '1') await assigned;
try {
  ({redact} = await load('redaction.js'));
  const {readConfig} = await load('config.js');
  const {loadCatalog, findItem, price, total} = await load('catalog.js');
  const {createProvider} = await load('providers.js');
  const {OrderService} = await load('service.js');
  const {createServer} = await load('http.js');
  const config = readConfig();
  secrets = [...secrets, config.anthropicApiKey, ...Object.values(config.tokens)];
  const catalog = await loadCatalog(config.menuPath);
  const ppaso = process.env.CLERK_TEST_TTS === 'ppaso';
  if (ppaso) {
    const {LocalSpeechProvider} = await load('local-speech.js');
    speech = new LocalSpeechProvider(config);
  }
  provider = createProvider(config, speech ? {localSpeech: speech} : {});
  // Test-only mock intent may still use real Ppaso speech, never a paid API.
  if (ppaso && config.provider === 'mock') provider.speak = speech.speak.bind(speech);
  if (ppaso) {
    send({event:'server_preparing', message:'Ppaso 안내 음성 준비 중'});
    const started = performance.now();
    await speech.speak('안녕하세요.', AbortSignal.timeout(30000));
    if (closing) { speech.close(); process.exit(0); }
    send({event:'tts_ready', engine:'ppaso', warmup_ms: Math.round(performance.now() - started)});
  }
  // Project a read-only cart for the test UI using the same server price functions.
  class DisplayOrderService extends OrderService {
    snapshot(session) {
      const reply = super.snapshot(session);
      reply.state.cartView = reply.state.cart.map(line => ({
        lineId: line.lineId, name: findItem(catalog, line.itemId).name, amount: price(catalog, line)
      }));
      reply.state.total = total(catalog, reply.state.cart);
      return reply;
    }
  }
  service = new DisplayOrderService(catalog, provider, {...config, logger: event => send(event)});
  server = createServer(service, config);
  let retried = false;
  server.on('error', error => {
    if (error.code === 'EADDRINUSE' && process.env.CLERK_TEST_AUTO_PORT === '1' && !retried && !closing) {
      retried = true;
      send({event:'server_preparing', message:'기존 서버를 유지하고 빈 포트를 자동 선택합니다.'});
      server.listen(0, config.host);
      return;
    }
    process.exitCode = 1; send({event:'server_error', code:error.code || 'listen_failed'}); stop();
  });
  cleanup = setInterval(() => service.cleanup(), 60000).unref();
  server.on('listening', () => send({event:'server_ready', host:config.host,
    port:server.address().port, provider:config.provider, tts: ppaso ? 'ppaso' : 'configured',
    item_names: Object.fromEntries(catalog.categories.flatMap(c => c.items.map(i => [i.id, i.name])))}));
  server.listen(config.port, config.host);
} catch (error) {
  // Do not serialize stacks/config/env; redact known credentials even in validation errors.
  process.exitCode = 1;
  send({event:'server_error', message:error.message});
  stop();
}
