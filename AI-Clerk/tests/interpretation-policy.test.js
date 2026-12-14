import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveInterpretation, resolveContextualSelection, pronunciationSimilarity } from '../server/interpretation-policy.js';
import { emptyIntent } from '../server/intent.js';
import { loadCatalog } from '../server/catalog.js';
import { newOrder } from '../server/order.js';

const catalog=await loadCatalog(new URL('../docs/menu-data.js',import.meta.url));
const state={...newOrder(),phase:'category',orderType:'takeout'};
const proposal=text=>emptyIntent({action:'answer',categoryId:'coffee',matchedText:text,confidence:0.9,needsConfirmation:true});
test('exact names skip acknowledgement, corrected names announce once, weak candidates are clarified',()=>{
  assert.equal(pronunciationSimilarity('커피','커피'),1);
  for(const text of ['커피']) {
    const r=resolveInterpretation(text,state,proposal(text),catalog);
    assert.equal(r.tier,'direct'); assert.equal(r.intent.needsConfirmation,false); assert.equal(r.announcement,'');
  }
  assert.equal(resolveInterpretation('커퓌',state,proposal('커퓌'),catalog).tier,'announce');
  const r=resolveInterpretation('코피',state,proposal('코피'),catalog);
  assert.equal(r.tier,'announce'); assert.match(r.announcement,/커피를 선택/);
  assert.equal(resolveInterpretation('코피',state,emptyIntent({...proposal('코피'),needsConfirmation:false,confidence:1}),catalog).tier,'announce');
  const unclear=emptyIntent({action:'answer',categoryId:'ade',matchedText:'엥잉ㄷ ㅡ',confidence:0.6,needsConfirmation:true});
  assert.equal(resolveInterpretation('엥잉ㄷ ㅡ 종류를 알려줘',state,unclear,catalog).tier,'clarify');
});
test('exact catalog names beat fuzzy competitors, absent evidence cannot auto-select',()=>{
  const ambiguous={categories:[{id:'coffee',name:'커피'},{id:'other',name:'코피'}]};
  assert.equal(resolveInterpretation('코피',state,proposal('코피'),ambiguous).intent.categoryId,'other');
  assert.equal(resolveInterpretation('엉뚱한 소리',state,proposal('커피'),catalog).tier,'clarify');
});
test('a high name similarity cannot bypass an uncertain quantity or authorize a cart change',()=>{
  for(const additions of [{quantity:3},{action:'change_cart',targetLineId:'line'},{orderItems:[{itemId:'coffee-basic',temperature:'HOT',size:'regular',quantity:1,requests:[]}]}]) {
    const r=resolveInterpretation('코피 세잔',state,emptyIntent({...proposal('코피'),...additions}),catalog);
    assert.equal(r.tier,'clarify');
  }
  assert.equal(resolveInterpretation('소음',state,emptyIntent({...proposal('커피'),confidence:0.2}),catalog).tier,'retry');
});

test('related consonants and service-choice phrases resolve without model reconfirmation',()=>{
  assert.ok(pronunciationSimilarity('보장','포장')>=0.8);
  assert.ok(pronunciationSimilarity('포짱','포장')>=0.8);
  for(const [text,orderType] of [['보장으로 할게요','takeout'],['보장으로 해주세요','takeout'],['포짱으로 할게요','takeout'],['네 보장으로요','takeout'],['보장이요','takeout'],['메장으로 할게요','dinein']]) {
    const result=resolveInterpretation(text,newOrder(),emptyIntent(),catalog);
    assert.equal(result.intent.orderType,orderType,text);
    assert.equal(result.intent.needsConfirmation,false,text);
  }
  const result=resolveContextualSelection('보장으로 할게요',newOrder(),catalog);
  assert.equal(result.tier,'announce');assert.match(result.announcement,/포장으로 진행/);
});

test('a unique single-consonant service name resolves without a second question',()=>{
  assert.equal(resolveContextualSelection('대장으로 할게요',newOrder(),catalog).intent.orderType,'dinein');
  const pending={...newOrder(),clarification:{intent:emptyIntent({action:'answer',orderType:'dinein',needsConfirmation:true,confidence:0.7})}};
  const result=resolveContextualSelection('대장으로 할게요',pending,catalog);
  assert.equal(result.intent.orderType,'dinein');assert.equal(result.intent.needsConfirmation,false);
  assert.equal(resolveContextualSelection('대장',pending,catalog).intent.orderType,'dinein');
});

test('named clarification accepts a positive selection but never inferred quantities or batches',()=>{
  const candidate=proposal('코피'),pending={...state,clarification:{intent:candidate}};
  assert.equal(resolveContextualSelection('코피로 할게요',pending,catalog).intent.categoryId,'coffee');
  assert.equal(resolveContextualSelection('코피 맞아요',pending,catalog).intent.categoryId,'coffee');
  const item=emptyIntent({action:'answer',itemId:'strawberry-cake',categoryId:'dessert',needsConfirmation:true});
  const itemState={...state,clarification:{intent:item}};
  assert.equal(resolveContextualSelection('딸기케이크로 주세요',itemState,catalog).intent.itemId,'strawberry-cake');
  for(const text of ['딸기케이크 두개로 할게요','딸기케이크 둘로 할게요','딸기케이크 맞으면 할게요','딸기케이크 말고 다른 거로 할게요']) {
    assert.equal(resolveContextualSelection(text,itemState,catalog),null,text);
  }
  for(const changes of [{quantity:3},{requests:['따로 포장']},{orderItems:[{itemId:'strawberry-cake',temperature:'없음',size:'regular',quantity:3,requests:[]}]}]) {
    assert.equal(resolveContextualSelection('딸기케이크로 할게요',{...itemState,clarification:{intent:emptyIntent({...item,...changes})}},catalog),null);
  }
});

test('negative, conditional, unrelated and mixed phrases do not qualify as a local selection',()=>{
  const pending={...newOrder(),clarification:{intent:emptyIntent({action:'answer',orderType:'takeout',needsConfirmation:true})}};
  for(const text of ['보장으로 안 할게요','보장 맞아요?','보장 맞나요','보장이 맞으면 할게요','보장 아니고 매장으로 할게요','보장이나 매장으로 할게요','보장으로 할게요 그런데 취소해주세요','보장으로 할게요 커피 두 잔','직원 불러주세요','고구마로 할게요']) {
    assert.equal(resolveContextualSelection(text,pending,catalog),null,text);
  }
  for(const phase of ['options','more_order','edit_confirm','final_confirm','payment_wait']) {
    assert.equal(resolveContextualSelection('보장으로 할게요',{...newOrder(),phase},catalog),null,phase);
  }
});
