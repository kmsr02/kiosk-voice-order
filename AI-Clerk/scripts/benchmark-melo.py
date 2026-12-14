"""Local-only warm/cold timings and audition WAVs. No microphone or order API."""
import json
import argparse
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from tts_backends import create_backend, load_profile, pcm_wav


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--onnx', action='store_true')
    args = parser.parse_args()
    profile = load_profile(ROOT / 'server/tts_profiles' / ('melo-kr-onnx.json' if args.onnx else 'melo-kr.json'))
    start = time.perf_counter()
    backend = create_backend(profile, args.threads)
    load_s = time.perf_counter() - start
    output = ROOT / 'data/tts-previews'
    output.mkdir(parents=True, exist_ok=True)
    records = []
    try:
        for index, text in enumerate((
            '안녕하세요. 주문을 도와드릴게요.',
            '포장하시겠어요, 매장에서 드시겠어요?',
            '아이스 아메리카노 한 잔, 맞으신가요?',
            '결제하실 카드를 넣어 주세요.',
            '안녕하세요. 주문을 도와드릴게요.',
        )):
            start = time.perf_counter()
            samples, rate = backend.synthesize(text)
            elapsed = time.perf_counter() - start
            path = output / f'{time.strftime("%Y%m%d-%H%M%S")}-melo-{index}.wav'
            with path.open('xb') as dest:
                dest.write(pcm_wav(samples, rate))
            result = dict(file=str(path), sample_rate=rate, duration_s=round(len(samples) / rate, 3),
                          generation_s=round(elapsed, 3), load_s=round(load_s, 3),
                          profile=profile.to_json(), text=text, warm=index > 0, threads=args.threads)
            path.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            records.append(result)
            print(json.dumps(result, ensure_ascii=True), flush=True)
    finally:
        backend.close()


if __name__ == '__main__':
    main()
