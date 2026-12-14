"""Audition installed alternative female voices; do not change server defaults."""
from dataclasses import replace
import json
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from tts_backends import create_backend, load_profile, pcm_wav


def main():
    original = load_profile(ROOT / 'server/tts_profiles/supertonic-f1.json')
    text = '안내 말씀 드리겠습니다. 화면에서 주문하실 메뉴를 선택해 주세요.'
    output = ROOT / 'data/tts-previews'
    output.mkdir(parents=True, exist_ok=True)
    # Keep the same timing and synthesis settings for a fair voice comparison.
    for speaker in ('F2', 'F3', 'F4', 'F5'):
        profile = replace(original, name=f'Supertonic 3 · 여성 {speaker} 안내 비교',
                          voice_path=original.model_path / 'voice_styles' / f'{speaker}.json')
        started = time.perf_counter()
        backend = create_backend(profile, 4)
        loaded = time.perf_counter()
        samples, rate = backend.synthesize(text)
        elapsed = time.perf_counter() - loaded
        path = output / f'{time.strftime("%Y%m%d-%H%M%S")}-{speaker}-{uuid.uuid4().hex[:6]}.wav'
        with path.open('xb') as destination:
            destination.write(pcm_wav(samples, rate))
        result = dict(file=str(path), text=text, sample_rate=rate,
                      duration_s=round(len(samples) / rate, 3), generation_s=round(elapsed, 3),
                      load_s=round(loaded - started, 3), profile=profile.to_json())
        path.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result, ensure_ascii=True), flush=True)
        del backend


if __name__ == '__main__':
    main()
