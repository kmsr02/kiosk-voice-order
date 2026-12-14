"""Read-only audition window: candidate files cannot change production voices."""
import json
import math
import statistics
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
import winsound

ROOT = Path(__file__).resolve().parents[1]


def read_record(path, audio_directory):
    if path.stat().st_size > 65536:
        raise ValueError('Oversized candidate metadata')
    value = json.loads(path.read_text(encoding='utf-8'))
    audio = Path(value['file']).resolve()
    if audio.parent != audio_directory.resolve() or audio != path.with_suffix('.wav').resolve() or not audio.is_file():
        raise ValueError('Audio must be paired with metadata inside the audition directory')
    for key in ('generation_s', 'duration_s', 'load_s'):
        number = value[key]
        if type(number) not in (int, float) or not math.isfinite(number) or number < 0:
            raise ValueError('Invalid measurement')
    for key in ('first_chunk_s', 'continuous_start_s', 'rtf'):
        number = value.get(key)
        if number is not None and (type(number) not in (int, float) or not math.isfinite(number) or number < 0):
            raise ValueError('Invalid optional measurement')
    if not isinstance(value['text'], str):
        raise ValueError('Invalid audition text')
    return value


def load_records():
    results, seen = [], set()
    previews = ROOT / 'data/tts-previews'
    for path in sorted(previews.glob('*F2*.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            value = read_record(path, previews)
            profile = value.get('profile', {})
            if profile.get('engine') != 'supertonic' or Path(profile.get('voice_path', '')).name != 'F2.json':
                continue
            value.update(model='Supertonic 3', voice='F2 · 보류', threads=4,
                         note='사용자가 비교 후보로 보류한 음성. 기본 적용하지 않음. 이전 전체 WAV 생성 측정.',
                         held=True)
            results.append(value)
            break
        except (OSError, ValueError, TypeError, KeyError):
            continue
    directory = ROOT / 'data/tts-candidates'
    measurements = []
    for path in sorted(directory.glob('*.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            value = read_record(path, directory)
            if value.get('measurement_valid') is False:
                continue
            measurements.append(value)
            key = (value['model'], value['voice'], value['threads'])
            if key in seen:
                continue
            seen.add(key)
            results.append(value)
        except (OSError, ValueError, TypeError, KeyError):
            continue
    for value in results:
        if value.get('run_id'):
            trials = [item for item in measurements if item.get('run_id') == value['run_id']
                      and item.get('warm') is True and not item.get('truncated')
                      and (item['model'], item['voice'], item['threads'], item['text']) ==
                          (value['model'], value['voice'], value['threads'], value['text'])]
            if trials:
                value['warm_median_s'] = statistics.median(item['generation_s'] for item in trials)
                value['warm_trials'] = len(trials)
    report = directory / 'asr-check.json'
    try:
        if report.is_file() and report.stat().st_size <= 65536:
            checks = json.loads(report.read_text(encoding='utf-8'))
            if isinstance(checks, list):
                by_file = {item['file']: item['transcription'] for item in checks
                           if isinstance(item, dict) and isinstance(item.get('file'), str)
                           and isinstance(item.get('transcription'), str)}
                for value in results:
                    value['asr_text'] = by_file.get(value['file'])
    except (OSError, ValueError, TypeError):
        pass
    return results


def comparison_text(records):
    valid = [x for x in records if x.get('warm_median_s') is not None and not x.get('truncated')]
    ppaso = next((x for x in valid if x['model'] == 'ppaso' and x['threads'] == 4), None)
    audio8 = next((x for x in valid if x['model'] == 'audio8' and x['threads'] == 4), None)
    if not ppaso or not audio8 or ppaso['text'] != audio8['text'] or ppaso['warm_median_s'] <= 0:
        return 'Audio8 / Ppaso: 같은 문장 · CPU 4스레드 반복 측정이 준비되면 중앙값을 비교합니다. F2는 보류 유지.'
    a, p = audio8['warm_median_s'], ppaso['warm_median_s']
    return (f'전체 합성 중앙값 · Audio8 {a:.3f}초 / Ppaso {p:.3f}초 · Audio8 소요 시간 {a / p:.1f}배\n'
            f'같은 문장 · CPU 4스레드 · 초기 1회 제외 · 각각 {audio8["warm_trials"]}/{ppaso["warm_trials"]}회 · F2 보류 유지')


class CandidateVoiceLab(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title('AI-Clerk · 저지연 음성 후보 비교')
        self.geometry('1060x680')
        self.minsize(800, 520)
        body = ttk.Frame(self, padding=18)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text='음색과 응답 속도 비교 · 기본 음성 변경 없음', font=('맑은 고딕', 16, 'bold')).pack(anchor='w')
        ttk.Label(body, text='첫 조각은 엔진 내부 준비 시간입니다. 실제 키오스크 재생 지연이 아니며, 초기 로딩은 별도입니다.',
                  wraplength=880).pack(anchor='w', pady=8)
        self.comparison = ttk.Label(body, text='', wraplength=1000, font=('맑은 고딕', 10, 'bold'))
        self.comparison.pack(anchor='w', pady=(0, 10))
        table_frame = ttk.Frame(body)
        table_frame.pack(fill='x')
        self.table = ttk.Treeview(table_frame, columns=('voice', 'first', 'total', 'rtf'), show='tree headings', height=8)
        for name, label, width in (('#0', '모델', 180), ('voice', '화자 / CPU 스레드', 205),
                                  ('first', '첫 조각', 105), ('total', '전체 합성(최근)', 125), ('rtf', 'RTF', 80)):
            self.table.heading(name, text=label)
            self.table.column(name, width=width)
        scroll = ttk.Scrollbar(table_frame, orient='vertical', command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.table.pack(side='left', fill='x', expand=True)
        self.table.bind('<<TreeviewSelect>>', self.select)
        row = ttk.Frame(body)
        row.pack(fill='x', pady=10)
        self.play = ttk.Button(row, text='선택한 음성 듣기', command=self.listen, state='disabled')
        self.play.pack(side='left')
        ttk.Button(row, text='재생 중지', command=lambda: winsound.PlaySound(None, 0)).pack(side='left', padx=8)
        ttk.Button(row, text='목록 새로고침', command=self.reload).pack(side='right')
        self.info = tk.Text(body, height=10, wrap='word', state='disabled', font=('맑은 고딕', 10))
        self.info.pack(fill='both', expand=True)
        ttk.Label(body, text='RTF가 1보다 크면 생성 속도가 재생 속도보다 느립니다. 첫 조각만 빠른 결과에 주의하세요.',
                  wraplength=880).pack(anchor='w', pady=(8, 0))
        self.records = []
        self.reload()
        self.protocol('WM_DELETE_WINDOW', self.close)

    def reload(self):
        winsound.PlaySound(None, 0)
        self.play.configure(state='disabled')
        self.records = load_records()
        self.comparison.configure(text=comparison_text(self.records))
        self.table.delete(*self.table.get_children())
        for index, value in enumerate(self.records):
            first = value.get('first_chunk_s')
            label = {'audio8': 'Audio8 · 전체 합성', 'audio8-stream': 'Audio8 · 스트리밍',
                     'ppaso': 'Ppaso'}.get(value['model'], str(value['model']))
            label += ' · 출력 잘림' if value.get('truncated') else ''
            self.table.insert('', 'end', iid=str(index), text=label, values=(
                f"{value['voice']} / {value.get('threads', '?')}",
                f'{first:.3f}초' if first is not None else '미측정',
                f"{value['generation_s']:.3f}초", value.get('rtf', '—')))
        if self.records:
            preferred = next((str(i) for i, value in enumerate(self.records)
                              if value['model'] == 'audio8' and value.get('threads') == 4), '0')
            self.table.selection_set(preferred)
            self.table.see(preferred)
            self.select()

    def select(self, _event=None):
        selected = self.table.selection()
        if not selected:
            return
        winsound.PlaySound(None, 0)
        value = self.records[int(selected[0])]
        self.play.configure(state='normal')
        median = value.get('warm_median_s')
        median_label = f'{median:.3f}' if median is not None else '미측정'
        note = (f"문장: {value['text']}\n\n{value.get('note', '')}\n\n"
                f"음성 길이: {value['duration_s']}초 / 초기 로딩: {value['load_s']}초\n"
                f"끊김 없이 시작하기 위한 이 측정상 최소 지연: {value.get('continuous_start_s', '미측정')}초\n"
                f"초기화 이후 반복 측정: {value.get('warm', '이전 측정')} / 잘림: {value.get('truncated', False)}\n"
                f"동일 실행 반복 합성 중앙값: {median_label}초 / {value.get('warm_trials', 0)}회\n"
                f"생성 단계별 시간: {value.get('stages') or '미측정'}\n"
                f"보조 음성 인식 결과: {value.get('asr_text') or '미검사'} (청취 평가를 대체하지 않음)\n"
                '스트리밍 재생은 아직 주문 서버에 적용하지 않았습니다.\n' + value['file'])
        self.info.configure(state='normal')
        self.info.delete('1.0', 'end')
        self.info.insert('1.0', note)
        self.info.configure(state='disabled')

    def listen(self):
        selected = self.table.selection()
        if selected:
            try:
                winsound.PlaySound(self.records[int(selected[0])]['file'], winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            except (OSError, RuntimeError):
                messagebox.showerror('재생 실패', '저장된 WAV와 Windows 기본 출력 장치를 확인하세요.', parent=self)

    def close(self):
        winsound.PlaySound(None, 0)
        self.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    root.withdraw()
    window = CandidateVoiceLab(root)
    def finish():
        window.close()
        root.destroy()
    window.protocol('WM_DELETE_WINDOW', finish)
    root.mainloop()
