"""One local preview, JSON on stdin/stdout. Never starts an order or an API call."""
import contextlib
from dataclasses import replace
import json
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))


def main(protocol):
    from tts_backends import create_backend, load_profile, pcm_wav
    from korean_speech_text import NORMALIZATION_VERSION, normalize_korean_speech
    request = json.loads(sys.stdin.buffer.readline(65536))
    text = request['text']
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        raise ValueError('미리듣기 문장은 1~1,000자로 입력하세요.')
    profile = load_profile(request['profile'])
    if profile.engine == 'qwen_cpp':
        instruction = request.get('instruction', profile.instruction)
        speaker = request.get('speaker', profile.speaker)
        if not isinstance(instruction, str) or len(instruction) > 500:
            raise ValueError('말투 지시는 500자 이내로 입력하세요.')
        if speaker not in {'sohee', 'vivian', 'serena', 'ono_anna', 'ryan', 'aiden', 'uncle_fu', 'eric', 'dylan'}:
            raise ValueError('지원하지 않는 Qwen 화자입니다.')
        profile = replace(profile, speaker=speaker, instruction=instruction)
    if request.get('voice_path'):
        if profile.engine != 'supertonic':
            raise ValueError('목소리 JSON 변경은 Supertonic 프로필에서 지원합니다.')
        profile = replace(profile, voice_path=Path(request['voice_path']).resolve())
    started = time.perf_counter()
    with contextlib.redirect_stdout(sys.stderr):
        backend = create_backend(profile, 4)
        loaded = time.perf_counter()
        samples, rate = backend.synthesize(text)
    audio = pcm_wav(samples, rate)
    elapsed = time.perf_counter() - loaded
    directory = ROOT / 'data/tts-previews'
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f'{time.strftime("%Y%m%d-%H%M%S")}-{uuid.uuid4().hex[:8]}.wav'
    with output.open('xb') as dest:
        dest.write(audio)
    result = {'file': str(output), 'sample_rate': rate, 'duration_s': round(len(samples) / rate, 3),
              'generation_s': round(elapsed, 3), 'load_s': round(loaded - started, 3),
              'profile': profile.to_json(), 'text': text,
              'spoken_text': normalize_korean_speech(text), 'normalization_version': NORMALIZATION_VERSION}
    output.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=True), file=protocol, flush=True)


if __name__ == '__main__':
    from speech_protocol import reserve_protocol_stdout
    protocol = reserve_protocol_stdout()
    try:
        main(protocol)
    except Exception as exc:
        # This process receives no API keys and never reads .env.
        print(json.dumps({'error': str(exc)}, ensure_ascii=True), file=protocol, flush=True)
        sys.exit(1)
