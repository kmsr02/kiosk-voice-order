import json
import os
from pathlib import Path
import queue
import socket
import threading
import time
import uuid

import pytest

from kiosk_asr.clerk import Bridge, ServerAPI
from tools.asr_lab.clerk_process import ClerkProcess, health, local_endpoint


@pytest.mark.parametrize("url", ["https://127.0.0.1:8787", "http://example.com:8787",
                                "http://name:secret@localhost", "http://localhost/path",
                                "http://localhost?x=1", "http://localhost:99999"])
def test_launcher_refuses_remote_or_ambiguous_addresses(url):
    with pytest.raises(ValueError):
        local_endpoint(url)


def test_log_redaction_and_no_unowned_shutdown():
    manager = ClerkProcess(lambda _: None)
    manager.secrets = ["dummy-kiosk-secret"]
    safe = manager._safe('dummy-kiosk-secret sk-ant-abcdef Bearer abcdefgh')
    assert "dummy-kiosk-secret" not in safe and "sk-ant" not in safe and "abcdefgh" not in safe
    manager.stop()  # no PID scans or port-based kill


@pytest.fixture
def mock_server(tmp_path, monkeypatch, request):
    root = os.getenv("AI_CLERK_DIR")
    if not root:
        pytest.skip("Set AI_CLERK_DIR to test local AI-Clerk with MockProvider, no AI API")
    token = "integration-" + uuid.uuid4().hex
    monkeypatch.setenv("AI_PROVIDER", "mock")
    monkeypatch.setenv("KIOSK_TOKENS_JSON", json.dumps({"test": token}))
    env = tmp_path / "test server.env"
    env.write_text("AI_PROVIDER=mock\n", encoding="utf-8")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    events = queue.Queue()
    manager = ClerkProcess(events.put)
    try:
        manager.start(root, env, url, tts_profile=getattr(request, 'param', None))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            event = events.get(timeout=15)
            if event["event"] == "server_ready":
                break
            if event["event"] == "server_error":
                pytest.fail(str(event))
        else:
            pytest.fail("server not ready")
        yield manager, url, root, env, token
    finally:
        manager.stop()
        assert not manager.running


@pytest.mark.skipif(not os.getenv('ASR_MODEL_TESTS'), reason='Real Ppaso/Nemotron opt-in')
@pytest.mark.parametrize('mock_server', ['ppaso'], indirect=True)
def test_ppaso_http_audio_to_nemotron_and_back_to_clerk(mock_server):
    import base64
    import io
    import wave
    import numpy as np
    from kiosk_asr.pipeline import Config, Pipeline
    manager, url, _, _, token = mock_server
    assert manager.tts_profile == 'ppaso'
    api = ServerAPI(url, 'test', token, timeout=30)
    reply = api.call('/v1/sessions', {'requestId': str(uuid.uuid4())})
    assert not reply['question']['audioError']
    audio = reply['question']['audio']
    with wave.open(io.BytesIO(base64.b64decode(audio['base64'])), 'rb') as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (22050, 1, 2)
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float32) / 32768
    pipe = Pipeline(Config(Path('models'), denoiser='none'))
    try:
        pipe.reset(22050)
        finals = []
        for start in range(0, len(samples), 441):
            finals.extend(pipe.feed(samples[start:start + 441])[1])
        finals.extend(pipe.finish()[1])
        text = ' '.join(e['text'] for e in finals)
        assert text, 'Real Ppaso WAV must reach the real Nemotron recognizer'
    finally:
        pipe.close()
    path = f"/v1/sessions/{reply['sessionId']}"
    api.call(path + '/playback', {'questionId': reply['question']['id'], 'status': 'played'})
    result = api.call(path + '/turns', {'requestId': str(uuid.uuid4()),
                     'questionId': reply['question']['id'], 'text': text})
    assert result['question']['audio']['base64'].startswith('UklGR')
    assert not result['question']['audioError']
    api.call(path + '/reset', {})


def test_owned_server_lifecycle_and_existing_server_protection(mock_server):
    manager, url, root, env, token = mock_server
    assert health(url)["provider"] == "mock"
    outsider = ClerkProcess(lambda _: None)
    with pytest.raises(ValueError, match="포트"):
        outsider.start(root, env, url)
    outsider.stop()
    assert manager.running and health(url)["status"] == "ok"
    api = ServerAPI(url, "test", token, timeout=3)
    reply = api.call("/v1/sessions", {"requestId": str(uuid.uuid4())})
    assert reply["question"]["text"]
    api.call(f"/v1/sessions/{reply['sessionId']}/reset", {})


def wait_ready(events):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        event = events.get(timeout=15)
        if event['event'] == 'server_ready':
            return event
        if event['event'] == 'server_error':
            pytest.fail(str(event))
    pytest.fail('server not ready')


def test_occupied_port_chooses_free_port_and_restart_releases_owned_port(mock_server):
    original, occupied_url, root, env, _ = mock_server
    events = queue.Queue()
    manager = ClerkProcess(events.put)
    try:
        manager.start(root, env, occupied_url, auto_port=True)
        ready = wait_ready(events)
        assert manager.url != occupied_url and str(ready['port']) in manager.url
        assert health(manager.url)['status'] == 'ok'
        assert original.running and health(occupied_url)['status'] == 'ok'
        previous_pid = manager.process.pid
        chosen_url = manager.url
        manager.stop()
        with socket.socket() as probe:
            assert probe.connect_ex(('127.0.0.1', local_endpoint(chosen_url)[1])) != 0
        manager.start(root, env, chosen_url, auto_port=True)
        wait_ready(events)
        assert manager.process.pid != previous_pid
        assert health(manager.url)['status'] == 'ok'
    finally:
        manager.stop()
    assert original.running and health(occupied_url)['status'] == 'ok'


def test_stdin_eof_shuts_down_owned_server(mock_server):
    manager, url, *_ = mock_server
    manager.process.stdin.close()
    manager.process.wait(timeout=5)
    assert not manager.running
    with socket.socket() as probe:
        assert probe.connect_ex(('127.0.0.1', local_endpoint(url)[1])) != 0


@pytest.mark.skipif(os.name != 'nt', reason='Windows job lifetime')
def test_gui_process_death_kills_owned_children_and_grandchildren():
    import ctypes
    from ctypes import wintypes
    import subprocess
    import sys
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    owner = subprocess.Popen([sys.executable, '-u', str(Path(__file__).with_name('job_owner_helper.py'))],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    handles = []
    try:
        replies = queue.Queue()
        threading.Thread(target=lambda: replies.put(owner.stdout.readline()), daemon=True).start()
        ids = json.loads(replies.get(timeout=10))
        for pid in ids.values():
            handle = api.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE only, stable process identity
            assert handle
            handles.append(handle)
        owner.kill()  # Simulates closing a hung/crashed GUI, not graceful shutdown.
        owner.wait(timeout=5)
        assert all(api.WaitForSingleObject(handle, 5000) == 0 for handle in handles)
    finally:
        if owner.poll() is None:
            owner.kill()
        owner.communicate(timeout=5)
        for handle in handles:
            api.CloseHandle(handle)


def test_bridge_real_http_monitor_and_reset_without_devices(mock_server):
    _, url, _, _, token = mock_server
    stop, events = threading.Event(), []
    class Audio:
        count = 0
        def play(self, payload, cancel):
            return True  # MockProvider has no real TTS; no playback acknowledgement in production is skipped.
        def record(self, cancel):
            self.count += 1
            if self.count > 1:
                cancel.set()
            return "포장"
    Bridge(ServerAPI(url, "test", token, timeout=3), Audio(), events.append).run(stop)
    responses = [e for e in events if e["event"] == "clerk_response"]
    turn = next(e for e in responses if e["path"].endswith("/turns"))
    assert turn["state"]["phase"] == "category" and turn["state"]["orderType"] == "takeout"
    assert responses[-1]["path"].endswith("/reset")
    assert not any(e["event"] == "bridge_error" for e in events)
    assert token not in json.dumps(events)


@pytest.mark.skipif(not os.getenv("ASR_MODEL_TESTS"), reason="Native ASR opt-in")
def test_nemotron_text_to_real_clerk_http(mock_server):
    from kiosk_asr.audio import read_wav
    from kiosk_asr.pipeline import Config, Pipeline
    from kiosk_asr.models import MODEL_NAME
    samples, rate = read_wav(Path("models") / MODEL_NAME / "test_wavs/0.wav")
    pipe = Pipeline(Config(Path("models"), denoiser="none"))
    try:
        pipe.reset(rate)
        finals = []
        for start in range(0, len(samples), rate // 50):
            finals.extend(pipe.feed(samples[start:start + rate // 50])[1])
        finals.extend(pipe.finish()[1])
        text = " ".join(e["text"] for e in finals)
        assert text
    finally:
        pipe.close()
    _, url, _, _, token = mock_server
    api = ServerAPI(url, "test", token, timeout=3)
    reply = api.call("/v1/sessions", {"requestId": str(uuid.uuid4())})
    path = f"/v1/sessions/{reply['sessionId']}"
    api.call(path + "/playback", {"questionId": reply["question"]["id"], "status": "played"})
    result = api.call(path + "/turns", {"questionId": reply["question"]["id"],
                                       "requestId": str(uuid.uuid4()), "text": text})
    assert result["sessionId"] == reply["sessionId"] and result["question"]["text"]
    api.call(path + "/reset", {})



def test_host_cart_display_uses_server_catalog_prices(mock_server):
    _, url, _, _, token = mock_server
    api = ServerAPI(url, 'test', token, timeout=3)
    reply = api.call('/v1/sessions', {'requestId': str(uuid.uuid4())})
    path = f"/v1/sessions/{reply['sessionId']}"
    assert reply['state']['cartView'] == [] and reply['state']['total'] == 0
    for text in ['포장', '아이스 아메리카노 큰 사이즈 두 잔', '없어요']:
        api.call(path + '/playback', {'questionId': reply['question']['id'], 'status': 'played'})
        reply = api.call(path + '/turns', {'requestId': str(uuid.uuid4()), 'questionId': reply['question']['id'], 'text': text})
    assert reply['state']['total'] == 7000
    assert reply['state']['cartView'] == [{'lineId': reply['state']['cart'][0]['lineId'], 'name': '아메리카노', 'amount': 7000}]
    reply = api.call(path + '/reset', {})
    assert reply['state']['cartView'] == [] and reply['state']['total'] == 0
