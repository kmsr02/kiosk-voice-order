import { emptyIntent } from './intent.js';
import { matchSpokenChoice, orderWordChoices } from './interpretation-policy.js';

const compact=text=>text.normalize('NFC').replace(/[\s.,!。~]/g,'');
const units=['','한','두','세','네','다섯','여섯','일곱','여덟','아홉'];
const tens=['','열','스물','서른','마흔','쉰','예순','일흔','여든','아흔'];
const quantities=new Map();
for(let n=1;n<=99;n++) {
  const name=tens[Math.floor(n/10)]+units[n%10];
  for(const unit of ['잔','개']) quantities.set(name+unit,n);
}
for(const [word,n] of [['하나',1],['둘',2],['셋',3],['넷',4]]) quantities.set(word,n);
for(const unit of ['잔','개']) quantities.set('스무'+unit,20);

// This is a bounded, full-coverage parser, not a substring replacement pass.
// Every meaningful character must belong to a uniquely matched slot. Anything
// outside this grammar (corrections, inquiries, multiple items, unclear counts)
// goes to the language model with the ORIGINAL utterance, without a partial order.
export function resolveCompoundOrder(text,state,catalog) {
  if(state.clarification || !['service','category','menu','options','more_order','cart_review'].includes(state.phase)) return null;
  // Do not turn decimal/list punctuation into an unrelated integer (2.5 -> 25).
  if(/[0-9]\s*[.,]\s*[0-9]/.test(text)) return null;
  let phrase=compact(text);
  if(!phrase || phrase.length>120 || !/^[가-힣0-9]+$/.test(phrase)) return null;
  if(/아니|말고|않|취소|수정|변경|직원|알레르|(?:안|못)(?:해|하|할|먹)|하지마|추가토핑|있나|없나|인가|할까|거나|또는|혹은|이라면|이면|더/.test(phrase)) return null;
  phrase=phrase.replace(/^(?:저는|저요|저기요)/,'').replace(/(?:(?:주문|추가)(?:해주세요|해줘|할게요|할게)|부탁드립니다|부탁해요|해주세요|해줘|주세요|하겠습니다|할게요|할게|할래요|이요|요)$/,'');
  const vocabulary=orderWordChoices(catalog);
  const lengths=[...new Set(vocabulary.flatMap(c=>c.aliases.flatMap(a=>{
    const length=compact(a).length;
    return [length-1,length,length+1].filter(n=>n>=2);
  })))];
  const edgeCache=new Map();
  function edges(start) {
    if(edgeCache.has(start)) return edgeCache.get(start);
    const remaining=phrase.slice(start),out=[];
    // Quantity is exact: a spelling correction in a menu must never decide a count.
    const digits=remaining.match(/^([0-9]+)(잔|개)/);
    if(digits && Number.isSafeInteger(Number(digits[1]))) out.push({length:digits[0].length,kind:'quantity',values:{quantity:Number(digits[1])},cost:0});
    for(const [word,quantity] of quantities) if(remaining.startsWith(word)) out.push({length:word.length,kind:'quantity',values:{quantity},cost:0});
    for(const length of lengths) {
      if(length>remaining.length) continue;
      const raw=remaining.slice(0,length);
      if(/[0-9]/.test(raw)) continue;
      const match=matchSpokenChoice(raw,vocabulary);
      if(match) out.push({length,kind:match.kind,values:match.values,
        cost:match.reason==='exact' ? 0 : 0.1+1-match.score});
    }
    edgeCache.set(start,out);return out;
  }
  const solutions=new Map();let visited=0,overflow=false;
  function walk(position,values,kinds,cost,canLink) {
    if(++visited>3000) {overflow=true;return;}
    if(position===phrase.length) {
      if(kinds.size<2 || (!values.itemId && !(state.phase==='options' && state.draft.itemId))) return;
      if(!values.itemId && !['temperature','size','quantity','requests'].some(k=>values[k]!=null)) return;
      const canonical={...values,...(values.requests ? {requests:[...values.requests].sort()} : {})};
      const key=JSON.stringify(Object.entries(canonical).sort(([a],[b])=>a.localeCompare(b)));
      if(!solutions.has(key) || solutions.get(key).cost>cost) solutions.set(key,{values:canonical,cost});
      return;
    }
    for(const edge of edges(position)) {
      const kind=edge.kind==='requests_none' ? 'request' : edge.kind;
      if(kinds.has(kind) && kind!=='request') continue;
      if(kind==='request' && values.requests && (!values.requests.length || !edge.values.requests.length)) continue;
      const next={...values,...edge.values};
      if(kind==='request' && values.requests) next.requests=[...new Set([...values.requests,...edge.values.requests])];
      walk(position+edge.length,next,new Set([...kinds,kind]),cost+edge.cost,true);
    }
    // Exact grammatical particles only; never discard unrecognized words.
    if(canLink) for(const link of ['으로','로','을','를','하고','그리고','와','과','랑']) {
      if(phrase.startsWith(link,position)) walk(position+link.length,values,kinds,cost,false);
    }
  }
  walk(0,{},new Set(),0,false);
  if(overflow) return null;
  const ranked=[...solutions.values()].sort((a,b)=>a.cost-b.cost);
  if(!ranked.length || ranked[1] && ranked[1].cost-ranked[0].cost<0.12) return null;
  // applyIntent validates all menu/temperature/request combinations atomically;
  // incompatible explicit options are kept so they cannot be silently removed.
  return {intent:emptyIntent({action:'answer',...ranked[0].values,matchedText:text,confidence:1}),
    tier:'direct',announcement:'',source:'compound_order'};
}
