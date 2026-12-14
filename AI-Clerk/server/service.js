import { createHash, randomUUID } from 'node:crypto';
import { newOrder, prompt, applyIntent, applySignal, stageOf } from './order.js';
import { explicitConsent } from './providers.js';
import { intentSchema, emptyIntent } from './intent.js';
import { resolveInterpretation, resolveContextualSelection, currentSelectionChoices } from './interpretation-policy.js';
import { resolveCompoundOrder } from './order-utterance.js';
import { AppError, requireValue } from './errors.js';
import { inputPrefix } from './input-window.js';

const fingerprint = body => createHash('sha256').update(JSON.stringify(body)).digest('hex');
const terminal = phase => ['complete', 'ended'].includes(phase);
export class OrderService {
  constructor(catalog, provider, options = {}) {
    this.catalog = catalog; this.provider = provider;
    this.now = options.now || Date.now; this.nextOrderNumber = 1;
    this.sessions = new Map(); this.starts = new Map(); this.active = new Map();
    this.ttl = options.sessionTtlMs || 3600000; this.maxSessions = options.maxSessions || 100;
    this.logger = options.logger || (() => {});
    this.assistanceAfter = options.assistanceAfter ?? 3;
  }
  cleanup() {
    const now = Date.now();
    for (const [id, session] of this.sessions) if (now - session.touchedAt > this.ttl) {
      session.controller.abort(); this.sessions.delete(id);
      if (this.active.get(session.kioskId) === id) this.active.delete(session.kioskId);
    }
    for (const [key, id] of this.starts) if (!this.sessions.has(id)) this.starts.delete(key);
  }
  get(kioskId, sessionId) {
    this.cleanup();
    const s = this.sessions.get(sessionId);
    requireValue(s && s.kioskId === kioskId, 'session_not_found', '주문 세션이 없거나 만료되었습니다.', 404);
    s.touchedAt = Date.now(); return s;
  }
  ensureOpen(s) { requireValue(!s.reset && !s.controller.signal.aborted, 'session_ended', '초기화된 주문입니다. 새 주문을 시작해 주세요.', 409); }
  snapshot(s) {
    return { sessionId: s.id, kioskId: s.kioskId, stage: stageOf(s.state.phase), state: structuredClone(s.state),
      question: s.question ? structuredClone(s.question) : null,
      signals: structuredClone(s.events.filter(e => e.status === 'pending' || e.status === 'failed').map(e=>({...e,
        ...(e.type==='payment.simulation_requested' ? {remainingMs:e.readyAt==null ? e.payload.delayMs : Math.max(0,e.readyAt-this.now())} : {})}))),
      ended: terminal(s.state.phase), processing: s.busy, provider: this.provider.name || 'custom' };
  }
  async synthesize(s) {
    const question = s.question;
    question.inputWindow = null;
    question.delivered = false;
    question.interrupted = false;
    for (const event of s.events) if (event.questionId === question.id) { event.playbackConfirmed = false; event.readyAt = null; }
    try {
      const audio = await this.provider.speak(question.text, s.controller.signal, { inputPrefix: s.inputPrefix });
      this.ensureOpen(s);
      if (s.question !== question) throw new AppError(409, 'stale_question', '안내가 변경되었습니다.');
      question.audio = audio; question.audioError = null;
      const window = audio?.inputWindow;
      if (s.inputPrefix && Number.isInteger(window?.frame) && window.frame > 0 &&
          Number.isInteger(window.sampleRate) && window.sampleRate >= 8000 && window.sampleRate <= 96000 &&
          Number.isFinite(window.afterMs) && window.afterMs === Math.ceil(window.frame * 1000 / window.sampleRate) &&
          window.afterMs <= Math.ceil(audio.durationMs)) {
        question.inputWindow = { ...window, preRollMs: 300 };
      }
    } catch (error) {
      this.ensureOpen(s);
      question.audio = null; question.audioError = 'tts_unavailable';
      this.logger({ event: 'tts_failed', sessionId: s.id, code: error.code || 'provider_error' });
    }
  }
  async commit(s, result) {
    this.ensureOpen(s);
    s.state = result.state;
    if (terminal(s.state.phase)) {
      for (const event of s.events) if (['pending','failed'].includes(event.status)) event.status='cancelled';
      s.state.waitingSignal=null; s.state.staffSignal=null; s.state.pending=null;
    }
    s.inputPrefix = inputPrefix(this.catalog, result);
    s.question = { id: randomUUID(), text: result.text, orderRevision: s.state.revision, delivered: false, interrupted: false, inputWindow: null, audio: null, audioError: null };
    for (const event of result.events) s.events.push({ ...event, sessionId: s.id, sequence: ++s.sequence,
      questionId: event.type === 'payment.simulation_requested' ? s.question.id : null, playbackConfirmed: false });
    const transitions = result.transitions.length ? result.transitions : [{ stage: stageOf(s.state.phase), phase: s.state.phase }];
    s.notifications = transitions.map(t => ({ type: 'order.stage_changed', sessionId: s.id, sequence: ++s.sequence, ...t }));
    for (const e of result.events.filter(e => e.status === 'notification')) s.notifications.push(e);
    this.logger({ event: 'order_state', sessionId: s.id, phase: s.state.phase, revision: s.state.revision, signals: result.events.map(e => e.type) });
    await this.synthesize(s);
  }
  async start(kioskId, requestId) {
    this.cleanup();
    const key = `${kioskId}:${requestId}`;
    if (this.starts.has(key)) {
      const old = this.sessions.get(this.starts.get(key));
      if (old.startPromise) await old.startPromise;
      return this.envelope(old);
    }
    const active = this.sessions.get(this.active.get(kioskId));
    if (active && !active.reset && (!terminal(active.state.phase) || !active.question?.delivered)) {
      if (active.startPromise) await active.startPromise;
      return this.envelope(active);
    }
    requireValue(this.sessions.size < this.maxSessions, 'capacity', '서버의 주문 처리 한도에 도달했습니다.', 503);
    const s = { id: randomUUID(), kioskId, state: newOrder(), events: [], notifications: [], sequence: 0,
      question: null, recentTurns: [], failureCount: 0, requests: new Map(), busy: true, reset: false, controller: new AbortController(), touchedAt: Date.now() };
    s.state.catalogVersion = this.catalog.version;
    this.sessions.set(s.id, s); this.starts.set(key, s.id); this.active.set(kioskId, s.id);
    s.startPromise = this.commit(s, { state: s.state, events: [], transitions: [], text:
      `안녕하세요. AI 주문 비서입니다. ${prompt(this.catalog, s.state)}` });
    try { await s.startPromise; } finally { s.busy = false; s.startPromise = null; }
    return this.envelope(s);
  }
  envelope(s) { return { ...this.snapshot(s), notifications: structuredClone(s.notifications) }; }
  async once(s, requestId, payload, operation) {
    const hash = fingerprint(payload), previous = s.requests.get(requestId);
    if (previous) {
      requireValue(previous.hash === hash, 'request_conflict', '같은 요청 ID에 다른 내용을 사용할 수 없습니다.', 409);
      if (previous.promise) await previous.promise;
      return this.envelope(s);
    }
    this.ensureOpen(s);
    requireValue(!s.busy, 'turn_in_progress', '이전 요청을 처리하고 있습니다.', 409);
    requireValue(s.requests.size < 1000, 'session_limit', '주문 세션 한도입니다. 초기화 후 다시 시작해 주세요.', 409);
    s.busy = true;
    const record = { hash, promise: null }; s.requests.set(requestId, record);
    record.promise = (async () => { await operation(); this.ensureOpen(s); })();
    try { await record.promise; }
    catch (error) { s.requests.delete(requestId); throw error; }
    finally { s.busy = false; record.promise = null; }
    return this.envelope(s);
  }
  async turn(kioskId, sessionId, body) {
    const s = this.get(kioskId, sessionId);
    return this.once(s, body.requestId, { type: 'turn', ...body }, async () => {
      requireValue(!terminal(s.state.phase), 'order_finished', '이미 끝난 주문입니다.', 409);
      requireValue(s.question?.id === body.questionId, 'stale_question', '이전 안내에 대한 답변입니다. 현재 안내를 확인해 주세요.', 409);
      requireValue(s.question.delivered || s.question.interrupted, 'playback_required', '안내 재생 또는 발화 허용 시점 확인이 먼저 필요합니다.', 409);
      const text = body.text ?? await this.provider.transcribe(body.audio, this.catalog, s.controller.signal);
      this.ensureOpen(s);
      const context = { ...s.state, currentQuestion: s.question.text, recentTurns: structuredClone(s.recentTurns),
        selectionChoices: currentSelectionChoices(s.state,this.catalog) };
      const compoundOrder=resolveCompoundOrder(text,s.state,this.catalog);
      const contextualSelection=compoundOrder ?? resolveContextualSelection(text,s.state,this.catalog);
      let intent = contextualSelection?.intent ?? (explicitConsent(text) ? emptyIntent({action:'confirm'})
        : text.trim() ? intentSchema.parse(await this.provider.interpret(text, context, this.catalog, s.controller.signal)) : emptyIntent());
      this.ensureOpen(s);
      const compact = text.replace(/[\s.!?]/g, '');
      const namedCategory = this.catalog.categories.find(c => compact === c.name || compact === c.name + '요');
      if (s.state.phase === 'category' && namedCategory) intent = emptyIntent({ action: 'answer', categoryId: namedCategory.id });
      if (s.state.phase === 'more_order' && explicitConsent(text) && /진행|계속|결제|다음|넘어/.test(compact)) intent = emptyIntent({action:'checkout'});
      // Short, unambiguous navigation is deterministic even if the model misses it.
      if (['more_order','cart_review','points'].includes(s.state.phase) && /^(다른메뉴|메뉴|추가주문)(요|할게요)?$/.test(compact)) intent = emptyIntent({action:'add_more'});
      // Cart confirmation now authorizes the simulation; require a spoken affirmative.
      if (intent.action === 'confirm' && !explicitConsent(text)) intent = emptyIntent();
      const interpretation=compoundOrder ?? resolveInterpretation(text,s.state,intent,this.catalog);
      intent=interpretation.intent;
      let result;
      try {
        result = applyIntent(this.catalog, s.state, intent);
        if(interpretation.announcement && !result.retry) result.text=interpretation.announcement+result.text;
      }
      catch (error) {
        if (!(error instanceof AppError) || error.status !== 400) throw error;
        const state = structuredClone(s.state);
        result = { state, events: [], transitions: [], retry:true, text: `${error.message} ${prompt(this.catalog, state)}` };
      }
      s.failureCount=result.retry ? s.failureCount+1 : 0;
      if(result.retry && s.failureCount % this.assistanceAfter===0) result.text+=' 직원의 도움이 필요하면 직원 불러주세요라고 말씀해 주세요.';
      await this.commit(s, result);
      s.recentTurns.push({question: context.currentQuestion, utterance: text.slice(0, 3000)});
      s.recentTurns = s.recentTurns.slice(-8);
    });
  }
  playback(kioskId, sessionId, body) {
    const s = this.get(kioskId, sessionId); this.ensureOpen(s);
    requireValue(s.question?.id === body.questionId, 'stale_question', '이전 안내의 재생 결과입니다.', 409);
    requireValue(!s.busy, 'turn_in_progress', '이전 요청을 처리하고 있습니다.', 409);
    requireValue(body.status === 'failed' || !s.question.audioError, 'speech_unavailable', '음성 생성부터 다시 시도해 주세요.', 409);
    if (body.status === 'interrupted') {
      const window = s.question.inputWindow;
      requireValue(window && Number.isFinite(body.playedMs) && body.playedMs >= window.afterMs &&
        body.playedMs <= Math.ceil(s.question.audio.durationMs), 'input_not_open', '발화 허용 시점까지 안내 재생이 필요합니다.', 409);
      s.question.interrupted = true;
      // An interrupted question is answerable, but is not a completed broadcast.
    }
    if (body.status === 'played') {
      s.question.delivered = true;
      for (const event of s.events) if (event.questionId === body.questionId) {
        event.playbackConfirmed = true;
        if(event.type==='payment.simulation_requested' && event.readyAt==null) event.readyAt=this.now()+event.payload.delayMs;
      }
    }
    return this.envelope(s);
  }
  async speech(kioskId, sessionId, body) {
    const s = this.get(kioskId, sessionId);
    return this.once(s, body.requestId, { type: 'speech', ...body }, async () => {
      requireValue(s.question.id === body.questionId, 'stale_question', '현재 안내만 재생성할 수 있습니다.', 409);
      await this.synthesize(s);
    });
  }
  async signalResult(kioskId, sessionId, signalId, body) {
    const s = this.get(kioskId, sessionId);
    return this.once(s, body.requestId, { type: 'signal', signalId, ...body }, async () => {
      const event = s.events.find(e => e.id === signalId);
      requireValue(event && event.status !== 'notification', 'unknown_signal', '해당 세션의 신호가 아닙니다.', 404);
      if (event.status === 'completed') return;
      requireValue(!terminal(s.state.phase) && event.status !== 'cancelled', 'order_finished', '끝난 주문의 신호입니다.',409);
      requireValue(event.type !== 'payment.simulation_requested' || body.status !== 'completed' || event.playbackConfirmed,
        'broadcast_not_played', '카드 삽입 안내를 재생한 뒤 완료 신호를 보내 주세요.', 409);
      const payment=event.type==='payment.simulation_requested' && body.status==='completed';
      requireValue(!payment || event.readyAt!=null && this.now()>=event.readyAt, 'payment_pending', '카드 결제를 처리하고 있습니다.', 409);
      const result = applySignal(this.catalog, s.state, event, body.status, {orderNumber:payment ? this.nextOrderNumber : undefined});
      if(payment) this.nextOrderNumber++;
      event.status = body.status;
      await this.commit(s, result);
    });
  }
  async retrySignal(kioskId, sessionId, signalId, body) {
    const s = this.get(kioskId, sessionId);
    return this.once(s, body.requestId, {type:'signal_retry',signalId,...body}, async()=>{
      const event = s.events.find(e => e.id === signalId);
      requireValue(event, 'unknown_signal', '해당 세션의 신호가 아닙니다.',404);
      if(event.status === 'completed') return;
      requireValue(event.status === 'failed' && !terminal(s.state.phase), 'signal_not_failed', '실패한 신호만 다시 처리할 수 있습니다.',409);
      event.status='pending';
      if(event.type === 'staff.assistance_requested') s.state.staffSignal=event.id;
      await this.commit(s,{state:s.state,events:[],transitions:[],text:prompt(this.catalog,s.state)});
      if(event.type === 'payment.simulation_requested') {event.questionId=s.question.id;event.playbackConfirmed=false;event.readyAt=null;}
    });
  }
  reset(kioskId, sessionId) {
    const s = this.get(kioskId, sessionId);
    s.reset = true; s.controller.abort(); s.state = { ...newOrder(), phase: 'ended', catalogVersion: this.catalog.version };
    s.events = []; s.question = null; s.recentTurns = []; s.failureCount=0;
    s.notifications = [{ type: 'session.ended', reason: 'reset', sessionId: s.id, sequence: ++s.sequence },
      { type: 'order.stage_changed', stage: 0, phase: 'idle', sessionId: s.id, sequence: ++s.sequence }];
    if (this.active.get(kioskId) === s.id) this.active.delete(kioskId);
    return this.envelope(s);
  }
}
