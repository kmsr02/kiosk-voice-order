"""Disposable process tree for Windows lifetime tests; no audio/network/API."""
import json
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.asr_lab.process_job import ProcessJob

if '--child' in sys.argv:
    assert sys.stdin.readline().strip() == 'launch'
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    print(json.dumps({'child': child.pid}), flush=True)
    time.sleep(60)  # Deliberately ignore EOF: only the owning job can clean this tree.
else:
    job = ProcessJob()
    child = subprocess.Popen([sys.executable, '-u', __file__, '--child'], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        job.assign(child)
        child.stdin.write('launch\n')
        child.stdin.flush()
        grandchild = json.loads(child.stdout.readline())['child']
        print(json.dumps({'child': child.pid, 'grandchild': grandchild}), flush=True)
        sys.stdin.readline()
    finally:
        job.close()
        child.wait(timeout=5)
