const get = id => document.getElementById(id);
const token = document.querySelector('meta[name="test-token"]').content;
const mock = document.querySelector('meta[name="test-mode"]').content === 'mock';
get('mode').textContent = mock ? '모의 모드 · API 비용 없음 · 정해진 표현으로 흐름을 확인합니다' : 'Claude 연결 모드 · AI 문장 해석 시 API 사용료가 발생합니다';
let reply, busy = false, generation = 0, activeRequest;
let retry = null, waitTimer;
const rendered = new Set();
const money = value => value.toLocaleString('ko-KR') + '원';

function bubble(id, kind, text) {
  if (rendered.has(id)) return;
  rendered.add(id);
  const element = document.createElement('div');
  element.className = kind === 'signal' ? 'signal' : 'bubble ' + kind;
  if (kind !== 'signal') {
    const label = document.createElement('span'); label.className = 'speaker';
    label.textContent = kind === 'user' ? '나' : '주문 비서'; element.append(label);
  }
  element.append(document.createTextNode(text)); get('messages').append(element);
  get('messages').scrollTop = get('messages').scrollHeight;
}
function controls() {
  get('message').disabled = busy || !reply || reply.ended || reply.waiting;
  get('send').disabled = busy || !reply || reply.ended || reply.waiting;
  get('restart-complete').hidden = !reply?.ended;
  get('status').textContent = reply?.waiting ? `카드 결제 처리 중 · 약 ${Math.ceil(reply.remainingMs/1000)}초` : busy ? '주문 내용을 확인하고 있어요…' : reply?.ended ? '주문 종료 · 새 주문으로 다시 시작하세요' : '메시지를 입력해 주세요';
}
function render(result) {
  reply = result;
  for (const entry of result.messages) bubble(entry.id, entry.kind, entry.text);
  get('stage').textContent = result.stage ? `${result.stage}단계 · ${result.stageName}` : '주문 종료';
  get('phase').textContent = result.ended ? (result.orderNumber ? `주문 완료 · 주문번호 ${result.orderNumber}` : '주문 종료') : result.waiting ? '카드를 넣고 기다려 주세요.' : '현재 질문에 답해 주세요.';
  get('cart').replaceChildren();
  for (const line of result.cart) {
    const item = document.createElement('li');
    item.append(document.createTextNode(`${line.name} × ${line.quantity} · ${money(line.amount)}`));
    const details = document.createElement('small');
    const options = [line.temperature === '없음' ? '' : line.temperature === 'ICE' ? '아이스' : '따뜻하게', line.size === 'large' ? '큰 사이즈' : '기본', ...line.requests];
    details.textContent = options.filter(Boolean).join(' · '); item.append(details); get('cart').append(item);
  }
  if (!result.cart.length) {const item = document.createElement('li');item.className = 'empty';item.textContent = '담긴 메뉴가 없습니다.';get('cart').append(item);}
  get('total').textContent = money(result.total);
  clearTimeout(waitTimer);
  if(result.waiting) waitTimer=setTimeout(pollPayment, Math.min(500,Math.max(20,result.remainingMs)));
  controls();
}
async function post(path, body, signal) {
  const response = await fetch(path, {method: 'POST', signal, headers: {'Content-Type': 'application/json', 'X-Test-Token': token}, body: JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || '요청을 처리하지 못했습니다.');
  return data;
}
function showError(error) {
  get('error').textContent = error instanceof TypeError ? '테스트 서버에 연결할 수 없습니다. 터미널에서 서버가 실행 중인지 확인해 주세요.' : error.message;
  get('error').hidden = false;
}
async function pollPayment() {
  const own=generation;
  activeRequest=new AbortController();
  try {const result=await post('/api/state',{},activeRequest.signal);if(own===generation) render(result);}
  catch(error) {
    if(own===generation && error.name!=='AbortError') {showError(error);waitTimer=setTimeout(pollPayment,1000);}
  }
}
async function restart() {
  clearTimeout(waitTimer);
  const own = ++generation;
  activeRequest?.abort(); activeRequest = new AbortController();
  busy = true; reply = null; retry = null; rendered.clear();
  get('messages').replaceChildren();get('message').value = '';get('error').hidden = true;
  get('stage').textContent = '주문 준비';get('cart').replaceChildren();get('total').textContent = '0원';controls();
  try {const data = await post('/api/start', {}, activeRequest.signal); if (own === generation) render(data);}
  catch (error) {if (own === generation && error.name !== 'AbortError') showError(error);}
  finally {if (own === generation) {busy = false;controls();get('message').focus();}}
}
get('form').addEventListener('submit', async event => {
  event.preventDefault();
  const text = get('message').value.trim();
  if (!text || busy || !reply || reply.ended || reply.waiting) return;
  const own = generation;
  const request = retry?.text === text ? retry : {requestId: crypto.randomUUID(), questionId: reply.questionId, text};
  retry = request; activeRequest = new AbortController(); busy = true; controls();
  bubble(request.requestId, 'user', text);get('message').value = '';get('error').hidden = true;
  try {const data = await post('/api/message', request, activeRequest.signal);if (own === generation) {render(data);retry = null;}}
  catch (error) {if (own === generation && error.name !== 'AbortError') {showError(error);get('message').value = text;}}
  finally {if (own === generation) {busy = false;controls();get('message').focus();}}
});
get('message').addEventListener('keydown', event => {if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {event.preventDefault();get('form').requestSubmit();}});
get('restart').addEventListener('click', restart);
get('restart-complete').addEventListener('click', restart);
restart();
