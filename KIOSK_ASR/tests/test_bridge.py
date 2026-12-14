import threading
from copy import deepcopy

from kiosk_asr.clerk import Bridge


class API:
    def __init__(self):
        self.calls = []
        self.reply = {"sessionId": "session", "ended": False, "signals": [],
                      "question": {"id": "question", "audio": {}, "delivered": False}}

    def call(self, path, body=None):
        self.calls.append((path, body))
        if path.endswith("/playback"):
            self.reply["question"]["delivered"] = True
        if path.endswith("/turns"):
            self.reply["ended"] = True
        return deepcopy(self.reply)


class Audio:
    def __init__(self, text="아이스 아메리카노 두 잔", cancel_during=None):
        self.text, self.cancel_during = text, cancel_during

    def play(self, audio, stop):
        if self.cancel_during == "play":
            stop.set()
            return False
        return True

    def record(self, stop):
        if self.cancel_during == "record":
            stop.set()
        return self.text


def test_final_text_only_after_playback():
    api = API()
    Bridge(api, Audio()).run(threading.Event())
    assert [p for p, _ in api.calls] == ["/v1/sessions", "/v1/sessions/session/playback", "/v1/sessions/session/turns"]
    body = api.calls[-1][1]
    assert body["text"] == "아이스 아메리카노 두 잔"
    assert body["questionId"] == "question"
    assert "audio" not in body


def test_monitor_projects_text_state_without_audio_or_credentials():
    api, events = API(), []
    api.reply.update(state={"phase": "category", "cart": []}, provider="mock", token="do-not-log")
    api.reply["question"].update(text="메뉴를 선택하세요", audio={"base64": "do-not-log-audio"})
    Bridge(api, Audio(), events.append).run(threading.Event())
    requests = [e for e in events if e["event"] == "clerk_request"]
    assert requests[-1]["text"] == "아이스 아메리카노 두 잔"
    responses = [e for e in events if e["event"] == "clerk_response"]
    assert responses[-1]["state"]["phase"] == "category"
    assert responses[0]["question"]["text"] == "메뉴를 선택하세요"
    import json
    assert "do-not-log" not in json.dumps(events)
    assert "audio" not in responses[0]["question"]


def test_silence_is_not_consent():
    api = API()
    Bridge(api, Audio(text=None)).run(threading.Event())
    assert api.calls[-1][1]["text"] == ""


def test_session_owns_one_capture_context_including_cancel():
    from contextlib import contextmanager
    class PersistentAudio(Audio):
        opened = closed = 0

        @contextmanager
        def capture(self):
            self.opened += 1
            try:
                yield self
            finally:
                self.closed += 1
    audio = PersistentAudio(cancel_during="record")
    api = API()
    Bridge(api, audio).run(threading.Event())
    assert audio.opened == audio.closed == 1
    assert not any(path.endswith("/turns") for path, _ in api.calls)


def test_cancel_drops_late_transcript():
    api = API()
    Bridge(api, Audio(cancel_during="record")).run(threading.Event())
    assert not any(p.endswith("/turns") for p, _ in api.calls)
    assert api.calls[-1][0].endswith("/reset")


def test_cancel_does_not_ack_unplayed_audio():
    api = API()
    Bridge(api, Audio(cancel_during="play")).run(threading.Event())
    assert not any(p.endswith("/playback") or p.endswith("/turns") for p, _ in api.calls)


def test_capture_failure_does_not_send_a_partial_order():
    class BrokenAudio(Audio):
        def record(self, stop):
            raise RuntimeError("audio_overflow")
    api = API()
    bridge = Bridge(api, BrokenAudio())
    bridge.run(threading.Event())
    assert bridge.state["phase"] == "error"
    assert not any(p.endswith("/turns") for p, _ in api.calls)


def test_reset_during_session_creation_cleans_up_created_session():
    stop = threading.Event()
    class SlowStart(API):
        def call(self, path, body=None):
            reply = super().call(path, body)
            if path == "/v1/sessions":
                stop.set()
            return reply
    api = SlowStart()
    Bridge(api, Audio()).run(stop)
    assert [p for p, _ in api.calls] == ["/v1/sessions", "/v1/sessions/session/reset"]


def test_retry_preserves_request_body_and_id(monkeypatch):
    import io
    import json
    import urllib.error
    from kiosk_asr.clerk import ServerAPI
    requests = []
    def open_request(req, timeout):
        requests.append(req.data)
        if len(requests) == 1:
            raise urllib.error.HTTPError(req.full_url, 503, "unavailable", {},
                                         io.BytesIO(b'{"error":{"code":"busy"}}'))
        return io.BytesIO(b'{"ok":true}')
    monkeypatch.setattr("urllib.request.urlopen", open_request)
    monkeypatch.setattr("kiosk_asr.clerk.time.sleep", lambda _: None)
    api = ServerAPI("http://127.0.0.1:1", "test", "not-a-real-token")
    assert api.call("/turns", {"requestId": "same", "text": "포장"}) == {"ok": True}
    assert requests[0] == requests[1]
    assert json.loads(requests[1])["requestId"] == "same"


def test_barge_in_ack_is_distinct_and_transcript_is_submitted_only_once():
    class TimedAPI(API):
        def __init__(self):
            super().__init__()
            self.reply["question"]["inputWindow"] = {"afterMs": 1000, "preRollMs": 300}
        def call(self, path, body=None):
            result = super().call(path, body)
            if path.endswith("/playback"):
                self.reply["question"]["delivered"] = False
                self.reply["question"]["interrupted"] = True
                result = deepcopy(self.reply)
            if path.endswith("/turns"):
                self.reply["question"]["delivered"] = True
                result = deepcopy(self.reply)
            return result

    class TimedAudio(Audio):
        def play_and_record(self, question, stop, opened):
            opened()
            return {"status": "interrupted", "playedMs": 1000, "text": "포장"}
        def record(self, stop):
            raise AssertionError("already captured the answer")

    api, events = TimedAPI(), []
    Bridge(api, TimedAudio(), events.append).run(threading.Event())
    acks = [body for path, body in api.calls if path.endswith("/playback")]
    assert acks == [{"questionId": "question", "status": "interrupted", "playedMs": 1000}]
    turns = [body for path, body in api.calls if path.endswith("/turns")]
    assert len(turns) == 1 and turns[0]["text"] == "포장"
    assert any(e.get("phase") == "listening" for e in events)


def test_barge_in_cancel_discards_ack_and_transcript():
    class TimedAudio(Audio):
        def play_and_record(self, question, stop, opened):
            stop.set()
            return {"status": "interrupted", "playedMs": 1000, "text": "포장"}
    api = API()
    api.reply["question"]["inputWindow"] = {"afterMs": 1000}
    Bridge(api, TimedAudio()).run(threading.Event())
    assert not any(path.endswith(("/playback", "/turns")) for path, _ in api.calls)
    assert api.calls[-1][0].endswith("/reset")


class PaymentAPI(API):
    def __init__(self):
        super().__init__()
        self.reply['signals'] = [{'id': 'payment', 'type': 'payment.simulation_requested',
                                 'status': 'pending', 'remainingMs': 10000}]

    def call(self, path, body=None):
        super().call(path, body)
        if path.endswith('/result'):
            self.reply.update(ended=True, signals=[])
            self.reply['question'] = {'id': 'complete', 'audio': {}, 'delivered': False}
        return deepcopy(self.reply)


class PaymentStop(threading.Event):
    def __init__(self, api, cancel=False):
        super().__init__()
        self.api, self.cancel, self.waits = api, cancel, []

    def wait(self, timeout=None):
        assert self.api.calls[-1][0].endswith('/playback')
        self.waits.append(timeout)
        if self.cancel:
            self.set()
        return self.is_set()


def test_card_wait_starts_after_playback_and_completion_is_spoken():
    api = PaymentAPI()
    stop = PaymentStop(api)
    bridge = Bridge(api, Audio())
    bridge.run(stop)
    assert stop.waits == [10]
    assert bridge.state['phase'] == 'complete'
    assert api.calls[-1][1] == {'questionId': 'complete', 'status': 'played'}
    assert not any(path.endswith('/turns') for path, _ in api.calls)


def test_reset_during_card_wait_never_reports_payment_success():
    api = PaymentAPI()
    stop = PaymentStop(api, cancel=True)
    bridge = Bridge(api, Audio())
    bridge.run(stop)
    assert stop.waits == [10]
    assert not any(path.endswith('/result') for path, _ in api.calls)
    assert api.calls[-1][0].endswith('/reset')
    assert bridge.state['phase'] == 'idle'
