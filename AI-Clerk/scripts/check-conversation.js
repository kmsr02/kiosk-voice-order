import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { readConfig } from '../server/config.js';
import { loadCatalog, total } from '../server/catalog.js';
import { AnthropicIntentProvider } from '../server/anthropic.js';
import { OrderService } from '../server/service.js';
import { newOrder, prompt } from '../server/order.js';
import { safeError } from '../server/redaction.js';

// Explicitly run only: real Claude requests cost money. No microphone, TTS or saved dialogue.
try {
  const config = readConfig();
  assert.equal(config.provider,'anthropic');
  const catalog = await loadCatalog(config.menuPath);
  const model = new AnthropicIntentProvider(config);
  const provider = {name:'anthropic', interpret:(...args)=>model.interpret(...args), speak:async()=>null};
  const service = new OrderService(catalog,provider);
  let r = await service.start('conversation-regression',randomUUID());
  assert.doesNotMatch(r.question.text,/직원/);
  const say = async text => {
    service.playback(r.kioskId,r.sessionId,{questionId:r.question.id,status:'played'});
    r = await service.turn(r.kioskId,r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text});
    console.log(`${text} → [${r.state.phase}] ${r.question.text}`);
  };
  const acceptInference = async () => { if(r.state.clarification) await say('그래'); };
  const ack = async type => {
    service.playback(r.kioskId,r.sessionId,{questionId:r.question.id,status:'played'});
    const event=r.signals.find(e=>e.type===type); assert.ok(event,type);
    if(event.remainingMs) await new Promise(resolve=>setTimeout(resolve,event.remainingMs));
    r=await service.signalResult(r.kioskId,r.sessionId,event.id,{requestId:randomUUID(),status:'completed'});
  };
  await say('매장에서 먹을게요'); await acceptInference();
  await say('코피'); assert.equal(r.state.categoryId,'coffee'); assert.equal(r.state.clarification,null);
  assert.match(r.question.text,/커피를 선택하셨습니다/); assert.doesNotMatch(r.question.text,/맞나요/);
  await say('따뜻한 커피 한 잔'); await acceptInference();
  assert.equal(r.state.draft.size,'regular'); assert.match(r.question.text,/변경할 내용/);
  await say('큰사이즈인데 추가토핑같은건 없나');
  assert.equal(r.state.draft.size,'large'); assert.equal(r.state.cart.length,0); assert.match(r.question.text,/토핑/);
  await say('업서요'); await acceptInference();
  assert.equal(r.state.cart[0].size,'large'); assert.equal(total(catalog,r.state.cart),3000);
  assert.doesNotMatch(r.question.text,/담을까요|맞나요/);
  await say('장바구니 확인'); assert.equal(r.state.phase,'cart_review');
  assert.match(r.question.text,/주문이 맞으면 카드로 결제할까요/); assert.doesNotMatch(r.question.text,/네 또는/);
  await say('좋아'); assert.equal(r.state.phase,'points');
  service.reset(r.kioskId,r.sessionId); r=await service.start('conversation-regression',randomUUID());
  await say('포장'); await say('커퓌'); assert.equal(r.state.categoryId,'coffee');
  assert.doesNotMatch(r.question.text,/선택하셨습니다|맞나요/);
  service.reset(r.kioskId,r.sessionId); r=await service.start('conversation-regression',randomUUID());
  await say('포장할게요'); await acceptInference(); assert.equal(r.state.phase,'category');
  await say('엥잉ㄷ ㅡ 종류를 알려줘');
  assert.equal(r.state.clarification?.intent.categoryId,'ade');
  assert.equal(r.state.categoryId,null); await acceptInference(); assert.equal(r.state.categoryId,'ade');
  await say('색다른 메뉴는 없을까'); assert.match(r.question.text,/어떤 맛/);
  await say('고소한거'); await acceptInference(); assert.match(r.question.text,/다른 종류에서 추천/);
  assert.ok(r.state.spokenChoices.length);
  await say('에이드요'); await acceptInference();
  await say('레몬에이드 셰잔 자에이드 두잔');
  assert.deepEqual(r.state.clarification?.intent.orderItems?.map(p=>[p.itemId,p.quantity]),[['lemon-ade',3],['grapefruit-ade',2]]);
  assert.equal(r.state.cart.length,0); await acceptInference();
  for (const text of ['없어요','없어요']) {
    await say(text); await acceptInference();
  }
  assert.equal(r.state.phase,'more_order');
  assert.deepEqual(r.state.cart.map(p=>[p.itemId,p.quantity]),[['lemon-ade',3],['grapefruit-ade',2]]);
  assert.equal(total(catalog,r.state.cart),22900);
  await say('없어요'); assert.equal(r.state.phase,'points');
  await say('아니요'); assert.equal(r.state.phase,'points_wait');
  await ack('points.simulation_requested'); assert.equal(r.state.phase,'payment_wait');
  await ack('payment.simulation_requested');
  assert.equal(r.state.phase,'complete');
  const variations = [
    {text:'애이두 종류 좀 알려 줘', phase:'category', check:i=>assert.equal(i.categoryId,'ade')},
    {text:'레몬에이드 새 잔이랑 자몽애이드 두 잔', phase:'menu', check:i=>assert.deepEqual(i.orderItems?.map(p=>[p.itemId,p.quantity]),[['lemon-ade',3],['grapefruit-ade',2]])},
    {text:'꼬소하고 견과류 느낌 나는 거', phase:'menu', check:i=>{assert.equal(i.action,'recommend');assert.equal(i.taste,'고소');}},
  ];
  for (const variation of variations) {
    const state={...newOrder(),phase:variation.phase,orderType:'takeout',categoryId:variation.phase==='menu'?'ade':null};
    const currentQuestion=prompt(catalog,state);
    const intent=await model.interpret(variation.text,{...state,currentQuestion,recentTurns:[]},catalog);
    variation.check(intent); console.log(`변형 문장 확인: ${variation.text}`);
  }
  console.log('실제 Claude 대화 검증 완료: 유사 발음 단계별 처리, 기본 사이즈·토핑 문의, 중복 확인 제거, 여러 상품·결제 및 변형 문장.');
} catch(error) {
  if (error instanceof assert.AssertionError) console.error(error.message);
  if (Number.isInteger(error.status)) console.error(`Claude HTTP 상태: ${error.status}`);
  console.error(safeError(error)); process.exitCode=1;
}
