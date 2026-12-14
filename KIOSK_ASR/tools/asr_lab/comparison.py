"""Test-only paired audio inspection/playback. Never normalize the recordings."""
from pathlib import Path
import json
import math
import threading
import time
import wave

import numpy as np


def pair_stem(path):
    value = str(path)
    for suffix in (".raw.wav", ".clean.wav", ".json"):
        if value.endswith(suffix):
            value = value[:-len(suffix)]
            break
    for version in ("raw", "clean"):
        if not Path(value + f".{version}.wav").is_file():
            raise ValueError("원본(.raw.wav)과 처리 후(.clean.wav) 파일이 같은 폴더에 있어야 합니다.")
    return value


def describe_wave(path, bins=320):
    total, power, peak, clipped, envelope = 0, 0.0, 0.0, 0, []
    with wave.open(str(path), "rb") as source:
        if source.getsampwidth() != 2:
            raise ValueError("16-bit PCM WAV만 지원합니다.")
        rate, channels, count = source.getframerate(), source.getnchannels(), source.getnframes()
        step = max(1, math.ceil(count / bins))
        while raw := source.readframes(step):
            x = np.frombuffer(raw, dtype="<i2").astype(np.float32).reshape(-1, channels).mean(axis=1) / 32768
            total += len(x)
            power += float(np.dot(x.astype(np.float64), x))
            peak = max(peak, float(np.max(np.abs(x))))
            clipped += int(np.count_nonzero(np.abs(x) >= .999))
            envelope.append([float(x.min()), float(x.max())])
    return {"seconds": total / rate, "rate": rate, "samples": total,
            "rms_dbfs": round(10 * math.log10(max(power / max(total, 1), 1e-24)), 1),
            "peak_dbfs": round(20 * math.log10(max(peak, 1e-12)), 1),
            "clipped": clipped, "envelope": envelope}


def describe_pair(stem):
    stem = pair_stem(stem)
    metadata_path = Path(stem + ".json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.is_file() else {}
    if not isinstance(metadata, dict):
        metadata = {}
    return {"stem": stem, "metadata": metadata,
            **{version: describe_wave(stem + f".{version}.wav") for version in ("raw", "clean")}}


def _windows_wave(path, version, duration, stop, emit, player):
    """Play the unchanged WAV; wait for real completion, not a guessed duration.

    PlaySound has no position query. Progress is elapsed time (approximate).
    A synchronous helper permits cancellation without cutting off the tail at
    duration + an assumed device latency. No newer-than-Python-3.11 flags.
    """
    done, errors = threading.Event(), []

    def play():
        try:
            player.PlaySound(str(Path(path).resolve()), player.SND_FILENAME | player.SND_NODEFAULT)
        except Exception as exc:
            errors.append(exc)
        finally:
            done.set()

    thread = threading.Thread(target=play, daemon=True)
    started = time.monotonic()
    thread.start()
    while not done.wait(.05):
        if stop.is_set():
            player.PlaySound(None, 0)
            if not done.wait(2):
                raise RuntimeError("Windows 재생을 중지하지 못했습니다. 테스트 화면을 다시 여세요.")
            break
        emit({"event": "playback_progress", "version": version,
              "seconds": min(duration, time.monotonic() - started), "total_s": duration,
              "position_estimated": True})
    if errors:
        raise errors[0]
    if not stop.is_set():
        emit({"event": "playback_progress", "version": version,
              "seconds": duration, "total_s": duration, "position_estimated": True})


def play_pair(stem, versions, output, stop, emit, device_api=None, *, backend="windows", player=None):
    """Playback only: never rewrite WAVs or send playback data to ASR.

    windows: use the WAV header and Windows default output, without PortAudio.
    device: explicitly selected PortAudio device, buffered PCM16, stereo mapping.
    """
    if backend not in {"windows", "device"}:
        raise ValueError("지원하지 않는 재생 방식입니다.")
    versions = tuple(versions)
    if any(v not in {"raw", "clean"} for v in versions):
        raise ValueError("원본 또는 처리 후 음성만 선택하세요.")
    stem = pair_stem(stem)
    if backend == "windows":
        if player is None:
            import winsound as player
        for index, version in enumerate(versions):
            if stop.is_set():
                return
            path = stem + f".{version}.wav"
            with wave.open(path, "rb") as source:
                duration = source.getnframes() / source.getframerate()
                emit({"event": "playback_format", "backend": backend,
                      "output": "Windows 기본 출력", "file": path,
                      "source_rate": source.getframerate(), "channels": source.getnchannels(),
                      "sample_width": source.getsampwidth(), "conversion": "none"})
            emit({"event": "playback_part", "version": version, "seconds": duration})
            if not stop.is_set():
                _windows_wave(path, version, duration, stop, emit, player)
            if index + 1 < len(versions) and stop.wait(.35):
                return
        return

    from kiosk_asr.playback import play_wav
    for index, version in enumerate(versions):
        if stop.is_set():
            return
        with wave.open(stem + f".{version}.wav", "rb") as source:
            duration = source.getnframes() / source.getframerate()
        emit({"event": "playback_part", "version": version, "seconds": duration})
        if not play_wav(Path(stem + f".{version}.wav").read_bytes(), output, stop, emit, device_api,
                        context={"version": version}):
            return
        if index + 1 < len(versions) and stop.wait(.35):
            return
