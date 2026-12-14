from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import urllib.request
from pathlib import Path

MODEL_NAME = "sherpa-onnx-streaming-zipformer-korean-2024-06-16"
ASR_FILES = ("tokens.txt", "encoder-epoch-99-avg-1.int8.onnx",
             "decoder-epoch-99-avg-1.onnx", "joiner-epoch-99-avg-1.int8.onnx")
RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


def required(root: Path, denoiser: str, include_asr=True) -> list[Path]:
    files = [root / MODEL_NAME / name for name in ASR_FILES] if include_asr else []
    files.append(root / "silero_vad.onnx")
    if denoiser != "none":
        files.append(root / ("gtcrn_simple.onnx" if denoiser == "gtcrn" else "dpdfnet2.onnx"))
    return files


def check_models(root: Path, denoiser: str, include_asr=True) -> None:
    missing = [str(p) for p in required(root, denoiser, include_asr) if not p.is_file() or p.stat().st_size == 0]
    if missing:
        raise ValueError("Missing models. Run kiosk-asr download first: " + ", ".join(missing))


def download(root: Path, asr="nemotron") -> None:
    """Download known individual files, no archive extraction or code execution."""
    root.mkdir(parents=True, exist_ok=True)
    sources = {f"{MODEL_NAME}/{name}":
               f"https://huggingface.co/k2-fsa/{MODEL_NAME}/resolve/main/{name}"
               for name in ASR_FILES} if asr in {"zipformer", "all"} else {}
    sources.update({"silero_vad.onnx": f"{RELEASE}/asr-models/silero_vad.onnx",
                    "gtcrn_simple.onnx": f"{RELEASE}/speech-enhancement-models/gtcrn_simple.onnx",
                    "dpdfnet2.onnx": f"{RELEASE}/speech-enhancement-models/dpdfnet2.onnx",
                    f"{MODEL_NAME}/test_wavs/0.wav":
                    f"https://huggingface.co/k2-fsa/{MODEL_NAME}/resolve/main/test_wavs/0.wav"})
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    for relative, url in sources.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.stat().st_size == 0:
            print(f"Downloading {relative}", flush=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as f:
                partial = Path(f.name)
                try:
                    with urllib.request.urlopen(url, timeout=120) as response:
                        shutil.copyfileobj(response, f)
                except BaseException:
                    f.close()
                    partial.unlink(missing_ok=True)
                    raise
            partial.replace(target)
        with target.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        manifest[relative] = {"url": url, "sha256": digest, "bytes": target.stat().st_size}
    # Provenance only; hashes record the fetched artifacts, not a publisher signature.
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if asr in {"nemotron", "all"}:
        from .provision import install_nemotron
        install_nemotron(root)
    print("Models ready.")
