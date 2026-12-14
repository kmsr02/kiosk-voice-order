"""Offline evidence-only capture diagnosis. No microphone, API, or settings writes."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import soxr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from kiosk_asr.audio import read_wav, level
from kiosk_asr.pipeline import Config, Pipeline


def stats(x, rate):
    hop = max(1, rate // 50)
    rms = np.array([np.sqrt(np.mean(x[i:i+hop] ** 2)) for i in range(0, len(x), hop)])
    active = np.flatnonzero(rms > 10 ** (-45 / 20))
    return {**level(x), 'rate': rate, 'seconds': round(len(x) / rate, 4),
            'active_start_s': round(int(active[0]) * hop / rate, 3) if len(active) else None,
            'active_end_s': round(min(len(x), (int(active[-1]) + 1) * hop) / rate, 3) if len(active) else None,
            'max_20ms_rms_dbfs': round(float(20 * np.log10(max(float(rms.max()), 1e-12))), 1)}


def direct(engine, x, rate):
    if rate != 16000:
        x = soxr.resample(x, rate, 16000).astype(np.float32)
    stream = engine.create_stream()
    try:
        partials = []
        for start in range(0, len(x), 320):
            stream.push(x[start:start+320])
            if stream.text and (not partials or stream.text != partials[-1]):
                partials.append(stream.text)
        return {'text': stream.finish(), 'partials': partials}
    finally:
        stream.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    files = sorted(args.directory.glob('*.raw.wav'))
    if not files:
        raise ValueError('No raw WAV recordings')
    events = []
    pipes = {mode: Pipeline(Config(Path('models'), denoiser=mode), events.append)
             for mode in ('none', 'gtcrn', 'dpdfnet')}
    results = []
    try:
        for file in files:
            stem = str(file)[:-len('.raw.wav')]
            meta = json.loads(Path(stem + '.json').read_text(encoding='utf-8'))
            raw, rate = read_wav(file)
            clean, clean_rate = read_wav(stem + '.clean.wav')
            result = {'file': file.name, 'recorded': meta, 'raw': stats(raw, rate),
                      'clean': stats(clean, clean_rate),
                      'direct_raw_no_vad': direct(pipes['none'].asr, raw, rate),
                      'direct_clean_no_vad': direct(pipes['none'].asr, clean, clean_rate), 'pipelines': {}}
            for mode, pipe in pipes.items():
                pipe.reset(rate)
                events.clear()
                consumed = 0
                segments = []
                original_decode, original_final = pipe._decode, pipe._final
                def decode(x):
                    nonlocal consumed
                    consumed += len(x)
                    original_decode(x)
                def final():
                    nonlocal consumed
                    event = original_final()
                    segments.append({'text': event['text'], 'asr_seconds': round(consumed / 16000, 4)})
                    consumed = 0
                    return event
                pipe._decode, pipe._final = decode, final
                try:
                    for start in range(0, len(raw), rate // 50):
                        pipe.feed(raw[start:start + rate // 50])
                    live_segments = list(segments)
                    pipe.finish()
                    result['pipelines'][mode] = {'live_segments': live_segments, 'with_eof': segments,
                        'speech_starts': sum(e['event'] == 'speech_start' for e in events),
                        'partials': [e['text'] for e in events if e['event'] == 'partial']}
                finally:
                    pipe._decode, pipe._final = original_decode, original_final
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        for pipe in pipes.values():
            pipe.close()
    if args.report:
        with args.report.open('x', encoding='utf-8') as output:
            json.dump(results, output, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
