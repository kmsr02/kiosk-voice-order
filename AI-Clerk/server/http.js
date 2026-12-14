import http from 'node:http';
import { timingSafeEqual } from 'node:crypto';
import { z } from 'zod';
import { AppError, requireValue } from './errors.js';
import { redact } from './redaction.js';

const requestId = z.string().min(1).max(100);
const questionId = z.string().uuid();
const audioSchema = z.object({ mimeType: z.enum(['audio/wav','audio/webm','audio/mpeg','audio/mp4','audio/ogg']),
  base64: z.string().min(4).max(8_000_000).regex(/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/) }).strict();
const turnSchema = z.object({ requestId, questionId, text: z.string().max(3000).optional(), audio: audioSchema.optional() }).strict()
  .refine(v => (v.text !== undefined) !== (v.audio !== undefined), 'Provide text or audio, not both');
const playbackSchema = z.object({ questionId, status: z.enum(['played','failed','interrupted']),
  playedMs: z.number().finite().min(0).max(120000).optional() }).strict()
  .refine(v => v.status !== 'interrupted' || v.playedMs !== undefined, 'Interrupted playback needs playedMs');
const resultSchema = z.object({ requestId, status: z.enum(['completed','failed']) }).strict();
const speechSchema = z.object({ requestId, questionId }).strict();
function tokenEquals(actual, expected) {
  const a = Buffer.from(actual), b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}
async function jsonBody(req) {
  requireValue(req.headers['content-type']?.split(';')[0] === 'application/json', 'content_type', 'JSON 요청이 필요합니다.', 415);
  const chunks = []; let length = 0;
  for await (const chunk of req) {
    length += chunk.length;
    if (length > 8_100_000) throw new AppError(413, 'body_too_large', '음성 메시지가 너무 큽니다.');
    chunks.push(chunk);
  }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); }
  catch { throw new AppError(400, 'invalid_json', '올바른 JSON 요청이 필요합니다.'); }
}
export function createServer(service, config) {
  const server = http.createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    try {
      const pathname = new URL(req.url, 'http://localhost').pathname;
      if (req.method === 'GET' && pathname === '/health') {
        res.end(JSON.stringify({ status: 'ok', provider: config.provider, catalogVersion: service.catalog.version })); return;
      }
      const kioskId = req.headers['x-kiosk-id'];
      const token = req.headers.authorization?.replace(/^Bearer /, '') || '';
      requireValue(typeof kioskId === 'string' && Object.hasOwn(config.tokens, kioskId) && tokenEquals(token, config.tokens[kioskId]),
        'unauthorized', '키오스크 인증이 필요합니다.', 401);
      requireValue(!req.headers.origin, 'browser_request', '이 API는 키오스크의 백그라운드 연결용입니다.', 403);
      let result;
      if (req.method === 'POST' && pathname === '/v1/sessions') {
        const body = z.object({ requestId }).strict().parse(await jsonBody(req));
        result = await service.start(kioskId, body.requestId);
      } else {
        const match = pathname.match(/^\/v1\/sessions\/([a-f0-9-]+)(?:\/(turns|playback|speech|reset|signals)(?:\/([a-f0-9-]+)\/(result|retry))?)?$/);
        requireValue(match, 'not_found', '없는 경로입니다.', 404);
        const [, id, action, signalId, signalAction] = match;
        if (req.method === 'GET' && !action) result = service.envelope(service.get(kioskId, id));
        else if (req.method === 'POST') {
          const body = await jsonBody(req);
          if (action === 'turns') result = await service.turn(kioskId, id, turnSchema.parse(body));
          else if (action === 'playback') result = service.playback(kioskId, id, playbackSchema.parse(body));
          else if (action === 'speech') result = await service.speech(kioskId, id, speechSchema.parse(body));
          else if (action === 'reset') { z.object({}).strict().parse(body); result = service.reset(kioskId, id); }
          else if (action === 'signals' && signalId && signalAction === 'result') result = await service.signalResult(kioskId, id, signalId, resultSchema.parse(body));
          else if (action === 'signals' && signalId && signalAction === 'retry') result = await service.retrySignal(kioskId,id,signalId,z.object({requestId}).strict().parse(body));
          else throw new AppError(404, 'not_found', '없는 경로입니다.');
        } else throw new AppError(405, 'method_not_allowed', '허용되지 않은 요청입니다.');
      }
      res.end(JSON.stringify(result));
    } catch (error) {
      const validation = error instanceof z.ZodError;
      res.statusCode = validation ? 400 : error.status >= 400 && error.status <= 599 ? error.status : 502;
      res.end(JSON.stringify({ error: { code: validation ? 'invalid_request' : error instanceof AppError ? error.code : 'service_unavailable',
        message: error instanceof AppError ? redact(error.message, [config.anthropicApiKey, ...Object.values(config.tokens)]) : validation ? '요청 형식을 확인해 주세요.' : '음성 서비스를 처리하지 못했습니다. 같은 요청 ID로 다시 시도해 주세요.' } }));
    }
  });
  server.requestTimeout = 120000; server.headersTimeout = 10000;
  return server;
}
