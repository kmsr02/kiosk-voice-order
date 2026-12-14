import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { loadCatalog,total } from '../server/catalog.js';
import { newOrder,applyIntent } from '../server/order.js';
import { emptyIntent } from '../server/intent.js';
import { OrderService } from '../server/service.js';
import { MockProvider } from '../server/providers.js';
import { resolveCompoundOrder } from '../server/order-utterance.js';

const catalog=await loadCatalog(new URL('../docs/menu-data.js',import.meta.url));
const category={...newOrder(),phase:'category',orderType:'takeout'};
const example='아이스 아메리카너 두 잔 큰 싸이즈 빨때 없이';
const expected={itemId:'americano',temperature:'ICE',size:'large',quantity:2,requests:['빨대 제외']};
const fields=intent=>Object.fromEntries(Object.keys(expected).map(k=>[k,intent[k]]));

test('a whole sentence corrects menu and multiple options, independent of spacing and order',()=>{
  for(const text of [example,'아이스아메리카너두잔큰싸이즈빨때없이',
    '큰 싸이즈 아메리카너 아이스 두 잔 빨때 없이로 추가해줘',
    '아메리카너를 두 잔 아이스로 큰 싸이즈 빨때 없이 주세요',
    '아잇스 아메리카너 2잔 큰 싸이즈 빨때 없이 주문할게요']) {
    const r=resolveCompoundOrder(text,category,catalog);
    assert.ok(r,text);assert.deepEqual(fields(r.intent),expected,text);
    assert.equal(r.intent.needsConfirmation,false);
    const order=applyIntent(catalog,category,r.intent);
    assert.equal(order.state.phase,'more_order');
    assert.deepEqual(fields(order.state.cart[0]),expected);
    assert.equal(total(catalog,order.state.cart),7000);
    assert.match(order.text,/장바구니에 담겼습니다/);
    assert.doesNotMatch(order.text,/맞나요|담을까요/);
  }
});

test('multiple requests, service choice and spoken quantities are retained together',()=>{
  const r=resolveCompoundOrder('보장으로 아잇스 카페라때 세 잔 큰 싸이즈 문지방 우유 덜 달개 빨때 없이 주세요',newOrder(),catalog);
  assert.ok(r);assert.equal(r.intent.orderType,'takeout');
  assert.equal(r.intent.quantity,3);assert.equal(r.intent.itemId,'cafe-latte');
  assert.deepEqual(r.intent.requests,['덜 달게','무지방 우유','빨대 제외']);
  assert.equal(applyIntent(catalog,newOrder(),r.intent).state.cart[0].quantity,3);
  for(const [word,count] of [['한 잔',1],['열두 잔',12],['스무 잔',20],['스물한 잔',21],['99잔',99]]) {
    const r=resolveCompoundOrder(`아이스 아메리카너 ${word} 빨때 없이`,category,catalog);
    assert.equal(r?.intent.quantity,count,word);
  }
});

test('omitted values use existing defaults without inventing answers to missing options',()=>{
  const r=resolveCompoundOrder('아이스 아메리카너 빨때 없이',category,catalog);
  assert.equal(r.intent.quantity,null);assert.equal(r.intent.size,null);
  const order=applyIntent(catalog,category,r.intent);
  assert.equal(order.state.cart[0].quantity,1);assert.equal(order.state.cart[0].size,'regular');
  const missing=resolveCompoundOrder('아메리카너 두 잔',category,catalog);
  const waiting=applyIntent(catalog,category,missing.intent);
  assert.equal(waiting.state.phase,'options');assert.equal(waiting.state.cart.length,0);
  assert.equal(waiting.state.draft.temperature,null);assert.equal(waiting.state.draft.requests,null);
});

test('options can be answered in one sentence for the current draft',()=>{
  const state={...category,phase:'options',draft:{itemId:'americano',temperature:null,size:'regular',quantity:1,requests:null}};
  const r=resolveCompoundOrder('아잇스 두 잔 큰 싸이즈 빨때 없이',state,catalog);
  assert.ok(r);assert.equal(r.intent.itemId,null);
  assert.deepEqual(fields(applyIntent(catalog,state,r.intent).state.cart[0]),expected);
});

test('an order spoken before the service choice is retained and added when takeout is answered',async()=>{
  const provider=new MockProvider();provider.interpret=async()=>{throw new Error('No model call expected');};
  const service=new OrderService(catalog,provider);
  let r=await service.start('test',randomUUID());
  for(const text of [example,'포장']) {
    service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
    r=await service.turn('test',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text});
    if(text===example) {
      assert.equal(r.state.phase,'service');assert.equal(r.state.cart.length,0);
      assert.deepEqual(fields(r.state.draft),expected);
    }
  }
  assert.equal(r.state.phase,'more_order');assert.equal(r.state.orderType,'takeout');
  assert.deepEqual(fields(r.state.cart[0]),expected);
});

test('a full sentence never silently drops negation, unknown requests, uncertain counts or other products',()=>{
  for(const text of ['아이스 아메리카노 두 잔 말고 세 잔','아이스 아메리카노 두 잔 헤이즐넛 추가',
    '아이스 아메리카너 두세 잔 빨대 없이','아이스 아메리카너 셰잔 빨대 없이',
    '아이스 아메리카너 두 잔 세 잔','아이스 따뜻한 아메리카노 두 잔',
    '아이스 아메리카너 한 잔 카페라때 두 잔','아이스 아메리카너 두 잔 그리고 딸기케이크 하나',
    '아이스 아메리카노 두 잔 큰 사이즈 기본 크기','아이스 아메리카노 두 잔 더',
    '아이스 아메리카노 두 잔이면 얼마야','아이스 아메리카노 두 잔 가능해요?',
    '아이스 아메리카노 두 잔 빨대 없이 직원 불러줘','아이스 아메리카노 두 잔 가격 알려줘',
    '아이스 아메리카노 2.5잔 빨대 없이','아이스 아메리카노 2,3잔 빨대 없이']) {
    assert.equal(resolveCompoundOrder(text,category,catalog),null,text);
  }
});

test('unsupported options and invalid counts reach validation without losing the offending field',()=>{
  for(const [text,code] of [['아이스 딸기케이크 두 개 빨대 없이','invalid_temperature'],
    ['아이스 아메리카너 100잔 빨때 없이','invalid_quantity'],
    ['아이스 아메리카너 0잔 빨때 없이','invalid_quantity'],
    ['따뜻한 아메리카노 한 잔 얼음 적게','invalid_request'],
    ['딸기케이크 큰 사이즈 한 개 따로 포장','invalid_size']]) {
    const r=resolveCompoundOrder(text,category,catalog);
    assert.ok(r,text);assert.throws(()=>applyIntent(catalog,category,r.intent),{code},text);
    assert.equal(category.cart.length,0);
  }
});

test('ambiguous menu names cannot be resolved by confident surrounding options',()=>{
  const competing={categories:[{id:'drinks',name:'음료',items:[{id:'one',name:'주스'},{id:'two',name:'주수'}]}]};
  assert.equal(resolveCompoundOrder('아이스 주서 두 잔 빨대 없이',category,competing),null);
  assert.equal(resolveCompoundOrder('아이스 주스 두 잔 빨대 없이',category,competing)?.intent.itemId,'one');
});

test('speech transcripts use the same compound correction as typed messages',async()=>{
  const provider=new MockProvider();let transcriptions=0;
  provider.transcribe=async()=>{transcriptions++;return example;};
  provider.interpret=async()=>{throw new Error('Clear compound transcript should not need AI');};
  const service=new OrderService(catalog,provider);
  let r=await service.start('test',randomUUID());
  service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
  r=await service.turn('test',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text:'포장'});
  service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
  r=await service.turn('test',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,audio:{format:'wav',data:'test'}});
  assert.equal(transcriptions,1);assert.deepEqual(fields(r.state.cart[0]),expected);
  assert.equal(r.state.phase,'more_order');assert.equal(r.state.clarification,null);
});

test('invalid compound options leave the existing cart intact through the service',async()=>{
  const provider=new MockProvider();provider.interpret=async()=>{throw new Error('No model call expected');};
  const service=new OrderService(catalog,provider);
  let r=await service.start('test',randomUUID());
  for(const text of ['포장',example,'따뜻한 아메리카노 두 잔 얼음 적게']) {
    service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
    r=await service.turn('test',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text});
  }
  assert.equal(r.state.cart.length,1);assert.deepEqual(fields(r.state.cart[0]),expected);
  assert.match(r.question.text,/선택한 메뉴와 온도에 맞지 않는 요청사항/);
});

test('compound parsing does not authorize payments, cart edits or pending guesses',()=>{
  for(const phase of ['payment','points','final_confirm','edit_confirm','cancel_confirm','payment_wait','complete','ended']) {
    assert.equal(resolveCompoundOrder(example,{...category,phase},catalog),null,phase);
  }
  assert.equal(resolveCompoundOrder(example,{...category,clarification:{intent:emptyIntent({itemId:'americano',quantity:3})}},catalog),null);
});

test('a new drink after a dessert is added in one turn without an AI call or inherited dessert options',async()=>{
  const provider=new MockProvider();provider.interpret=async()=>{throw new Error('No model call expected');};
  const service=new OrderService(catalog,provider);
  let r=await service.start('test',randomUUID());
  for(const text of ['포장','딸기케이크 한 개 따로 포장',example]) {
    service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
    const body={requestId:randomUUID(),questionId:r.question.id,text};
    r=await service.turn('test',r.sessionId,body);
    assert.equal(r.state.clarification,null,text);
    if(text===example) assert.deepEqual(await service.turn('test',r.sessionId,body),r);
  }
  assert.equal(r.state.phase,'more_order');assert.equal(r.state.cart.length,2);
  assert.deepEqual(r.state.cart[0].requests,['따로 포장']);
  assert.deepEqual(fields(r.state.cart[1]),expected);
  assert.equal(total(catalog,r.state.cart),12900);
  assert.doesNotMatch(r.question.text,/맞나요|담을까요|몇 개/);
  assert.equal(r.signals.some(s=>s.type==='payment.announcement_requested'),false);
});

test('sentences needing language interpretation reach the model intact, not as a partial selection',async()=>{
  const seen=[];const provider=new MockProvider();
  provider.interpret=async text=>{seen.push(text);return emptyIntent();};
  const service=new OrderService(catalog,provider);
  let r=await service.start('test',randomUUID());
  for(const text of ['포장','아이스 아메리카너 두 잔 말고 카페라때 한 잔',
    '아이스 아메리카너 두 잔 헤이즐넛 추가']) {
    service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
    r=await service.turn('test',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text});
  }
  assert.deepEqual(seen,['아이스 아메리카너 두 잔 말고 카페라때 한 잔','아이스 아메리카너 두 잔 헤이즐넛 추가']);
  assert.equal(r.state.cart.length,0);
});
