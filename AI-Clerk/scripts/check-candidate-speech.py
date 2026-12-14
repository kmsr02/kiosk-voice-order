"""Secondary ASR sanity check, not a naturalness score or user listening test."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
from candidate_voice_lab import load_records


def main():
    from faster_whisper import WhisperModel
    model = WhisperModel(str(ROOT / '.models/whisper-small'), device='cpu', compute_type='int8',
                         cpu_threads=4, local_files_only=True)
    records = []
    for item in load_records():
        if item.get('held'):
            continue
        segments, _ = model.transcribe(item['file'], language='ko', beam_size=5,
                                       vad_filter=False, condition_on_previous_text=False)
        text = ''.join(segment.text for segment in segments).strip()
        result = dict(file=item['file'], model=item['model'], voice=item['voice'],
                      expected=item['text'], transcription=text)
        records.append(result)
        print(json.dumps(result, ensure_ascii=True), flush=True)
    (ROOT / 'data/tts-candidates/asr-check.json').write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
