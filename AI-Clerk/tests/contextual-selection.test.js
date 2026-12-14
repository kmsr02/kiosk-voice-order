import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { loadCatalog } from '../server/catalog.js';
import { newOrder } from '../server/order.js';
import { emptyIntent } from '../server/intent.js';
import { OrderService } from '../server/service.js';
import { MockProvider } from '../server/providers.js';
import { resolveContextualSelection, phonemeDistance, currentSelectionChoices } from '../server/interpretation-policy.js';

const catalog=await loadCatalog(new URL('../docs/menu-data.js',import.meta.url));
const category={...newOrder(),phase:'category',orderType:'takeout'};
const payment={...category,phase:'payment'};
const menu={...category,phase:'menu',categoryId:'coffee'};
const options={...menu,phase:'options',draft:{itemId:'americano',temperature:'ICE',size:'regular',quantity:1,requests:null}};
const temperature={...options,draft:{...options.draft,temperature:null}};
const taste={...menu,recommendation:{ids:[],offset:0,preference:''}};

// Realistic transcript mistakes, not arbitrary aliases added to the matcher.
const cases=[
  [category,'코피',{categoryId:'coffee'},'커피'],
  [category,'커퓌로 할게요',{categoryId:'coffee'},'커피'],
  [category,'주스트로 할게',{categoryId:'juice'},'주스'],
  [category,'주스트 종류를 알려줘',{categoryId:'juice'},'주스'],
  [category,'쥬스요',{categoryId:'juice'},'주스'],
  [category,'스무티',{categoryId:'smoothie'},'스무디'],
  [category,'디저뜨',{categoryId:'dessert'},'디저트'],
  [category,'베이커니로 할게요',{categoryId:'bakery'},'베이커리'],
  [category,'에이즈',{categoryId:'ade'},'에이드'],
  [category,'짜로 할게요',{categoryId:'tea'},'차'],
  [newOrder(),'보장으로 할게요',{orderType:'takeout'},'포장'],
  [newOrder(),'메장',{orderType:'dinein'},'매장'],
  [menu,'아메리카너',{itemId:'americano'},'아메리카노'],
  [menu,'카페라때로 주세요',{itemId:'cafe-latte'},'카페라떼'],
  [{...menu,categoryId:'ade'},'레몬에이즈',{itemId:'lemon-ade'},'레몬에이드'],
  [{...menu,categoryId:'juice'},'오렌지쥬스',{itemId:'orange-juice'},'오렌지주스'],
  [temperature,'아잇스',{temperature:'ICE'},'아이스'],
  [temperature,'차갑개',{temperature:'ICE'},'아이스'],
  [temperature,'따듯하게',{temperature:'HOT'},'따뜻한 것'],
  [options,'큰 싸이즈',{size:'large'},'큰 사이즈'],
  [options,'기본 크키로 해줘',{size:'regular'},'기본 크기'],
  [options,'빨때 제외',{requests:['빨대 제외']},'빨대 제외'],
  [options,'얼음 젹게',{requests:['얼음 적게']},'얼음 적게'],
  [options,'덜 달개',{requests:['덜 달게']},'덜 달게'],
  [options,'업서요',{requests:[]},'추가 요청 없이'],
  [{...options,draft:{...options.draft,itemId:'coffee-basic'}},'문지방 우유',{requests:['무지방 우유']},'무지방 우유'],
  [{...options,draft:{...options.draft,itemId:'strawberry-cake',temperature:'없음'}},'다로 포장',{requests:['따로 포장']},'따로 포장'],
  [taste,'꼬소한거',{action:'recommend',taste:'고소'},'고소한 맛'],
  [taste,'상큼한거',{action:'recommend',taste:'상큼'},null],
];

test('closed-choice phonetic regression cases resolve without asking for confirmation',()=>{
  for(const [state,text,expected,spoken] of cases) {
    const r=resolveContextualSelection(text,state,catalog);
    assert.ok(r,text);
    for(const [key,value] of Object.entries(expected)) assert.deepEqual(r.intent[key],value,`${text}: ${key}`);
    assert.equal(r.intent.needsConfirmation,false,text);
    if(spoken) {
      assert.ok(r.announcement.includes(spoken),`${text}: ${r.announcement}`);
      assert.doesNotMatch(r.announcement,/맞나요|맞으신가|다시 말씀/);
    }
  }
});

test('initial, vowel, final and liaison errors are counted at the phoneme level',()=>{
  for(const [raw,name] of [['한편결제','간편결제'],['코피','커피'],['현급','현금'],['아잇스','아이스']]) {
    assert.equal(phonemeDistance(raw,name),1,raw);
  }
  assert.equal(phonemeDistance('업서요','없어요'),0);
});

test('unrelated, negative, mixed and multi-item phrases never lose parts in a short-choice match',()=>{
  const inputs=['아니요','카드 말고 현금','한편 결제 안 할게요','현급 안','카트 맞아요?',
    '카트면 할게요','주스트 또는 커피','주스트 두 잔','커피두','커피 더','아메리카노 세 잔',
    '커피 한 잔 빨대 없이','빨대 제외 얼음 적게','커피 주세요 직원 불러 주세요','삭제해줘',
    '추천해 주세요','아직 모르겠어요','날씨가 좋네요','감사합니다','환불해주세요','돈이 없어요'];
  for(const state of [category,payment,menu,options,temperature]) {
    for(const text of inputs) assert.equal(resolveContextualSelection(text,state,catalog),null,`${state.phase}: ${text}`);
  }
  for(const phase of ['points','final_confirm','edit_confirm','cancel_confirm','payment_wait','receipt_wait','complete','ended']) {
    for(const text of ['한편 결제','코피','주스트','네']) {
      assert.equal(resolveContextualSelection(text,{...payment,phase},catalog),null,`${phase}: ${text}`);
    }
  }
});

test('similar competing names need clarification; exact names and menu categories retain their meaning',()=>{
  const competing={categories:[{id:'one',name:'주스',items:[]},{id:'two',name:'주수',items:[]}]};
  assert.equal(resolveContextualSelection('주서',category,competing),null);
  assert.equal(resolveContextualSelection('쥬수',category,competing).intent.categoryId,'two');
  assert.equal(resolveContextualSelection('주스',category,competing).intent.categoryId,'one');
  assert.equal(resolveContextualSelection('코피',category,catalog).intent.categoryId,'coffee');
  assert.equal(resolveContextualSelection('코피',menu,catalog).intent.itemId,'coffee-basic');
  assert.equal(resolveContextualSelection('주스트',{...category,offset:0},catalog).intent.categoryId,'juice');
  assert.equal(resolveContextualSelection('아이스',{...options,draft:{...options.draft,itemId:'chamomile',temperature:null}},catalog),null);
  assert.equal(resolveContextualSelection('얼음 젹게',{...options,draft:{...options.draft,temperature:'HOT'}},catalog),null);
});

test('the interpreter receives only the current question choice list as primary candidates',()=>{
  assert.deepEqual(currentSelectionChoices(payment,catalog).map(c=>c.paymentMethod),[]);
  assert.deepEqual(currentSelectionChoices(temperature,catalog).map(c=>c.temperature),['ICE','HOT']);
  assert.deepEqual(currentSelectionChoices({...payment,phase:'final_confirm'},catalog),[]);
});

test('a misrecognized multi-step order advances with canonical acknowledgements and no model calls',async()=>{
  const provider=new MockProvider();
  provider.interpret=async()=>{throw new Error('Clear context selection should not need the model');};
  const service=new OrderService(catalog,provider);
  let r=await service.start('test',randomUUID());
  for(const [text,phase] of [['보장으로 할게요','category'],['코피','menu'],['아메리카너','options'],
    ['아잇스','options'],['빨때 제외','more_order'],['네','points']]) {
    service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
    r=await service.turn('test',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text});
    assert.equal(r.state.phase,phase,text);
    assert.equal(r.state.clarification,null,text);
    assert.doesNotMatch(r.question.text,/맞나요|잘 이해하지 못/);
  }
  assert.equal(r.state.paymentMethod,'card');
  assert.equal(r.state.cart.length,1);
  assert.equal(r.state.cart[0].itemId,'americano');
  assert.equal(r.state.cart[0].quantity,1);
  assert.deepEqual(r.state.cart[0].requests,['빨대 제외']);
  assert.equal(r.question.text,'포인트 적립을 선택하시겠어요?');
  assert.equal(r.signals.some(s=>s.type==='payment.announcement_requested'),false);
});

test('juice with an extra recognized syllable selects the category without an AI round trip',async()=>{
  const provider=new MockProvider();
  provider.interpret=async()=>emptyIntent();
  const service=new OrderService(catalog,provider);
  let r=await service.start('test',randomUUID());
  for(const text of ['포장','주스트로 할게']) {
    service.playback('test',r.sessionId,{questionId:r.question.id,status:'played'});
    r=await service.turn('test',r.sessionId,{requestId:randomUUID(),questionId:r.question.id,text});
  }
  assert.equal(r.state.phase,'menu');
  assert.equal(r.state.categoryId,'juice');
  assert.match(r.question.text,/^주스를 선택하셨습니다\. 주스는 오렌지주스/);
});
