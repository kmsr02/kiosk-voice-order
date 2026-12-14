import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { privatePath, findingsFor, printFindings } from './secret-guard.js';

const root=fileURLToPath(new URL('../',import.meta.url));
try {
  const npmCli=process.env.npm_execpath;
  if(!npmCli) throw new Error('Run npm run security:package, not this script directly');
  const result=spawnSync(process.execPath,[npmCli,'pack','--dry-run','--ignore-scripts','--json'],{cwd:root,encoding:'utf8',maxBuffer:4*1024*1024});
  if(result.status!==0) throw new Error('Package inventory failed; npm diagnostics were suppressed to protect credentials');
  const packages=JSON.parse(result.stdout),findings=[];
  for(const entry of packages[0].files) {
    const name=entry.path;
    const absolute=path.resolve(root,name);
    if(!absolute.startsWith(path.resolve(root)+path.sep)) throw new Error('Invalid package path');
    if(privatePath(name)) findings.push({path:name,rule:'secret-file-in-package'});
    else findings.push(...findingsFor(name,fs.readFileSync(absolute)));
  }
  printFindings(findings);
  if(findings.length) process.exitCode=1;
  else console.log(`Package inspection passed (${packages[0].files.length} files). No local credential files included.`);
} catch(error) {console.error(error.message);process.exitCode=1;}
