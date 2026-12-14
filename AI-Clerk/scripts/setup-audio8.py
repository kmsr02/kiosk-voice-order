"""Install pinned Audio8 audition assets, isolated from production TTS."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import urllib.request
import venv

ROOT = Path(__file__).resolve().parents[1]
REPO = 'Edge0/audio8-TTS-0.1B-ONNX-INT8'
REVISION = '317c12d4e0da83847b594fcf8bd74bf2c76615ec'
SOURCE_REV = '7d3702b4668b22334f0044e668ab9377f274522f'
SOURCE = ROOT / '.runtimes/audio8-source'
MODEL = ROOT / '.models/audio8-0.1b-int8'
PYTHON = ROOT / '.runtimes/audio8-python/Scripts/python.exe'


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def main():
    spec = importlib.util.spec_from_file_location('assets', ROOT / 'scripts/setup-tts.py')
    assets = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(assets)
    info = json.loads(fetch(f'https://huggingface.co/api/models/{REPO}/revision/{REVISION}?blobs=true'))
    assets.REPO, assets.REVISION, assets.ROOT = REPO, REVISION, MODEL
    # No reference encoder needed: use only the officially packaged voice.
    assets.FILES = [x['rfilename'] for x in info['siblings'] if x['rfilename'].endswith(
        ('.onnx', '.onnx.data', '.json', '.npy', '.md')) and not x['rfilename'].startswith('registration/')]
    assets.main()
    manifest_path = MODEL / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['sdk'] = 'Audio8 standalone ONNX CPU; onnxruntime==1.23.2; tokenizers==0.22.1'
    manifest['source_revision'] = SOURCE_REV
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    tree = json.loads(fetch(f'https://api.github.com/repos/Edge0-AI/Audio8_TTS/git/trees/{SOURCE_REV}?recursive=1'))
    records = {x['path']: x for x in tree['tree'] if x['type'] == 'blob'}
    names = ['LICENSE', 'NOTICE'] + ['onnx_runtime_0_1b_int8/' + x for x in (
        'README.md', 'arktts_runtime/__init__.py', 'arktts_runtime/runtime.py',
        'arktts_runtime/prompt.py', 'arktts_runtime/voices.py', 'scripts/register_default_voice.py')]
    for name in names:
        data = fetch(f'https://raw.githubusercontent.com/Edge0-AI/Audio8_TTS/{SOURCE_REV}/{name}')
        if hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest() != records[name]['sha']:
            raise ValueError('Source integrity failure')
        relative = name.removeprefix('onnx_runtime_0_1b_int8/')
        target = SOURCE / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.read_bytes() != data:
                raise ValueError(f'Existing source differs; preserved: {target}')
        else:
            with target.open('xb') as output:
                output.write(data)
    if not PYTHON.is_file():
        venv.EnvBuilder(with_pip=True).create(PYTHON.parents[1])
    subprocess.run([str(PYTHON), '-m', 'pip', 'install', 'numpy==2.2.6',
                    'onnxruntime==1.23.2', 'tokenizers==0.22.1'], check=True)
    voices = MODEL / 'voices'
    if not (voices / 'default').exists():
        subprocess.run([str(PYTHON), str(SOURCE / 'scripts/register_default_voice.py'),
                        '--model-dir', str(MODEL), '--voices-dir', str(voices)], check=True)
    print('Audio8 audition ready. Production and F2 profiles unchanged.')


if __name__ == '__main__':
    main()
