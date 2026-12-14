import { prompt, cartDescription } from './order.js';

// These are spoken-text boundaries, never character-count duration estimates.
// The speech worker supplies the corresponding PCM frame after synthesis.
export function inputPrefix(catalog, result) {
  const s = result.state;
  // A failed understanding keeps the same question. Let the user answer while
  // "다시 말씀해 주세요" and the repeated choices are still being spoken.
  const retryCue = '잘 이해하지 못했습니다.';
  if (result.retry && result.text.startsWith(retryCue + ' 다시 말씀해 주세요.') &&
      !['points_wait','payment_wait','complete','ended'].includes(s.phase)) return retryCue;
  if (result.retry || s.clarification || s.recommendation ||
      result.events.some(e => e.type === 'staff.assistance_requested')) return null;
  if (!['service','category','menu','options','more_order','cart_review','points'].includes(s.phase)) return null;
  const standard = prompt(catalog, structuredClone(s));
  if (!result.text.endsWith(standard)) return null;
  let marker;
  switch (s.phase) {
    case 'service': marker = '포장하시겠어요, 매장에서'; break;
    case 'category': marker = '어떤 종류를 원하시나요?'; break;
    case 'menu': {
      const category = catalog.categories.find(c => c.id === s.categoryId);
      const choices = category.items.slice(s.offset, s.offset + 3);
      // The last page can have only one choice: read that choice's price first.
      marker = `${category.name}는 ${choices.slice(0, 2).map(i => `${i.name} ${i.price.toLocaleString('ko-KR')}원`).join(', ')}`;
      break;
    }
    case 'options': {
      const end = !s.draft.temperature ? standard.indexOf(' 중 어느 것으로') : standard.indexOf('도 가능합니다.');
      if (end < 0) return null;
      marker = standard.slice(0, end + (s.draft.temperature ? 1 : 0));
      break;
    }
    case 'more_order': marker = '카드로 결제할까요?'; break;
    case 'cart_review': marker = cartDescription(catalog, s); break;
    case 'points': marker = '포인트 적립을 선택하시겠어요?'; break;
  }
  const index = standard.indexOf(marker);
  const prefix = index < 0 ? null : result.text.slice(0, result.text.length - standard.length + index + marker.length);
  // A short question can end at this boundary. Preserve its 300 ms pre-roll
  // without asking the TTS engine to synthesize punctuation on its own.
  return prefix && /[\p{L}\p{N}]/u.test(result.text.slice(prefix.length)) ? prefix : prefix ? result.text : null;
}
