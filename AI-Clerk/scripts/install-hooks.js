import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';

const root=fileURLToPath(new URL('../',import.meta.url));
try {
  const options={cwd:root,encoding:'utf8',stdio:['ignore','pipe','pipe']};
  let actual='';
  try {actual=execFileSync('git',['rev-parse','--show-toplevel'],options).trim();} catch {}
  if(!actual) {
    console.log('No Git repository yet. After git init, run npm run security:install.');
  } else {
    const relative=path.relative(actual,root);
    if(relative==='..' || relative.startsWith('..'+path.sep) || path.isAbsolute(relative)) throw new Error('Refusing to modify a different repository');
    const hooksPath=path.join(relative,'.githooks').replaceAll('\\','/');
    let previous='';
    try {previous=execFileSync('git',['config','--local','--get','core.hooksPath'],options).trim();} catch {}
    if(previous && previous!==hooksPath) throw new Error('Existing hooksPath is preserved. Integrate the secret checks into those hooks manually.');
    for(const name of ['pre-commit','pre-push']) fs.chmodSync(path.join(root,'.githooks',name),0o755);
    execFileSync('git',['config','--local','core.hooksPath',hooksPath],options);
    console.log('Local pre-commit and pre-push secret checks installed.');
  }
} catch(error) {console.error(error.message?.startsWith('Command failed')?'Unable to install Git hooks. Run npm run security:install in this repository.':error.message);process.exitCode=1;}
