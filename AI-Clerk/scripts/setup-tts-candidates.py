"""Pinned, isolated CPU audition assets. No default profile or server changes."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import urllib.request
import venv

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / '.runtimes/tts-candidates-python/Scripts/python.exe'
MOSS_REV = '8b7bcc9341b3b4ef3a3a58ba1338a7d85ff133eb'
REPOS = {
    'ppaso': [('akamotaco/ppaso-tts-v1', '53d09664c4f636a5fb6f2ebe3ec22cd83ee249b9', '.models/ppaso-tts')],
    'moss': [
        ('OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX', 'f52645cb467506d8e18e746ddd59482685b74e58', '.models/moss-tts/MOSS-TTS-Nano-100M-ONNX'),
        ('OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX', 'ceff0d0749bfb3fa2d61149794ec6feef0d1e1ae', '.models/moss-tts/MOSS-Audio-Tokenizer-Nano-ONNX'),
    ],
}


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', choices=['all', 'ppaso', 'moss'], default='all')
    parser.add_argument('--assets-only', action='store_true', help='Skip the separate audition Python environment')
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('assets', ROOT / 'scripts/setup-tts.py')
    assets = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(assets)
    kinds = ['ppaso', 'moss'] if args.model == 'all' else [args.model]
    for kind in kinds:
        for repo, revision, location in REPOS[kind]:
            info = json.loads(fetch(f'https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true'))
            names = [item['rfilename'] for item in info['siblings']]
            if kind == 'ppaso':
                names = [name for name in names if name.startswith(('onnx/', 'runtime/')) or
                         name in {'LICENSE', 'README.md', 'config.json', 'example/ppaso_tts.py'}]
            else:
                names = [name for name in names if name != '.gitattributes']
            assets.REPO, assets.REVISION, assets.ROOT, assets.FILES = repo, revision, ROOT / location, names
            assets.main()
            manifest = assets.ROOT / 'manifest.json'
            metadata = json.loads(manifest.read_text())
            metadata['sdk'] = 'CPU audition runtime; onnxruntime==1.23.2'
            manifest.write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    if 'moss' in kinds:
        tree = json.loads(fetch(f'https://api.github.com/repos/OpenMOSS/MOSS-TTS-Nano/git/trees/{MOSS_REV}?recursive=1'))
        records = {item['path']: item for item in tree['tree'] if item['type'] == 'blob'}
        for name in ('ort_cpu_runtime.py', 'LICENSE'):
            data = fetch(f'https://raw.githubusercontent.com/OpenMOSS/MOSS-TTS-Nano/{MOSS_REV}/{name}')
            digest = hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()
            if digest != records[name]['sha']:
                raise ValueError('Source hash mismatch')
            path = ROOT / '.runtimes/moss-onnx-source' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                if path.read_bytes() != data:
                    raise ValueError(f'Existing source differs; preserved: {path}')
            else:
                with path.open('xb') as output:
                    output.write(data)
    if args.assets_only:
        print('Pinned model assets ready. Install server/speech-requirements.txt for production inference.')
        return
    if not PYTHON.is_file():
        venv.EnvBuilder(with_pip=True).create(PYTHON.parents[1])
    subprocess.run([str(PYTHON), '-m', 'pip', 'install',
                    'numpy==2.2.6', 'onnxruntime==1.23.2', 'sentencepiece==0.2.1',
                    'python-mecab-ko==1.3.7', 'python-mecab-ko-dic==2.1.1.post2'], check=True)
    print('Candidate assets ready. F2 and default profiles unchanged.')


if __name__ == '__main__':
    main()
