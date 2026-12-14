import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

export const privatePath = name => name.split(/[\\/]/).some(part =>
  (/^\.env/i.test(part) && part !== '.env.example') || part.toLowerCase() === 'secrets');
const excludedDirectories = new Set(['.git','node_modules','.venv','.venv-speech','.models','.runtimes','__pycache__','coverage']);

export function findingsFor(name, data, { allowLocalEnv = false } = {}) {
  if (privatePath(name)) return allowLocalEnv ? [] : [{ path:name, rule:'local-secret-file' }];
  const bytes = Buffer.isBuffer(data) ? data : Buffer.from(data);
  const texts = [bytes.toString('utf8'), bytes.toString('utf16le')];
  const rules = [
    ['openai-api-key', /\bsk-(?!ant-)(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}/],
    ['anthropic-api-key', /\bsk-ant-[A-Za-z0-9_-]{20,}/],
    ['private-key', /-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----/],
  ];
  const findings = rules.filter(([, pattern]) => texts.some(text => pattern.test(text))).map(([rule]) => ({ path:name,rule }));
  if (path.basename(name) === '.env.example' && texts[0].split(/\r?\n/).some(line => /^\s*(?:OPENAI|ANTHROPIC)_API_KEY\s*=\s*[^\s#]/.test(line))) {
    findings.push({ path:name,rule:'example-key-must-be-empty' });
  }
  return findings;
}

export function git(root, args) {
  try { return execFileSync('git', ['-C', root, ...args], {encoding:'utf8',stdio:['ignore','pipe','pipe'],maxBuffer:32*1024*1024}); }
  catch { throw new Error('Git inspection failed; no file contents or credentials were printed.'); }
}

export function scanWorkspace(root) {
  const findings=[];
  function walk(directory) {
    for(const entry of fs.readdirSync(directory,{withFileTypes:true})) {
      const absolute=path.join(directory,entry.name), relative=path.relative(root,absolute).replaceAll('\\','/');
      if(privatePath(relative)) continue; // Local configuration belongs here, never in the index or package.
      if(entry.isSymbolicLink()) {findings.push({path:relative,rule:'uninspected-symlink'});continue;}
      if(entry.isDirectory()) {if(!excludedDirectories.has(entry.name)) walk(absolute);continue;}
      if(!entry.isFile() || /\.tgz$/i.test(entry.name)) continue;
      const size=fs.statSync(absolute).size;
      if(size>32*1024*1024) {findings.push({path:relative,rule:'file-too-large-to-inspect'});continue;}
      findings.push(...findingsFor(relative,fs.readFileSync(absolute)));
    }
  }
  walk(root); return findings;
}

export function scanIndex(root) {
  const findings=[];
  for(const row of git(root,['ls-files','--stage','-z']).split('\0').filter(Boolean)) {
    const match=row.match(/^(\d+) ([a-f0-9]+) ([0-3])\t([\s\S]*)$/);
    if(!match) throw new Error('Unrecognized Git index entry');
    const [,mode,oid,stage,name]=match;
    if(stage!=='0' || !['100644','100755'].includes(mode)) {findings.push({path:name,rule:'uninspected-git-entry'});continue;}
    findings.push(...findingsFor(name,git(root,['cat-file','blob',oid])));
  }
  return findings;
}

export function scanHistory(root) {
  const findings=[];
  // Scope history to this module, including when it lives inside a larger repository.
  const objects=git(root,['rev-list','--objects','--all','--','.']).split('\n').filter(Boolean);
  for(const object of objects) {
    const space=object.indexOf(' ');
    if(space<0) continue;
    const oid=object.slice(0,space),name=object.slice(space+1);
    if(git(root,['cat-file','-t',oid]).trim()!=='blob') continue;
    findings.push(...findingsFor(name,git(root,['cat-file','blob',oid])));
  }
  return findings;
}

export function printFindings(findings, write = console.error) {
  for(const finding of findings) write(`BLOCKED ${JSON.stringify(finding.path)} (${finding.rule})`);
  if(findings.length) write('Secret check blocked this operation. Remove the secret/file from Git or the package; values are never printed.');
}
