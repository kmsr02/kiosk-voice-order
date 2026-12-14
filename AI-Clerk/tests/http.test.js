import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { loadCatalog } from '../server/catalog.js';
import { MockProvider } from '../server/providers.js';
import { OrderService } from '../server/service.js';
import { createServer } from '../server/http.js';

const catalog=await loadCatalog(new URL('../docs/menu-data.js',import.meta.url));
async function setup(t,provider=new MockProvider()){
  const service=new OrderService(catalog,provider);
  const server=createServer(service,{provider:'mock',tokens:{one:'first-kiosk-token',two:'second-kiosk-token'}});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(()=>new Promise(resolve=>{server.closeAllConnections();server.close(resolve);}));
  const base=`http://127.0.0.1:${server.address().port}`;
  const headers={'Content-Type':'application/json','X-Kiosk-Id':'one',Authorization:'Bearer first-kiosk-token'};
  const call=async(path,body,override={})=>{
    const response=await fetch(base+path,{method:body===undefined?'GET':'POST',headers:{...headers,...override},body:body===undefined?undefined:JSON.stringify(body)});
    return {status:response.status,body:await response.json()};
  };
  return {service,call};
}
test('HTTP authenticates devices, rejects browser calls and malformed bodies',async t=>{
  const {call}=await setup(t);
  assert.equal((await call('/health')).status,200);
  assert.equal((await call('/v1/sessions',{requestId:'test'},{Authorization:'wrong'})).status,401);
  assert.equal((await call('/v1/sessions',{requestId:'test'},{Origin:'https://example.org'})).status,403);
  assert.equal((await call('/v1/sessions',{other:'bad'})).status,400);
  const start=await call('/v1/sessions',{requestId:'start'});
  assert.equal(start.status,200);
  assert.equal((await call(`/v1/sessions/${start.body.sessionId}`,undefined,{'X-Kiosk-Id':'two',Authorization:'Bearer second-kiosk-token'})).status,404);
});
test('HTTP audio flows through STT, intent and TTS with no local model',async t=>{
  const provider=new MockProvider(), calls=[];
  provider.transcribe=async audio=>{calls.push(['stt',audio.mimeType]);return '포장';};
  provider.speak=async text=>{calls.push(['tts',text]);return {mimeType:'audio/wav',base64:'UklGRg=='};};
  const {call}=await setup(t,provider);
  let reply=(await call('/v1/sessions',{requestId:'start'})).body;
  const path=`/v1/sessions/${reply.sessionId}`;
  assert.equal(reply.question.audio.mimeType,'audio/wav');
  await call(path+'/playback',{questionId:reply.question.id,status:'played'});
  const turn=await call(path+'/turns',{requestId:'audio-1',questionId:reply.question.id,audio:{mimeType:'audio/wav',base64:'UklGRg=='}});
  assert.equal(turn.status,200); assert.equal(turn.body.state.phase,'category');
  assert.ok(calls.some(c=>c[0]==='stt')); assert.equal(calls.filter(c=>c[0]==='tts').length,2);
  assert.equal((await call(path+'/turns',{requestId:'bad',questionId:turn.body.question.id,audio:{mimeType:'audio/wav',base64:'not-base64'}})).status,400);
  const reset=await call(path+'/reset',{});assert.equal(reset.body.stage,0);
});
test('concurrent duplicate request waits for one interpretation and mutation',async t=>{
  const provider=new MockProvider();const baseInterpret=provider.interpret.bind(provider);
  let count=0;provider.interpret=async(...args)=>{count++;await new Promise(resolve=>setTimeout(resolve,30));return baseInterpret(...args);};
  const {call}=await setup(t,provider);const start=(await call('/v1/sessions',{requestId:'start'})).body;
  const path=`/v1/sessions/${start.sessionId}`;
  await call(path+'/playback',{questionId:start.question.id,status:'played'});
  const body={requestId:randomUUID(),questionId:start.question.id,text:'포장 주문 부탁해요'};
  const results=await Promise.all([call(path+'/turns',body),call(path+'/turns',body)]);
  assert.ok(results.every(r=>r.status===200));assert.equal(count,1);assert.equal(results[0].body.state.revision,1);
});

test('HTTP requires a valid reached boundary for interrupted playback',async t=>{
  const provider=new MockProvider();
  provider.speak=async()=>({mimeType:'audio/wav',base64:'UklGRg==',durationMs:3000,
    inputWindow:{frame:16000,sampleRate:16000,afterMs:1000}});
  const {call}=await setup(t,provider);
  const r=(await call('/v1/sessions',{requestId:'start'})).body;
  const path=`/v1/sessions/${r.sessionId}`;
  const ack={questionId:r.question.id,status:'interrupted'};
  assert.equal((await call(path+'/playback',ack)).status,400);
  assert.equal((await call(path+'/playback',{...ack,playedMs:'1000'})).status,400);
  assert.equal((await call(path+'/playback',{...ack,playedMs:999})).status,409);
  const ready=await call(path+'/playback',{...ack,playedMs:1000});
  assert.equal(ready.status,200);
  assert.equal(ready.body.question.delivered,false);
  assert.equal(ready.body.question.interrupted,true);
  assert.equal((await call(path+'/turns',{requestId:'answer',questionId:r.question.id,text:'포장'})).body.state.phase,'category');
});
