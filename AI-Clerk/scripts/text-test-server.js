import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { randomBytes, randomUUID } from 'node:crypto';
import { z } from 'zod';
import { OrderService } from '../server/service.js';
import { AppError, requireValue } from '../server/errors.js';
import { findItem, price, total } from '../server/catalog.js';
import { redact, safeError } from '../server/redaction.js';

const signalNames = {
  'staff.assistance_requested': '직원 도움 요청',
  'points.simulation_requested': '포인트 선택',
  'payment.simulation_requested': '카드 결제 처리',
};
const stageNames = ['종료', '포장·매장 선택', '카테고리 선택', '메뉴 선택', '옵션·수량 선택', '장바구니 담기', '장바구니 확인', '결제 동의·포인트 선택', '주문 완료 처리'];

// Development harness only. Production /playback and signal confirmation rules stay intact.
export class TextTestHarness {
  constructor(catalog, provider, options = {}) {
    this.catalog = catalog;
    this.provider = provider;
    this.service = new OrderService(catalog, provider, options);
    this.clients = new Map();
  }
  browser() {
    this.service.cleanup();
    for (const [key, client] of this.clients) if (Date.now() - client.touched > 3600000) this.clients.delete(key);
    requireValue(this.clients.size < 100, 'capacity', '테스트 탭이 너무 많습니다. 테스트 서버를 다시 실행해 주세요.', 503);
    const token = randomBytes(32).toString('base64url');
    this.clients.set(token, {kioskId: 'text-test-' + randomUUID(), sessionId: null, touched: Date.now()});
    return token;
  }
  client(token) {
    const client = this.clients.get(token);
    requireValue(client && Date.now() - client.touched < 3600000, 'test_session_expired', '테스트 화면을 새로고침해 주세요.', 403);
    client.touched = Date.now();
    return client;
  }
  async start(token) {
    const client = this.client(token);
    if (client.sessionId) {
      try { this.service.reset(client.kioskId, client.sessionId); }
      catch (error) { if (error.code !== 'session_not_found') throw error; }
    }
    const reply = await this.service.start(client.kioskId, randomUUID());
    client.sessionId = reply.sessionId;
    return this.settle(client, reply);
  }
  async message(token, body) {
    const client = this.client(token);
    requireValue(client.sessionId, 'start_required', '새 주문을 먼저 시작해 주세요.', 409);
    const reply = await this.service.turn(client.kioskId, client.sessionId, body);
    return this.settle(client, reply);
  }
  async state(token) {
    const client=this.client(token);
    requireValue(client.sessionId,'start_required','새 주문을 먼저 시작해 주세요.',409);
    return this.settle(client,this.service.envelope(this.service.get(client.kioskId,client.sessionId)));
  }
  async settle(client, initial) {
    let reply = initial;
    const messages = [];
    for (let count = 0; count < 12; count++) {
      if (reply.question) {
        messages.push({id: reply.question.id, kind: 'assistant', text: reply.question.text});
        // A text test simulates guide delivery; it never claims actual audio was played.
        if(!reply.question.delivered) reply = this.service.playback(client.kioskId, reply.sessionId, {questionId: reply.question.id, status: 'played'});
      }
      const event = reply.signals.find(signal => signal.status === 'pending');
      if (!event || event.type==='payment.simulation_requested' && event.remainingMs>0) return this.view(reply, messages);
      requireValue(Object.hasOwn(signalNames, event.type), 'unknown_test_signal', '지원하지 않는 테스트 신호입니다.', 500);
      messages.push({id: event.id, kind: 'signal', text: `시연 신호 확인: ${signalNames[event.type]} (실제 실행 없음)`});
      reply = await this.service.signalResult(client.kioskId, reply.sessionId, event.id, {requestId: randomUUID(), status: 'completed'});
    }
    throw new AppError(500, 'test_signal_loop', '테스트 신호 처리를 완료하지 못했습니다. 새 주문을 시작해 주세요.');
  }
  view(reply, messages) {
    return {messages, stage: reply.stage, stageName: stageNames[reply.stage], phase: reply.state.phase,
      orderNumber:reply.state.orderNumber, waiting:reply.state.phase==='payment_wait',
      remainingMs:reply.signals.find(e=>e.type==='payment.simulation_requested')?.remainingMs ?? 0,
      ended: reply.ended, questionId: reply.question?.id,
      cart: reply.state.cart.map(line => ({name: findItem(this.catalog, line.itemId).name,
        quantity: line.quantity, temperature: line.temperature, size: line.size, requests: line.requests,
        amount: price(this.catalog, line)})), total: total(this.catalog, reply.state.cart)};
  }
  close() { for (const session of this.service.sessions.values()) session.controller.abort(); this.provider.close?.(); }
}

const messageSchema = z.object({requestId: z.string().uuid(), questionId: z.string().uuid(), text: z.string().trim().min(1).max(3000)}).strict();
async function body(req) {
  requireValue(req.headers['content-type']?.split(';')[0] === 'application/json', 'content_type', 'JSON 요청이 필요합니다.', 415);
  const chunks = []; let length = 0;
  for await (const chunk of req) {
    length += chunk.length;
    requireValue(length <= 20000, 'too_long', '메시지는 3,000자 이하로 입력해 주세요.', 413);
    chunks.push(chunk);
  }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); }
  catch { throw new AppError(400, 'invalid_json', '요청 형식을 확인해 주세요.'); }
}

export async function createTextTestServer(harness, {mock = false, secrets = []} = {}) {
  const assets = new Map(await Promise.all([
    ['/','text/html; charset=utf-8','index.html'],
    ['/app.js','text/javascript; charset=utf-8','app.js'],
    ['/app.css','text/css; charset=utf-8','app.css'],
  ].map(async ([route, type, name]) => [route, {type, data: await readFile(new URL(`./text-test-ui/${name}`, import.meta.url), 'utf8')}])));
  const server = http.createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    try {
      const port = server.address().port;
      const hosts = [`127.0.0.1:${port}`, `localhost:${port}`];
      requireValue(hosts.includes(req.headers.host), 'invalid_host', '로컬 테스트 주소로 접속해 주세요.', 403);
      const route = new URL(req.url, 'http://127.0.0.1').pathname;
      if (req.method === 'GET' && assets.has(route)) {
        const asset = assets.get(route);
        const content = route === '/' ? asset.data.replace('__TEST_TOKEN__', harness.browser()).replace('__MODE__', mock ? 'mock' : 'claude') : asset.data;
        res.setHeader('Content-Type', asset.type); res.end(content); return;
      }
      requireValue(req.method === 'POST' && ['/api/start','/api/message','/api/state'].includes(route), 'not_found', '없는 테스트 경로입니다.', 404);
      requireValue(req.headers.origin === `http://${req.headers.host}`, 'origin', '테스트 화면에서 요청해 주세요.', 403);
      const token = req.headers['x-test-token']; harness.client(token);
      const input = await body(req);
      let result;
      if (route === '/api/start') {z.object({}).strict().parse(input); result = await harness.start(token);}
      else if(route==='/api/state') {z.object({}).strict().parse(input);result=await harness.state(token);}
      else result = await harness.message(token, messageSchema.parse(input));
      res.end(JSON.stringify(redact(result, secrets)));
    } catch (error) {
      const validation = error instanceof z.ZodError;
      res.statusCode = validation ? 400 : error instanceof AppError ? error.status : 502;
      const message = validation ? '메시지는 1~3,000자로 입력해 주세요.' : error instanceof AppError ? error.message : safeError(error);
      res.end(JSON.stringify({error: {message: redact(message, secrets)}}));
    }
  });
  server.requestTimeout = 10000;
  return server;
}
