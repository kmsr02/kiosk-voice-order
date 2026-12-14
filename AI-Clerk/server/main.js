import { readConfig } from './config.js';
import { loadCatalog } from './catalog.js';
import { createProvider } from './providers.js';
import { OrderService } from './service.js';
import { createServer } from './http.js';
import { redact } from './redaction.js';

try {
  const config = readConfig();
  const catalog = await loadCatalog(config.menuPath);
  const provider = createProvider(config);
  const secrets = [config.anthropicApiKey, ...Object.values(config.tokens)];
  const service = new OrderService(catalog, provider, { ...config, logger: event => console.log(JSON.stringify(redact(event, secrets))) });
  const server = createServer(service, config);
  const cleanup = setInterval(() => service.cleanup(), 60000).unref();
  server.listen(config.port, config.host, () => console.log(`AI Clerk: http://${config.host}:${config.port} (${config.provider})`));
  const close = () => { clearInterval(cleanup); for (const session of service.sessions.values()) session.controller.abort(); provider.close?.(); server.close(); };
  process.on('SIGINT', close); process.on('SIGTERM', close);
} catch (error) { console.error(redact(error.message, [process.env.OPENAI_API_KEY, process.env.ANTHROPIC_API_KEY])); process.exitCode = 1; }
