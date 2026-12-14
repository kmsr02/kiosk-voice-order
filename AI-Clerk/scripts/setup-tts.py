"""Download pinned, official Supertonic assets, never user speech or credentials."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import urllib.request

REPO = 'Supertone/supertonic-3'
REVISION = '3cadd1ee6394adea1bd021217a0e650ede09a323'
ROOT = Path(__file__).resolve().parents[1] / '.models/supertonic-3'
FILES = ['onnx/' + name for name in ('duration_predictor.onnx', 'text_encoder.onnx',
         'vector_estimator.onnx', 'vocoder.onnx', 'tts.json', 'unicode_indexer.json')]
FILES += [f'voice_styles/F{i}.json' for i in range(1, 6)] + ['config.json', 'LICENSE', 'README.md']


def sha256_file(source):
    value = hashlib.sha256()
    for block in iter(lambda: source.read(1024 * 1024), b''):
        value.update(block)
    return value.hexdigest()


def digest(path, record):
    lfs = record.get('lfs')
    with path.open('rb') as source:
        if lfs:
            return sha256_file(source) == lfs['sha256']
        # Small HF files use Git blob IDs, not LFS SHA256.
        h = hashlib.sha1(f'blob {path.stat().st_size}\0'.encode())
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
        return h.hexdigest() == record['blobId']


def main():
    with urllib.request.urlopen(f'https://huggingface.co/api/models/{REPO}/revision/{REVISION}?blobs=true', timeout=30) as reply:
        info = json.load(reply)
    if info['sha'] != REVISION:
        raise ValueError('Unexpected model revision')
    records = {item['rfilename']: item for item in info['siblings']}
    manifest = {'repo': REPO, 'revision': REVISION, 'sdk': 'supertonic==1.3.1', 'files': {}}
    for name in FILES:
        target, record = ROOT / name, records[name]
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if not digest(target, record):
                raise ValueError(f'Existing file differs; preserved: {target}')
        else:
            print('Downloading ' + name, flush=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.part', delete=False) as output:
                    temporary = Path(output.name)
                    with urllib.request.urlopen(f'https://huggingface.co/{REPO}/resolve/{REVISION}/{name}', timeout=120) as reply:
                        shutil.copyfileobj(reply, output)
                if not digest(temporary, record):
                    raise ValueError('Downloaded hash mismatch: ' + name)
                temporary.rename(target)
            finally:
                if temporary:
                    temporary.unlink(missing_ok=True)
        with target.open('rb') as source:
            sha = sha256_file(source)
        manifest['files'][name] = {'sha256': sha, 'bytes': target.stat().st_size}
    (ROOT / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(f'{REPO} assets ready. Runtime downloads are disabled.')


if __name__ == '__main__':
    main()
