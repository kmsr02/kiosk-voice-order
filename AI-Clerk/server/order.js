import { randomUUID } from 'node:crypto';
import { findItem, categoryFor, requestOptions, normalizeRequests, validateItem, price, total } from './catalog.js';
import { requireValue } from './errors.js';

export const stageOf = phase => ({ service: 1, category: 2, menu: 3, options: 4, add_confirm: 5,
  more_order: 6, cart_review: 6, edit_confirm: 6, cancel_confirm: 6,
  points: 7, points_wait: 7,
  payment_wait: 8, complete: 8, ended: 0 })[phase];
const blankDraft = () => ({ itemId: null, temperature: null, size: null, quantity: null, requests: null });
export const PAYMENT_DELAY_MS = 10000;
const money = amount => `${amount.toLocaleString('ko-KR')}원`;
const optionKeys = ['temperature','size','quantity','requests'];
export function newOrder() {
  return { phase: 'service', revision: 0, orderType: null, categoryId: null, draft: blankDraft(), cart: [],
    paymentMethod: 'card', points: null, checkoutRevision: null, orderNumber: null, pending: null, waitingSignal: null, staffSignal: null,
    spokenChoices: [], offset: 0, catalogVersion: null, clarification: null, queuedItems: [], recommendation: null, lastAddedLineId:null };
}
function prepareDraft(catalog, values) {
  const draft = {...blankDraft(), ...values};
  const item = findItem(catalog, draft.itemId);
  requireValue(item, 'invalid_item', '메뉴에 없는 상품입니다.');
  if (item.temperatures.includes('없음') && draft.temperature==null) draft.temperature = '없음';
  else if (item.temperatures.length === 1 && !draft.temperature) draft.temperature = item.temperatures[0];
  if(draft.size==null) draft.size='regular';
  if(draft.quantity==null) draft.quantity=1;
  draft.requests=normalizeRequests(draft.requests);
  validateItem(catalog, draft, false);
  return draft;
}
function partialDescription(catalog, item) {
  const food=findItem(catalog,item.itemId).temperatures.includes('없음');
  return [item.temperature === 'ICE' ? '아이스' : item.temperature === 'HOT' ? '따뜻한' : '',
    findItem(catalog, item.itemId).name, food ? '' : item.size === 'large' ? '큰 사이즈' : item.size === 'regular' ? '기본 크기' : '',
    `${item.quantity ?? 1}${food ? '개' : '잔'}`,
    item.requests == null ? '' : item.requests.length ? item.requests.join(', ') : '추가 요청 없음'].filter(Boolean).join(' ');
}
function interpretationDescription(catalog, s, i) {
  if (i.orderItems?.length) return i.orderItems.map(item => {validateItem(catalog,item,false);return partialDescription(catalog,item);}).join(', ');
  if (i.itemId || (s.draft.itemId && optionKeys.some(key => i[key] != null))) {
    const draft = i.itemId && i.itemId !== s.draft.itemId ? {...blankDraft(), itemId: i.itemId} : {...s.draft};
    for (const key of optionKeys) if (i[key] != null) draft[key] = i[key];
    return partialDescription(catalog, prepareDraft(catalog, draft));
  }
  if (i.action === 'recommend' && i.taste !== 'unspecified') return `${i.taste} 느낌의 메뉴를 원하신다는 뜻`;
  if (i.categoryId) {
    const category = catalog.categories.find(c => c.id === i.categoryId);
    requireValue(category, 'invalid_category', '없는 카테고리입니다.');
    return `${category.name} 종류를 보고 싶으시다는 뜻`;
  }
  if (i.orderType) return i.orderType === 'takeout' ? '포장 주문' : '매장 식사';
  return null;
}
function recommendationPrompt(catalog, s) {
  const recommendation = s.recommendation;
  if (!recommendation.ids.length) return '상큼한 것, 달콤한 것, 고소한 것 중 어떤 맛을 원하시나요? 다른 맛이나 메뉴 이름을 말씀하셔도 됩니다.';
  const choices = recommendation.ids.slice(recommendation.offset, recommendation.offset + 3).map(id => findItem(catalog, id));
  s.spokenChoices = choices.map(p => ({kind:'item', id:p.id, name:p.name}));
  return `${recommendation.explanation}${choices.map(p => `${p.name}, ${money(p.price)}, ${p.tags.join(', ')}이 특징입니다`).join('. ')}. 어느 메뉴로 드릴까요? 다른 추천도 들으실 수 있습니다.`;
}
export function lineDescription(catalog, line) {
  const item = findItem(catalog, line.itemId);
  const temp = line.temperature === 'ICE' ? '아이스 ' : line.temperature === 'HOT' ? '따뜻한 ' : '';
  const size = line.temperature === '없음' ? '' : line.size === 'large' ? ' 큰 사이즈' : ' 기본 크기';
  return `${temp}${item.name}${size} ${line.quantity}${item.temperatures.includes('없음') ? '개' : '잔'}${line.requests?.length ? ', ' + line.requests.join(', ') : ''}, ${money(price(catalog, line))}`;
}
export function cartDescription(catalog, state) {
  if (!state.cart.length) return '장바구니가 비어 있습니다.';
  return `${state.orderType === 'takeout' ? '포장' : '매장 이용'}, ${state.cart.map((l, i) => `${i + 1}번 ${lineDescription(catalog, l)}`).join('. ')}. 합계 ${money(total(catalog, state.cart))}입니다.`;
}
export function prompt(catalog, s) {
  s.spokenChoices = [];
  if (s.clarification && s.phase !== 'cancel_confirm') return `제가 이해한 내용은 ${s.clarification.description}입니다. 맞나요? 다르면 원하시는 내용을 다시 말씀해 주세요.`;
  if (s.recommendation && ['category','menu'].includes(s.phase)) return recommendationPrompt(catalog, s);
  const item = findItem(catalog, s.draft.itemId);
  switch (s.phase) {
    case 'service': return '포장하시겠어요, 매장에서 드시겠어요?';
    case 'category': {
      const choices = catalog.categories.slice(s.offset, s.offset + 3);
      s.spokenChoices = choices.map(c => ({ kind: 'category', id: c.id, name: c.name }));
      return `${choices.map(c => c.name).join(', ')} 종류가 있습니다. 어떤 종류를 원하시나요? 다른 종류는 더 알려줘라고 말씀해 주세요.`;
    }
    case 'menu': {
      const category = catalog.categories.find(c => c.id === s.categoryId);
      const choices = category.items.slice(s.offset, s.offset + 3);
      s.spokenChoices = choices.map(i => ({ kind: 'item', id: i.id, name: i.name }));
      return `${category.name}는 ${choices.map(i => `${i.name} ${money(i.price)}`).join(', ')} 등이 있습니다. 어떤 메뉴로 드릴까요?`;
    }
    case 'options':
      if (!s.draft.temperature) return `${item.name}, ${item.temperatures.map(t => t === 'ICE' ? '아이스' : '따뜻한 것').join(' 또는 ')} 중 어느 것으로 드릴까요?`;
      if (s.draft.requests == null) {
        const sizeGuide=item.temperatures.includes('없음') ? '' : s.draft.size==='large' ? '큰 사이즈는 500원이 추가됩니다. ' : '기본 크기로 준비합니다. 큰 사이즈는 500원이 추가됩니다. ';
        return `${item.name}, ${sizeGuide}${requestOptions(item, s.draft.temperature).join(', ')}도 가능합니다. 변경할 내용이 있나요?`;
      }
      return '선택 내용을 확인하겠습니다.';
    case 'add_confirm': return `${lineDescription(catalog, s.draft)}입니다. 맞나요?`;
    case 'more_order': return '카드로 결제할까요? 메뉴를 추가하시려면 말씀해 주세요.';
    case 'cart_review':
      s.spokenChoices = s.cart.map(l => ({kind:'line',id:l.lineId,name:findItem(catalog,l.itemId).name}));
      return `${cartDescription(catalog, s)} 주문이 맞으면 카드로 결제할까요?`;
    case 'points': return '포인트 적립을 선택하시겠어요?';
    case 'points_wait': return '포인트 선택을 확인하고 있습니다.';
    case 'payment_wait': return `${cartDescription(catalog, s)} 카드 투입구에 카드를 넣어 주세요. 결제를 처리하고 있습니다.`;
    case 'complete': return `결제가 완료되었습니다. 주문번호는 ${s.orderNumber}번입니다. 방송으로 주문번호를 불러 드릴 때까지 기다려 주세요. 감사합니다. 수화기를 내려놓아 주세요.`;
    case 'ended': return '주문을 종료했습니다.';
    case 'cancel_confirm': return '현재 주문을 전부 취소하고 종료할까요?';
    case 'edit_confirm': return s.pending.kind === 'remove'
      ? `${lineDescription(catalog, s.cart.find(l => l.lineId === s.pending.lineId))} 항목을 삭제할까요?`
      : `${lineDescription(catalog, s.pending.candidate)}로 변경할까요?`;
    default: throw new Error(`Unknown phase: ${s.phase}`);
  }
}

export function applyIntent(catalog, original, input, {interpretationConfirmed = false} = {}) {
  const s = structuredClone(original), events = [], transitions = [];
  const move = phase => { if (s.phase !== phase) { s.phase = phase; transitions.push({ stage: stageOf(phase), phase }); } };
  const emit = (type, payload = {}) => { const event = { id: randomUUID(), type, payload, status: type === 'session.ended' ? 'notification' : 'pending' }; events.push(event); return event.id; };
  const result = (prefix = '', override = null, retry = false) => ({ state: s, events, transitions, retry, text: override ?? `${prefix}${prompt(catalog, s)}` });
  const addDraft = () => {
    validateItem(catalog,s.draft);
    const keyOf=l=>JSON.stringify([l.itemId,l.temperature,l.size,[...l.requests].sort()]);
    const existing=s.cart.find(l=>keyOf(l)===keyOf(s.draft));
    requireValue(!existing || existing.quantity+s.draft.quantity<=99,'invalid_quantity','같은 항목은 합계 99개까지 담을 수 있습니다. 수량을 바꿔 주세요.');
    const description=lineDescription(catalog,s.draft);
    if(existing) {existing.quantity+=s.draft.quantity; s.lastAddedLineId=existing.lineId;}
    else {const line={...s.draft,lineId:randomUUID()};s.cart.push(line);s.lastAddedLineId=line.lineId;}
    s.revision++; move('add_confirm');
    return description;
  };
  const nextItem = prefix => {
    // A confirmed complete batch can be added in this same turn. Missing details
    // stop here for a question; there is no second "add?" confirmation.
    let message=prefix;
    if (s.queuedItems.length) {
      s.draft = prepareDraft(catalog, s.queuedItems.shift()); s.categoryId = categoryFor(catalog, s.draft.itemId).id;
      if(optionKeys.every(key=>s.draft[key]!=null)) {
        message+=`${addDraft()}. 장바구니에 담겼습니다. `;
        return nextItem(message);
      }
      move('options'); return result(message);
    }
    s.draft = blankDraft(); move('more_order'); return result(message);
  };
  const i = structuredClone(input);
  i.requests=normalizeRequests(i.requests);
  i.orderItems=i.orderItems.map(item=>({...item,requests:normalizeRequests(item.requests)}));
  if (i.ordinal != null) {
    const choice = original.spokenChoices[i.ordinal - 1];
    if (!choice) return result('어떤 메뉴를 뜻하시는지 이름으로 말씀해 주세요. ');
    if (choice.kind === 'category') i.categoryId = choice.id;
    else if (choice.kind === 'item') i.itemId = choice.id;
    else if (choice.kind === 'line') i.targetLineId = choice.id;
  }
  if (i.action === 'repeat' || i.action === 'status') return result();
  if (i.action === 'staff') {
    if (!s.staffSignal) s.staffSignal = emit('staff.assistance_requested', { phase: s.phase });
    return result('직원 도움 요청을 키오스크로 보내고 있습니다. ');
  }
  if (['complete','ended'].includes(s.phase)) return result();
  if (i.action === 'cancel') {
    if (s.phase !== 'cancel_confirm') { s.pending = {returnPhase:s.phase, previousPending:s.pending}; move('cancel_confirm'); }
    return result();
  }
  if (s.phase === 'cancel_confirm') {
    if (i.action === 'confirm') { s.cart = []; s.draft = blankDraft(); s.queuedItems = []; s.clarification = null; s.recommendation = null; s.revision++; move('ended'); emit('session.ended', { reason: 'cancelled' }); }
    else if (i.action === 'reject' || i.action === 'back') { const pending=s.pending; move(pending.returnPhase); s.pending=pending.previousPending; }
    return result();
  }
  if (['points_wait','payment_wait'].includes(s.phase)) return result('처리 결과를 확인 중입니다. ');
  if (s.clarification) {
    if (i.action === 'confirm') {
      const candidate = s.clarification.intent; s.clarification = null;
      return applyIntent(catalog, s, candidate, {interpretationConfirmed:true});
    }
    if (['reject','back'].includes(i.action)) { s.clarification = null; return result('다시 확인하겠습니다. '); }
    if (i.action === 'answer' && !i.itemId && !i.orderItems?.length && !s.clarification.intent.orderItems?.length &&
        s.clarification.intent.itemId && optionKeys.some(key => i[key] != null)) {
      const correction = {...s.clarification.intent};
      for (const key of optionKeys) if (i[key] != null) correction[key] = i[key];
      Object.assign(i, correction, {action:'answer', needsConfirmation:true});
    }
    if (i.action === 'answer' && !i.orderItems?.length && s.clarification.intent.orderItems?.length) {
      const candidates = s.clarification.intent.orderItems;
      const matches = candidates.filter(item => item.itemId === i.itemId);
      if (matches.length !== 1) return result('어느 메뉴를 바꿀지 메뉴 이름과 변경 내용을 함께 말씀해 주세요. ');
      i.orderItems = candidates.map(item => item === matches[0] ? {...item, ...Object.fromEntries(optionKeys.filter(key => i[key] != null).map(key => [key,i[key]]))} : item);
      i.itemId = null; i.needsConfirmation = true;
    }
    if (['answer','recommend','add_more'].includes(i.action)) s.clarification = null;
    else return result('먼저 제가 이해한 내용이 맞는지 확인해 주세요. ',null,true);
  }
  if(i.action==='add_same') {
    const matches=s.cart.filter(line=>i.targetLineId ? line.lineId===i.targetLineId : i.itemId ? line.itemId===i.itemId :
      s.lastAddedLineId ? line.lineId===s.lastAddedLineId : s.cart.length===1);
    if(matches.length!==1) {
      s.spokenChoices=s.cart.map(line=>({kind:'line',id:line.lineId,name:findItem(catalog,line.itemId).name}));
      return result('',`${cartDescription(catalog,s)} 어떤 메뉴를 더 드릴지 번호나 이름으로 말씀해 주세요.`);
    }
    const source=matches[0];
    Object.assign(i,{action:'answer',itemId:source.itemId,categoryId:categoryFor(catalog,source.itemId).id,
      quantity:i.quantity ?? 1,temperature:i.temperature ?? source.temperature,size:i.size ?? source.size,
      requests:i.requests ?? [...source.requests]});
  }
  if (!interpretationConfirmed && (i.needsConfirmation || i.orderItems?.length)) {
    const description = interpretationDescription(catalog, s, i);
    if (description && ['answer','recommend','add_more'].includes(i.action)) {
      s.clarification = {description, intent:i}; return result();
    }
    if (i.needsConfirmation) return result('추정한 내용이 불확실합니다. 메뉴 이름이나 원하시는 맛을 다시 말씀해 주세요. ');
  }
  if (i.action === 'show_cart') {
    if (s.phase === 'more_order' && s.cart.length) { move('cart_review'); return result(); }
    if (['cart_review'].includes(s.phase)) return result();
    const text = `${cartDescription(catalog, s)} ${prompt(catalog, s)}`;
    s.spokenChoices = s.cart.map(l => ({kind:'line', id:l.lineId, name:findItem(catalog,l.itemId).name}));
    return result('', text);
  }
  if (i.action === 'unknown') return result('잘 이해하지 못했습니다. 다시 말씀해 주세요. ',null,true);
  if (i.action === 'recommend') {
    if (!['category','menu','more_order','cart_review'].includes(s.phase)) return result('먼저 현재 선택을 확인해 주세요. ');
    if (['more_order','cart_review'].includes(s.phase)) { s.draft = blankDraft(); move('category'); }
    const category = catalog.categories.find(c => c.id === s.categoryId);
    const all = catalog.categories.flatMap(c => c.items);
    const preference = (i.taste !== 'unspecified' ? i.taste : i.preference) || '';
    const matching = p => p.tags.some(tag => preference.includes(tag.slice(0, 2)));
    let matches = (category?.items || all).filter(matching), explanation = '';
    if (!matches.length && category) {
      matches = all.filter(matching);
      if (matches.length) explanation = `${category.name}에는 말씀하신 맛으로 등록된 메뉴가 없어 다른 종류에서 추천드리겠습니다. `;
    }
    s.recommendation = {ids:matches.map(p => p.id), offset:0, explanation, preference};
    return result();
  }
  if (i.action === 'more' && ['category','menu'].includes(s.phase)) {
    if (s.recommendation?.ids.length) {
      s.recommendation.offset = s.recommendation.offset + 3 >= s.recommendation.ids.length ? 0 : s.recommendation.offset + 3;
      return result();
    }
    s.recommendation = null;
    const length = s.phase === 'category' ? catalog.categories.length : catalog.categories.find(c => c.id === s.categoryId).items.length;
    s.offset = s.offset + 3 >= length ? 0 : s.offset + 3;
    return result();
  }
  if (i.action === 'back') {
    const previous = { category: 'service', menu: 'category', options: 'menu', add_confirm: 'options', more_order: 'category', cart_review: 'category', points: 'cart_review', edit_confirm: 'cart_review' };
    if (previous[s.phase]) { move(previous[s.phase]); s.pending = null; s.offset = 0; s.recommendation = null; }
    return result();
  }
  if (['change_cart','remove_cart'].includes(i.action)) {
    const matches = s.cart.filter(l => i.targetLineId ? l.lineId === i.targetLineId : i.itemId ? l.itemId === i.itemId : s.cart.length === 1);
    if (matches.length !== 1) {
      const description = cartDescription(catalog, s);
      s.spokenChoices = s.cart.map(l => ({ kind: 'line', id: l.lineId, name: findItem(catalog, l.itemId).name }));
      return result('', `${description} 어떤 항목을 변경할지 번호와 변경 내용을 함께 말씀해 주세요.`);
    }
    const line = matches[0];
    const candidate = { ...line };
    for (const key of optionKeys) if (i[key] != null) candidate[key] = i[key];
    validateItem(catalog, candidate);
    const returnPhase = ['options','add_confirm'].includes(s.phase) ? s.phase : s.pending?.returnPhase || 'cart_review';
    s.pending = { kind: i.action === 'remove_cart' ? 'remove' : 'update', lineId: line.lineId, candidate, returnPhase };
    move('edit_confirm'); return result();
  }
  if (s.phase === 'edit_confirm') {
    if (i.action === 'confirm') {
      const pending = s.pending;
      if (pending.kind === 'remove') s.cart = s.cart.filter(l => l.lineId !== pending.lineId);
      else s.cart = s.cart.map(l => l.lineId === pending.lineId ? pending.candidate : l);
      s.revision++; s.pending = null;
      move(['options','add_confirm'].includes(pending.returnPhase) ? pending.returnPhase : s.cart.length ? 'cart_review' : 'category');
      return result('장바구니를 변경했습니다. ');
    }
    if (i.action === 'reject') { const returnPhase=s.pending.returnPhase; s.pending = null; move(returnPhase || 'cart_review'); }
    return result();
  }
  if (i.orderType && i.orderType !== s.orderType) { s.orderType = i.orderType; s.revision++; }
  if (i.orderItems?.length) {
    requireValue(['service','category','menu','options','add_confirm','more_order','cart_review'].includes(s.phase), 'finish_selection', '현재 단계를 마치거나 추가 주문이라고 말씀해 주세요.');
    const items = i.orderItems.map(item => prepareDraft(catalog, item));
    requireValue(s.queuedItems.length + items.length <= 8, 'too_many_items', '한 번에 최대 8개 항목을 확인할 수 있습니다. 현재 메뉴부터 확인해 주세요.');
    s.queuedItems = [...items.slice(1), ...s.queuedItems];
    Object.assign(i, items[0], {categoryId:categoryFor(catalog, items[0].itemId).id, action:'answer'});
    s.draft = blankDraft();
  }
  // Selection changes invalidate any earlier confirmation. They never imply consent.
  const hasSelection = i.itemId != null || i.categoryId != null || optionKeys.some(k => i[k] != null);
  if (['more_order','cart_review','points'].includes(s.phase) && (i.itemId || i.categoryId)) {
    s.draft = blankDraft(); move('category');
  }
  if (i.action === 'add_more') {
    requireValue(!s.queuedItems.length, 'queued_items_pending', '말씀하신 메뉴의 확인이 남아 있습니다. 먼저 현재 메뉴를 확인해 주세요.');
    s.draft = blankDraft(); s.categoryId = null; s.offset = 0; s.recommendation = null; move('category');
    if (!hasSelection) return result();
  }
  if (hasSelection && ['service','category','menu','options','add_confirm'].includes(s.phase)) {
    s.recommendation = null;
    if (i.categoryId) requireValue(catalog.categories.some(c => c.id === i.categoryId), 'invalid_category', '없는 카테고리입니다.');
    if (i.itemId) {
      requireValue(findItem(catalog, i.itemId), 'invalid_item', '메뉴에 없는 상품입니다.');
      if (s.draft.itemId !== i.itemId) s.draft = { ...blankDraft(), itemId: i.itemId };
      s.categoryId = categoryFor(catalog, i.itemId).id;
    } else if (i.categoryId && i.categoryId !== s.categoryId) {
      s.categoryId = i.categoryId; s.draft = blankDraft();
      if (s.phase !== 'service') { s.offset = 0; move('menu'); }
    }
    for (const key of optionKeys) if (i[key] != null) s.draft[key] = i[key];
    if(original.phase==='options' && original.draft.temperature && original.draft.quantity!=null &&
      original.draft.requests==null && i.size!=null && i.requests==null && !i.optionInquiry) s.draft.requests=[];
    if (s.draft.itemId) {
      s.draft = prepareDraft(catalog, s.draft);
    }
    s.revision++;
  }
  if (s.phase === 'service' && s.orderType) move('category');
  if (s.phase === 'category' && s.categoryId) { s.offset = 0; move('menu'); }
  if (s.phase === 'menu' && s.draft.itemId) move('options');
  if (['options','add_confirm'].includes(s.phase) && s.draft.itemId) {
    if(i.optionInquiry) {
      s.draft.requests=null; move('options');
      return result('추가 토핑은 등록되어 있지 않습니다. ');
    }
    const complete = optionKeys.every(k => s.draft[k] != null);
    if (original.phase === 'add_confirm' && i.action === 'reject') {
      if (s.queuedItems.length) return nextItem('이 메뉴는 담지 않겠습니다. ');
      s.draft = blankDraft(); move('menu'); return result();
    }
    const completedService=original.phase==='service' && i.orderType!=null;
    if(complete && (hasSelection || completedService || interpretationConfirmed || i.action==='confirm')) return nextItem(`${addDraft()}. 장바구니에 담겼습니다. `);
    move('options');
    return result();
  }
  if (s.phase === 'more_order') {
    if (i.action === 'reject') { s.categoryId = null; s.offset = 0; move('category'); }
    else if (i.action === 'confirm' || i.action === 'checkout') {
      requireValue(s.cart.length,'empty_cart','장바구니가 비어 있습니다.');
      move('cart_review'); s.checkoutRevision=s.revision; s.points=null; move('points'); return result();
    }
    return result();
  }
  if (i.action === 'checkout' && !['cart_review','points'].includes(s.phase)) {
    requireValue(!s.queuedItems.length, 'queued_items_pending', '아직 확인하지 않은 메뉴가 있습니다. 먼저 현재 메뉴를 확인해 주세요.');
    requireValue(s.cart.length, 'empty_cart', '장바구니에 메뉴를 먼저 담아 주세요.'); move('cart_review'); return result();
  }
  if (s.phase === 'cart_review' && ['confirm','checkout'].includes(i.action) && !i.orderType) {
    requireValue(s.cart.length, 'empty_cart', '장바구니가 비어 있습니다.'); s.checkoutRevision=s.revision; s.points=null; move('points'); return result();
  }
  if (s.phase === 'points' && (i.points != null || ['confirm','reject'].includes(i.action))) {
    if (s.checkoutRevision !== s.revision) { s.points=null; move('cart_review'); return result(); }
    s.points = i.points ?? i.action === 'confirm'; s.revision++;
    s.waitingSignal = emit('points.simulation_requested', { requested: s.points, simulated: true });
    move('points_wait'); return result();
  }
  return result('',null,transitions.length===0 && s.revision===original.revision);
}

export function applySignal(catalog, original, event, status, {orderNumber} = {}) {
  const s = structuredClone(original), events = [], transitions = [];
  const move = phase => { s.phase = phase; transitions.push({ stage: stageOf(phase), phase }); };
  let prefix = '';
  if (event.type === 'staff.assistance_requested') {
    s.staffSignal = null;
    prefix = status === 'completed' ? '키오스크에 직원 도움 요청을 전달했습니다. ' : '직원 도움 요청을 전달하지 못했습니다. 다시 직원 불러주세요라고 말씀하실 수 있습니다. ';
  } else if (s.waitingSignal === event.id) {
    if (status === 'failed') {
      return { state: s, events, transitions, text: '요청을 완료하지 못했습니다. 직원의 도움이 필요하시면 말씀해 주세요.' };
    }
    s.waitingSignal = null;
    if (event.type === 'points.simulation_requested') {
      const payment = { id: randomUUID(), type: 'payment.simulation_requested',
        payload: {simulated:true, method:'card', amount:total(catalog,s.cart), orderRevision:s.revision, delayMs:PAYMENT_DELAY_MS}, status:'pending' };
      events.push(payment); s.waitingSignal=payment.id; move('payment_wait');
    }
    if (event.type === 'payment.simulation_requested') {
      requireValue(Number.isSafeInteger(orderNumber) && orderNumber > 0, 'order_number_required', '주문번호를 발급하지 못했습니다.');
      s.orderNumber=orderNumber;
      move('complete'); events.push({ id: randomUUID(), type: 'session.ended', payload: { reason: 'completed', orderNumber }, status: 'notification' });
    }
  }
  return { state: s, events, transitions, text: `${prefix}${prompt(catalog, s)}` };
}
