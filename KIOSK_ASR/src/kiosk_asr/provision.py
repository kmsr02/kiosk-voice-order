"""Pinned official Windows CPU assets. No remote installation scripts."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import urllib.request
import zipfile

RUNTIME = "nemo-speech-0.2.0-windows-x86_64-cpu"
RUNTIME_SHA = "82c80451086e86194aba9af19f800da77cd66d1c28d993d0efceffd6cdb49bb8"
RUNTIME_URL = f"https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.2.0/{RUNTIME}.zip"
MODEL = "nemotron-3.5-asr-streaming-0.6b.q8_0.gguf"
MODEL_SHA = "3fc991d3badad7277c11030a7519832cddaf2057aafed6d4b25147e953a070b1"
REVISION = "ea30d66debe3740a08b573244286791d423d6b3e"
MODEL_URL = f"https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b/resolve/{REVISION}/{MODEL}"


def sha256(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verified_download(url, target: Path, expected: str):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if sha256(target) != expected:
            raise ValueError(f"Checksum mismatch, existing file preserved: {target}")
        return
    print(f"Downloading {target.name}", flush=True)
    partial = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as output:
            partial = Path(output.name)
            with urllib.request.urlopen(url, timeout=120) as response:
                shutil.copyfileobj(response, output)
        if sha256(partial) != expected:
            raise ValueError(f"Downloaded checksum mismatch: {target.name}")
        if target.exists():
            raise FileExistsError(target)
        partial.rename(target)
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)


def install_runtime(archive: Path, root: Path):
    """Validate every path first; stage new installs; never replace an existing DLL."""
    if sha256(archive) != RUNTIME_SHA:
        raise ValueError("Runtime archive checksum mismatch")
    destination = root / RUNTIME
    with zipfile.ZipFile(archive) as package:
        for entry in package.infolist():
            name = PurePosixPath(entry.filename)
            if (name.is_absolute() or ".." in name.parts or "\\" in entry.filename
                    or ":" in entry.filename or not name.parts or name.parts[0] != RUNTIME
                    or ((entry.external_attr >> 16) & 0o170000) == 0o120000):
                raise ValueError("Unsafe runtime archive path")
        if destination.exists():
            for entry in package.infolist():
                if not entry.is_dir():
                    path = root / entry.filename
                    if (not path.is_file() or path.stat().st_size != entry.file_size
                            or sha256(path) != hashlib.sha256(package.read(entry)).hexdigest()):
                        raise ValueError(f"Runtime file differs; preserved without overwrite: {path}")
            return
        with tempfile.TemporaryDirectory(prefix="nemo-stage-", dir=root) as staging:
            package.extractall(staging)
            (Path(staging) / RUNTIME).rename(destination)


def install_nemotron(models: Path):
    if os.name != "nt":
        raise ValueError("Automatic runtime installation currently supports Windows x64 only")
    root = models.resolve().parent / "runtimes"
    archive = root / "downloads" / f"{RUNTIME}.zip"
    model = models / "nemotron-3.5" / MODEL
    verified_download(RUNTIME_URL, archive, RUNTIME_SHA)
    install_runtime(archive, root)
    verified_download(MODEL_URL, model, MODEL_SHA)
    manifest = {"runtime": {"url": RUNTIME_URL, "sha256": RUNTIME_SHA, "version": "0.2.0"},
                "model": {"url": MODEL_URL, "sha256": MODEL_SHA, "revision": REVISION,
                          "bytes": model.stat().st_size}}
    (model.parent / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Nemotron Q8 + NeMo-Speech.cpp CPU ready (SHA256 verified).", flush=True)
