from __future__ import annotations

import argparse
import gc
import json
import os
import signal
import sys
import threading
from pathlib import Path

from .models import download


def emit(event):
    # stdout contains JSON only. Diagnostics and model download messages are separate commands.
    print(json.dumps(event, ensure_ascii=False), flush=True)


def device(value):
    return int(value) if value.isdecimal() else value


def parser():
    p = argparse.ArgumentParser(description="USB handset -> denoising -> Korean ASR -> AI-Clerk")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("devices", help="List audio devices, without recording")
    dl = commands.add_parser("download", help="Fetch all public models")
    dl.add_argument("--models", type=Path, default=Path("models"))
    dl.add_argument("--asr", choices=["nemotron", "zipformer", "all"], default="nemotron")
    ctl = commands.add_parser("control", help="Send start/reset/state to the running bridge")
    ctl.add_argument("action", choices=["start", "reset", "state"])
    ctl.add_argument("--control-port", type=int, default=8790)
    for command in ("listen", "bridge", "file", "compare"):
        sub = commands.add_parser(command)
        sub.add_argument("--models", type=Path, default=Path("models"))
        sub.add_argument("--asr-profile", default="nemotron", help="nemotron, zipformer, or a model-profile JSON path")
        sub.add_argument("--denoiser", choices=["gtcrn", "dpdfnet", "none"], default="none")
        sub.add_argument("--threads", type=int, default=1)
        sub.add_argument("--gain-db", type=float, default=0)
        sub.add_argument("--vad-threshold", type=float, default=.5)
        sub.add_argument("--silence-ms", type=int, default=700)
        sub.add_argument("--max-speech-seconds", type=float, default=20)
        sub.add_argument("--beam", action="store_true")
        sub.add_argument("--record-dir", type=Path, help="Opt-in raw/clean WAV and transcript saving")
        if command in {"file", "compare"}:
            sub.add_argument("wav", type=Path, help="16-bit PCM WAV; mono or stereo")
        else:
            sub.add_argument("--input-device", type=device, required=True, help="Exact ID or unambiguous USB device name")
            sub.add_argument("--sample-rate", type=int, help="Default: device native rate; resampled continuously")
            sub.add_argument("--wait-seconds", type=float, default=10)
            sub.add_argument("--level-meter", action="store_true")
        if command == "bridge":
            sub.add_argument("--output-device", type=device, required=True)
            sub.add_argument("--server", default=os.getenv("CLERK_SERVER_URL", "http://127.0.0.1:8787"))
            sub.add_argument("--kiosk", default=os.getenv("KIOSK_ID", "demo-kiosk"))
            sub.add_argument("--clerk-env", type=Path, help="Read kiosk token from AI-Clerk .env; no AI API key is used here")
            sub.add_argument("--control-port", type=int, default=8790)
            sub.add_argument("--start", action="store_true", help="Begin session immediately instead of awaiting /start")
    return p


def config(args, mode=None):
    from .pipeline import Config
    return Config(models=args.models.resolve(), denoiser=mode or args.denoiser, threads=args.threads,
                  gain_db=args.gain_db, vad_threshold=args.vad_threshold, silence_s=args.silence_ms / 1000,
                  max_speech_s=args.max_speech_seconds, beam=args.beam, asr_profile=args.asr_profile)


def file_run(args):
    from .audio import Recording, read_wav
    from .pipeline import Pipeline
    samples, rate = read_wav(args.wav)
    summaries = []
    modes = ["none", "gtcrn", "dpdfnet"] if args.command == "compare" else [args.denoiser]
    for mode in modes:
        pipe = Pipeline(config(args, mode), lambda e: emit({**e, "denoiser": mode}))
        pipe.reset(rate)
        recording = Recording(args.record_dir, rate, mode)
        finals = []
        try:
            for start in range(0, len(samples), rate // 50):
                raw = samples[start:start + rate // 50]
                clean, events = pipe.feed(raw)
                recording.write(raw, clean)
                finals.extend(events)
            clean, events = pipe.finish()
            recording.write(clean=clean)
            finals.extend(events)
            summary = {"event": "file_result", "denoiser": mode, "text": " ".join(e["text"] for e in finals),
                       **pipe.metrics(), **pipe.asr_metadata()}
            summaries.append(summary)
            emit(summary)
        finally:
            try:
                recording.close({"denoiser": mode, "finals": finals, **pipe.metrics(), **pipe.asr_metadata()})
            finally:
                pipe.close()
        del pipe
        gc.collect()
    return summaries


def kiosk_token(args):
    token = os.getenv("KIOSK_API_TOKEN")
    if not token and args.clerk_env:
        from dotenv import dotenv_values
        if not args.clerk_env.is_file():
            raise ValueError("AI-Clerk env file not found")
        values = dotenv_values(args.clerk_env, interpolate=False)
        try:
            tokens = json.loads(values.get("KIOSK_TOKENS_JSON") or "{}")
            token = tokens.get(args.kiosk)
        except (ValueError, AttributeError):
            raise ValueError("Invalid KIOSK_TOKENS_JSON in AI-Clerk env file") from None
    if not isinstance(token, str) or len(token) < 16:
        raise ValueError("Set KIOSK_API_TOKEN or --clerk-env with a matching kiosk ID")
    return token


def main(argv=None):
    args = parser().parse_args(argv)
    pipe = None
    bridge = None
    try:
        if args.command == "devices":
            import sounddevice as sd
            print(sd.query_devices())
            return 0
        if args.command == "download":
            download(args.models.resolve(), args.asr)
            return 0
        if args.command == "control":
            from .clerk import ServerAPI
            token = os.getenv("KIOSK_CONTROL_TOKEN", "")
            if len(token) < 16:
                raise ValueError("Set KIOSK_CONTROL_TOKEN (16+ characters)")
            emit(ServerAPI(f"http://127.0.0.1:{args.control_port}", "local", token).call("/" + args.action, {}))
            return 0
        if args.command in {"file", "compare"}:
            file_run(args)
            return 0
        if not 1 <= args.wait_seconds <= 120:
            raise ValueError("wait-seconds must be 1..120")
        if args.command == "bridge":
            token = kiosk_token(args)
            control_token = os.getenv("KIOSK_CONTROL_TOKEN", "")
            if len(control_token) < 16:
                raise ValueError("Set KIOSK_CONTROL_TOKEN (16+ characters)")
        from .audio import Handset
        from .pipeline import Pipeline
        pipe = Pipeline(config(args), emit)
        audio = Handset(pipe, args.input_device, getattr(args, "output_device", None), args.sample_rate,
                        args.wait_seconds, args.record_dir, args.level_meter, emit)
        if args.command == "listen":
            stop = threading.Event()
            signal.signal(signal.SIGINT, lambda *_: stop.set())
            audio.listen(stop)
        else:
            from .clerk import Bridge, ServerAPI, control_server
            bridge = Bridge(ServerAPI(args.server, args.kiosk, token), audio, emit)
            server = control_server(bridge, control_token, args.control_port)
            if args.start:
                bridge.start()
            emit({"event": "bridge_ready", "control_port": args.control_port})
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                bridge.reset()
            finally:
                bridge.cancelled.set()
                server.server_close()
                if bridge.worker:
                    bridge.worker.join(timeout=95)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    finally:
        # Never free native handles while a timed-out worker could still use them.
        if pipe is not None and not (bridge and bridge.worker and bridge.worker.is_alive()):
            pipe.close()


if __name__ == "__main__":
    raise SystemExit(main())
