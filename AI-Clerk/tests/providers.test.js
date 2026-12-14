import test from 'node:test';
import assert from 'node:assert/strict';
import { createProvider, MockProvider } from '../server/providers.js';
import { readConfig } from '../server/config.js';
import { OrderService } from '../server/service.js';
import { emptyIntent } from '../server/intent.js';
import { loadCatalog } from '../server/catalog.js';

const catalog=await loadCatalog(new URL('../docs/menu-data.js',import.meta.url));
const fakeKey = ['sk','ant','api03','a'.repeat(48)].join('-');
const env = {ANTHROPIC_API_KEY: fakeKey, KIOSK_TOKENS_JSON: '{"demo":"fixture-kiosk-token"}'};
test('Claude voice ordering starts without an OpenAI key and keeps the handset contract',async()=>{
  const calls=[];
  const provider=createProvider(readConfig(env),{
    localSpeech:{
      speak:async()=>{calls.push('tts');return {mimeType:'audio/wav',base64:'UklGRg=='};},
      transcribe:async()=>{calls.push('stt');return '가져갈게요';}, close:()=>calls.push('close'),
    },
    anthropicFetch:async(url,{body})=>{
      calls.push('claude');assert.equal(url,'https://api.anthropic.com/v1/messages');
      assert.equal(JSON.parse(JSON.parse(body).messages[0].content).utterance,'가져갈게요');
      return Response.json({stop_reason:'tool_use',content:[{type:'tool_use',name:'interpret_order',input:emptyIntent({action:'answer',orderType:'takeout'})}]});
    },
  });
  const service=new OrderService(catalog,provider);
  const start=await service.start('demo','start');assert.equal(start.provider,'anthropic');
  service.playback('demo',start.sessionId,{questionId:start.question.id,status:'played'});
  const reply=await service.turn('demo',start.sessionId,{requestId:'audio',questionId:start.question.id,audio:{mimeType:'audio/wav',base64:'UklGRg=='}});
  assert.equal(reply.state.phase,'category');assert.equal(reply.provider,'anthropic');
  provider.close();assert.deepEqual(calls,['tts','stt','claude','tts','close']);
});
test('no legacy key or provider can silently select OpenAI',()=>{
  assert.equal(readConfig({...env,OPENAI_API_KEY:'obsolete'}).provider,'anthropic');
  assert.equal(readConfig({...env,AI_PROVIDER:'claude'}).provider,'anthropic');
  assert.throws(()=>readConfig({...env,AI_PROVIDER:'openai'}),/no longer used/);
  assert.throws(()=>readConfig({...env,ANTHROPIC_API_KEY:''}),/ANTHROPIC_API_KEY/);
  assert.throws(()=>readConfig({...env,ANTHROPIC_API_KEY:'wrong-provider'}),/Claude Console/);
  assert.ok(createProvider(readConfig({AI_PROVIDER:'mock'})) instanceof MockProvider);
});
