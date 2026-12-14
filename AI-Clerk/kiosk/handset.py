"""Headless Type-C audio bridge. Hardware sends POST /start or /reset locally."""
import argparse
import base64
import collections
import io
import json
import os
import queue
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ApiError(RuntimeError):
    def __init__(self, status, payload):
        super().__init__(payload.get('error', {}).get('message', str(payload)))
        self.status = status
        self.payload = payload


class ServerAPI:
    def __init__(self, base, kiosk_id, token):
        self.base = base.rstrip('/')
        self.headers = {'Content-Type': 'application/json', 'X-Kiosk-Id': kiosk_id,
                        'Authorization': 'Bearer ' + token}

    def call(self, path, body=None):
        # A retry sends the exact same requestId and body.
        data = None if body is None else json.dumps(body).encode()
        for attempt in range(3):
            try:
                req = urllib.request.Request(self.base + path, data=data, headers=self.headers)
                with urllib.request.urlopen(req, timeout=150) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                payload = json.loads(exc.read())
                if exc.code < 500 or attempt == 2:
                    raise ApiError(exc.code, payload) from exc
            except (urllib.error.URLError, TimeoutError):
                if attempt == 2:
                    raise
            time.sleep(0.5 * (attempt + 1))


class HandsetAudio:
    def __init__(self, args):
        import numpy as np
        import sounddevice as sd
        self.np, self.sd, self.args = np, sd, args

    def record(self, cancelled):
        """Energy VAD defaults are tunable. No stream is open during TTS playback."""
        np, sd, args = self.np, self.sd, self.args
        blocks = queue.Queue(maxsize=200)
        def capture(data, frames, timing, status):
            try:
                blocks.put_nowait(data.copy())
            except queue.Full:
                pass
        rate, block_ms = args.sample_rate, 20
        preroll = collections.deque(maxlen=15)
        frames, heard, silence_ms, voiced_ms, elapsed_ms = [], False, 0, 0, 0
        with sd.InputStream(samplerate=rate, channels=1, dtype='int16', device=args.input_device,
                            blocksize=int(rate * block_ms / 1000), callback=capture):
            while not cancelled.is_set():
                try:
                    block = blocks.get(timeout=0.2)
                except queue.Empty:
                    continue
                elapsed_ms += block_ms
                rms = float(np.sqrt(np.mean((block.astype(np.float32) / 32768.0) ** 2)))
                voiced = rms >= args.voice_threshold
                if not heard:
                    preroll.append(block)
                    if voiced:
                        heard = True
                        frames.extend(preroll)
                    elif elapsed_ms >= args.wait_ms:
                        return None
                else:
                    frames.append(block)
                if heard:
                    voiced_ms += block_ms if voiced else 0
                    silence_ms = 0 if voiced else silence_ms + block_ms
                    if silence_ms >= args.silence_ms or elapsed_ms >= args.max_utterance_ms:
                        break
        if cancelled.is_set() or voiced_ms < 200:
            return None
        output = io.BytesIO()
        with wave.open(output, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(np.concatenate(frames).astype('<i2').tobytes())
        return {'mimeType': 'audio/wav', 'base64': base64.b64encode(output.getvalue()).decode()}

    def play(self, audio, cancelled):
        if not audio or audio['mimeType'] != 'audio/wav':
            raise RuntimeError('서버의 WAV 음성이 없습니다. 서버의 음성 서비스와 API 키를 확인해 주세요.')
        with wave.open(io.BytesIO(base64.b64decode(audio['base64'])), 'rb') as wav:
            if wav.getsampwidth() != 2:
                raise RuntimeError('16-bit PCM WAV is required')
            with self.sd.RawOutputStream(samplerate=wav.getframerate(), channels=wav.getnchannels(),
                                         dtype='int16', device=self.args.output_device) as stream:
                while not cancelled.is_set():
                    data = wav.readframes(1024)
                    if not data:
                        return True
                    stream.write(data)
        return False


def log(kind, **fields):
    print(json.dumps({'event': kind, **fields}, ensure_ascii=False), flush=True)


class Bridge:
    def __init__(self, api, audio, staff_url=None, offline_audio=None):
        self.api, self.audio, self.staff_url = api, audio, staff_url
        self.offline_audio = offline_audio
        self.lock = threading.Lock()
        self.worker = None
        self.cancelled = threading.Event()
        self.session_id = None
        self.state = {'stage': 0, 'phase': 'idle'}

    def start(self):
        with self.lock:
            if self.worker and self.worker.is_alive():
                return {'accepted': False, 'reason': 'already_running', **self.state}
            self.cancelled = threading.Event()
            self.worker = threading.Thread(target=self.run, args=(self.cancelled,), daemon=True)
            self.worker.start()
        return {'accepted': True}

    def reset(self):
        with self.lock:
            self.cancelled.set()
            session_id = self.session_id
            self.state = {'stage': 0, 'phase': 'idle'}
        if session_id:
            self.api.call('/v1/sessions/' + session_id + '/reset', {})
        return {'accepted': True}

    def handle_signal(self, signal, session_id, cancelled):
        if cancelled.is_set() or signal['sessionId'] != session_id:
            return False
        # This log is the default kiosk-side demo signal sink; no employee message is sent here.
        log('kiosk.signal', type=signal['type'], signalId=signal['id'], payload=signal['payload'])
        if signal['type'] == 'staff.assistance_requested' and self.staff_url:
            req = urllib.request.Request(self.staff_url, data=json.dumps(signal).encode(),
                                         headers={'Content-Type': 'application/json', 'Idempotency-Key': signal['id']})
            with urllib.request.urlopen(req, timeout=10) as response:
                return 200 <= response.status < 300
        return True

    def run(self, cancelled):
        session_id = None
        played = set()
        try:
            reply = self.api.call('/v1/sessions', {'requestId': str(uuid.uuid4())})
            session_id = reply['sessionId']
            with self.lock:
                self.session_id = session_id
            path = '/v1/sessions/' + session_id
            if reply['provider'] != 'anthropic':
                raise RuntimeError('수화기 프로그램은 실제 음성용입니다. 모의 검증은 npm run demo를 사용하세요.')
            while not cancelled.is_set():
                with self.lock:
                    self.state = {'stage': reply['stage'], 'phase': reply['state']['phase'], 'sessionId': session_id}
                log('order.stage', **self.state)
                question = reply['question']
                if question and question['audioError']:
                    reply = self.api.call(path + '/speech', {'requestId': str(uuid.uuid4()), 'questionId': question['id']})
                    question = reply['question']
                    if question['audioError']:
                        raise RuntimeError('TTS 음성을 생성하지 못했습니다. 주문 상태는 서버에 남아 있습니다.')
                if question and question['id'] not in played and not question['delivered']:
                    if not self.audio.play(question['audio'], cancelled):
                        break
                    played.add(question['id'])
                    reply = self.api.call(path + '/playback', {'questionId': question['id'], 'status': 'played'})
                if cancelled.is_set():
                    break
                pending = next((s for s in reply['signals'] if s['status'] == 'pending'), None)
                if pending:
                    if pending['type']=='payment.simulation_requested':
                        delay=max(0,pending.get('remainingMs',10000))/1000
                        if cancelled.wait(delay):
                            break
                    try:
                        success = self.handle_signal(pending, session_id, cancelled)
                    except Exception:
                        success = False
                    if cancelled.is_set():
                        break
                    reply = self.api.call(path + '/signals/' + pending['id'] + '/result',
                                          {'requestId': str(uuid.uuid4()), 'status': 'completed' if success else 'failed'})
                    continue
                if reply['ended']:
                    break
                audio = self.audio.record(cancelled)
                if cancelled.is_set():
                    break
                body = {'requestId': str(uuid.uuid4()), 'questionId': reply['question']['id']}
                if audio:
                    body['audio'] = audio
                else:
                    # Silence asks again; it never becomes "yes".
                    body['text'] = ''
                reply = self.api.call(path + '/turns', body)
        except Exception as exc:
            if not cancelled.is_set():
                log('bridge.error', message=str(exc))
                if self.offline_audio:
                    try:
                        with open(self.offline_audio, 'rb') as file:
                            self.audio.play({'mimeType': 'audio/wav', 'base64': base64.b64encode(file.read()).decode()}, cancelled)
                    except Exception:
                        log('offline_audio.failed')
        finally:
            # A reset arriving while /start or an AI call was in flight also cancels that server session.
            if cancelled.is_set() and session_id:
                try:
                    self.api.call('/v1/sessions/' + session_id + '/reset', {})
                except Exception:
                    log('reset.delivery_failed', sessionId=session_id)


def control_server(bridge, token, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, data):
            raw = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            if self.headers.get('Origin') or not secrets.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token):
                return self.send(401, {'error': 'unauthorized'})
            if self.path not in ('/start', '/reset', '/state'):
                return self.send(404, {'error': 'not_found'})
            try:
                result = bridge.start() if self.path == '/start' else bridge.reset() if self.path == '/reset' else bridge.state
                self.send(200, result)
            except Exception:
                self.send(503, {'error': 'server_unavailable'})
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main():
    parser = argparse.ArgumentParser(description='AI Clerk headless handset bridge')
    parser.add_argument('--server', default=os.getenv('CLERK_SERVER_URL', 'http://127.0.0.1:8787'))
    parser.add_argument('--kiosk', default=os.getenv('KIOSK_ID', 'demo-kiosk'))
    parser.add_argument('--input-device', type=int)
    parser.add_argument('--output-device', type=int)
    parser.add_argument('--list-devices', action='store_true')
    parser.add_argument('--control-port', type=int, default=8790)
    parser.add_argument('--sample-rate', type=int, default=16000)
    parser.add_argument('--voice-threshold', type=float, default=0.015)
    parser.add_argument('--silence-ms', type=int, default=1000)
    parser.add_argument('--wait-ms', type=int, default=10000)
    parser.add_argument('--max-utterance-ms', type=int, default=30000)
    args = parser.parse_args()
    if args.list_devices:
        import sounddevice
        print(sounddevice.query_devices())
        return
    token = os.getenv('KIOSK_API_TOKEN')
    control_token = os.getenv('KIOSK_CONTROL_TOKEN')
    if not token or not control_token or len(control_token) < 16:
        parser.error('Set KIOSK_API_TOKEN and KIOSK_CONTROL_TOKEN (16+ characters) in the kiosk environment')
    if not (0 < args.voice_threshold < 1 and args.silence_ms >= 200 and args.wait_ms >= 1000 and args.max_utterance_ms >= 1000):
        parser.error('Invalid audio timing or threshold')
    bridge = Bridge(ServerAPI(args.server, args.kiosk, token), HandsetAudio(args),
                    os.getenv('STAFF_SIGNAL_URL'), os.getenv('OFFLINE_AUDIO_PATH'))
    server = control_server(bridge, control_token, args.control_port)
    log('bridge.ready', controlPort=args.control_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        bridge.reset()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
