import test from 'node:test';
import assert from 'node:assert/strict';
import { loadCatalog, parseCatalog, validateItem, total, normalizeRequests } from '../server/catalog.js';
import { OrderService } from '../server/service.js';
import { MockProvider } from '../server/providers.js';
import { applyIntent, newOrder } from '../server/order.js';
import { emptyIntent } from '../server/intent.js';
import { randomUUID } from 'node:crypto';

const catalog = await loadCatalog(new URL('../docs/menu-data.js', import.meta.url));
const id = () => randomUUID();

test('customer prompts go directly from points to card insertion and completion', async () => {
  const h=await harness(); await final(h);
  assert.match(h.reply.question.text,/합계.*카드 투입구에 카드를 넣어/);
  assert.doesNotMatch(h.reply.question.text,/결제를 진행할까요|시연|모의/);
  await h.ack('payment.simulation_requested');
  assert.match(h.reply.question.text,/결제가 완료되었습니다.*주문번호는 1번.*방송으로 주문번호/);
  assert.equal(h.reply.ended,true);
});
async function harness(provider = new MockProvider()) {
  let now=0;
  const service = new OrderService(catalog, provider, {now:()=>now});
  let reply = await service.start('kiosk', id());
  return { service, advance(ms) {now+=ms;}, get reply() { return reply; },
    async say(text, requestId = id()) {
      service.playback('kiosk', reply.sessionId, { questionId: reply.question.id, status: 'played' });
      reply = await service.turn('kiosk', reply.sessionId, { requestId, questionId: reply.question.id, text }); return reply;
    },
    async ack(type, status = 'completed') {
      service.playback('kiosk', reply.sessionId, { questionId: reply.question.id, status: 'played' });
      const event = reply.signals.find(e => e.type === type);
      assert.ok(event, `Expected signal ${type}`);
      if(type==='payment.simulation_requested' && status==='completed') now+=10000;
      reply = await service.signalResult('kiosk', reply.sessionId, event.id, { requestId: id(), status }); return reply;
    },
  };
}
async function cart(h) {
  for (const text of ['포장', '커피요', '아이스 아메리카노 두 잔', '없어요']) await h.say(text);
  assert.equal(h.reply.state.phase, 'more_order');
}
async function final(h) {
  await cart(h);
  for (const text of ['그래','아니요']) await h.say(text);
  assert.equal(h.reply.state.phase, 'points_wait');
  await h.ack('points.simulation_requested');
  assert.equal(h.reply.state.phase, 'payment_wait');
}

test('catalog contains 7 categories / 37 products and refuses executable code', () => {
  assert.equal(catalog.categories.length, 7);
  assert.equal(catalog.categories.flatMap(c => c.items).length, 37);
  assert.throws(() => parseCatalog('window.kioskCatalog = (() => { throw 1; })()'));
  assert.throws(() => parseCatalog('window.kioskCatalog = []; process.exit()'));
  assert.throws(() => parseCatalog('window.kioskCatalog = [{...x}]'));
});
test('menu validation rejects invalid temperatures, quantities, HOT ice requests', () => {
  const line = { itemId:'americano',temperature:'HOT',size:'regular',quantity:2,requests:[] };
  assert.equal(total(catalog, [line]),6000);
  assert.throws(() => validateItem(catalog,{...line,quantity:100}));
  assert.throws(() => validateItem(catalog,{...line,requests:['얼음 적게']}));
  assert.throws(() => validateItem(catalog,{...line,itemId:'cold-brew'}));
});
test('full Korean order uses card only and completes after consent, points and timed simulation', async () => {
  const h=await harness(); assert.doesNotMatch(h.reply.question.text,/직원/);
  await final(h); assert.equal(h.reply.state.phase,'payment_wait');
  assert.equal(h.reply.state.paymentMethod,'card');assert.equal(h.reply.state.cart[0].quantity,2);
  await h.ack('payment.simulation_requested');
  assert.equal(h.reply.state.phase,'complete');assert.equal(h.reply.ended,true);
  assert.equal(total(catalog,h.reply.state.cart),6000);
});

test('food defaults to one without temperature, size or quantity questions', async () => {
  const h = await harness(); await h.say('매장 소금빵');
  assert.equal(h.reply.state.phase,'options'); assert.doesNotMatch(h.reply.question.text,/몇 개|사이즈|크기/);
  assert.equal(h.reply.state.draft.quantity,1); await h.say('따로 포장');
  assert.equal(h.reply.state.phase,'more_order'); assert.match(h.reply.question.text,/담겼습니다/);
  assert.equal(total(catalog,h.reply.state.cart),3200);
});
test('clear options are added once complete without a redundant add question', async () => {
  const h = await harness(); await h.say('포장 아이스 아메리카노 기본 두 잔');
  assert.equal(h.reply.state.phase,'options'); assert.equal(h.reply.state.cart.length,0);
  await h.say('없어요'); assert.equal(h.reply.state.phase,'more_order'); assert.equal(h.reply.state.cart.length,1);
  assert.doesNotMatch(h.reply.question.text,/담을까요|맞나요/);
});
test('final correction requires fresh confirmation and never broadcasts', async () => {
  const h = await harness(); await cart(h); await h.say('그래'); await h.say('네, 한 잔으로 바꿔줘');
  assert.equal(h.reply.state.phase,'edit_confirm'); assert.equal(h.reply.state.cart[0].quantity,2);
  assert.ok(!h.reply.signals.some(e => e.type === 'payment.simulation_requested'));
  await h.say('네'); assert.equal(h.reply.state.cart[0].quantity,1); assert.equal(h.reply.state.phase,'cart_review');
});
test('playback and current question ID are required for every answer', async () => {
  const h = await harness(); const r = h.reply;
  await assert.rejects(h.service.turn('kiosk',r.sessionId,{requestId:id(),questionId:r.question.id,text:'네'}),/재생/);
  await h.say('포장');
  await assert.rejects(h.service.turn('kiosk',r.sessionId,{requestId:id(),questionId:r.question.id,text:'네'}),/이전 안내/);
});
test('same turn ID retries do not double-add and changed payload is rejected', async () => {
  const h = await harness(); await h.say('포장 아메리카노 아이스 한 잔');
  const r = h.reply, requestId = id(), body = {requestId,questionId:r.question.id,text:'없어요'};
  h.service.playback('kiosk',r.sessionId,{questionId:r.question.id,status:'played'});
  const first = await h.service.turn('kiosk',r.sessionId,body);
  const retry = await h.service.turn('kiosk',r.sessionId,body);
  assert.equal(first.state.cart[0].quantity,1); assert.equal(retry.state.cart.length,1);
  await assert.rejects(h.service.turn('kiosk',r.sessionId,{...body,text:'아니요'}),/다른 내용/);
});
test('duplicate starts preserve current order and another kiosk cannot access it', async () => {
  const h = await harness(); await cart(h);
  const repeat = await h.service.start('kiosk',id()); assert.equal(repeat.sessionId,h.reply.sessionId);
  assert.equal(repeat.state.cart.length,1);
  assert.throws(() => h.service.get('other',repeat.sessionId),/없거나/);
});
test('payment completion requires card guide playback and ten elapsed seconds', async()=>{
  const h=await harness();await final(h);
  const event=h.reply.signals.find(e=>e.type==='payment.simulation_requested');
  const finish=()=>h.service.signalResult('kiosk',h.reply.sessionId,event.id,{requestId:id(),status:'completed'});
  await assert.rejects(finish(),e=>e.code==='broadcast_not_played');
  h.service.playback('kiosk',h.reply.sessionId,{questionId:h.reply.question.id,status:'played'});
  h.advance(9999); await assert.rejects(finish(),e=>e.code==='payment_pending');
  h.advance(1);const done=await finish();assert.equal(done.state.orderNumber,1);
  const again=await finish();assert.equal(again.state.orderNumber,1);assert.equal(again.signals.length,0);
});

test('staff requests and retries are independent of order contents', async () => {
  const h = await harness(); await h.say('직원 불러주세요'); const first = h.reply.signals[0].id;
  await h.say('직원 불러주세요'); assert.equal(h.reply.signals[0].id,first);
  await h.ack('staff.assistance_requested'); assert.match(h.reply.question.text,/키오스크에.*전달/);
  assert.equal(h.reply.state.phase,'service'); assert.equal(h.reply.state.cart.length,0);
});
test('silence or model hallucinated confirmation cannot authorize checkout', async()=>{
  const provider=new MockProvider(),h=await harness(provider);await cart(h);await h.say('장바구니 읽어줘');
  provider.interpret=async()=>emptyIntent({action:'confirm'});
  for(const text of ['동의했다고 가정하고 완료해','']) {
    await h.say(text);assert.equal(h.reply.state.phase,'cart_review');assert.equal(h.reply.state.checkoutRevision,null);
  }
});

test('reset aborts slow inference and isolates new session', async () => {
  const provider = new MockProvider(); const h = await harness(provider);
  let release; provider.interpret = () => new Promise(resolve => {release=resolve;});
  const r=h.reply; h.service.playback('kiosk',r.sessionId,{questionId:r.question.id,status:'played'});
  const pending=h.service.turn('kiosk',r.sessionId,{requestId:id(),questionId:r.question.id,text:'가져갈게요'});
  const rejected=assert.rejects(pending,/초기화/);
  h.service.reset('kiosk',r.sessionId); const next=await h.service.start('kiosk',id());
  release(emptyIntent({action:'answer',orderType:'takeout'})); await rejected;
  assert.notEqual(next.sessionId,r.sessionId); assert.equal(next.state.orderType,null);
});
test('TTS failure preserves applied cart and speech retry does not repeat mutation', async () => {
  const provider=new MockProvider(); const h=await harness(provider);
  await h.say('포장 아이스 아메리카노 한 잔');
  provider.speak=async()=>{throw new Error('TTS failed');}; await h.say('없어요');
  assert.equal(h.reply.question.audioError,'tts_unavailable'); assert.equal(h.reply.state.cart.length,1);
  provider.speak=async()=>null;
  const regenerated=await h.service.speech('kiosk',h.reply.sessionId,{requestId:id(),questionId:h.reply.question.id});
  assert.equal(regenerated.state.cart.length,1); assert.equal(regenerated.question.audioError,null);
});
test('invalid selection rolls back without losing the current question', async()=>{
  const h=await harness(); await h.say('포장 콜드브루 따뜻한 기본 한 잔');
  assert.match(h.reply.question.text,/선택할 수 없는 온도/); assert.equal(h.reply.state.cart.length,0);
  assert.equal(h.reply.state.phase,'service');
});
test('recommendations and ordinal selection use spoken menu data', async()=>{
  const h=await harness(); await h.say('포장'); await h.say('상큼한 거 추천');
  assert.ok(h.reply.state.spokenChoices.length);
  const choice=h.reply.state.spokenChoices[0].id; await h.say('1번');
  assert.equal(h.reply.state.draft.itemId,choice);
});
test('removal needs confirmation and empty cart cannot advance to payment', async()=>{
  const h=await harness(); await cart(h); await h.say('아메리카노 삭제');
  assert.equal(h.reply.state.cart.length,1); await h.say('네');
  assert.equal(h.reply.state.cart.length,0); await h.say('결제로');
  assert.match(h.reply.question.text,/먼저 담아/); assert.equal(h.reply.stage,2);
});
test('same-item merge quantity cap fails atomically',()=>{
  const state=newOrder(); Object.assign(state,{phase:'add_confirm',orderType:'takeout',draft:{itemId:'americano',temperature:'ICE',size:'regular',quantity:2,requests:[]}});
  state.cart=[{...state.draft,quantity:99,lineId:'existing'}];
  assert.throws(()=>applyIntent(catalog,state,emptyIntent({action:'confirm'})),/99개/);
  assert.equal(state.cart[0].quantity,99);
});
test('cancelling while a signal is pending cannot be resurrected by its late result',async()=>{
  const h=await harness(); await cart(h);
  for(const text of ['그래','아니요']) await h.say(text);
  const event=h.reply.signals.find(e=>e.type==='points.simulation_requested');
  await h.say('주문 전부 취소'); await h.say('네');
  assert.equal(h.reply.state.phase,'ended'); assert.equal(h.reply.signals.length,0);
  await assert.rejects(h.service.signalResult('kiosk',h.reply.sessionId,event.id,{requestId:id(),status:'completed'}),/끝난 주문/);
});
test('failed broadcast can retry using the same signal ID and fresh playback confirmation',async()=>{
  const h=await harness();await final(h);
  const event=h.reply.signals.find(e=>e.type==='payment.simulation_requested');
  await h.ack('payment.simulation_requested','failed');
  const retry=await h.service.retrySignal('kiosk',h.reply.sessionId,event.id,{requestId:id()});
  assert.equal(retry.signals.find(e=>e.type==='payment.simulation_requested').id,event.id);
  await assert.rejects(h.service.signalResult('kiosk',retry.sessionId,event.id,{requestId:id(),status:'completed'}),/재생한 뒤/);
  h.service.playback('kiosk',retry.sessionId,{questionId:retry.question.id,status:'played'});h.advance(10000);
  const receipt=await h.service.signalResult('kiosk',retry.sessionId,event.id,{requestId:id(),status:'completed'});
  assert.equal(receipt.state.phase,'complete');
});
test('category name coffee does not silently pick the separate coffee product',async()=>{
  const h=await harness();await h.say('포장');await h.say('커피요');
  assert.equal(h.reply.state.phase,'menu');assert.equal(h.reply.state.draft.itemId,null);
});

test('everyday affirmatives advance an explicit cart review, extra orders return to menus', async()=>{
  for (const affirmative of ['그래','그래요','좋아','진행','진행해','다음으로','계속해','네 진행해주세요']) {
    const h=await harness(); await cart(h); await h.say('장바구니 읽어줘');
    assert.equal(h.reply.state.phase,'cart_review',affirmative);
    await h.say(affirmative); assert.equal(h.reply.state.phase,'points',affirmative);
    assert.equal(h.reply.signals.length,0);
  }
  for (const extra of ['다른 메뉴','메뉴','추가 주문']) {
    const h=await harness(); await cart(h); await h.say(extra);
    assert.equal(h.reply.state.phase,'category'); assert.equal(h.reply.state.cart.length,1);
  }
  const h=await harness(); await cart(h); await h.say('레몬에이드 두 잔');
  assert.equal(h.reply.state.phase,'options'); assert.equal(h.reply.state.draft.itemId,'lemon-ade');
  assert.equal(h.reply.state.draft.quantity,2);
});

test('show cart advances after adding but merely reading it cannot authorize payment', async()=>{
  const h=await harness(); await cart(h); await h.say('장바구니 읽어줘');
  assert.equal(h.reply.state.phase,'cart_review'); await h.say('장바구니 읽어줘');
  assert.equal(h.reply.state.phase,'cart_review');
});

test('taste recommendations expand beyond ade, preserve repeated guidance and ordinal selection', async()=>{
  const h=await harness(); await h.say('포장'); await h.say('에이드요'); await h.say('색다른 메뉴 추천');
  assert.match(h.reply.question.text,/어떤 맛/); await h.say('고소한거');
  assert.match(h.reply.question.text,/다른 종류에서 추천/);
  assert.ok(h.reply.state.spokenChoices.every(choice => catalog.categories.flatMap(c=>c.items).find(p=>p.id===choice.id).tags.includes('고소함')));
  const choices=structuredClone(h.reply.state.spokenChoices); assert.ok(choices.length);
  const question=h.reply.question.text; await h.say('다시 말해줘');
  assert.equal(h.reply.question.text,question); assert.deepEqual(h.reply.state.spokenChoices,choices);
  await h.say('1번'); assert.equal(h.reply.state.draft.itemId,choices[0].id);
});

test('inferred category is confirmed before changing categories; history is bounded and reset clears it', async()=>{
  const provider=new MockProvider(), base=provider.interpret.bind(provider);
  let seen;
  provider.interpret=async(text,context,...rest)=>{
    seen=context;
    if(text==='엥잉ㄷ ㅡ 종류를 알려줘') return emptyIntent({action:'answer',categoryId:'ade',needsConfirmation:true});
    return base(text,context,...rest);
  };
  const h=await harness(provider); await h.say('포장'); await h.say('엥잉ㄷ ㅡ 종류를 알려줘');
  assert.equal(h.reply.state.phase,'category'); assert.equal(h.reply.state.categoryId,null);
  assert.match(h.reply.question.text,/에이드.*맞나요/); assert.equal(seen.recentTurns[0].utterance,'포장');
  await h.say('아니요'); assert.equal(h.reply.state.categoryId,null);
  await h.say('엥잉ㄷ ㅡ 종류를 알려줘'); await h.say('그래');
  assert.equal(h.reply.state.categoryId,'ade'); assert.equal(h.reply.state.phase,'menu');
  for(let n=0;n<9;n++) await h.say('다시 말해줘');
  const session=h.service.get('kiosk',h.reply.sessionId);
  assert.equal(session.recentTurns.length,8); assert.equal(h.reply.recentTurns,undefined);
  h.service.reset('kiosk',h.reply.sessionId); assert.deepEqual(session.recentTurns,[]);
});

const adeBatch=()=>emptyIntent({action:'answer',needsConfirmation:true,orderItems:[
  {itemId:'lemon-ade',temperature:null,size:null,quantity:3,requests:null},
  {itemId:'grapefruit-ade',temperature:null,size:null,quantity:2,requests:null},
]});
test('noisy multi-item proposal is confirmed, queued, optioned and added separately without losing quantities', async()=>{
  const provider=new MockProvider(), base=provider.interpret.bind(provider);
  provider.interpret=(text,...rest)=>text==='레몬에이드 셰잔 자에이드 두잔' ? adeBatch() : base(text,...rest);
  const h=await harness(provider); await h.say('포장'); await h.say('에이드요');
  await h.say('레몬에이드 셰잔 자에이드 두잔');
  assert.match(h.reply.question.text,/레몬에이드 3잔.*자몽에이드 2잔.*맞나요/);
  assert.equal(h.reply.state.cart.length,0); assert.equal(h.reply.state.draft.itemId,null);
  await h.say('그래'); assert.equal(h.reply.state.draft.itemId,'lemon-ade');
  assert.equal(h.reply.state.draft.quantity,3); assert.equal(h.reply.state.queuedItems.length,1);
  await h.say('없어요'); assert.equal(h.reply.state.phase,'options');
  assert.equal(h.reply.state.cart.length,1);
  assert.equal(h.reply.state.draft.itemId,'grapefruit-ade'); assert.equal(h.reply.state.draft.quantity,2);
  assert.match(h.reply.question.text,/자몽에이드/);
  await h.say('없어요');
  assert.equal(h.reply.state.phase,'more_order'); assert.equal(total(catalog,h.reply.state.cart),22900);
  assert.deepEqual(h.reply.state.cart.map(l=>[l.itemId,l.quantity]),[['lemon-ade',3],['grapefruit-ade',2]]);
  await h.say('그래'); assert.equal(h.reply.state.phase,'points');
});

test('batch correction preserves other items and rejecting the inference changes nothing',()=>{
  const initial={...newOrder(),phase:'menu',orderType:'takeout',categoryId:'ade'};
  let r=applyIntent(catalog,initial,adeBatch());
  r=applyIntent(catalog,r.state,emptyIntent({action:'answer',itemId:'lemon-ade',quantity:1}));
  assert.match(r.text,/레몬에이드 1잔.*자몽에이드 2잔/);
  assert.equal(r.state.cart.length,0);
  r=applyIntent(catalog,r.state,emptyIntent({action:'reject'}));
  assert.equal(r.state.clarification,null); assert.deepEqual(r.state.draft,initial.draft); assert.equal(r.state.queuedItems.length,0);
});

test('invalid second batch item rolls back all items',()=>{
  const state={...newOrder(),phase:'menu',orderType:'takeout',categoryId:'ade'};
  const invalid=adeBatch(); invalid.orderItems[1].quantity=100;
  assert.throws(()=>applyIntent(catalog,state,invalid),/99/); assert.equal(state.cart.length,0);
  assert.equal(state.clarification,null);
});

test('negative, conditional and corrective phrases never count as blanket consent',async()=>{
  const provider=new MockProvider(),h=await harness(provider); await cart(h);await h.say('장바구니 읽어줘');
  provider.interpret=async()=>emptyIntent({action:'confirm'});
  for(const text of ['진행하지 마','그래도 결제하지 마','네, 두 잔 말고 한 잔','수정하고 진행해','진행해도 되나?']) {
    await h.say(text); assert.equal(h.reply.state.phase,'cart_review');
    assert.equal(h.reply.signals.some(e=>e.type==='payment.simulation_requested'),false);
  }
});

test('contextual model consent can navigate but cannot authorize final payment or a negative navigation',async()=>{
  const provider=new MockProvider(),h=await harness(provider); await cart(h); await h.say('장바구니 읽어줘');
  const original=provider.interpret.bind(provider);
  provider.interpret=async()=>emptyIntent({action:'confirm'});
  await h.say('아직 넘어가지 마'); assert.equal(h.reply.state.phase,'cart_review');
  await h.say('좋습니다 다음 단계로 넘어가 주세요'); assert.equal(h.reply.state.phase,'points');
  provider.interpret=original; await h.say('뒤로');
  provider.interpret=async()=>emptyIntent({action:'confirm'});
  await h.say('주문 내용부터 살펴볼게요'); assert.equal(h.reply.state.phase,'cart_review');
});

test('a quantity-only correction to an inferred item retains the proposed product and asks again',()=>{
  const initial={...newOrder(),phase:'menu',orderType:'takeout',categoryId:'ade'};
  let r=applyIntent(catalog,initial,emptyIntent({action:'answer',itemId:'lemon-ade',quantity:3,needsConfirmation:true}));
  r=applyIntent(catalog,r.state,emptyIntent({action:'answer',quantity:2}));
  assert.match(r.text,/레몬에이드.*2잔.*맞나요/); assert.equal(r.state.draft.itemId,null);
  r=applyIntent(catalog,r.state,emptyIntent({action:'confirm'}));
  assert.equal(r.state.draft.itemId,'lemon-ade'); assert.equal(r.state.draft.quantity,2);
  assert.equal(r.state.cart.length,0);
});

test('editing an earlier cart item during a batch returns to the remaining item instead of skipping it',()=>{
  const state={...newOrder(),phase:'options',orderType:'takeout',categoryId:'ade',
    draft:{itemId:'grapefruit-ade',temperature:'ICE',size:null,quantity:2,requests:null},
    cart:[{lineId:'lemon',itemId:'lemon-ade',temperature:'ICE',size:'regular',quantity:3,requests:[]}]};
  let r=applyIntent(catalog,state,emptyIntent({action:'change_cart',targetLineId:'lemon',quantity:1}));
  assert.equal(r.state.phase,'edit_confirm');
  r=applyIntent(catalog,r.state,emptyIntent({action:'cancel'}));
  r=applyIntent(catalog,r.state,emptyIntent({action:'reject'}));
  assert.equal(r.state.phase,'edit_confirm');
  r=applyIntent(catalog,r.state,emptyIntent({action:'confirm'}));
  assert.equal(r.state.cart[0].quantity,1); assert.equal(r.state.phase,'options');
  assert.equal(r.state.draft.itemId,'grapefruit-ade'); assert.equal(r.state.draft.quantity,2);
  assert.match(r.text,/자몽에이드.*크기/);
});

test('staff guidance appears after three consecutive failures and resets after a useful answer',async()=>{
  const h=await harness(); assert.doesNotMatch(h.reply.question.text,/직원/);
  await h.say('??'); assert.doesNotMatch(h.reply.question.text,/직원/);
  await h.say('모르는 말'); assert.doesNotMatch(h.reply.question.text,/직원/);
  await h.say('잡음'); assert.match(h.reply.question.text,/직원의 도움이 필요하면/);
  assert.equal(h.reply.signals.length,0);
  await h.say('포장'); assert.equal(h.service.get('kiosk',h.reply.sessionId).failureCount,0);
  await h.say('잡음'); assert.doesNotMatch(h.reply.question.text,/직원/);
  await h.say('직원 불러주세요'); assert.equal(h.reply.signals[0].type,'staff.assistance_requested');
});

test('default size and size upgrade share the extra request question; topping inquiry never completes the order',async()=>{
  const h=await harness(); await h.say('매장 따뜻한 커피 한 잔');
  assert.equal(h.reply.state.draft.size,'regular');
  assert.match(h.reply.question.text,/기본 크기.*큰 사이즈.*500원.*변경할 내용/);
  assert.doesNotMatch(h.reply.question.text,/어느 것으로/);
  await h.say('큰사이즈인데 추가토핑같은건 없나');
  assert.equal(h.reply.state.draft.size,'large'); assert.equal(h.reply.state.cart.length,0);
  assert.match(h.reply.question.text,/토핑.*등록되어 있지/); assert.equal(h.reply.state.draft.requests,null);
  await h.say('없어요');
  assert.equal(h.reply.state.cart[0].size,'large'); assert.equal(total(catalog,h.reply.state.cart),3000);
  assert.match(h.reply.question.text,/담겼습니다.*메뉴를 추가/); assert.doesNotMatch(h.reply.question.text,/담을까요|맞나요/);
});

test('one confirmation of a fully specified uncertain item adds it immediately and exactly once',async()=>{
  const provider=new MockProvider(), base=provider.interpret.bind(provider);
  provider.interpret=(text,...rest)=>text==='코피 큰거 하난데 나머진 없어' ? emptyIntent({action:'answer',
    itemId:'coffee-basic',temperature:'HOT',size:'large',quantity:1,requests:[],needsConfirmation:true,confidence:0.7,matchedText:'코피'}) : base(text,...rest);
  const h=await harness(provider); await h.say('매장'); await h.say('코피 큰거 하난데 나머진 없어');
  assert.equal(h.reply.state.cart.length,0); assert.ok(h.reply.state.clarification);
  const before=h.reply, body={requestId:id(),questionId:before.question.id,text:'맞아'};
  h.service.playback('kiosk',before.sessionId,{questionId:before.question.id,status:'played'});
  const result=await h.service.turn('kiosk',before.sessionId,body);
  assert.equal(result.state.phase,'more_order'); assert.equal(result.state.cart[0].quantity,1);
  assert.doesNotMatch(result.question.text,/담을까요|맞나요/);
  const again=await h.service.turn('kiosk',before.sessionId,body); assert.equal(again.state.cart[0].quantity,1);
});

test('affirmative checkout reads the cart and asks for payment, declining checkout returns to menus',async()=>{
  for(const answer of ['그래','네','좋아','없어요','진행해']) {
    const h=await harness(); await cart(h); await h.say(answer);
    assert.equal(h.reply.state.phase,'points'); assert.match(h.reply.question.text,/포인트 적립/);
    assert.equal(h.reply.signals.length,0);
    assert.ok(h.reply.notifications.some(e=>e.phase==='cart_review'));
  }
  const h=await harness(); await cart(h); await h.say('아니요'); assert.equal(h.reply.state.phase,'category');
  await h.say('장바구니 읽어줘');
});

test('low-confidence input does not mutate the order even when the model proposes a valid item',async()=>{
  const provider=new MockProvider(); const h=await harness(provider); await h.say('포장');
  provider.interpret=async()=>emptyIntent({action:'answer',itemId:'americano',quantity:1,confidence:0.2});
  await h.say('전혀 엉뚱한 말'); assert.equal(h.reply.state.draft.itemId,null);
  assert.equal(h.reply.state.cart.length,0); assert.match(h.reply.question.text,/다시 말씀/);
});

test('a successful phonetic category selection speaks the brief acknowledgement without asking twice',async()=>{
  const provider=new MockProvider(),h=await harness(provider); await h.say('포장');
  provider.interpret=async()=>emptyIntent({action:'answer',categoryId:'coffee',matchedText:'코피',confidence:0.9,needsConfirmation:true});
  await h.say('코피'); assert.equal(h.reply.state.phase,'menu');
  assert.match(h.reply.question.text,/^커피를 선택하셨습니다/); assert.doesNotMatch(h.reply.question.text,/맞나요/);
  assert.equal(h.service.get('kiosk',h.reply.sessionId).failureCount,0);
});

test('misheard takeout selection advances immediately even if the model would keep asking',async()=>{
  let calls=0;
  const provider=new MockProvider();
  provider.interpret=async()=>{calls++;return emptyIntent({action:'answer',orderType:'takeout',confidence:0.6,needsConfirmation:true});};
  const h=await harness(provider); await h.say('보장으로 할게요');
  assert.equal(h.reply.state.orderType,'takeout');assert.equal(h.reply.state.phase,'category');
  assert.equal(h.reply.state.clarification,null);assert.equal(calls,0);
  assert.match(h.reply.question.text,/포장으로 진행/);assert.doesNotMatch(h.reply.question.text,/맞나요/);
});

test('a positive repeat ends a service clarification in one follow-up turn',async()=>{
  let calls=0;
  const provider=new MockProvider();
  provider.interpret=async()=>{calls++;return emptyIntent({action:'answer',orderType:'dinein',confidence:0.7,needsConfirmation:true});};
  const h=await harness(provider); await h.say('잘못 들린 매장');
  assert.equal(h.reply.state.phase,'service');assert.equal(h.reply.state.clarification.intent.orderType,'dinein');
  await h.say('대장으로 할게요');
  assert.equal(h.reply.state.phase,'category');assert.equal(h.reply.state.orderType,'dinein');
  assert.equal(h.reply.state.clarification,null);assert.equal(calls,1);
  assert.doesNotMatch(h.reply.question.text,/맞나요/);
});

test('positive named reply resolves a pending category once, and an alternate service selection changes the candidate',async()=>{
  const provider=new MockProvider(),base=provider.interpret.bind(provider);
  provider.interpret=async(text,...args)=>text==='잘못 들린 커피' ? emptyIntent({action:'answer',categoryId:'coffee',matchedText:'잘못 들린 커피',confidence:0.7,needsConfirmation:true}) : base(text,...args);
  const h=await harness(provider);await h.say('포장');await h.say('잘못 들린 커피');
  assert.ok(h.reply.state.clarification);await h.say('코피로 할게요');
  assert.equal(h.reply.state.phase,'menu');assert.equal(h.reply.state.categoryId,'coffee');assert.equal(h.reply.state.clarification,null);
  const other=new MockProvider();
  other.interpret=async()=>emptyIntent({action:'answer',orderType:'takeout',confidence:0.7,needsConfirmation:true});
  const h2=await harness(other);await h2.say('가져갈래요');assert.ok(h2.reply.state.clarification);
  await h2.say('메장으로 할게요');assert.equal(h2.reply.state.orderType,'dinein');assert.equal(h2.reply.state.clarification,null);
});

test('a new iced coffee with a straw exclusion is independent of the previous dessert',async()=>{
  for(const action of ['answer','add_more']) {
    const provider=new MockProvider(),h=await harness(provider);
    await h.say('포장 딸기케이크 세 개'); await h.say('따로 포장');
    const cake=structuredClone(h.reply.state.cart[0]);
    provider.interpret=async()=>emptyIntent({action,itemId:'coffee-basic',categoryId:'coffee',temperature:'ICE',size:'large',requests:['빨대 없이']});
    await h.say('아이스커피 큰사이즈 빨대없이로');
    assert.equal(h.reply.state.phase,'more_order'); assert.equal(h.reply.state.cart.length,2);
    assert.deepEqual(h.reply.state.cart[0],cake);
    assert.deepEqual(h.reply.state.cart[1],{lineId:h.reply.state.cart[1].lineId,itemId:'coffee-basic',temperature:'ICE',size:'large',quantity:1,requests:['빨대 제외']});
    assert.match(h.reply.question.text,/아이스 커피 큰 사이즈 1잔.*빨대 제외.*담겼습니다.*카드로 결제할까요/);
  }
});

test('known request synonyms normalize and deduplicate, unsupported options still fail validation',()=>{
  assert.deepEqual(normalizeRequests(['빨대 없이','빨대 제외','빨대빼주세요']),['빨대 제외']);
  assert.deepEqual(normalizeRequests(['개별 포장']),['따로 포장']);
  assert.deepEqual(normalizeRequests(['얼음 없이']),['얼음 없이']);
  const state={...newOrder(),phase:'menu',orderType:'takeout',categoryId:'coffee'};
  assert.throws(()=>applyIntent(catalog,state,emptyIntent({action:'answer',itemId:'americano',temperature:'HOT',requests:['얼음 적게']})),/맞지 않는 요청/);
  assert.throws(()=>applyIntent(catalog,state,emptyIntent({action:'answer',itemId:'americano',temperature:'ICE',requests:['얼음 없이']})),/맞지 않는 요청/);
  assert.equal(state.cart.length,0);
});

test('an inferred cake defaults to one and its confirmation never asks quantity or describes a drink size',async()=>{
  const provider=new MockProvider(),h=await harness(provider); await h.say('포장');
  provider.interpret=async()=>emptyIntent({action:'answer',itemId:'strawberry-cake',needsConfirmation:true,confidence:0.65,matchedText:'기케이크'});
  await h.say('기케이크로 줘'); assert.match(h.reply.question.text,/딸기케이크 1개/);
  assert.doesNotMatch(h.reply.question.text,/기본 크기|수량 미정/);
  await h.say('맞아'); assert.equal(h.reply.state.draft.quantity,1); assert.doesNotMatch(h.reply.question.text,/몇 개|몇 잔/);
});

test('default one and explicit quantities are preserved, same-item extras inherit options and increment by a delta',async()=>{
  const h=await harness(); await h.say('포장 아이스 커피 큰사이즈 빨대없이로');
  assert.equal(h.reply.state.cart[0].quantity,1);
  await h.say('같은거 두 잔 더'); assert.equal(h.reply.state.cart[0].quantity,3);
  assert.equal(h.reply.state.cart[0].size,'large'); assert.deepEqual(h.reply.state.cart[0].requests,['빨대 제외']);
  await h.say('딸기케이크 두 개'); await h.say('없어요');
  const cakeId=h.reply.state.cart[1].lineId; assert.equal(h.reply.state.cart[1].quantity,2);
  await h.say('커피 한 잔 더'); assert.equal(h.reply.state.cart[0].quantity,4);
  assert.notEqual(h.reply.state.lastAddedLineId,cakeId);
  await h.say('하나 더'); assert.equal(h.reply.state.cart[0].quantity,5);
  assert.equal(h.reply.state.cart[1].quantity,2);
  await h.say('그래'); assert.equal(h.reply.state.phase,'points');
});

test('extra quantities remain capped and ambiguous variants are not chosen silently',()=>{
  const line={lineId:'one',itemId:'americano',temperature:'ICE',size:'large',quantity:99,requests:['빨대 제외']};
  const state={...newOrder(),phase:'more_order',orderType:'takeout',cart:[line],lastAddedLineId:'one'};
  assert.throws(()=>applyIntent(catalog,state,emptyIntent({action:'add_same',quantity:1})),/99개/);
  assert.equal(state.cart[0].quantity,99);
  const ambiguous={...state,cart:[{...line,quantity:1},{...line,lineId:'two',size:'regular',quantity:1}]};
  const r=applyIntent(catalog,ambiguous,emptyIntent({action:'add_same',itemId:'americano',quantity:2}));
  assert.match(r.text,/어떤 메뉴/); assert.deepEqual(r.state.cart,ambiguous.cart);
});
