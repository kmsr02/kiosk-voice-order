"""Install an isolated CPU-only Melo Korean runtime; never modifies speech venv."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import urllib.request
import venv

ROOT = Path(__file__).resolve().parents[1]
SOURCE_REV = '209145371cff8fc3bd60d7be902ea69cbdb7965a'
MODEL_REV = '0207e5adfc90129a51b6b03d89be6d84360ed323'
BERT_REV = '1779cc0982ada0216dd6de0dd4e86fb78201926d'
SOURCE = ROOT / '.runtimes/melo-source'
MODEL = ROOT / '.models/melo-korean'
PYTHON = ROOT / '.runtimes/melo-python/Scripts/python.exe'


def fetch(url):
    with urllib.request.urlopen(url, timeout=120) as response:
        return response.read()


def main():
    # Reuse the existing hash-verified HF asset downloader without running it.
    spec = importlib.util.spec_from_file_location('assets', ROOT / 'scripts/setup-tts.py')
    assets = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(assets)
    for repo, revision, directory, names in (
        ('myshell-ai/MeloTTS-Korean', MODEL_REV, MODEL, ['checkpoint.pth', 'config.json', 'README.md']),
        ('kykim/bert-kor-base', BERT_REV, MODEL / 'bert', ['pytorch_model.bin', 'config.json', 'tokenizer_config.json', 'vocab.txt', 'README.md']),
    ):
        assets.REPO, assets.REVISION, assets.ROOT, assets.FILES = repo, revision, directory, names
        assets.main()
        manifest = directory / 'manifest.json'
        value = json.loads(manifest.read_text())
        value['sdk'] = 'Melo Korean CPU adapter; torch==2.8.0'
        manifest.write_text(json.dumps(value, indent=2), encoding='utf-8')
    tree = json.loads(fetch(f'https://api.github.com/repos/myshell-ai/MeloTTS/git/trees/{SOURCE_REV}?recursive=1'))
    records = {item['path']: item for item in tree['tree'] if item['type'] == 'blob'}
    names = ['LICENSE'] + ['melo/' + name for name in (
        '__init__.py', 'models.py', 'modules.py', 'attentions.py', 'commons.py', 'transforms.py',
        'monotonic_align/__init__.py', 'monotonic_align/core.py',
        'text/__init__.py', 'text/korean.py', 'text/ko_dictionary.py', 'text/symbols.py')]
    for name in names:
        target = SOURCE / name
        record = {'blobId': records[name]['sha']}
        target.parent.mkdir(parents=True, exist_ok=True)
        data = fetch(f'https://raw.githubusercontent.com/myshell-ai/MeloTTS/{SOURCE_REV}/{name}')
        import hashlib
        if hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest() != record['blobId']:
            raise ValueError('Source hash mismatch: ' + name)
        # Only upstream adaptation: explicit local tokenizer instead of a hub lookup.
        if name == 'melo/text/korean.py':
            old = b"model_id = 'kykim/bert-kor-base'"
            if data.count(old) != 1:
                raise ValueError('Unexpected Korean frontend source')
            data = data.replace(old, b"import os\nmodel_id = os.environ['MELO_BERT_PATH']")
        if target.exists():
            if target.read_bytes().replace(b'\r\n', b'\n').rstrip(b'\n') != data.replace(b'\r\n', b'\n').rstrip(b'\n'):
                raise ValueError(f'Existing source differs; preserved: {target}')
            continue
        with target.open('xb') as output:
            output.write(data)
    if not PYTHON.exists():
        venv.EnvBuilder(with_pip=True).create(PYTHON.parents[1])
    subprocess.run([str(PYTHON), '-m', 'pip', 'install', 'torch==2.8.0', '--index-url', 'https://download.pytorch.org/whl/cpu'], check=True)
    subprocess.run([str(PYTHON), '-m', 'pip', 'install', '-r', str(ROOT / 'server/melo-requirements.txt')], check=True)
    subprocess.run([str(PYTHON), '-m', 'nltk.downloader', '-d', str(MODEL / 'nltk_data'), 'cmudict'], check=True)
    print('Melo Korean assets and isolated CPU runtime installed. Default voice unchanged.')


if __name__ == '__main__':
    main()
