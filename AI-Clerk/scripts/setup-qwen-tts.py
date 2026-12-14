"""Provision pinned Qwen3 CustomVoice Q8 assets; no user audio or credentials."""
import hashlib
import json
from pathlib import Path
import tempfile
import time
import urllib.request
import zipfile
import shutil
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / '.models/qwen3-tts-1.7b'
REVISION = 'b7ee2e8c7459c3bea99da23e3d178125a7d1713c'
RUNTIME_REVISION = '16bb5afcd06311031c72a8488f8d59660dc2fb46'
RUNTIME_ZIP = ROOT / '.models/downloads/qwen-tts-studio-0.2.9-windows-cuda-bundled.zip'
RUNTIME = ROOT / '.runtimes/qwen3-tts-0.2.9'
ASSETS = [
    (MODEL / 'qwen-talker-1.7b-customvoice-Q8_0.gguf',
     f'https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/{REVISION}/qwen-talker-1.7b-customvoice-Q8_0.gguf',
     'cab2cff67a0a557310febe558dc83076b28ed790e491867eb2751759f4cd89fa'),
    (MODEL / 'qwen-tokenizer-12hz-Q8_0.gguf',
     f'https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/{REVISION}/qwen-tokenizer-12hz-Q8_0.gguf',
     '1883beeed99348fc35e23dd225e9082f93f6f8c109330a33d935baa8acdbfd94'),
    (RUNTIME_ZIP,
     'https://github.com/Danmoreng/qwen-tts-studio/releases/download/v0.2.9/qwen-tts-studio-0.2.9-windows-cuda-bundled.zip',
     '8d131f76bbd226c4833c0e9eecb1d2043157e1c0938d7614cd244ae8019fd52b'),
]


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def file_operation(operation):
    # Windows may briefly scan a newly written DLL before releasing its handle.
    for attempt in range(12):
        try:
            return operation()
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(.5)


def download(asset):
    target, url, expected = asset
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if digest(target) != expected:
            raise ValueError(f'Existing file differs; preserved: {target}')
        return
    temporary = None
    print('Downloading ' + target.name, flush=True)
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.part', delete=False) as out:
            temporary = Path(out.name)
            with urllib.request.urlopen(url, timeout=120) as source:
                total = int(source.headers.get('Content-Length', 0))
                size, last = 0, 0
                for block in iter(lambda: source.read(4 * 1024 * 1024), b''):
                    out.write(block)
                    size += len(block)
                    if size - last >= 256 * 1024 * 1024:
                        print(f'{target.name}: {size // 1048576}/{total // 1048576} MiB', flush=True)
                        last = size
        if digest(temporary) != expected:
            raise ValueError('Download hash mismatch: ' + target.name)
        file_operation(lambda: temporary.rename(target))
        print('Verified ' + target.name, flush=True)
    finally:
        if temporary:
            file_operation(lambda: temporary.unlink(missing_ok=True))


def main():
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(download, ASSETS))
    install_runtime()
    install_notices()
    (MODEL / 'manifest.json').write_text(json.dumps({
        'repo': 'Serveurperso/Qwen3-TTS-GGUF', 'revision': REVISION,
        'runtime_revision': RUNTIME_REVISION,
        'assets': [{'path': str(p.relative_to(ROOT)), 'url': url, 'sha256': sha} for p, url, sha in ASSETS],
    }, indent=2), encoding='utf-8')


def install_runtime():
    # Explicit allowlist: no Java app, installer, arbitrary ZIP paths or scripts.
    filenames = ['qwen3_tts.dll', 'ggml.dll', 'ggml-base.dll', 'ggml-cpu.dll',
                 'ggml-cuda.dll', 'cublas64_13.dll', 'cublasLt64_13.dll', 'cudart64_13.dll']
    RUNTIME.mkdir(parents=True, exist_ok=True)
    installed = {}
    with zipfile.ZipFile(RUNTIME_ZIP) as archive:
        for name in filenames:
            target = RUNTIME / name
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=RUNTIME, suffix='.part', delete=False) as out:
                    temporary = Path(out.name)
                    with archive.open('qwen-tts-studio/' + name) as source:
                        shutil.copyfileobj(source, out)
                sha = digest(temporary)
                if target.exists():
                    if digest(target) != sha:
                        raise ValueError('Existing runtime differs; preserved: ' + str(target))
                else:
                    file_operation(lambda: temporary.rename(target))
                installed[name] = sha
            finally:
                if temporary:
                    file_operation(lambda: temporary.unlink(missing_ok=True))
    (RUNTIME / 'manifest.json').write_text(json.dumps({
        'release': 'Danmoreng/qwen-tts-studio v0.2.9', 'source_revision': RUNTIME_REVISION,
        'archive_sha256': ASSETS[2][2], 'files': installed,
        'backend': 'CPU forced by AI-Clerk; CUDA dependencies bundled, no GPU used',
    }, indent=2), encoding='utf-8')
    print('Qwen native runtime installed; CPU will be forced.', flush=True)


def install_notices():
    sources = {
        MODEL / 'MODEL-LICENSE': 'https://raw.githubusercontent.com/QwenLM/Qwen3-TTS/022e286b98fbec7e1e916cb940cdf532cd9f488e/LICENSE',
        MODEL / 'MODEL_CARD.md': f'https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/{REVISION}/README.md',
        RUNTIME / 'RUNTIME-LICENSE': f'https://raw.githubusercontent.com/Danmoreng/qwen3-tts.cpp/{RUNTIME_REVISION}/LICENSE',
        RUNTIME / 'GGML-LICENSE': 'https://raw.githubusercontent.com/ggml-org/ggml/af97976c7810cdabb1863172f31c432dab767de7/LICENSE',
        RUNTIME / 'qwen3_tts_c.h': f'https://raw.githubusercontent.com/Danmoreng/qwen3-tts.cpp/{RUNTIME_REVISION}/src/qwen3_tts_c.h',
    }
    for target, url in sources.items():
        with urllib.request.urlopen(url, timeout=30) as source:
            content = source.read(1024 * 1024)
        if target.exists() and target.read_bytes() != content:
            raise ValueError('Existing notice differs; preserved: ' + str(target))
        if not target.exists():
            with target.open('xb') as out:
                out.write(content)
    print('Pinned model/runtime licenses and native ABI header saved.', flush=True)


if __name__ == '__main__':
    main()
