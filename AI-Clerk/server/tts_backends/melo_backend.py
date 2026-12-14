"""Resident isolated Melo worker. No torch/transformers changes to the speech venv."""
import atexit
import base64
import json
import os
from pathlib import Path
import subprocess
import threading

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


class MeloBackend:
    def __init__(self, profile, threads):
        python = ROOT / '.runtimes/melo-python/Scripts/python.exe'
        if not python.is_file() or not (profile.model_path / 'checkpoint.pth').is_file():
            raise ValueError('Melo is not installed; run scripts/setup-melo-tts.py')
        allow = {'path', 'systemroot', 'windir', 'temp', 'tmp', 'userprofile', 'localappdata', 'appdata'}
        env = {key: value for key, value in os.environ.items() if key.lower() in allow}
        env.update(PYTHONUTF8='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                   HF_HUB_DISABLE_TELEMETRY='1', TOKENIZERS_PARALLELISM='false')
        self.process = subprocess.Popen([str(python), '-u', str(ROOT / 'server/melo_worker.py')],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        atexit.register(self.close)
        try:
            self._call({'profile': profile.to_json(), 'threads': threads})
        except Exception:
            self.close()
            raise

    def _call(self, value):
        process = self.process
        timer = threading.Timer(90, lambda: process.kill() if process.poll() is None else None)
        timer.daemon = True
        timer.start()
        try:
            self.process.stdin.write((json.dumps(value) + '\n').encode())
            self.process.stdin.flush()
            raw = self.process.stdout.readline(32 * 1024 * 1024)
            if not raw.endswith(b'\n'):
                raise RuntimeError('Melo worker stopped or exceeded the output limit')
            result = json.loads(raw)
            if 'error' in result:
                raise RuntimeError(result['error'])
            return result
        except Exception:
            self.close()
            raise
        finally:
            timer.cancel()

    def synthesize(self, text):
        result = self._call({'text': text})
        return np.frombuffer(base64.b64decode(result['samples'], validate=True), dtype='<f4').copy(), result['rate']

    def close(self):
        atexit.unregister(self.close)
        process = getattr(self, 'process', None)
        if process:
            self.process = None
            if process.stdin:
                process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            if process.stdout:
                process.stdout.close()
