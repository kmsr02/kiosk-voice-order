import { emptyIntent } from './intent.js';
import { AppError } from './errors.js';
import { AnthropicIntentProvider } from './anthropic.js';
import { LocalSpeechProvider } from './local-speech.js';

export function explicitConsent(text) {
  const compact = text.replace(/[\s.,!?。~]/g, '');
  const affirmative = '(?:네|넵|예|응|어|그래|그래요|그럼요|맞아|맞아요|맞습니다|좋아|좋아요|좋습니다|오케이|알겠어|알겠어요)';
  const proceed = '(?:(?:진행|계속|결제)(?:해|해줘|해요|해주세요|해주십시오|하자|하죠|할게요)?|다음(?:으로)?|(?:다음단계로)?넘어가(?:자|줘|요)?|(?:다음단계로)?넘어가주세요|담아(?:줘|주세요)|확인(?:했어요)?|그렇게해(?:줘|주세요))';
  return new RegExp(`^(?:${affirmative}|${proceed}|${affirmative}${proceed}|${affirmative}${affirmative})$`).test(compact);
}
// The kiosk protocol stays the same; only the server's intent interpreter changes.
class ClaudeVoiceProvider {
  name = 'anthropic';
  #intent;
  #audio;
  constructor(intent, audio) { this.#intent = intent; this.#audio = audio; }
  interpret(...args) { return this.#intent.interpret(...args); }
  transcribe(...args) { return this.#audio.transcribe(...args); }
  speak(...args) { return this.#audio.speak(...args); }
  close() { this.#audio.close?.(); }
}

export function createProvider(config, {localSpeech, anthropicFetch} = {}) {
  if (config.provider === 'mock') return new MockProvider();
  if (config.provider === 'anthropic') return new ClaudeVoiceProvider(
    new AnthropicIntentProvider(config, anthropicFetch), localSpeech || new LocalSpeechProvider(config));
  throw new Error('Unsupported AI provider');
}

// Offline integration aid, not an alternative production language model.
export class MockProvider {
  name = 'mock';
  async transcribe() { throw new AppError(503, 'mock_audio_unavailable', '모의 모드는 텍스트 검증 전용입니다. 실제 음성은 anthropic 모드를 사용해 주세요.'); }
  async speak() { return null; }
  async interpret(text, context, catalog) {
    const compact = text.replace(/\s/g, '');
    const data = { action: 'answer' };
    if (/직원|사람불러/.test(compact)) return emptyIntent({ action: 'staff' });
    if (/다시말|다시들|반복/.test(compact)) return emptyIntent({ action: 'repeat' });
    if (/어디까지|현재단계/.test(compact)) return emptyIntent({ action: 'status' });
    if (/주문.*취소|전부취소/.test(compact)) return emptyIntent({ action: 'cancel' });
    if (/뒤로/.test(compact)) return emptyIntent({ action: 'back' });
    if (/장바구니.*(읽|알려|보여)/.test(compact)) return emptyIntent({ action: 'show_cart' });
    if (/더알려|더들/.test(compact)) return emptyIntent({ action: 'more' });
    if (/추천|상큼|고소|달콤/.test(compact)) return emptyIntent({ action: 'recommend', preference: text });
    if (/포장/.test(compact)) data.orderType = 'takeout';
    if (/매장|먹고/.test(compact)) data.orderType = 'dinein';
    const items = catalog.categories.flatMap(c => c.items).filter(p => compact.includes(p.name.replace(/\s/g, ''))).sort((a,b) => b.name.length - a.name.length);
    if (/아아|뜨아/.test(compact)) data.itemId = 'americano';
    else if (items.length) data.itemId = items[0].id;
    if (data.itemId) data.categoryId = catalog.categories.find(c => c.items.some(p => p.id === data.itemId)).id;
    else data.categoryId = catalog.categories.find(c => compact === c.name || compact === c.name + '요')?.id;
    const namedCategory = catalog.categories.find(c => compact === c.name || compact === c.name + '요');
    if (context.phase === 'category' && namedCategory) { data.categoryId = namedCategory.id; delete data.itemId; }
    if (/아이스|차갑|아아/.test(compact)) data.temperature = 'ICE';
    if (/따뜻|뜨겁|뜨아|핫/.test(compact)) data.temperature = 'HOT';
    if (/기본|레귤러/.test(compact)) data.size = 'regular';
    if (/큰|라지/.test(compact)) data.size = 'large';
    if (/토핑.*(없|있|뭐|무엇)|추가.*(뭐|무엇)/.test(compact)) data.optionInquiry = true;
    const count = compact.match(/(\d+)\s*(잔|개)/);
    if (count) data.quantity = Number(count[1]);
    else if (/한잔|한개|하나/.test(compact)) data.quantity = 1;
    else if (/두잔|두개|둘/.test(compact)) data.quantity = 2;
    else if (/세잔|세개|셋/.test(compact)) data.quantity = 3;
    const requests = ['덜 달게','얼음 적게','무지방 우유','빨대 제외','따로 포장','일회용품 제외'].filter(r => compact.includes(r.replace(/\s/g,'')));
    if(/빨대(?:없이|없음|빼|제거)/.test(compact)) requests.push('빨대 제외');
    if (requests.length) data.requests = requests;
    if (/없어|없습|추가요청없/.test(compact) && context.phase === 'options') data.requests = [];
    if (/카드/.test(compact)) data.paymentMethod = 'card';
    const ordinal = compact.match(/([1-9])번/);
    if (ordinal) data.ordinal = Number(ordinal[1]);
    if (/빼|삭제/.test(compact) && !/빨대/.test(compact)) data.action = 'remove_cart';
    else if (/바꿔|변경|수정/.test(compact) && !['service','category','menu','options','add_confirm'].includes(context.phase)) data.action = 'change_cart';
    else if ((/더/.test(compact) && (data.quantity || data.itemId || /같은|그거|방금/.test(compact))) || /같은.*추가/.test(compact)) data.action = 'add_same';
    else if (/더주문|추가주문/.test(compact) || /^(다른메뉴|메뉴)$/.test(compact)) data.action = 'add_more';
    else if (/장바구니확인|결제로/.test(compact)) data.action = 'checkout';
    else if (explicitConsent(text)) data.action = 'confirm';
    else if (/^(아니|아니요|아니오|없어요|없습니다|안할게요)[.!?]*$/.test(compact)) data.action = 'reject';
    if(context.phase==='more_order' && /^(없어요|없습니다|추가(?:주문)?없어요)$/.test(compact)) data.action='checkout';
    if (context.phase === 'points') {
      if (data.action === 'confirm' || /적립할/.test(compact)) data.points = true;
      if (data.action === 'reject' || /안할|안해/.test(compact)) data.points = false;
    }
    if (Object.values(data).filter(v => v != null).length === 1 && data.action === 'answer') data.action = 'unknown';
    return emptyIntent(data);
  }
}
