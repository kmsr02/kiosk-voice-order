import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {readConfig} from '../server/config.js';
import {loadCatalog} from '../server/catalog.js';
import {AnthropicIntentProvider} from '../server/anthropic.js';
import {OrderService} from '../server/service.js';
import {safeError} from '../server/redaction.js';

// Explicit live regression: synthetic dialogue only; uses paid Claude requests, no audio.
try {
  const config=readConfig(), catalog=await loadCatalog(config.menuPath);
  const model=new AnthropicIntentProvider(config);
  const provider={name:'anthropic',speak:async()=>null,interpret:(...args)=>model.interpret(...args)};
  const service=new OrderService(catalog,provider);
  let reply=await service.start('addition-regression',randomUUID());
  const say=async text=>{
    service.playback(reply.kioskId,reply.sessionId,{questionId:reply.question.id,status:'played'});
    reply=await service.turn(reply.kioskId,reply.sessionId,{requestId:randomUUID(),questionId:reply.question.id,text});
    console.log(`${text} → [${reply.state.phase}] ${reply.question.text}`);
  };
  await say('포장'); await say('기케이크로 줘');
  if(reply.state.clarification) await say('맞아');
  assert.equal(reply.state.draft.quantity,1);
  assert.doesNotMatch(reply.question.text,/몇 개|몇 잔|수량 미정/);
  if(reply.state.phase==='options') await say('없어요');
  assert.equal(reply.state.cart[0].itemId,'strawberry-cake');
  const cake=structuredClone(reply.state.cart[0]);
  for(const text of ['아이스커피 큰사이즈 빨대없이로','아이스 커피 큰사이즈 빨대없이로 추가해줘']) {
    await say(text);
    if(reply.state.clarification) await say('맞아');
    assert.doesNotMatch(reply.question.text,/선택한 메뉴와 온도에 맞지/);
    assert.deepEqual(reply.state.cart[0],cake);
    const coffee=reply.state.cart.find(line=>line.itemId==='coffee-basic');
    assert.ok(coffee,'coffee was added');
    assert.equal(coffee.temperature,'ICE'); assert.equal(coffee.size,'large');
    assert.deepEqual(coffee.requests,['빨대 제외']);
  }
  assert.equal(reply.state.cart.find(line=>line.itemId==='coffee-basic').quantity,2);
  await say('같은거 두 잔 더');
  if(reply.state.clarification) await say('맞아');
  assert.equal(reply.state.cart.find(line=>line.itemId==='coffee-basic').quantity,4);
  assert.deepEqual(reply.state.cart[0],cake);
  await say('그래'); assert.equal(reply.state.phase,'points');
  console.log('추가 주문 실제 대화 검증 완료: 디저트 이후 음료 옵션, 기본 1개·1잔, 추가 수량, 긍정 결제 이동.');
} catch(error) {
  if(error instanceof assert.AssertionError) console.error(error.message);
  if(Number.isInteger(error.status)) console.error(`Claude HTTP 상태: ${error.status}`);
  console.error(safeError(error)); process.exitCode=1;
}
