import { readdir } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
for (const directory of ['server','scripts','tests','kiosk']) {
  for (const entry of await readdir(new URL(`../${directory}/`,import.meta.url))) {
    if (!entry.endsWith('.js')) continue;
    const result=spawnSync(process.execPath,['--check',fileURLToPath(new URL(`../${directory}/${entry}`,import.meta.url))],{stdio:'inherit'});
    if(result.status) process.exit(result.status);
  }
}
console.log('JavaScript syntax OK');
