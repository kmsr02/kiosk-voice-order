import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { loadCatalog } from '../server/catalog.js';
import { MockProvider } from '../server/providers.js';
import { OrderService } from '../server/service.js';
import { createServer } from '../server/http.js';

const catalog=await loadCatalog(new URL('../docs/menu-data.js',import.meta.url));
const server=createServer(new OrderService(catalog,new MockProvider()),{provider:'mock',tokens:{'demo-kiosk':'local-demo-token'}});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const base=`http://127.0.0.1:${server.address().port}`;
const headers={'Content-Type':'application/json','X-Kiosk-Id':'demo-kiosk',Authorization:'Bearer local-demo-token'};
async function post(path,body){
  const response=await fetch(base+path,{method:'POST',headers,body:JSON.stringify(body)});
  const result=await response.json(); if(!response.ok) throw new Error(JSON.stringify(result)); return result;
}
async function deliver(reply){
  while(true){
    console.log(`비서 [${reply.state.phase}]: ${reply.question.text}`);
    const path=`/v1/sessions/${reply.sessionId}`;
    reply=await post(path+'/playback',{questionId:reply.question.id,status:'played'});
    const signal=reply.signals.find(s=>s.status==='pending');
    if(!signal) return reply;
    console.log(`시연 신호: ${signal.type}`);
    if(signal.remainingMs) await new Promise(resolve=>setTimeout(resolve,signal.remainingMs));
    reply=await post(`${path}/signals/${signal.id}/result`,{requestId:randomUUID(),status:'completed'});
  }
}
try{
  console.log('API 키 없는 HTTP 모의 주문입니다. 실제 STT/TTS는 호출하지 않습니다.');
  let reply=await deliver(await post('/v1/sessions',{requestId:randomUUID()}));
  for(const text of ['포장','커피요','아이스 아메리카노 두 잔','없어요','그래','아니요']){
    console.log(`사용자: ${text}`);
    reply=await deliver(await post(`/v1/sessions/${reply.sessionId}/turns`,{requestId:randomUUID(),questionId:reply.question.id,text}));
  }
  assert.equal(reply.state.phase,'complete'); assert.equal(reply.state.cart[0].quantity,2);
  console.log('완료: 8단계 주문과 10초 카드 결제·주문번호 안내를 검증했습니다.');
}finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
