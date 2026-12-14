import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { findingsFor, scanWorkspace, scanIndex, scanHistory, printFindings } from '../scripts/secret-guard.js';
import { redact, safeError } from '../server/redaction.js';
import { readConfig } from '../server/config.js';
import { speechEnvironment } from '../server/local-speech.js';

const project=fileURLToPath(new URL('../',import.meta.url));
const fakeKey=['sk','proj','a'.repeat(48)].join('-');
const claudeKey=['sk','ant','api03','b'.repeat(48)].join('-');
function command(root,args){return spawnSync('git',['-C',root,...args],{encoding:'utf8'});}
function temporary(t){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'ai-clerk-secret-test-'));
  t.after(()=>{
    const resolved=fs.realpathSync(root),base=fs.realpathSync(os.tmpdir());
    if(!resolved.startsWith(base+path.sep) || !path.basename(resolved).startsWith('ai-clerk-secret-test-')) throw new Error('Unsafe cleanup target');
    fs.rmSync(resolved,{recursive:true,force:true});
  });
  assert.equal(command(root,['init','-q']).status,0);
  return root;
}
test('working tree excludes the local env but flags a copied key without displaying it',t=>{
  const root=temporary(t);
  fs.writeFileSync(path.join(root,'.env'),'OPENAI_API_KEY='+fakeKey);
  fs.writeFileSync(path.join(root,'example.js'),'const copied='+JSON.stringify(fakeKey));
  const found=scanWorkspace(root);assert.equal(found.length,1);assert.equal(found[0].path,'example.js');
  const messages=[];printFindings(found,line=>messages.push(line));
  assert.ok(!messages.join('\n').includes(fakeKey));
});

test('downloaded runtimes are excluded locally but force-staged contents are still checked',t=>{
  const root=temporary(t);
  fs.mkdirSync(path.join(root,'.runtimes'));
  const name='.runtimes/fixture.txt';
  fs.writeFileSync(path.join(root,name),fakeKey);
  assert.deepEqual(scanWorkspace(root),[]);
  assert.equal(command(root,['add','-f',name]).status,0);
  assert.equal(scanIndex(root)[0].rule,'openai-api-key');
});
test('staged content is checked even when the working copy was cleaned',t=>{
  const root=temporary(t),file=path.join(root,'example.js');
  fs.writeFileSync(file,fakeKey);assert.equal(command(root,['add','example.js']).status,0);
  fs.writeFileSync(file,'clean');
  assert.equal(scanWorkspace(root).length,0);assert.equal(scanIndex(root)[0].rule,'openai-api-key');
});
test('gitignore hides env variants and force-added env files are blocked',t=>{
  const root=temporary(t);
  fs.copyFileSync(path.join(project,'.gitignore'),path.join(root,'.gitignore'));
  fs.writeFileSync(path.join(root,'.env'),fakeKey);
  fs.writeFileSync(path.join(root,'.env.backup'),'anything');
  fs.writeFileSync(path.join(root,'.env.example'),'OPENAI_API_KEY=\n');
  assert.equal(command(root,['check-ignore','-q','.env']).status,0);
  assert.equal(command(root,['check-ignore','-q','.env.backup']).status,0);
  assert.equal(command(root,['check-ignore','-q','.env.example']).status,1);
  assert.equal(command(root,['add','-f','.env']).status,0);
  assert.equal(scanIndex(root)[0].rule,'local-secret-file');
});
test('actual pre-commit hook rejects a staged synthetic key',t=>{
  const root=temporary(t);
  fs.mkdirSync(path.join(root,'scripts'));fs.mkdirSync(path.join(root,'.githooks'));
  for(const name of ['secret-guard.js','check-secrets.js']) fs.copyFileSync(path.join(project,'scripts',name),path.join(root,'scripts',name));
  fs.copyFileSync(path.join(project,'.githooks','pre-commit'),path.join(root,'.githooks','pre-commit'));
  fs.chmodSync(path.join(root,'.githooks','pre-commit'),0o755);
  fs.writeFileSync(path.join(root,'package.json'),'{"type":"module"}');
  fs.writeFileSync(path.join(root,'example.js'),fakeKey);
  assert.equal(command(root,['add','example.js']).status,0);
  const result=command(root,['-c','core.hooksPath=.githooks','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-m','must be blocked']);
  assert.notEqual(result.status,0);assert.match(result.stdout+result.stderr,/BLOCKED/);
  assert.ok(!(result.stdout+result.stderr).includes(fakeKey));
});
test('history scan finds keys removed by a later commit',t=>{
  const root=temporary(t),file=path.join(root,'example.js');
  const commit=()=>command(root,['-c','core.hooksPath=.unused','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','fixture']);
  fs.writeFileSync(file,fakeKey);assert.equal(command(root,['add','example.js']).status,0);assert.equal(commit().status,0);
  fs.writeFileSync(file,'clean');assert.equal(command(root,['add','example.js']).status,0);assert.equal(commit().status,0);
  assert.equal(scanIndex(root).length,0);assert.ok(scanHistory(root).some(f=>f.rule==='openai-api-key'));
});

test('nested module installs working hooks and scans only its own index and history',t=>{
  const root=temporary(t),module=path.join(root,'test_samples','AI-Clerk');
  fs.mkdirSync(path.join(module,'scripts'),{recursive:true});
  fs.mkdirSync(path.join(module,'.githooks'));
  for(const name of ['secret-guard.js','check-secrets.js','install-hooks.js']) fs.copyFileSync(path.join(project,'scripts',name),path.join(module,'scripts',name));
  for(const name of ['pre-commit','pre-push']) fs.copyFileSync(path.join(project,'.githooks',name),path.join(module,'.githooks',name));
  fs.writeFileSync(path.join(module,'package.json'),'{"type":"module"}');
  fs.writeFileSync(path.join(root,'unrelated.txt'),fakeKey);
  assert.equal(command(root,['add','--','unrelated.txt']).status,0);
  const commit=['-c','user.name=Fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','fixture'];
  assert.equal(command(root,['-c','core.hooksPath=.unused',...commit]).status,0);
  assert.deepEqual(scanHistory(module),[]);
  const installed=spawnSync(process.execPath,[path.join(module,'scripts','install-hooks.js')],{cwd:module,encoding:'utf8'});
  assert.equal(installed.status,0,installed.stderr);
  assert.equal(command(root,['config','--get','core.hooksPath']).stdout.trim(),'test_samples/AI-Clerk/.githooks');
  const stagedPath='test_samples/AI-Clerk/example.js';
  fs.writeFileSync(path.join(module,'example.js'),claudeKey);
  assert.equal(command(root,['add','--',stagedPath]).status,0);
  assert.equal(scanIndex(module)[0].rule,'anthropic-api-key');
  const blocked=command(root,commit);
  assert.notEqual(blocked.status,0);assert.match(blocked.stdout+blocked.stderr,/BLOCKED/);
  assert.ok(!(blocked.stdout+blocked.stderr).includes(claudeKey));
  assert.equal(command(root,['-c','core.hooksPath=.unused',...commit]).status,0);
  fs.writeFileSync(path.join(module,'example.js'),'clean');
  assert.equal(command(root,['add','--',stagedPath]).status,0);
  assert.equal(command(root,commit).status,0);
  assert.deepEqual(scanIndex(module),[]);
  assert.ok(scanHistory(module).some(f=>f.rule==='anthropic-api-key'));
});
test('example key must be empty and UTF-16 encoded keys are detected',()=>{
  assert.equal(findingsFor('.env.example','OPENAI_API_KEY=\n').length,0);
  assert.equal(findingsFor('.env.example','OPENAI_API_KEY=nonempty')[0].rule,'example-key-must-be-empty');
  assert.ok(findingsFor('notes.txt',Buffer.from(fakeKey,'utf16le')).length);
  assert.equal(findingsFor('.env.example','ANTHROPIC_API_KEY=nonempty')[0].rule,'example-key-must-be-empty');
  assert.equal(findingsFor('notes.txt',Buffer.from(claudeKey,'utf16le'))[0].rule,'anthropic-api-key');
});
test('redaction and provider errors omit full keys, partial keys and bearer values',()=>{
  const result=redact({apiKey:fakeKey,nested:[`value ${fakeKey}`,'Bearer temporary-token', 'sk-'+'proj-abcd****wxyz']});
  assert.ok(!JSON.stringify(result).includes(fakeKey));assert.ok(!JSON.stringify(result).includes('abcd'));
  assert.equal(result.apiKey,'[REDACTED]');
  assert.ok(!safeError({status:401,message:fakeKey}).includes(fakeKey));
  assert.equal(redact({anthropicApiKey:claudeKey}).anthropicApiKey,'[REDACTED]');
  assert.ok(!redact('value '+claudeKey).includes(claudeKey));
});
test('malformed kiosk token settings are not echoed in errors',()=>{
  try {readConfig({KIOSK_TOKENS_JSON:fakeKey});assert.fail('must throw');}
  catch(error){assert.ok(!error.message.includes(fakeKey));assert.match(error.message,/valid JSON/);}
});
test('local speech subprocess never inherits AI keys or kiosk tokens',()=>{
  const env=speechEnvironment({sttModelPath:'local-stt',ttsModelPath:'local-tts',speechThreads:4},
    {PATH:'system-path',SystemRoot:'windows',OPENAI_API_KEY:fakeKey,ANTHROPIC_API_KEY:claudeKey,KIOSK_TOKENS_JSON:'private',HF_TOKEN:'private'});
  assert.equal(env.PATH,'system-path');assert.equal(env.HF_HUB_OFFLINE,'1');
  assert.ok(!JSON.stringify(env).includes(fakeKey));assert.ok(!JSON.stringify(env).includes(claudeKey));
  assert.ok(!JSON.stringify(env).includes('private'));
});
test('serializing configuration excludes both provider and kiosk credentials',()=>{
  const config=readConfig({ANTHROPIC_API_KEY:claudeKey,KIOSK_TOKENS_JSON:JSON.stringify({demo:'fixture-kiosk-token'})});
  assert.equal(config.anthropicApiKey,claudeKey);assert.equal(config.tokens.demo,'fixture-kiosk-token');
  assert.ok(!JSON.stringify(config).includes(claudeKey));assert.ok(!JSON.stringify(config).includes('fixture-kiosk-token'));
});

test('Claude keys are blocked in staged contents and Git history without printing values',t=>{
  const root=temporary(t),file=path.join(root,'example.js');
  fs.writeFileSync(file,claudeKey);assert.equal(command(root,['add','example.js']).status,0);
  assert.equal(scanIndex(root)[0].rule,'anthropic-api-key');
  assert.equal(command(root,['-c','core.hooksPath=.unused','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','fixture']).status,0);
  const found=scanHistory(root);assert.ok(found.some(f=>f.rule==='anthropic-api-key'));
  const messages=[];printFindings(found,line=>messages.push(line));assert.ok(!messages.join('').includes(claudeKey));
});
