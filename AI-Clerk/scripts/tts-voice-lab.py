"""Standalone TTS audition/configuration UI, not part of the order server."""
from dataclasses import replace
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import winsound

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
from tts_backends import DEFAULT_PROFILE, load_profile
from korean_speech_text import NORMALIZATION_VERSION, normalize_korean_speech


class VoiceLab(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('AI-Clerk · 안내 목소리 선택')
        self.geometry('900x820')
        self.minsize(800, 720)
        self.events = queue.Queue()
        self.process = None
        self.audio = None
        self.busy = False
        self.validated = None
        self.closing = False
        # Audition the installed new model first, without changing the server profile.
        qwen_ready = ((ROOT / '.runtimes/qwen3-tts-0.2.9/qwen3_tts.dll').is_file() and
                      (ROOT / '.models/qwen3-tts-1.7b/qwen-talker-1.7b-customvoice-Q8_0.gguf').is_file() and
                      (ROOT / '.models/qwen3-tts-1.7b/qwen-tokenizer-12hz-Q8_0.gguf').is_file())
        self.profile_path = tk.StringVar(value=str(DEFAULT_PROFILE.with_name('qwen-sohee.json') if qwen_ready else DEFAULT_PROFILE))
        self.model_choice = tk.StringVar(value='고품질 한국어 · Qwen3 1.7B Sohee' if qwen_ready else '현재 기본 설정')
        self.presets = {'현재 기본 설정': DEFAULT_PROFILE,
                        '선택한 안내 음성 · Ppaso': DEFAULT_PROFILE.with_name('ppaso.json'),
                        'CPU 최적화 비교 · MeloTTS KR ONNX': DEFAULT_PROFILE.with_name('melo-kr-onnx.json'),
                        '빠른 안내 비교 · MeloTTS 한국어 KR': DEFAULT_PROFILE.with_name('melo-kr.json'),
                        '고품질 한국어 · Qwen3 1.7B Sohee': DEFAULT_PROFILE.with_name('qwen-sohee.json'),
                        '기존 경량 모델 · Supertonic F1': DEFAULT_PROFILE.with_name('supertonic-f1.json'),
                        '예전 음성 비교 · Piper': DEFAULT_PROFILE.with_name('piper-legacy.json')}
        for speaker in ('F2', 'F3', 'F4', 'F5'):
            self.presets[f'다른 여성 음성 {speaker} · 안내 비교'] = DEFAULT_PROFILE.with_name(f'supertonic-{speaker.lower()}.json')
        self.model_summary = tk.StringVar()
        self.voice = tk.StringVar(value='프로필 기본 목소리')
        self.custom_voice = None
        melo_ready = ((ROOT / '.runtimes/melo-python/Scripts/python.exe').is_file() and
                      (ROOT / '.models/melo-korean/nltk_data/corpora/cmudict.zip').is_file())
        if melo_ready:
            has_onnx = (ROOT / '.models/melo-korean/model.onnx').is_file()
            self.profile_path.set(str(DEFAULT_PROFILE.with_name('melo-kr-onnx.json' if has_onnx else 'melo-kr.json')))
            self.model_choice.set('CPU 최적화 비교 · MeloTTS KR ONNX' if has_onnx else '빠른 안내 비교 · MeloTTS 한국어 KR')
        self.status = tk.StringVar(value='Melo KR은 속도 우선 비교 후보입니다. 미리듣기는 첫 로딩을 포함하며, 서버에서는 모델을 유지합니다. 기본 적용 전까지 서버 설정은 유지됩니다.')
        if load_profile(DEFAULT_PROFILE).engine == 'ppaso':
            self.profile_path.set(str(DEFAULT_PROFILE))
            self.model_choice.set('현재 기본 설정')
            self.status.set('Ppaso가 기본 안내 음성입니다. F2는 보류 상태이며, 실제 수화기 체험은 KIOSK_ASR의 Start-Voice-Order-Test.cmd에서 시작합니다.')
        body = ttk.Frame(self, padding=20)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text='한국어 안내 목소리', font=('맑은 고딕', 19, 'bold')).pack(anchor='w')
        ttk.Label(body, textvariable=self.model_summary).pack(anchor='w', pady=8)
        self.model_combo = ttk.Combobox(body, textvariable=self.model_choice, values=list(self.presets), state='readonly')
        self.model_combo.pack(fill='x', pady=4)
        self.model_combo.bind('<<ComboboxSelected>>', self.pick_preset)
        row = ttk.Frame(body)
        row.pack(fill='x', pady=5)
        self.profile_entry = ttk.Entry(row, textvariable=self.profile_path, state='readonly')
        self.profile_entry.pack(side='left', fill='x', expand=True)
        self.load_button = ttk.Button(row, text='모델 프로필 불러오기', command=self.pick_profile)
        self.load_button.pack(side='right', padx=(8, 0))
        row = ttk.Frame(body)
        row.pack(fill='x', pady=8)
        self.combo = ttk.Combobox(row, textvariable=self.voice, state='readonly',
                                 values=['프로필 기본 목소리'] + [f'여성 F{i}' for i in range(1, 6)] + ['가져온 목소리 JSON'])
        self.combo.pack(side='left', fill='x', expand=True)
        self.voice_button = ttk.Button(row, text='목소리 JSON 가져오기', command=self.pick_voice)
        self.voice_button.pack(side='right', padx=(8, 0))
        ttk.Label(body, text='말투 지시 (Qwen 1.7B 전용 · 원하는 말투를 한국어 또는 영어로 입력)').pack(anchor='w', pady=(6, 3))
        self.instruction = tk.Text(body, height=3, wrap='word', font=('맑은 고딕', 10))
        self.instruction.pack(fill='x')
        ttk.Label(body, text='미리듣기 문장').pack(anchor='w', pady=(12, 4))
        self.text = tk.Text(body, height=5, wrap='word', font=('맑은 고딕', 12))
        self.text.pack(fill='x')
        self.text.insert('1.0', '안녕하세요. AI 주문 도우미입니다. 포장하시겠어요, 매장에서 드시겠어요?')
        buttons = ttk.Frame(body)
        buttons.pack(fill='x', pady=14)
        self.generate = ttk.Button(buttons, text='① 음성 생성', command=self.synthesize)
        self.generate.pack(side='left')
        self.play = ttk.Button(buttons, text='② 미리듣기', command=self.listen, state='disabled')
        self.play.pack(side='left', padx=6)
        ttk.Button(buttons, text='재생 중지', command=lambda: winsound.PlaySound(None, 0)).pack(side='left')
        self.recent = ttk.Button(buttons, text='이 설정의 최근 음성', command=self.load_recent)
        self.recent.pack(side='left', padx=6)
        self.apply_button = ttk.Button(buttons, text='③ 기본 안내로 적용', command=self.apply, state='disabled')
        self.apply_button.pack(side='right')
        ttk.Label(body, textvariable=self.status, wraplength=740).pack(anchor='w', pady=5)
        self.detail = tk.Text(body, height=6, state='disabled', wrap='word', font=('맑은 고딕', 10))
        ttk.Label(body, text='Melo: 한국어 KR 고정 음성 / Qwen: GGUF + 내장 화자 / Supertonic: ONNX + 목소리 JSON\n'
                  '다른 모델 계열의 파일은 전용 어댑터가 필요합니다. 실제 나이·직업이 보증된 목소리는 아닙니다.\n'
                  '적용 후 실행 중인 AI-Clerk 서버를 종료했다가 다시 시작하세요. 음성 파일은 data/tts-previews에 저장됩니다.',
                  wraplength=740).pack(side='bottom', anchor='w')
        self.detail.pack(fill='both', expand=True, pady=8)
        ttk.Button(body, text='새 모델 저지연 샘플 비교 · F2 보류 후보 포함', command=self.open_candidates).pack(anchor='w')
        self.sync_profile()
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.after(100, self.poll)
        self.after(150, lambda: self.load_recent(quiet=True))

    def open_candidates(self):
        from candidate_voice_lab import CandidateVoiceLab
        CandidateVoiceLab(self)

    def selected(self):
        profile = load_profile(self.profile_path.get())
        voice = self.voice.get()
        if profile.engine == 'qwen_cpp':
            if voice not in {'프로필 기본 목소리', '한국어 여성 Sohee'}:
                raise ValueError('선택한 모델에 맞는 목소리를 지정하세요.')
            return replace(profile, speaker='sohee' if voice == '한국어 여성 Sohee' else profile.speaker,
                           instruction=self.instruction.get('1.0', 'end').strip())
        if voice != '프로필 기본 목소리':
            if profile.engine != 'supertonic':
                raise ValueError('Piper 비교는 프로필 기본 목소리를 선택하세요.')
            path = self.custom_voice if voice == '가져온 목소리 JSON' else profile.model_path / 'voice_styles' / f'{voice.split()[-1]}.json'
            if not path:
                raise ValueError('먼저 목소리 JSON 파일을 선택하세요.')
            profile = replace(profile, voice_path=Path(path).resolve())
        return profile

    def sync_profile(self):
        profile = load_profile(self.profile_path.get())
        is_qwen = profile.engine == 'qwen_cpp'
        self.voice.set('프로필 기본 목소리')
        values = ['프로필 기본 목소리']
        if is_qwen:
            values += ['한국어 여성 Sohee']
        elif profile.engine == 'supertonic':
            values += [f'여성 F{i}' for i in range(1, 6)] + ['가져온 목소리 JSON']
        self.combo.configure(values=values)
        self.voice_button.configure(state='normal' if profile.engine == 'supertonic' else 'disabled')
        self.instruction.configure(state='normal')
        self.instruction.delete('1.0', 'end')
        self.instruction.insert('1.0', profile.instruction if is_qwen else '')
        self.instruction.configure(state='normal' if is_qwen else 'disabled')
        self.model_summary.set(profile.name + (' · CPU 고품질 비교용, 생성 대기 시간이 길 수 있습니다.' if is_qwen else ' · 비교용 목소리'))
        self.apply_button.configure(state='disabled')
        self.play.configure(state='disabled')
        self.audio = None
        self.validated = None

    def pick_preset(self, _event=None):
        self.profile_path.set(str(self.presets[self.model_choice.get()]))
        self.sync_profile()
        self.load_recent(quiet=True)

    def load_recent(self, quiet=False):
        if self.busy:
            return
        try:
            selected = self.selected().to_json()
            directory = (ROOT / 'data/tts-previews').resolve()
            for path in sorted(directory.glob('*.json'), key=lambda item: item.stat().st_mtime, reverse=True):
                try:
                    if path.stat().st_size > 65536:
                        continue
                    value = json.loads(path.read_text(encoding='utf-8'))
                    audio_path = Path(value['file']).resolve()
                    if value['profile'] != selected or audio_path.parent != directory or audio_path != path.with_suffix('.wav'):
                        continue
                    if not audio_path.is_file() or not isinstance(value['text'], str):
                        continue
                    spoken = normalize_korean_speech(value['text'])
                    if spoken != value['text'] and (value.get('normalization_version') != NORMALIZATION_VERSION
                                                   or value.get('spoken_text') != spoken):
                        continue  # An old numeric preview still contains the old pronunciation.
                    if not all(isinstance(value[key], (int, float)) for key in ('sample_rate', 'duration_s', 'generation_s')):
                        continue
                    self.text.delete('1.0', 'end')
                    self.text.insert('1.0', value['text'])
                    self.events.put(('ready', value))
                    return
                except (ValueError, KeyError, TypeError, OSError):
                    continue
            if not quiet:
                self.status.set('현재 설정과 발음 규칙에 맞는 음성이 없습니다. 새로 음성을 생성하세요.')
        except Exception as exc:
            if not quiet:
                messagebox.showerror('최근 음성 확인', str(exc))

    def pick_profile(self):
        path = filedialog.askopenfilename(initialdir=ROOT / 'server/tts_profiles', filetypes=[('TTS profile', '*.json')])
        if path:
            self.profile_path.set(path)
            self.model_choice.set('가져온 프로필')
            try:
                self.sync_profile()
            except Exception as exc:
                messagebox.showerror('프로필 확인', str(exc))

    def pick_voice(self):
        path = filedialog.askopenfilename(initialdir=ROOT / '.models/supertonic-3/voice_styles', filetypes=[('Compatible voice style', '*.json')])
        if path:
            self.custom_voice = Path(path)
            self.voice.set('가져온 목소리 JSON')

    def synthesize(self):
        if self.busy:
            return
        try:
            profile = self.selected()
            text = self.text.get('1.0', 'end').strip()
            if not 1 <= len(text) <= 1000:
                raise ValueError('문장은 1~1,000자로 입력하세요.')
        except Exception as exc:
            messagebox.showerror('설정 확인', str(exc))
            return
        winsound.PlaySound(None, 0)
        self.busy = True
        self.play.configure(state='disabled')
        self.apply_button.configure(state='disabled')
        for widget in (self.generate, self.combo, self.model_combo, self.load_button, self.voice_button, self.recent):
            widget.configure(state='disabled')
        self.instruction.configure(state='disabled')
        self.status.set('CPU에서 음성을 생성하고 있습니다…')
        request = {'profile': self.profile_path.get(), 'voice_path': str(profile.voice_path) if profile.engine == 'supertonic' else None,
                   'speaker': profile.speaker, 'instruction': profile.instruction, 'text': text}
        # Only OS necessities; never pass Claude credentials into the preview process.
        allowed = {'path', 'systemroot', 'windir', 'temp', 'tmp', 'userprofile', 'localappdata', 'appdata'}
        env = {k: v for k, v in os.environ.items() if k.lower() in allowed}
        env.update(PYTHONUTF8='1', HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
        def run():
            try:
                if self.closing:
                    raise RuntimeError('창을 닫는 중입니다.')
                self.process = subprocess.Popen([str(ROOT / '.venv-speech/Scripts/python.exe'), str(ROOT / 'scripts/tts-preview.py')],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding='utf-8', env=env, creationflags=subprocess.CREATE_NO_WINDOW)
                if self.closing:
                    self.process.terminate()
                output, _ = self.process.communicate(json.dumps(request) + '\n', timeout=300)
                value = json.loads(output)
                if self.process.returncode or 'error' in value:
                    raise ValueError(value.get('error', '음성 생성 실패'))
                self.events.put(('ready', value))
            except Exception as exc:
                if self.process and self.process.poll() is None:
                    self.process.kill()
                    self.process.communicate()
                self.events.put(('error', str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def listen(self):
        if self.audio and not self.busy:
            try:
                winsound.PlaySound(str(self.audio), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            except RuntimeError:
                self.status.set('재생 실패: Windows 기본 출력 장치와 WAV 파일을 확인하세요.')

    def apply(self):
        try:
            profile = self.selected()
            if self.validated != profile.to_json():
                raise ValueError('선택한 설정으로 먼저 음성을 생성하고 확인하세요.')
            if not messagebox.askyesno('기본 안내 변경', '이 설정을 AI-Clerk 기본 음성으로 저장할까요?\n실행 중인 서버는 자동 재시작하지 않습니다.'):
                return
            if profile.engine == 'qwen_cpp' and not messagebox.askyesno('CPU 지연 확인',
                    'Qwen은 이 PC에서 짧은 안내도 수십 초 걸릴 수 있습니다.\n긴 안내는 서버 제한 시간(기본 120초)을 넘길 수 있습니다.\n이 지연을 감수하고 실시간 안내의 기본 모델로 적용할까요?'):
                return
            value = profile.to_json()
            value['name'] = (f'{profile.model} · {profile.speaker}' if profile.engine == 'qwen_cpp' else
                             f'{profile.model} · KR' if profile.engine == 'melo' else
                             f'{profile.model if profile.engine == "supertonic" else "Piper"} · {profile.voice_path.stem if profile.voice_path else "legacy"}')
            for key in ('model_path', 'voice_path'):
                if value.get(key):
                    try:
                        value[key] = os.path.relpath(value[key], DEFAULT_PROFILE.parent).replace('\\', '/')
                    except ValueError:
                        pass
            # Preserve the previous non-secret profile, then atomically replace it.
            previous = DEFAULT_PROFILE.read_bytes()
            backup = DEFAULT_PROFILE.with_suffix('.json.previous')
            backup.write_bytes(previous)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=DEFAULT_PROFILE.parent, suffix='.tmp', delete=False) as out:
                    temporary = Path(out.name)
                    json.dump(value, out, ensure_ascii=False, indent=2)
                temporary.replace(DEFAULT_PROFILE)
            finally:
                if temporary:
                    temporary.unlink(missing_ok=True)
            self.status.set('기본 음성을 저장했습니다. 연동을 중지하고 AI-Clerk 서버를 재시작하세요. LOCAL_TTS_PROFILE 별도 지정 시 그 설정이 우선합니다.')
        except Exception as exc:
            messagebox.showerror('적용 실패', str(exc))

    def poll(self):
        try:
            kind, value = self.events.get_nowait()
        except queue.Empty:
            kind = None
        if kind:
            self.busy = False
            for widget in (self.generate, self.load_button, self.recent):
                widget.configure(state='normal')
            self.combo.configure(state='readonly')
            self.model_combo.configure(state='readonly')
            try:
                engine = load_profile(self.profile_path.get()).engine
            except Exception:
                engine = ''
            self.voice_button.configure(state='normal' if engine == 'supertonic' else 'disabled')
            self.instruction.configure(state='normal' if engine == 'qwen_cpp' else 'disabled')
            if kind == 'ready':
                self.audio = Path(value['file'])
                self.validated = value['profile']
                self.play.configure(state='normal')
                self.apply_button.configure(state='normal')
                self.status.set(f"생성 완료 · {value['sample_rate']:,} Hz · {value['duration_s']}초 음성 · 합성 {value['generation_s']}초 · 초기 로딩 {value.get('load_s', 0)}초")
                self.detail.configure(state='normal')
                self.detail.delete('1.0', 'end')
                self.detail.insert('end', str(self.audio) + '\n' + json.dumps(value['profile'], ensure_ascii=False, indent=2))
                self.detail.configure(state='disabled')
            else:
                self.status.set('오류: ' + value)
        if self.closing and not self.busy:
            self.destroy()
            return
        self.after(100, self.poll)

    def close(self):
        self.closing = True
        winsound.PlaySound(None, 0)
        if self.process and self.process.poll() is None:
            self.process.terminate()


if __name__ == '__main__':
    VoiceLab().mainloop()
