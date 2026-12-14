"""Local-only speech worker. JSON lines on stdio; no keys, network, or audio files."""
import base64
import contextlib
import io
import json
import logging
import os
from pathlib import Path
import sys


class SpeechEngine:
    def __init__(self):
        self.stt = None
        self.tts = None

    def transcribe(self, audio, menu_names):
        from faster_whisper import WhisperModel
        from faster_whisper.audio import decode_audio
        raw = base64.b64decode(audio['base64'], validate=True)
        if len(raw) > 6_000_000:
            raise ValueError('Audio too large')
        samples = decode_audio(io.BytesIO(raw), sampling_rate=16000)
        if len(samples) > 16000 * 60:
            raise ValueError('Audio too long')
        if len(samples) == 0:
            return {'text': ''}
        if self.stt is None:
            model_path = Path(os.environ['LOCAL_STT_MODEL_PATH'])
            if not (model_path / 'model.bin').is_file() or not (model_path / 'tokenizer.json').is_file():
                raise ValueError('Local STT model missing')
            self.stt = WhisperModel(str(model_path), device='cpu', compute_type='int8',
                                    cpu_threads=int(os.environ['SPEECH_CPU_THREADS']), local_files_only=True)
        segments, _ = self.stt.transcribe(samples, language='ko', beam_size=5,
                                         vad_filter=True, condition_on_previous_text=False,
                                         initial_prompt='카페 주문 메뉴: ' + ', '.join(menu_names))
        return {'text': ''.join(segment.text for segment in segments).strip()}

    def speak(self, text, input_prefix=None):
        from tts_backends import DEFAULT_PROFILE, create_backend, load_profile, pcm_wav
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError('Invalid speech text')
        if self.tts is None:
            profile = load_profile(os.environ.get('LOCAL_TTS_PROFILE') or DEFAULT_PROFILE)
            self.tts = create_backend(profile, int(os.environ.get('SPEECH_CPU_THREADS', '4')))
        window = None
        if input_prefix is not None:
            if not isinstance(input_prefix, str) or not input_prefix.strip() or not text.startswith(input_prefix):
                raise ValueError('Invalid input boundary')
            import math
            import numpy as np
            before, rate = self.tts.synthesize(input_prefix)
            remainder = text[len(input_prefix):].strip()
            if remainder:
                after, after_rate = self.tts.synthesize(remainder)
                if rate != after_rate or not len(after):
                    raise ValueError('Invalid segmented speech')
            else:
                after = np.empty(0, dtype=np.float32)
            if not len(before):
                raise ValueError('Invalid segmented speech')
            window = {'frame': len(before), 'sampleRate': rate, 'afterMs': math.ceil(len(before) * 1000 / rate)}
            samples = np.concatenate((before, after))
        else:
            samples, rate = self.tts.synthesize(text)
        output = pcm_wav(samples, rate)
        result = {'mimeType': 'audio/wav', 'base64': base64.b64encode(output).decode('ascii'),
                  'durationMs': len(samples) * 1000 / rate}
        if window:
            result['inputWindow'] = window
        return result

    def dispatch(self, request):
        if request['op'] == 'speak':
            return self.speak(request['text'], request.get('inputPrefix'))
        if request['op'] == 'transcribe':
            return self.transcribe(request['audio'], request.get('menuNames', []))
        raise ValueError('Unknown operation')


def main():
    from speech_protocol import reserve_protocol_stdout
    protocol = reserve_protocol_stdout()
    logging.disable(logging.CRITICAL)
    engine = SpeechEngine()
    while True:
        raw = sys.stdin.buffer.readline(8_200_000)
        if not raw:
            return
        if not raw.endswith(b'\n'):
            return  # Refuse oversized/incomplete protocol frames.
        request_id = None
        try:
            request = json.loads(raw)
            request_id = request['id']
            # Library diagnostics never enter our protocol or application logs.
            with contextlib.redirect_stdout(sys.stderr):
                result = engine.dispatch(request)
            reply = {'id': request_id, 'ok': True, 'result': result}
        except Exception:
            reply = {'id': request_id, 'ok': False, 'error': 'local_speech_failed'}
        protocol.write(json.dumps(reply, ensure_ascii=True) + '\n')
        protocol.flush()


if __name__ == '__main__':
    main()
