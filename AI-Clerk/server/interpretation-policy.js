import { emptyIntent } from './intent.js';
import { findItem, requestOptions } from './catalog.js';

// Similarity scores, not calibrated probabilities. Tune with recorded evaluation cases.
export const interpretationThresholds = Object.freeze({direct:0.95, announce:0.80, clarify:0.50, margin:0.12});
const consonants = ['ㄱ','ㄲ','ㄴ','ㄷ','ㄸ','ㄹ','ㅁ','ㅂ','ㅃ','ㅅ','ㅆ','ㅇ','ㅈ','ㅉ','ㅊ','ㅋ','ㅌ','ㅍ','ㅎ'];
const vowels = ['ㅏ','ㅐ','ㅑ','ㅒ','ㅓ','ㅔ','ㅕ','ㅖ','ㅗ','ㅘ','ㅙ','ㅚ','ㅛ','ㅜ','ㅝ','ㅞ','ㅟ','ㅠ','ㅡ','ㅢ','ㅣ'];
const finals = ['', 'ㄱ','ㄲ','ㄳ','ㄴ','ㄵ','ㄶ','ㄷ','ㄹ','ㄺ','ㄻ','ㄼ','ㄽ','ㄾ','ㄿ','ㅀ','ㅁ','ㅂ','ㅄ','ㅅ','ㅆ','ㅇ','ㅈ','ㅊ','ㅋ','ㅌ','ㅍ','ㅎ'];
const finalParts = {'ㄳ':'ㄱㅅ','ㄵ':'ㄴㅈ','ㄶ':'ㄴㅎ','ㄺ':'ㄹㄱ','ㄻ':'ㄹㅁ','ㄼ':'ㄹㅂ','ㄽ':'ㄹㅅ','ㄾ':'ㄹㅌ','ㄿ':'ㄹㅍ','ㅀ':'ㄹㅎ','ㅄ':'ㅂㅅ'};
const normalize = text => text.normalize('NFC').replace(/[\s.,!?。~]/g,'').toLowerCase();
function hangul(char) {
  const code=char.codePointAt(0)-0xac00;
  return code<0 || code>=11172 ? null : [Math.floor(code/588),Math.floor(code%588/28),code%28];
}
function substitution(a,b) {
  if(a===b) return 0;
  const left=hangul(a),right=hangul(b);
  if(!left || !right) return 1;
  const vowelPair=[vowels[left[1]],vowels[right[1]]];
  const sameGroup = groups => groups.some(group=>vowelPair.every(v=>group.includes(v)));
  const vowelCost=left[1]===right[1] ? 0 : sameGroup(['ㅐㅔ','ㅒㅖ','ㅟㅣ']) ? 0.06 : sameGroup(['ㅓㅗ','ㅡㅜ','ㅚㅙㅞ']) ? 0.20 : 0.30;
  const consonantPair=[consonants[left[0]],consonants[right[0]]];
  const closeConsonants=['ㄱㄲㅋ','ㄷㄸㅌ','ㅂㅃㅍ','ㅅㅆ','ㅈㅉㅊ'].some(group=>consonantPair.every(c=>group.includes(c)));
  return (left[0]===right[0] ? 0 : closeConsonants ? 0.18 : 0.5) + vowelCost + (left[2]===right[2] ? 0 : 0.2);
}
export function pronunciationSimilarity(raw, name) {
  const a=[...normalize(raw)], b=[...normalize(name)];
  if(!a.length || !b.length) return 0;
  let row=Array.from({length:b.length+1},(_,i)=>i);
  for(let i=1;i<=a.length;i++) {
    const next=[i];
    for(let j=1;j<=b.length;j++) next[j]=Math.min(row[j]+1,next[j-1]+1,row[j-1]+substitution(a[i-1],b[j-1]));
    row=next;
  }
  return Math.max(0,1-row[b.length]/Math.max(a.length,b.length));
}

// Count individual initial/vowel/final edits, independently of word length.
// A single consonant error in a short choice must not fail a percentage cutoff.
export function phonemeDistance(raw, name) {
  const split = text => [...normalize(text)].flatMap(char => {
    const h=hangul(char);
    return h ? [...(consonants[h[0]]==='ㅇ' ? [] : [consonants[h[0]]]),vowels[h[1]],
      ...(h[2] ? [...(finalParts[finals[h[2]]] || finals[h[2]])] : [])] : [char];
  });
  const a=split(raw), b=split(name);
  let row=Array.from({length:b.length+1},(_,i)=>i);
  for(let i=1;i<=a.length;i++) {
    const next=[i];
    for(let j=1;j<=b.length;j++) next[j]=Math.min(row[j]+1,next[j-1]+1,row[j-1]+Number(a[i-1]!==b[j-1]));
    row=next;
  }
  return row[b.length];
}

const serviceChoices=[{id:'takeout',name:'포장'},{id:'dinein',name:'매장'}];
const additionalFields=['temperature','size','quantity','requests','paymentMethod','points','targetLineId','ordinal','preference'];
function nameOnly(intent, kind) {
  return intent?.action==='answer' && !intent.orderItems.length && !intent.optionInquiry && intent.taste==='unspecified' &&
    additionalFields.every(key=>intent[key]==null) && (kind==='service' ? intent.orderType && !intent.itemId && !intent.categoryId
      : !intent.orderType && (kind==='item' ? intent.itemId : intent.categoryId && !intent.itemId));
}
function selectionPhrase(text) {
  // Match the whole utterance: a positive word inside a negative, question or
  // multi-part correction must not approve a pending candidate.
  if (/[?？]/.test(text)) return null;
  let phrase=normalize(text);
  if (/(아니|않|말고|싫|취소|수정|변경|잠깐|기다|보류|아직|안할|안해|안하|안되|안돼|하지마|못|할까|할지|맞나|인가|있나|될까|몰라|직원|이면|라면|다면|맞으면|면(?:할|해|주|좋|$)|경우|거나|또는|혹은|그런데|하지만|(?:안|못)$)/.test(phrase)) return null;
  if (/[0-9]|하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|(?:한|두|세|네|열)(?:개|잔|장)/.test(phrase)) return null;
  const forms=new Set([phrase]);
  const prefix=phrase.match(/^(?:네|넵|예|응|그래요|그래|맞아요)/)?.[0];
  if(prefix) {phrase=phrase.slice(prefix.length);forms.add(phrase);}
  const suffix=phrase.match(/(?:(?:으로|로)?(?:(?:주문|선택|결제|결재)?(?:할게요|할게|하겠습니다|할래요)|해주세요|해줘|주세요|부탁해요|부탁드립니다)|(?:종류|메뉴)?(?:를|을)?(?:알려줘|알려주세요|보여줘|보여주세요)|(?:이|가)?(?:맞습니다|맞아요|맞아)|(?:으로|로)요|으로|로|이요|요)$/)?.[0];
  if(suffix) forms.add(phrase.slice(0,-suffix.length));
  const names=[...forms].filter(name=>/^[가-힣]{1,24}$/.test(name));
  return names.length ? {names} : null;
}

const choice = (kind,id,name,values,aliases=[]) => ({kind,id,name,values,aliases:[name,...aliases]});
const servicePool=serviceChoices.map(c=>choice('service',c.id,c.name,{orderType:c.id}));
const temperatures=[
  choice('temperature','ICE','아이스',{temperature:'ICE'},['차갑게','차가운 것','차가운 거','차가운','시원하게']),
  choice('temperature','HOT','따뜻한 것',{temperature:'HOT'},['따뜻하게','따뜻한 거','따뜻한','뜨겁게','뜨거운 것','뜨거운 거','핫']),
];
const sizes=[
  choice('size','regular','기본 크기',{size:'regular'},['기본 사이즈','기본']),
  choice('size','large','큰 사이즈',{size:'large'},['큰 크기','큰 거','라지']),
];
const requestAliases={
  '덜 달게':['당도 낮게'], '얼음 적게':['얼음 조금'], '무지방 우유':[],
  '빨대 제외':['빨대 없이','빨대 없이로','빨대 빼기','빨대 빼'],
  '따로 포장':['개별 포장'], '일회용품 제외':['일회용품 없이','일회용품 없음'],
};
const tastes=[['고소','고소한 맛',['고소','고소한 거','고소한 것']],['상큼','상큼한 맛',['상큼','상큼한 거','상큼한 것','새콤한 거']],
  ['달콤','달콤한 맛',['달콤','달콤한 거','달콤한 것','달달한 거']]]
  .map(([id,name,aliases])=>choice('taste',id,name,{action:'recommend',taste:id},aliases));

function selectionPools(state,catalog) {
  const categories=catalog.categories.map(c=>choice('category',c.id,c.name,{categoryId:c.id}));
  const items=catalog.categories.flatMap(c=>(c.items || []).map(i=>choice('item',i.id,i.name,{itemId:i.id,categoryId:c.id})));
  const candidate=state.clarification?.intent;
  if(candidate) {
    if(state.phase==='service' && nameOnly(candidate,'service')) return [servicePool];
    if(['category','menu','options'].includes(state.phase)) {
      if(nameOnly(candidate,'category')) return [categories];
      if(nameOnly(candidate,'item')) return [items];
    }
    return []; // Never approve uncertain quantities/batches via a name alone.
  }
  if(state.phase==='service') return [servicePool];
  if(state.recommendation && ['category','menu'].includes(state.phase)) {
    return state.recommendation.ids.length ? [items.filter(i=>state.recommendation.ids.includes(i.id)),items] : [tastes];
  }
  if(state.phase==='category') return [categories,items];
  if(state.phase==='menu') return [items.filter(i=>i.values.categoryId===state.categoryId),items,categories];
  if(['more_order','cart_review'].includes(state.phase)) return [items,categories];
  if(state.phase==='options' && state.draft.itemId) {
    const item=findItem(catalog,state.draft.itemId);
    if(!item) return [];
    if(!state.draft.temperature) return [temperatures.filter(t=>item.temperatures.includes(t.id))];
    if(state.draft.requests==null) return [[
      ...(item.temperatures.includes('없음') ? [] : sizes),
      ...requestOptions(item,state.draft.temperature).map(name=>choice('request',name,name,{requests:[name]},requestAliases[name])),
      choice('requests_none','none','추가 요청 없음',{requests:[]},['없어요','없어','없습니다','없음','그대로']),
    ]];
  }
  return []; // Points consent, edits and final payment approval stay explicit.
}

export function currentSelectionChoices(state,catalog) {
  return (selectionPools(state,catalog)[0] || []).map(c=>({name:c.name,aliases:c.aliases,...c.values}));
}

function extraSyllable(raw,name) {
  if(raw.length!==name.length+1 || name.length<2) return false;
  for(let i=0;i<raw.length;i++) {
    // Do not discard a quantity, extra order or negation appended to a name.
    if('한두세네둘셋넷잔개장더안못빼면'.includes(raw[i])) continue;
    if(raw.slice(0,i)+raw.slice(i+1)===name) return true;
  }
  return false;
}

function rankChoices(pool,phrase) {
  const compare=(a,b)=>a.matchClass-b.matchClass || (a.matchClass===1 ? a.edits-b.edits : 0) || b.score-a.score;
  return pool.map(c=>{
    const matches=phrase.names.flatMap(raw=>c.aliases.map(alias=>{
      const name=normalize(alias),score=pronunciationSimilarity(raw,name);
      const edits=phonemeDistance(raw,name), inserted=extraSyllable(raw,name);
      const short=name.length===1 || raw.length===1;
      const eligible=raw===name || (!short && (edits<=1 || inserted || raw.length===name.length && score>=interpretationThresholds.announce)) ||
        short && raw.length===name.length && score>=interpretationThresholds.announce;
      const reason=raw===name?'exact':edits<=1?'phoneme':inserted?'extra_syllable':'similarity';
      const matchClass=eligible ? ({exact:0,phoneme:1,extra_syllable:2,similarity:3}[reason]) : 4;
      return {raw,alias:name,score,edits,eligible,reason,matchClass};
    })).sort(compare);
    return {...c,...matches[0]};
  }).sort(compare);
}

// Shared by whole-answer and compound-order matching. Compare distinct values,
// so two aliases of the same menu never count as competing interpretations.
export function matchSpokenChoice(raw, pool) {
  const [best,second]=rankChoices(pool,{names:[normalize(raw)]});
  if(!best?.eligible) return null;
  const margin=best.score-(second?.score ?? 0);
  const uniqueEdit=best.matchClass<=2 && (!second || second.matchClass>best.matchClass ||
    best.matchClass===1 && second.edits>best.edits);
  if(best.score===1 ? second?.score===1 : !uniqueEdit && margin<interpretationThresholds.margin) return null;
  return best;
}

export function orderWordChoices(catalog) {
  return [
    ...catalog.categories.flatMap(c=>c.items.map(i=>choice('item',i.id,i.name,{itemId:i.id,categoryId:c.id}))),
    ...temperatures,...sizes,...servicePool,
    ...Object.entries(requestAliases).map(([name,aliases])=>choice('request',name,name,{requests:[name]},aliases)),
    choice('requests_none','none','추가 요청 없음',{requests:[]},['추가 요청 없이','추가 요청 없어요','없어요']),
  ];
}

function announcement(c) {
  if(c.kind==='service') return `${c.id==='takeout'?'포장':'매장 이용'}으로 진행하겠습니다. `;
  if(c.kind==='requests_none') return '추가 요청 없이 준비하겠습니다. ';
  if(c.kind==='taste') return `${c.name}으로 추천하겠습니다. `;
  const last=hangul([...c.name].at(-1));
  return `${c.name}${last?.[2] ? '을' : '를'} 선택하셨습니다. `;
}

// Resolve short answers against the choices for this question before calling
// the language model. Rank distinct choices, not aliases of the same choice.
export function resolveContextualSelection(text, state, catalog) {
  const phrase=selectionPhrase(text);
  if(!phrase) return null;
  const pools=selectionPools(state,catalog).filter(p=>p.length).map(p=>rankChoices(p,phrase));
  // An exact named choice wins over a fuzzy match in another category.
  const ranked=pools.find(p=>p[0].score===1) || pools.find(p=>p[0].eligible);
  if(!ranked) return null;
  const best=ranked[0],margin=best.score-(ranked[1]?.score ?? 0);
  const second=ranked[1];
  // A unique one-phoneme or extra-syllable match is stronger evidence than a
  // nearby weighted percentage. Compare peers before deciding it is ambiguous.
  const uniqueEdit=best.matchClass<=2 && (!second || second.matchClass>best.matchClass ||
    best.matchClass===1 && second.edits>best.edits);
  if(best.score===1 ? second?.score===1 : !uniqueEdit && margin<interpretationThresholds.margin) return null;
  const tier=best.reason==='exact' ? 'direct' : 'announce';
  return {intent:emptyIntent({action:'answer',...best.values,matchedText:best.raw,confidence:1}),tier,
    score:best.score,margin,matchReason:best.reason,announcement:tier==='announce' ? announcement(best) : ''};
}

export function resolveInterpretation(text, state, proposed, catalog) {
  const contextual=resolveContextualSelection(text,state,catalog);
  if(contextual) return contextual;
  const intent=structuredClone(proposed), limits=interpretationThresholds;
  if(intent.action==='unknown' || intent.confidence<limits.clarify) return {intent:emptyIntent(),tier:'retry',score:intent.confidence,announcement:''};
  // Only isolated names can bypass clarification. Never use a menu match to approve
  // an inferred quantity, option, cart edit or payment action.
  const simpleName=intent.action==='answer' && !state.clarification && !intent.orderItems.length &&
    ['orderType','temperature','size','quantity','requests','paymentMethod','points','targetLineId','ordinal'].every(key=>intent[key]==null);
  const pool=intent.itemId ? catalog.categories.flatMap(c=>c.items) : catalog.categories;
  const candidate=pool.find(p=>p.id===(intent.itemId || intent.categoryId));
  const evidence=normalize(intent.matchedText);
  if(simpleName && candidate && evidence && normalize(text).includes(evidence)) {
    const ranked=pool.map(p=>({id:p.id,score:pronunciationSimilarity(evidence,p.name)})).sort((a,b)=>b.score-a.score);
    const score=pronunciationSimilarity(evidence,candidate.name);
    const margin=score-Math.max(0,...ranked.filter(p=>p.id!==candidate.id).map(p=>p.score));
    if(ranked[0].id===candidate.id && score>=limits.announce && margin>=limits.margin) {
      intent.needsConfirmation=false;
      const tier=score>=limits.direct ? 'direct' : 'announce';
      return {intent,tier,score,margin,announcement:tier==='announce' ? `${candidate.name}를 선택하셨습니다. ` : ''};
    }
    return {intent:{...intent,needsConfirmation:true},tier:'clarify',score,margin,announcement:''};
  }
  if(!intent.needsConfirmation && intent.confidence>=limits.announce) return {intent,tier:'direct',score:intent.confidence,announcement:''};
  return {intent:{...intent,needsConfirmation:true},tier:'clarify',score:intent.confidence,announcement:''};
}
