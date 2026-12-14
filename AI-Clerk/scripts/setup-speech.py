"""Download public speech model assets once. No API key or user audio is used."""
from pathlib import Path
import argparse
import shutil
import sys
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--legacy-piper', action='store_true', help='Also download the old comparison-only voice')
    args = parser.parse_args()
    from huggingface_hub import hf_hub_download, snapshot_download
    root = Path(__file__).resolve().parent.parent / '.models'
    root.mkdir(exist_ok=True)
    print('Downloading Whisper small for server CPU transcription...', flush=True)
    snapshot_download('Systran/faster-whisper-small', token=False, local_dir=root / 'whisper-small',
                      allow_patterns=['model.bin', 'config.json', 'tokenizer.json', 'vocabulary.txt', 'preprocessor_config.json', 'README.md'])
    subprocess.run([sys.executable, str(Path(__file__).with_name('setup-tts-candidates.py')),
                    '--model', 'ppaso', '--assets-only'], check=True)
    if not args.legacy_piper:
        print('Speech models ready. Runtime processing stays local.', flush=True)
        return
    print('Downloading legacy Korean Piper voice and model card...', flush=True)
    target = root / 'piper'
    target.mkdir(exist_ok=True)
    folder = 'ko/ko_KR/kss/medium/'
    for name in ['ko_KR-kss-medium.onnx', 'ko_KR-kss-medium.onnx.json', 'MODEL_CARD']:
        downloaded = hf_hub_download('rhasspy/piper-voices', folder + name, token=False, cache_dir=root / 'download-cache')
        temporary = target / (name + '.part')
        shutil.copyfile(downloaded, temporary)
        temporary.replace(target / name)
    print('Speech models ready. Runtime speech processing stays local. No credentials used.', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('Speech model setup failed. Check the installed libraries, network and disk space; rerun to resume.', file=sys.stderr)
        sys.exit(1)
