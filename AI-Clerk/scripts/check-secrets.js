import { fileURLToPath } from 'node:url';
import { scanWorkspace, scanIndex, scanHistory, printFindings } from './secret-guard.js';

const root=fileURLToPath(new URL('../',import.meta.url));
try {
  const args=process.argv.slice(2);
  if(args.some(arg=>!['--staged','--history'].includes(arg))) throw new Error('Unsupported secret-check option');
  const findings=args.includes('--history') ? scanHistory(root) : args.includes('--staged') ? scanIndex(root) : scanWorkspace(root);
  printFindings(findings);
  if(findings.length) process.exitCode=1;
  else console.log('Secret check passed. Credential values were not printed.');
} catch(error) {console.error(error.message);process.exitCode=1;}
