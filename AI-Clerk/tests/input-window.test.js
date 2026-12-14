import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { loadCatalog } from '../server/catalog.js';
import { newOrder, prompt, cartDescription } from '../server/order.js';
import { inputPrefix } from '../server/input-window.js';
import { OrderService } from '../server/service.js';
import { MockProvider } from '../server/providers.js';

const catalog = await loadCatalog(new URL('../docs/menu-data.js', import.meta.url));
const line = {lineId:'line', itemId:'americano', quantity:1, temperature:'ICE', size:'regular', requests:[]};
const state = (phase, extra={}) => ({...newOrder(), phase, orderType:'takeout', categoryId:'coffee', draft:{...line}, cart:[line], ...extra});
const result = (s, prefix='') => ({state:s, events:[], transitions:[], text:prefix+prompt(catalog, s)});

test('every selected boundary ends on the requested words, with the full preceding context', () => {
  const cases = [
    [state('service'), '안녕하세요. AI 주문 비서입니다. ', '안녕하세요. AI 주문 비서입니다. 포장하시겠어요, 매장에서'],
    [state('category'), '', '커피, 차, 에이드 종류가 있습니다. 어떤 종류를 원하시나요?'],
    [state('menu'), '', '커피는 커피 2,500원, 아메리카노 3,000원'],
    [state('options', {draft:{...line,temperature:null}}), '', '아메리카노, 아이스 또는 따뜻한 것'],
    [state('options', {draft:{...line,requests:null}}), '', '아메리카노, 기본 크기로 준비합니다. 큰 사이즈는 500원이 추가됩니다. 덜 달게, 얼음 적게, 빨대 제외도'],
    [state('more_order'), '아메리카노 1잔. 장바구니에 담겼습니다. ', '아메리카노 1잔. 장바구니에 담겼습니다. 카드로 결제할까요?'],
    [state('cart_review'), '', cartDescription(catalog, state('cart_review'))],
    [state('points'), '', '포인트 적립을 선택하시겠어요?'],
  ];
  for (const [s, before, expected] of cases) {
    const r=result(s,before);
    assert.equal(inputPrefix(catalog,r),expected,s.phase);
    assert.ok(r.text.length>=expected.length);
  }
});

test('menu pages and item-specific options determine the boundary dynamically', () => {
  for (const category of catalog.categories) {
    for (let offset=0;offset<category.items.length;offset+=3) {
      const s=state('menu',{categoryId:category.id,offset});
      const r=result(s), p=inputPrefix(catalog,r);
      const items=category.items.slice(offset,offset+2);
      assert.ok(p.endsWith(`${items.at(-1).name} ${items.at(-1).price.toLocaleString('ko-KR')}원`));
      assert.ok(r.text.startsWith(p));
    }
  }
  const s=state('options',{draft:{...line,itemId:'strawberry-cake',temperature:'없음',requests:null}});
  assert.ok(inputPrefix(catalog,result(s)).endsWith('일회용품 제외도'));
});

test('final consent, simulations, corrections, errors and inferred confirmations keep the full gate', () => {
  for (const phase of ['payment_wait','complete','ended','cancel_confirm','add_confirm']) {
    assert.equal(inputPrefix(catalog,result(state(phase))),null,phase);
  }
  const r=result(state('service'));
  assert.equal(inputPrefix(catalog,{...r,retry:true}),null);
  assert.equal(inputPrefix(catalog,{...r,events:[{type:'staff.assistance_requested'}]}),null);
  assert.equal(inputPrefix(catalog,{...r,text:'다시 말씀해 주세요.'}),null);
  assert.equal(inputPrefix(catalog,result(state('service',{clarification:{description:'포장'}}))),null);
});

test('misunderstanding retries open during the short request, before repeated choices', () => {
  for (const phase of ['service','category','menu','options','more_order','cart_review','points']) {
    const r={...result(state(phase),'잘 이해하지 못했습니다. 다시 말씀해 주세요. '), retry:true};
    assert.equal(inputPrefix(catalog,r),'잘 이해하지 못했습니다.',phase);
    assert.equal(inputPrefix(catalog,{...r,text:r.text+' 직원의 도움이 필요하면 직원 불러주세요라고 말씀해 주세요.'}), '잘 이해하지 못했습니다.');
  }
  for (const phase of ['payment_wait','complete','ended']) {
    const r={...result(state(phase),'잘 이해하지 못했습니다. 다시 말씀해 주세요. '),retry:true};
    assert.equal(inputPrefix(catalog,r),null);
  }
});

function timedProvider() {
  const provider=new MockProvider();
  provider.speak=async (text,signal,{inputPrefix:p}={})=>({mimeType:'audio/wav',base64:'UklGRg==',durationMs:3000,
    ...(p ? {inputWindow:{frame:16000,sampleRate:16000,afterMs:1000}} : {})});
  return provider;
}

test('only a current, reached input boundary opens an interrupted question, once', async () => {
  const service=new OrderService(catalog,timedProvider());
  const r=await service.start('kiosk',randomUUID());
  const ack={questionId:r.question.id,status:'interrupted',playedMs:1000};
  assert.equal(r.question.inputWindow.preRollMs,300);
  for (const playedMs of [undefined,NaN,999,3001]) {
    assert.throws(()=>service.playback('kiosk',r.sessionId,{...ack,playedMs}),e=>e.code==='input_not_open');
  }
  assert.throws(()=>service.playback('kiosk',r.sessionId,{...ack,questionId:randomUUID()}),e=>e.code==='stale_question');
  let ready=service.playback('kiosk',r.sessionId,ack);
  ready=service.playback('kiosk',r.sessionId,ack);
  assert.equal(ready.question.delivered,false);
  assert.equal(ready.question.interrupted,true);
  const body={requestId:randomUUID(),questionId:r.question.id,text:'포장'};
  const next=await service.turn('kiosk',r.sessionId,body);
  assert.equal(next.state.phase,'category');
  assert.equal(next.question.interrupted,false);
  assert.equal((await service.turn('kiosk',r.sessionId,body)).state.revision,next.state.revision);
  assert.throws(()=>service.playback('kiosk',r.sessionId,ack),e=>e.code==='stale_question');
  service.reset('kiosk',r.sessionId);
  assert.throws(()=>service.playback('kiosk',r.sessionId,ack),e=>e.code==='session_ended');
});

test('missing timing and failed TTS never allow partial playback acknowledgement', async () => {
  for (const provider of [new MockProvider(),{...timedProvider(),speak:async()=>{throw Error('offline');}}]) {
    const service=new OrderService(catalog,provider);
    const r=await service.start('kiosk',randomUUID());
    assert.equal(r.question.inputWindow,null);
    assert.throws(()=>service.playback('kiosk',r.sessionId,{questionId:r.question.id,status:'interrupted',playedMs:1000}));
  }
});

test('regenerating speech clears the previous interruption acknowledgement', async () => {
  const service=new OrderService(catalog,timedProvider());
  const r=await service.start('kiosk',randomUUID());
  service.playback('kiosk',r.sessionId,{questionId:r.question.id,status:'interrupted',playedMs:1000});
  const regenerated=await service.speech('kiosk',r.sessionId,{questionId:r.question.id,requestId:randomUUID()});
  assert.equal(regenerated.question.interrupted,false);
  assert.equal(regenerated.question.delivered,false);
  await assert.rejects(service.turn('kiosk',r.sessionId,{questionId:r.question.id,requestId:randomUUID(),text:'포장'}),e=>e.code==='playback_required');
});

test('an interrupted ordinary question cannot complete a payment announcement', async () => {
  const service=new OrderService(catalog,timedProvider());
  let r=await service.start('kiosk',randomUUID());
  for (const text of ['포장','커피요','아이스 아메리카노 두 잔','없어요','그래','아니요']) {
    service.playback('kiosk',r.sessionId,{questionId:r.question.id,status:'played'});
    r=await service.turn('kiosk',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text});
  }
  r=await service.signalResult('kiosk',r.sessionId,r.signals.find(e=>e.type==='points.simulation_requested').id,{requestId:randomUUID(),status:'completed'});
  assert.equal(r.state.phase,'payment_wait');
  assert.equal(r.question.inputWindow,null);
  assert.throws(()=>service.playback('kiosk',r.sessionId,{questionId:r.question.id,status:'interrupted',playedMs:1000}));
  const payment=r.signals.find(e=>e.type==='payment.simulation_requested');
  assert.equal(r.question.inputWindow,null);
  assert.throws(()=>service.playback('kiosk',r.sessionId,{questionId:r.question.id,status:'interrupted',playedMs:1000}));
  await assert.rejects(service.signalResult('kiosk',r.sessionId,payment.id,{requestId:randomUUID(),status:'completed'}),e=>e.code==='broadcast_not_played');
});
