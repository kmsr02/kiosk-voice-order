"""CPU audition only: measure first playable chunk and total generation separately.

No microphone, external service, order mutation, or default profile changes.
This is not a streaming integration into the production HTTP/WAV contract.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import uuid

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from tts_backends import pcm_wav

TEXT = '안내 말씀 드리겠습니다. 화면에서 주문하실 메뉴를 선택해 주세요.'


def cpu_session(path, threads):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.log_severity_level = 3
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    options.add_session_config_entry('session.inter_op.allow_spinning', '0')
    return ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])


class Ppaso:
    voices = ['KR-female']
    rate = 22050
    kind = 'sentence'
    note = '한국어 여성 단일 화자. 속도 우선 모델로 기계적인 음색이 남을 수 있음.'

    def __init__(self, threads):
        directory = ROOT / '.models/ppaso-tts'
        sys.path.insert(0, str(directory / 'example'))
        import ppaso_tts

        class BoundedCPU(ppaso_tts._ONNXBackend):
            def __init__(self, model_dir, device='cpu'):
                self.sessions = {name: cpu_session(model_dir / 'onnx' / f'{name}.onnx', threads)
                                 for name in ('text_encoder', 'variance', 'acoustic', 'vocoder')}

        ppaso_tts._ONNXBackend = BoundedCPU
        self.model = ppaso_tts.PpasoTTS(directory, backend='onnx', device='cpu')

    def generate(self, text, voice, emit):
        # Sentence-level emission, not sub-word streaming. Same sentence split for all trials.
        for sentence in re.split(r'(?<=[.!?])\s+', text):
            if sentence.strip():
                emit(self.model.synthesize(sentence))
        return False


class Moss:
    voices = ['Ava', 'Bella']
    kind = 'audio_frames'
    note = '공식 제공 여성 화자로 한국어 합성 비교. 한국어 전용 화자가 아니며 배포 전 음색 권리 확인 필요.'

    def __init__(self, threads):
        import sentencepiece as spm
        sys.path.insert(0, str(ROOT / '.runtimes/moss-onnx-source'))
        from ort_cpu_runtime import OrtCpuRuntime

        class BoundedCPU(OrtCpuRuntime):
            def _session(self, path):
                return cpu_session(path, self.thread_count)

        self.model = BoundedCPU(ROOT / '.models/moss-tts', thread_count=threads,
                               max_new_frames=250, sample_mode='fixed', execution_provider='cpu')
        directory = ROOT / '.models/moss-tts/MOSS-TTS-Nano-100M-ONNX'
        self.tokenizer = spm.SentencePieceProcessor(model_file=str(directory / 'tokenizer.model'))
        self.rate = int(self.model.codec_meta['codec_config']['sample_rate'])
        self.voices_by_name = {item['voice']: item for item in self.model.list_builtin_voices()}

    def generate(self, text, voice, emit):
        self.model.rng = np.random.default_rng(1234)
        self.model.codec_streaming_session.reset()
        tokens = self.tokenizer.encode(text, out_type=int)
        rows = self.model.build_voice_clone_request_rows(self.voices_by_name[voice]['prompt_audio_codes'], tokens)

        def on_frame(_frames, _index, frame):
            decoded = self.model.codec_streaming_session.run_frames([frame])
            if decoded is not None:
                audio, length = decoded
                # Upstream output is [batch, channels, samples]; mono kiosk comparison.
                if length > 0:
                    value = np.asarray(audio, dtype=np.float32)
                    if value.ndim != 3 or value.shape[0] != 1:
                        raise ValueError(f'Unexpected MOSS audio shape: {value.shape}')
                    emit(value[0, :, :length].mean(axis=0))

        frames = self.model.generate_audio_frames(rows, on_frame=on_frame)
        return len(frames) >= 250


class Audio8:
    voices = ['default']
    kind = 'full_utterance'
    note = ('Audio8 0.1B INT8 공식 기본 참조 음색(중국어 참조). 한국어 안내 적합성은 청취 확인 필요. '
            '전체 합성 방식으로 첫 조각 시간은 전체 합성 시간과 같음. 개인 음성 복제 없음.')

    def __init__(self, threads):
        sys.path.insert(0, str(ROOT / '.runtimes/audio8-source'))
        from arktts_runtime import runtime
        # Same ONNX thread/spinning policy as the Ppaso benchmark.
        runtime._session = lambda path, threads=None: cpu_session(path, threads or 4)
        directory = ROOT / '.models/audio8-0.1b-int8'
        self.model = runtime.ArkTtsRuntime(directory, directory / 'voices', threads=threads)
        self.rate = int(self.model.manifest['sample_rate'])

    def generate(self, text, voice, emit):
        started = time.perf_counter()
        frames = list(self.model.iter_codes(text=text, voice=voice, max_new_tokens=320, seed=42))
        if not frames:
            raise ValueError('Audio8 generated no codec frames')
        codes = np.stack(frames, axis=1)
        code_done = time.perf_counter()
        audio = self.model.decode_codes(codes)
        self.last_metrics = dict(codes_s=round(code_done - started, 3),
                                 waveform_s=round(time.perf_counter() - code_done, 3))
        emit(audio)
        return codes.shape[1] >= 320


class Audio8Stream(Audio8):
    kind = 'audio_frames'
    note = ('Audio8 0.1B INT8 공식 기본 참조 음색 / 12프레임 스트리밍. '
            '첫 조각은 실제 장치 재생 시작 시간이 아님. 기본 모델 설정 변경 없음.')

    def generate(self, text, voice, emit):
        truncated = False
        for result in self.model.stream(chunk_frames=12, text=text, voice=voice,
                                        max_new_tokens=320, seed=42):
            if result['type'] == 'audio_chunk':
                emit(result['audio'])
            elif result['type'] == 'complete':
                truncated = result['codes'].shape[1] >= 320
        return truncated


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', choices=['ppaso', 'moss', 'audio8', 'audio8-stream'], required=True)
    parser.add_argument('--threads', type=int, choices=[1, 2, 4], default=4)
    parser.add_argument('--trials', type=int, choices=[1, 2, 3], default=3)
    parser.add_argument('--voices', nargs='+', choices=['Ava', 'Bella', 'Yuewen'])
    args = parser.parse_args()
    directory = ROOT / 'data/tts-candidates'
    directory.mkdir(parents=True, exist_ok=True)
    # Bound even a native graph hang. This is a disposable benchmark process.
    watchdog = threading.Timer(300, lambda: os._exit(124))
    watchdog.daemon = True
    watchdog.start()
    started = time.perf_counter()
    model = {'ppaso': Ppaso, 'moss': Moss, 'audio8': Audio8, 'audio8-stream': Audio8Stream}[args.model](args.threads)
    if args.voices:
        if args.model != 'moss':
            raise ValueError('Named voices are only supported by MOSS')
        model.voices = args.voices
    load_s = time.perf_counter() - started
    run_id = uuid.uuid4().hex
    print(json.dumps({'ready': args.model, 'load_s': round(load_s, 3)}), flush=True)
    try:
        for voice in model.voices:
            for trial in range(args.trials):
                chunks, emissions = [], []
                start = time.perf_counter()

                def emit(audio):
                    samples = np.asarray(audio, dtype=np.float32)
                    if samples.ndim != 1 or not len(samples) or not np.isfinite(samples).all():
                        raise ValueError('Invalid candidate audio')
                    chunks.append(samples.copy())
                    emissions.append((time.perf_counter() - start, len(samples)))

                truncated = model.generate(TEXT, voice, emit)
                elapsed = time.perf_counter() - start
                if elapsed > 300:
                    raise TimeoutError('Measurement exceeded budget; do not publish an invalid timing')
                if not chunks:
                    raise ValueError('Candidate generated no playable audio')
                samples = np.concatenate(chunks)
                prior_duration, continuous_start = 0., 0.
                for emitted_at, length in emissions:
                    continuous_start = max(continuous_start, emitted_at - prior_duration)
                    prior_duration += length / model.rate
                file = directory / f'{time.strftime("%Y%m%d-%H%M%S")}-{args.model}-{voice}-{uuid.uuid4().hex[:6]}.wav'
                with file.open('xb') as output:
                    output.write(pcm_wav(samples, model.rate))
                result = dict(file=str(file), model=args.model, voice=voice, text=TEXT, trial=trial, run_id=run_id,
                    threads=args.threads, warm=trial > 0, sample_rate=model.rate, load_s=round(load_s, 3),
                    duration_s=round(len(samples) / model.rate, 3), generation_s=round(elapsed, 3),
                    first_chunk_s=round(emissions[0][0], 3), continuous_start_s=round(continuous_start, 3),
                    rtf=round(elapsed / (len(samples) / model.rate), 3), chunk_count=len(chunks),
                    chunk_mode=model.kind, truncated=truncated,
                    note=model.note + (f" 원래 화자 분류: {model.voices_by_name[voice]['group']}" if args.model == 'moss' else ''),
                    stages=getattr(model, 'last_metrics', {}),
                    timing_scope='engine-only; excludes process launch, transport and device playback')
                file.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
                print(json.dumps(result, ensure_ascii=True), flush=True)
    finally:
        watchdog.cancel()


if __name__ == '__main__':
    main()
