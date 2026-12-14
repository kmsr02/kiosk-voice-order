"""Shared prompt/A-B playback: native-rate PCM16 with explicit channel mapping."""
import io
import wave

import numpy as np
import soxr


def decode_wav(data):
    with wave.open(io.BytesIO(data), 'rb') as source:
        rate, channels, frames = source.getframerate(), source.getnchannels(), source.getnframes()
        if source.getsampwidth() != 2 or source.getcomptype() != 'NONE':
            raise ValueError('16-bit PCM WAV만 재생할 수 있습니다.')
        if channels not in (1, 2) or not 8000 <= rate <= 96000 or not 0 < frames <= rate * 120:
            raise ValueError('유효한 2분 이하 모노/스테레오 WAV가 필요합니다.')
        raw = source.readframes(frames)
        if len(raw) != frames * channels * 2:
            raise ValueError('WAV 파일이 중간에 잘렸습니다.')
    return np.frombuffer(raw, dtype='<i2').reshape(-1, channels), rate


def prepare_output(source, rate, native, channels):
    """Convert the whole buffer before opening the device; preserve time/pitch."""
    x = source.astype(np.float32) / 32768
    if channels == 1:
        x = x.mean(axis=1, keepdims=True)
    elif x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    if rate != native:
        x = soxr.resample(x, rate, native)
    return np.ascontiguousarray(np.rint(np.clip(x, -1, 32767 / 32768) * 32768), dtype=np.int16)


def play_wav(data, output, stop, emit=lambda _: None, device_api=None, *, context=None):
    if stop.is_set():
        return False
    if device_api is None:
        import sounddevice as device_api
    source, rate = decode_wav(data)
    info = device_api.query_devices(output, 'output')
    native = int(info['default_samplerate'])
    channels = min(2, int(info['max_output_channels']))
    if not 8000 <= native <= 192000 or channels < 1:
        raise ValueError('유효한 출력 장치를 선택하세요.')
    host = device_api.query_hostapis(info['hostapi'])['name']
    settings = dict(device=output, channels=channels, samplerate=native, dtype='int16', latency='high')
    if 'WASAPI' in host:
        settings['extra_settings'] = device_api.WasapiSettings(auto_convert=True)
    pcm = prepare_output(source, rate, native, channels)
    duration = len(source) / rate
    details = context or {}
    emit({**details, 'event': 'playback_format', 'backend': 'device', 'output': output,
          'source_rate': rate, 'source_channels': source.shape[1], 'output_rate': native,
          'channels': channels, 'dtype': 'int16', 'host': host, 'latency': 'high',
          'duration_s': duration})
    if stop.is_set():
        return False
    with device_api.OutputStream(**settings) as stream:
        if abs(stream.samplerate - native) > 1:
            stream.abort()
            raise RuntimeError('출력 샘플레이트가 요청과 다릅니다. 출력 장치를 다시 선택하세요.')
        block = max(1, native // 10)
        for start in range(0, len(pcm), block):
            if stop.is_set():
                stream.abort()
                return False
            chunk = pcm[start:start + block]
            if stream.write(chunk):
                stream.abort()
                emit({**details, 'event': 'playback_fault', 'reason': 'underflow'})
                raise RuntimeError('안내 재생 데이터 공급이 끊겼습니다 (underflow). CPU 부하와 출력 장치를 확인하세요.')
            emit({**details, 'event': 'playback_progress', 'seconds': min(duration, (start + len(chunk)) / native),
                  'total_s': duration, 'position_estimated': True})
        if stop.is_set():
            stream.abort()
            return False
    # OutputStream's normal exit drains queued audio before playback is acknowledged.
    emit({**details, 'event': 'playback_complete', 'duration_s': duration})
    return not stop.is_set()
