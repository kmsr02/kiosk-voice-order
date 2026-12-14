"""Test the separate lab without opening a microphone or contacting AI-Clerk."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("asr_lab_app", ROOT / "tools/asr_lab/app.py")
lab = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lab)


@pytest.fixture(scope="module")
def native_window():
    if not os.getenv("ASR_GUI_TESTS"):
        pytest.skip("Set ASR_GUI_TESTS=1 to initialize the native Tk test window")
    window = lab.Lab(scan=False)
    window.withdraw()
    window.update_idletasks()
    yield window
    if window.process:
        window.process.kill()
        window.process.wait(timeout=10)
    for callback in window.tk.call("after", "info"):
        window.after_cancel(callback)
    window.destroy()


@pytest.fixture
def app(native_window, monkeypatch):
    window = native_window
    window.task.set("수화기 인식 테스트")
    window.gain.set("0")
    window.asr_profile.set(next(iter(lab.ASR_PROFILES)))
    window.beam.set(False)
    window.save_audio.set(False)
    window.play_backend.set(next(iter(lab.PLAYBACK)))
    window.search.set("")
    window.filter.set("중요 로그")
    window.logs.clear()
    window.results.clear()
    window.artifacts.clear()
    for tree in (window.result_tree, window.log_tree, window.compare_tree, window.record_tree):
        tree.delete(*tree.get_children())
    window.saw_error = False
    def fail_dialog(title, message, **kwargs):
        raise AssertionError(f"{title}: {message}")
    monkeypatch.setattr(lab.messagebox, "showerror", fail_dialog)
    yield window
    if window.process:
        window.process.kill()
        window.process.wait(timeout=10)
        window.process = None


def test_gui_start_stop_remain_visible_at_minimum_size(app):
    app.deiconify()
    app.geometry("1080x760")
    app.update()
    for button in (app.start_button, app.stop_button, app.footer):
        assert button.winfo_ismapped(), (app.winfo_geometry(), button.master.winfo_geometry(), button.winfo_geometry())
        assert button.winfo_rooty() + button.winfo_height() <= app.winfo_rooty() + app.winfo_height()
    app.withdraw()


def test_gui_validation_defaults_and_comparison_options(app):
    assert not app.save_audio.get()
    with pytest.raises(ValueError, match="입력 장치"):
        app.options()
    app.sample_wav()
    options = app.options()
    assert options["task"] == "compare"
    assert options["record_dir"] is None
    assert options["denoiser"] == "none"
    assert options["asr_profile"] == "nemotron"
    app.gain.set("nan")
    with pytest.raises(ValueError):
        app.options()


def test_gui_device_choice_filters_and_selection_survive_events(app):
    app.apply_devices([
        {"id": 2, "name": "Laptop", "host": "WASAPI", "inputs": 1, "outputs": 0},
        {"id": 17, "name": "Native Union POP Phone", "host": "Windows WASAPI", "inputs": 1, "outputs": 0},
        {"id": 16, "name": "Native Union POP Phone", "host": "Windows WASAPI", "inputs": 0, "outputs": 1},
    ])
    assert app.options()["input_device"] == 17
    app.handle_event({"event": "final", "text": "따뜻한 커피 주세요"})
    app.redraw_logs()
    first = app.log_tree.get_children()[0]
    app.log_tree.selection_set(first)
    app.handle_event({"event": "level", "raw": {"rms_dbfs": -30, "peak_dbfs": -10, "clipped": 0}})
    assert not app.log_dirty  # hidden high-frequency level must not redraw the table
    app.handle_event({"event": "error", "message": "audio_disconnected"})
    app.redraw_logs()
    assert app.log_tree.selection() == (first,)
    assert app.transcript.get("1.0", "end").strip() == "따뜻한 커피 주세요"
    app.filter.set("오류")
    assert len(app.log_tree.get_children()) == 1
    app.search.set("없는 오류")
    assert not app.log_tree.get_children()


def test_gui_result_limit_and_busy_controls(app):
    for i in range(505):
        app.handle_event({"event": "final", "text": str(i)})
    assert len(app.results) == len(app.result_tree.get_children()) == 500
    assert app.results[0]["text"] == "5"
    app.busy(True)
    assert str(app.input_combo["state"]) == "disabled"
    assert str(app.asr_combo["state"]) == "disabled"
    app.busy(False)
    assert str(app.input_combo["state"]) == "readonly"


def test_gui_model_switch_and_external_profile(app):
    app.sample_wav()
    app.asr_profile.set("Zipformer · 이전 모델")
    app.beam.set(True)
    assert app.options()["asr_profile"] == "zipformer"
    app.asr_profile.set("Nemotron 3.5 Q8 · 기본")
    with pytest.raises(ValueError, match="Beam"):
        app.options()
    app.beam.set(False)
    app.asr_profile.set("프로필 · nemotron-q8")
    assert Path(app.options()["asr_profile"]).name == "nemotron-q8.json"


def test_integration_window_projects_bridge_events_and_reopens(app):
    app.open_integration()
    window = app.integration
    window.update_idletasks()
    app.handle_event({"event": "clerk_request", "path": "/v1/sessions/s/turns", "text": "아이스 커피"})
    reply = {"event": "clerk_response", "sessionId": "test-session", "elapsed_ms": 123,
             "state": {"phase": "options", "cart": []}, "stage": 4,
             "question": {"id": "q1", "text": "크기를 골라주세요", "delivered": False}}
    app.handle_event(reply)
    app.handle_event(reply)  # playback acknowledgement must not duplicate the question
    conversation = window.conversation.get("1.0", "end")
    assert "아이스 커피" in conversation and conversation.count("크기를 골라주세요") == 1
    assert "test-session" in window.session.get() and "123" in window.latency.get()
    assert "options" in window.order.get("1.0", "end")
    window.withdraw()
    app.open_integration()
    assert app.integration is window
    assert window.shutdown()
    window.withdraw()


def test_customer_window_shows_real_transcript_question_and_cart(app, monkeypatch):
    app.open_customer()
    window = app.customer
    app.integration.item_names = {'americano': '아메리카노'}
    app.handle_event({'event': 'partial', 'text': '아메리카노 한 잔'})
    assert window.heard.get() == '아메리카노 한 잔'
    app.handle_event({'event': 'clerk_response', 'path': '/v1/sessions/s/turns', 'elapsed_ms': 123,
                     'question': {'id': 'q2', 'text': '추가 주문하시겠어요?'},
                     'state': {'cart': [{'itemId': 'americano', 'quantity': 1, 'temperature': 'ICE', 'size': 'regular'}]}})
    assert '추가 주문' in window.question.get()
    assert '아메리카노 × 1' in window.cart.get()
    app.handle_event({'event': 'bridge_state', 'phase': 'listening'})
    assert '듣고 있습니다' in window.phase.get()
    # Integration playback shares the renderer, not the A/B panel's version field.
    app.handle_event({'event': 'playback_progress', 'purpose': 'clerk_prompt', 'seconds': .1, 'total_s': 1})
    app.handle_event({'event': 'playback_format', 'purpose': 'clerk_prompt', 'source_rate': 22050,
                     'output_rate': 48000, 'channels': 2, 'dtype': 'int16'})
    assert 'playback_format' in app.integration.logs.get('1.0', 'end')
    window.geometry('900x720')
    app.update()
    for field in [window.begin, window.reset, window.reconnect, *window.fields]:
        assert field.winfo_ismapped()
        assert field.winfo_rooty() + field.winfo_height() <= window.winfo_rooty() + window.winfo_height()
    monkeypatch.setattr(app.integration, 'start_experience', lambda: None)
    window.start()  # no real microphone or paid API in GUI tests
    window.withdraw()


def test_customer_stop_cancels_queued_start(app, monkeypatch):
    app.open_customer()
    calls = []
    monkeypatch.setattr(app, 'start', lambda: calls.append('started'))
    monkeypatch.setattr(app, 'stop', lambda: None)
    window = app.integration
    window.pending_experience = True
    window.cancel_experience()
    window.events.put({'event': 'begin_ready', 'result': {'provider': 'mock'}})
    window.poll()
    assert not window.pending_experience
    assert not calls
    app.customer.withdraw()


def test_customer_one_click_restart_waits_for_worker_and_never_auto_orders(app, monkeypatch):
    from types import SimpleNamespace
    app.open_customer()
    ui = app.integration
    calls = []
    manager = SimpleNamespace(instance='old', url=app.server.get(), running=False,
                              _safe=lambda x: x, stop=lambda: calls.append('server_stop'))
    def start(*args, **kwargs):
        calls.append(('server_start', kwargs))
        manager.instance = 'new'
        manager.url = 'http://127.0.0.1:49152'
        ui.events.put({'event': 'server_ready', 'instance': 'new', 'tts': 'ppaso', 'provider': 'mock'})
    manager.start = start
    monkeypatch.setattr(ui, 'manager', manager)
    monkeypatch.setattr(app, 'stop', lambda: calls.append('worker_stop'))
    monkeypatch.setattr(app, 'start', lambda: calls.append('ORDER_MUST_NOT_START'))
    def background(operation, success):
        operation()
        ui.events.put({'event': success})
    monkeypatch.setattr(ui, 'background', background)
    monkeypatch.setattr(app, 'process', object())
    app.customer.reconnect.invoke()
    ui.poll()
    assert calls == ['worker_stop'] and ui.restarting
    monkeypatch.setattr(app, 'process', None)
    ui.poll()
    ui.poll()
    assert calls == ['worker_stop', 'server_stop', ('server_start', {'tts_profile': 'ppaso', 'auto_port': True})]
    assert not ui.restarting and app.server.get() == manager.url
    assert '초기화 완료' in app.customer.phase.get()
    ui.events.put({'event': 'server_exit', 'instance': 'old', 'returncode': 0})
    ui.poll()
    assert ui.experience_ready  # An old server cannot clear the new ready state.
    app.customer.withdraw()


def test_close_cancels_queued_restart_without_spawning_server(app, monkeypatch):
    app.open_customer()
    ui = app.integration
    calls = []
    monkeypatch.setattr(ui, '_restart_server', lambda: calls.append('must not restart'))
    monkeypatch.setattr(app, 'stop', lambda: None)
    ui.restart_connection()
    app.close()
    assert app.closing and not ui.restart_pending
    ui.poll()
    assert calls == []
    app.closing = False
    ui.restarting = False
    app.customer.withdraw()


def test_hung_worker_has_bounded_stop_without_blocking_ui(app, monkeypatch):
    from types import SimpleNamespace
    calls = []
    fake = SimpleNamespace(poll=lambda: None, terminate=lambda: calls.append('terminate_owned_worker'))
    monkeypatch.setattr(app, 'process', fake)
    app.stop_deadline = time.monotonic() - 1
    app.poll()
    assert calls == ['terminate_owned_worker'] and app.stop_deadline is None
    assert any(e['event'] == 'worker_forced_stop' for e in app.logs)
    monkeypatch.setattr(app, 'process', None)


@pytest.mark.skipif(not os.getenv("ASR_MODEL_TESTS"), reason="Native model opt-in")
def test_gui_to_real_worker_three_models(app, tmp_path):
    import hashlib
    app.sample_wav()
    app.save_audio.set(True)
    app.record_dir.set(str(tmp_path))
    app.start()
    assert app.process is not None
    deadline = time.monotonic() + 90
    while app.process is not None and time.monotonic() < deadline:
        app.update()
        time.sleep(.02)
    assert app.process is None, "Worker did not finish"
    assert not app.saw_error, list(app.logs)
    rows = [app.compare_tree.item(key, "values") for key in app.compare_tree.get_children()]
    assert [row[0] for row in rows] == ["none", "gtcrn", "dpdfnet"]
    assert all(row[3] for row in rows)
    assert len(app.artifacts) == 3
    for stem in app.artifacts.values():
        assert Path(stem + ".raw.wav").is_file()
        assert Path(stem + ".clean.wav").is_file()
        metadata = json.loads(Path(stem + ".json").read_text(encoding="utf-8"))
        assert metadata["completed"]
        assert metadata["gain_db"] == 0
        assert metadata["asr"]["engine"] == "nemo_cpp"
        assert metadata["source_file"] == str(Path(app.wav.get()).resolve())
        assert metadata["source_sha256"] == hashlib.sha256(Path(app.wav.get()).read_bytes()).hexdigest()
        from kiosk_asr.audio import read_wav
        import numpy as np
        original, original_rate = read_wav(app.wav.get())
        saved, saved_rate = read_wav(stem + ".raw.wav")
        assert original_rate == saved_rate
        np.testing.assert_array_equal(original, saved)


def test_worker_invalid_configuration_reports_structured_error():
    result = subprocess.run([sys.executable, str(ROOT / "tools/asr_lab/worker.py")],
                            input="{}\n", capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert result.returncode == 1
    assert json.loads(result.stdout)["event"] == "error"


@pytest.mark.skipif(not os.getenv("ASR_MODEL_TESTS"), reason="Native model opt-in")
def test_gui_cancel_worker_before_microphone(app):
    # File mode cannot open a microphone; cancellation during startup exercises IPC.
    app.sample_wav()
    app.start()
    app.stop()
    deadline = time.monotonic() + 30
    while app.process is not None and time.monotonic() < deadline:
        app.update()
        time.sleep(.02)
    assert app.process is None
    assert any(e.get("event") == "done" and e.get("cancelled") for e in app.logs)
    assert not app.saw_error


def test_gui_ab_inspection_and_layout(app, tmp_path):
    import wave
    import numpy as np
    stem = str(tmp_path / "paired")
    for version, gain in (("raw", .5), ("clean", .25)):
        with wave.open(stem + f".{version}.wav", "wb") as target:
            target.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            target.writeframes(np.full(1600, int(gain * 32768), dtype="<i2").tobytes())
    Path(stem + ".json").write_text(json.dumps({"text": "시험 문장", "denoiser": "gtcrn", "gain_db": 0}), encoding="utf-8")
    app.handle_event({"event": "artifact", "stem": stem, "denoiser": "gtcrn", "text": "시험 문장"})
    app.detail_tabs.select(3)
    app.deiconify()
    app.geometry("1080x760")
    deadline = time.monotonic() + 5
    while (not app.pair_data or app.pair_data["stem"] != stem) and time.monotonic() < deadline:
        app.update()
        time.sleep(.02)
    assert app.pair_data["raw"]["rms_dbfs"] == -6
    assert app.pair_data["clean"]["rms_dbfs"] == -12
    assert "시험 문장" in app.pair_title.get()
    assert not app.live_panels[0].winfo_manager()
    for canvas in app.pair_canvases.values():
        assert canvas.winfo_ismapped()
        assert canvas.winfo_rootx() + canvas.winfo_width() <= app.winfo_rootx() + app.winfo_width()
    app.detail_tabs.select(0)
    app.update()
    assert app.live_panels[0].winfo_manager() == "pack"
    app.withdraw()


def test_gui_ab_playback_uses_selected_pair_and_restores_controls(app, monkeypatch):
    from tools.asr_lab import comparison
    called = []
    def play(stem, versions, output, stop, emit, *, backend):
        called.append((stem, versions, output, backend))
        emit({"event": "playback_part", "version": "raw", "seconds": .1})
        emit({"event": "playback_progress", "version": "clean", "seconds": .1, "total_s": .1})
    monkeypatch.setattr(comparison, "play_pair", play)
    monkeypatch.setattr(app, "inspect_recording", lambda: None)
    app.apply_devices([{"id": 16, "name": "Native Union POP Phone", "host": "WASAPI", "inputs": 0, "outputs": 1}])
    key = app.add_recording({"stem": "paired", "text": "시험"})
    app.record_tree.selection_set(key)
    app.play_recording("both")
    deadline = time.monotonic() + 5
    while app.playing and time.monotonic() < deadline:
        app.update()
        time.sleep(.02)
    assert called == [("paired", ("raw", "clean"), None, "windows")]
    assert not app.playing
    assert str(app.start_button["state"]) == "normal"


def test_gui_compare_selected_original_starts_file_only_with_saved_audio(app, monkeypatch):
    monkeypatch.setattr(app, "inspect_recording", lambda: None)
    key = app.add_recording({"stem": "paired", "text": "시험"})
    app.record_tree.selection_set(key)
    calls = []
    monkeypatch.setattr(app, "start", lambda: calls.append((app.task.get(), app.wav.get(), app.save_audio.get())))
    app.compare_recording()
    assert calls == [("WAV 파일 3종 비교", "paired.raw.wav", True)]



def test_customer_chat_history_prices_completion_and_reset(app, monkeypatch):
    app.open_customer()
    window = app.customer
    window.clear_order()
    window.stopping = False
    app.integration.item_names = {'americano': '아메리카노'}
    response = {'event': 'clerk_response', 'sessionId': 'chat-ui', 'path': '/v1/sessions/chat-ui/turns',
                'stage': 6, 'question': {'id': 'chat-question', 'text': '카드로 결제할까요?'},
                'state': {'phase': 'more_order', 'cart': [{'lineId': 'line-1', 'itemId': 'americano',
                           'quantity': 2, 'temperature': 'ICE', 'size': 'large', 'requests': ['빨대 제외']}],
                          'cartView': [{'lineId': 'line-1', 'name': '아메리카노', 'amount': 7000}], 'total': 7000}}
    window.observe({'event': 'partial', 'text': '아이스 아메리'})
    assert not window.chat.messages  # Partial recognition stays in the live-input area.
    window.observe({'event': 'clerk_request', 'text': '아이스 아메리카노 두 잔 큰 사이즈 빨대 없이'})
    window.observe(response)
    window.observe({**response, 'path': '/v1/sessions/chat-ui/playback'})
    assert len(window.chat.messages) == 2
    assert window.chat.messages[0]['kind'] == 'user'
    assert '7,000원' in window.cart.get() and window.total.get() == '7,000원'
    assert '6단계' in window.stage.get()
    for index in range(8):
        window.chat.append('assistant', '창 크기가 바뀌어도 최신 안내를 보여 줍니다. ' * 4)
    window.geometry('900x720')
    app.update()
    assert window.chat.canvas.yview()[1] >= .99
    window.observe({**response, 'question': {'id': 'complete', 'text': '주문번호는 12번입니다.'},
                    'state': {**response['state'], 'phase': 'complete', 'orderNumber': 12}, 'ended': True})
    window.observe({'event': 'bridge_state', 'phase': 'complete'})
    window.refresh()
    assert '12번' in window.order_number.get()
    assert window.begin['text'] == '처음부터 다시 주문하기'
    monkeypatch.setattr(app.integration, 'start_experience', lambda: setattr(app.integration, 'pending_experience', True))
    window.start()
    assert not window.completed and window.total.get() == '0원'
    assert all('아메리카노' not in item['text'] for item in window.chat.messages)
    app.integration.pending_experience = False
    monkeypatch.setattr(app.integration, 'cancel_experience', lambda: None)
    window.stop()
    window.observe(response)  # A late reply cannot restore a cancelled order.
    assert window.total.get() == '0원' and not window.chat.messages
    window.stopping = False
    window.geometry('900x720')
    app.update()
    for field in [window.begin, window.reset, window.reconnect, *window.fields]:
        assert field.winfo_ismapped()
        assert field.winfo_rootx() + field.winfo_width() <= window.winfo_rootx() + window.winfo_width()
        if field is window.cart_field:
            assert field.winfo_height() >= 60
        assert field.winfo_rooty() + field.winfo_height() <= window.winfo_rooty() + window.winfo_height()
    window.withdraw()
