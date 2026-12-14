"""Chat-style voice test surface. Audio and sessions remain owned by ASR Lab."""
import tkinter as tk
from tkinter import ttk

BG = '#f3f6f4'
INK = '#19332c'
MUTED = '#65796e'
GREEN = '#205a47'
LINE = '#dce7df'
FONT = '맑은 고딕'
PHASE_TEXT = {
    'playing': '안내 중 · 입력이 열리면 말씀해 주세요',
    'listening': '듣고 있습니다 · 수화기에 말씀해 주세요',
    'processing': '말씀하신 내용을 처리하고 있습니다',
    'complete': '주문이 끝났습니다 · 다시 주문할 수 있습니다',
    'idle': '대기 중 · 음성 주문 시작을 눌러 주세요',
    'error': '연결을 확인해 주세요 · 상세 설정에서 로그를 확인할 수 있습니다',
}
STAGES = {1: '시작 · 이용 방법', 2: '메뉴 카테고리', 3: '메뉴 선택',
          4: '옵션 · 수량', 5: '장바구니 담기', 6: '장바구니 확인',
          7: '결제 동의 · 포인트', 8: '카드 결제'}
PHASE_STAGES = {'service': 1, 'category': 2, 'menu': 3, 'options': 4,
                'add_confirm': 5, 'more_order': 6, 'cart_review': 6,
                'points': 7, 'points_wait': 7, 'payment_wait': 8}


def cart_text(state, names):
    lines = []
    # Display prices only when the test host supplies its catalog-calculated view.
    priced = {item.get('lineId'): item for item in state.get('cartView', [])}
    for item in state.get('cart', []):
        if not isinstance(item, dict):
            continue
        view = priced.get(item.get('lineId'), {}) if item.get('lineId') else {}
        name = view.get('name') or names.get(item.get('itemId'), item.get('itemId') or '메뉴')
        options = [({'ICE': '아이스', 'HOT': '따뜻하게'}.get(item.get('temperature'), '')),
                   {'regular': '기본 크기', 'large': '큰 크기'}.get(item.get('size'), '')]
        options.extend(item.get('requests') or [])
        amount = view.get('amount')
        price = f' · {amount:,}원' if isinstance(amount, int) and amount >= 0 else ''
        lines.append(f"{name} × {item.get('quantity') or 1}{price}\n" + ' · '.join(x for x in options if x))
    return '\n\n'.join(lines) or '담긴 메뉴가 없습니다.'


def label(parent, text=None, variable=None, size=10, bold=False, color=INK, **kw):
    return tk.Label(parent, text=text, textvariable=variable, bg=parent['bg'], fg=color,
                    font=(FONT, size, 'bold' if bold else 'normal'), anchor='w', justify='left', **kw)


def button(parent, text, command, primary=False):
    return tk.Button(parent, text=text, command=command, bg=GREEN if primary else 'white',
                     fg='white' if primary else GREEN, activebackground='#e5eee8',
                     activeforeground=INK, disabledforeground='#8b9c92', font=(FONT, 10, 'bold'),
                     relief='flat', borderwidth=0, padx=15, pady=9, cursor='hand2',
                     highlightthickness=1, highlightbackground=LINE, highlightcolor='#83bda2')


def card(parent):
    return tk.Frame(parent, bg='white', highlightbackground=LINE, highlightthickness=1)


class ChatLog(tk.Frame):
    """Scrollable, width-aware bubbles; only submitted turns enter the history."""
    def __init__(self, parent):
        super().__init__(parent, bg='white')
        self.messages = []
        self.rows = []
        self.follow_latest = True
        self.canvas = tk.Canvas(self, bg='white', highlightthickness=0, width=420, height=230)
        scroll = ttk.Scrollbar(self, orient='vertical', command=self._scroll)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.inner = tk.Frame(self.canvas, bg='white')
        self.inner_id = self.canvas.create_window(0, 0, window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', self._content_size)
        self.canvas.bind('<Configure>', self._width)
        self.canvas.bind('<MouseWheel>', self._wheel)

    def _scroll(self, *args):
        self.canvas.yview(*args)
        self.follow_latest = self.canvas.yview()[1] >= .98

    def _wheel(self, event):
        self.canvas.yview_scroll(-int(event.delta / 120), 'units')
        self.follow_latest = self.canvas.yview()[1] >= .98
        return 'break'

    def _content_size(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        if self.follow_latest:
            self.canvas.yview_moveto(1)

    def _width(self, event):
        self.canvas.itemconfigure(self.inner_id, width=event.width)
        for _, bubble, item in self.rows:
            self._draw(bubble, item, event.width)
        if self.follow_latest:
            self.after_idle(lambda: self.canvas.yview_moveto(1) if self.winfo_exists() else None)

    def _draw(self, bubble, item, width):
        bubble.delete('all')
        user = item['kind'] == 'user'
        fill = '#1e5746' if user else '#f1f5f2'
        color = 'white' if user else INK
        wrap = max(130, int((width - 56) * .88) - 32)
        speaker = bubble.create_text(16, 11, text='나' if user else '주문 비서', anchor='nw',
                                     fill='#c2ddcf' if user else MUTED, font=(FONT, 9, 'bold'))
        text = bubble.create_text(16, 33, text=item['text'], anchor='nw', width=wrap,
                                  fill=color, font=(FONT, 11), justify='left')
        a, b = bubble.bbox(speaker), bubble.bbox(text)
        w, h = max(a[2], b[2]) + 16, b[3] + 13
        radius = 12
        points = [radius, 0, w-radius, 0, w, 0, w, radius, w, h-radius, w, h,
                  w-radius, h, radius, h, 0, h, 0, h-radius, 0, radius, 0, 0]
        shape = bubble.create_polygon(points, smooth=True, splinesteps=18, fill=fill, outline='')
        bubble.tag_lower(shape)
        bubble.configure(width=w, height=h)

    def append(self, kind, text):
        item = {'kind': kind, 'text': text}
        row = tk.Frame(self.inner, bg='white')
        row.pack(fill='x', padx=20, pady=(8, 8))
        bubble = tk.Canvas(row, bg='white', highlightthickness=0)
        bubble.pack(side='right' if kind == 'user' else 'left')
        bubble.bind('<MouseWheel>', self._wheel)
        row.bind('<MouseWheel>', self._wheel)
        self.messages.append(item)
        self.rows.append((row, bubble, item))
        self._draw(bubble, item, max(320, self.canvas.winfo_width()))
        if len(self.rows) > 200:
            self.rows.pop(0)[0].destroy()
            self.messages.pop(0)
        self.follow_latest = True
        self.update_idletasks()
        self.canvas.yview_moveto(1)

    def clear(self):
        for row, _, _ in self.rows:
            row.destroy()
        self.rows.clear()
        self.messages.clear()
        self.follow_latest = True
        self.canvas.yview_moveto(0)


class CustomerWindow(tk.Toplevel):
    def __init__(self, lab):
        super().__init__(lab)
        self.lab = lab
        self.completed = False
        self.session_id = None
        self.seen_questions = set()
        self.stopping = False
        self.refresh_id = None
        self.title('AI-Clerk · 수화기 음성 주문 체험')
        self.geometry('1160x860')
        self.minsize(900, 720)
        self.configure(bg=BG)
        self.protocol('WM_DELETE_WINDOW', self.finish)
        self.phase = tk.StringVar(value=PHASE_TEXT['idle'])
        self.question = tk.StringVar(value='수화기를 들고 음성으로 주문해 보세요.')
        self.heard = tk.StringVar(value='말씀하신 내용이 여기에 표시됩니다.')
        self.cart = tk.StringVar(value='담긴 메뉴가 없습니다.')
        self.total = tk.StringVar(value='0원')
        self.stage = tk.StringVar(value='주문 준비')
        self.order_number = tk.StringVar(value='음성 주문 시작을 눌러 주세요.')
        self.latency = tk.StringVar(value='응답 시간 —')
        self.audio_path = tk.StringVar(value='수화기로 말하면 주문 비서가 음성으로 답합니다.')
        body = tk.Frame(self, bg=BG, padx=24, pady=20)
        body.pack(fill='both', expand=True)
        header = tk.Frame(body, bg=BG)
        header.pack(fill='x', pady=(0, 12))
        titles = tk.Frame(header, bg=BG)
        titles.pack(side='left')
        label(titles, 'AI CLERK · 음성 주문 테스트', size=9, bold=True, color=MUTED).pack(anchor='w')
        label(titles, '음성으로 주문해 보세요', size=23, bold=True).pack(anchor='w', pady=(3, 3))
        label(titles, variable=self.audio_path, size=10, color=MUTED).pack(anchor='w')
        self.reset = button(header, '중지 / 처음으로', self.stop)
        self.reset.pack(side='right')
        notice = tk.Frame(body, bg='#eaf1eb', highlightbackground=LINE, highlightthickness=1, padx=13, pady=9)
        notice.pack(fill='x', pady=(0, 16))
        self.notice = label(notice, '수화기로 질문에 답해 주세요. 카드 안내 후 10초 뒤 주문번호를 안내합니다. 실제 결제·포인트 적립은 하지 않습니다.', color='#526b60', size=10)
        self.notice.pack(fill='x')
        notice.bind('<Configure>', lambda e: self.notice.configure(wraplength=max(200, e.width-30)))

        # Persistent footer keeps device selection and recovery available at minimum size.
        equipment = card(body)
        equipment.pack(side='bottom', fill='x', pady=(14, 0))
        devices = tk.Frame(equipment, bg='white', padx=14, pady=9)
        devices.pack(fill='x')
        devices.columnconfigure(0, weight=1, uniform='device')
        devices.columnconfigure(1, weight=1, uniform='device')
        label(devices, '마이크', size=9, color=MUTED).grid(row=0, column=0, sticky='w')
        label(devices, '안내 출력', size=9, color=MUTED).grid(row=0, column=1, sticky='w', padx=(12, 0))
        self.inputs = ttk.Combobox(devices, textvariable=lab.input, state='readonly', width=24)
        self.outputs = ttk.Combobox(devices, textvariable=lab.output, state='readonly', width=24)
        self.inputs.grid(row=1, column=0, sticky='ew', pady=3)
        self.outputs.grid(row=1, column=1, sticky='ew', padx=(12, 12), pady=3)
        self.scan = button(devices, '장치 새로고침', lab.refresh_devices)
        self.scan.grid(row=0, column=2, rowspan=2)
        tools = tk.Frame(equipment, bg='white', padx=14, pady=5)
        tools.pack(fill='x')
        self.reconnect = button(tools, '연결 초기화 / 재시작', lab.integration.restart_connection)
        self.reconnect.pack(side='left')
        button(tools, '상세 설정 · 로그', self.advanced).pack(side='right')
        label(tools, variable=self.latency, color=MUTED, size=9).pack(side='left', padx=12)

        content = tk.Frame(body, bg=BG)
        content.pack(fill='both', expand=True)
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, minsize=285)
        content.rowconfigure(0, weight=1)
        conversation = card(content)
        conversation.grid(row=0, column=0, sticky='nsew', padx=(0, 18))
        compose = tk.Frame(conversation, bg='white', padx=18, pady=12)
        compose.pack(side='bottom', fill='x')
        tk.Frame(compose, bg=LINE, height=1).pack(fill='x', pady=(0, 10))
        label(compose, '음성 입력', size=10, bold=True).pack(anchor='w')
        self.heard_field = self.text_field(compose, self.heard, height=2, size=10)
        self.heard_field.pack(fill='x', pady=(3, 7))
        self.begin = button(compose, '음성 주문 시작', self.start, primary=True)
        self.begin.pack(fill='x')
        self.status_label = label(compose, variable=self.phase, size=9, color=MUTED)
        self.status_label.pack(fill='x', pady=(7, 0))
        compose.bind('<Configure>', lambda e: self.status_label.configure(wraplength=max(200, e.width-40)))
        self.chat = ChatLog(conversation)
        self.chat.pack(fill='both', expand=True, pady=(10, 0))
        self.chat.append('assistant', '수화기를 준비한 뒤 아래의 음성 주문 시작을 눌러 주세요.\n안내와 주문 내용이 이곳에 차례로 표시됩니다.')

        sidebar = tk.Frame(content, bg=BG, width=285)
        sidebar.grid(row=0, column=1, sticky='nsew')
        sidebar.grid_propagate(False)
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(1, weight=1)
        status = card(sidebar)
        status.grid(row=0, column=0, sticky='ew', pady=(0, 12))
        status_body = tk.Frame(status, bg='white', padx=16, pady=12)
        status_body.pack(fill='both')
        label(status_body, '현재 단계', bold=True).pack(anchor='w')
        label(status_body, variable=self.stage, size=13, bold=True, wraplength=245).pack(anchor='w', pady=(7, 4))
        label(status_body, variable=self.order_number, size=9, color=MUTED, wraplength=245).pack(anchor='w')
        cart = card(sidebar)
        cart.grid(row=1, column=0, sticky='nsew')
        label(cart, '장바구니', bold=True).pack(anchor='w', padx=16, pady=(14, 8))
        summary = tk.Frame(cart, bg='white', padx=16, pady=12)
        summary.pack(side='bottom', fill='x')
        tk.Frame(summary, bg=LINE, height=1).pack(fill='x', pady=(0, 10))
        label(summary, '합계').pack(side='left')
        label(summary, variable=self.total, size=15, bold=True).pack(side='right')
        cart_body = tk.Frame(cart, bg='white')
        cart_body.pack(fill='both', expand=True, padx=16)
        self.cart_field = self.text_field(cart_body, self.cart, height=3, size=10)
        cart_scroll = ttk.Scrollbar(cart_body, command=self.cart_field.yview)
        self.cart_field.configure(yscrollcommand=cart_scroll.set)
        cart_scroll.pack(side='right', fill='y')
        self.cart_field.pack(fill='both', expand=True)
        examples = card(sidebar)
        examples.grid(row=2, column=0, sticky='ew', pady=(12, 0))
        example_body = tk.Frame(examples, bg='white', padx=16, pady=12)
        example_body.pack(fill='both')
        label(example_body, '이렇게 말씀해 보세요', bold=True).pack(anchor='w')
        label(example_body, '“포장할게요”\n“아이스 아메리카노 두 잔”\n“한 잔으로 바꿔줘”', color=MUTED, size=10).pack(anchor='w', pady=(6, 0))
        # Keep the cart readable at 900x720; examples are supplemental.
        def compact(event):
            if event.height < 450:
                examples.grid_remove()
            else:
                examples.grid()
        content.bind('<Configure>', compact)
        self.fields = [self.chat.canvas, self.heard_field, self.cart_field]
        self.refresh()

    @staticmethod
    def text_field(parent, variable, height, size):
        field = tk.Text(parent, height=height, width=1, wrap='word', state='disabled', relief='flat',
                        font=(FONT, size), bg='white', fg=INK, padx=0, pady=3, cursor='arrow')
        def update(*_):
            field.configure(state='normal')
            field.delete('1.0', 'end')
            field.insert('1.0', variable.get())
            field.configure(state='disabled')
        trace = variable.trace_add('write', update)
        field.bind('<Destroy>', lambda event: variable.trace_remove('write', trace) if event.widget is field else None)
        update()
        return field

    def clear_order(self):
        self.completed = False
        self.session_id = None
        self.seen_questions.clear()
        self.chat.clear()
        self.cart.set('담긴 메뉴가 없습니다.')
        self.total.set('0원')
        self.stage.set('주문 준비')
        self.order_number.set('음성 주문 시작을 눌러 주세요.')
        self.heard.set('말씀하신 내용이 여기에 표시됩니다.')
        self.question.set('수화기를 들고 음성으로 주문해 보세요.')

    def start(self):
        self.lab.integration.start_experience()
        if self.lab.integration.pending_experience:
            self.stopping = False
            self.clear_order()
            self.phase.set('서버와 음성 모델을 준비하고 있습니다…')
            self.chat.append('assistant', '새 주문을 준비하고 있습니다. 잠시만 기다려 주세요.')

    def stop(self):
        self.stopping = True
        self.lab.integration.cancel_experience()
        self.clear_order()
        self.phase.set('중지 요청 · 진행 중인 연결을 정리하고 있습니다')

    def finish(self):
        self.lab.integration.cancel_experience()
        self.lab.close()

    def advanced(self):
        self.lab.deiconify()
        self.lab.open_integration()

    def observe(self, event):
        kind = event.get('event')
        if kind == 'run_start':
            self.stopping = False
            self.phase.set('음성 인식 모델을 준비하고 있습니다…')
        elif kind == 'asr_ready':
            self.audio_path.set('수화기로 말하면 주문 비서가 음성으로 답합니다.')
        elif kind in {'partial', 'final'} and event.get('text') and not self.stopping:
            self.heard.set(event['text'])
        elif kind == 'clerk_request' and 'text' in event and not self.stopping:
            text = event['text'] or '(말씀을 듣지 못했습니다)'
            self.heard.set(text)
            self.chat.append('user', text)
        elif kind == 'clerk_response':
            if event.get('path', '').endswith('/reset'):
                self.clear_order()
                return
            if self.stopping:
                return
            session = event.get('sessionId')
            if session and self.session_id and session != self.session_id:
                self.clear_order()
            if session:
                self.session_id = session
            question = event.get('question') or {}
            if question.get('text'):
                self.question.set(question['text'])
                key = (session, question.get('id') or question['text'])
                if key not in self.seen_questions:
                    self.seen_questions.add(key)
                    self.chat.append('assistant', question['text'])
            if question.get('audioError'):
                self.phase.set('안내 음성 생성 실패 · 상세 설정을 확인해 주세요')
            state = event.get('state') or {}
            self.cart.set(cart_text(state, self.lab.integration.item_names))
            total = state.get('total')
            self.total.set(f'{total:,}원' if isinstance(total, int) and total >= 0 else ('0원' if not state.get('cart') else '금액 확인 중'))
            step = event.get('stage') or PHASE_STAGES.get(state.get('phase'))
            self.stage.set(f'{step}단계 · {STAGES[step]}' if step in STAGES else '주문 진행 중')
            self.order_number.set('현재 안내에 음성으로 답해 주세요.')
            if state.get('phase') == 'payment_wait':
                self.order_number.set('카드를 넣고 기다려 주세요.\n안내가 끝난 뒤 10초 후 완료됩니다.')
            if state.get('phase') == 'complete':
                self.stage.set('주문 완료')
                number = state.get('orderNumber')
                self.order_number.set(f'주문번호 {number}번 · 방송을 기다려 주세요.' if number else '주문이 완료되었습니다.')
            elif event.get('ended'):
                self.stage.set('주문 종료')
                self.order_number.set('새 주문을 시작할 수 있습니다.')
            if not event.get('path', '').endswith('/playback'):
                self.latency.set(f"서버 응답 {event.get('elapsed_ms', 0):,} ms")
        elif kind == 'bridge_state':
            if self.stopping and event.get('phase') != 'idle':
                return
            if event.get('phase') == 'complete':
                self.completed = True
            self.phase.set(PHASE_TEXT.get(event.get('phase'), '연결 준비 중…'))
        elif kind in {'error', 'bridge_error', 'clerk_request_error'}:
            self.phase.set(PHASE_TEXT['error'])
        elif kind == 'process_exit' and event.get('returncode'):
            self.phase.set(PHASE_TEXT['error'])

    def refresh(self):
        if not self.winfo_exists():
            return
        manager = self.lab.integration
        busy = bool(self.lab.process or self.lab.scanning or self.lab.playing or self.lab.closing or
                    manager.operation or manager.pending_experience or manager.restarting)
        self.inputs.configure(values=self.lab.input_combo['values'], state='disabled' if busy else 'readonly')
        self.outputs.configure(values=self.lab.output_combo['values'], state='disabled' if busy else 'readonly')
        self.begin.configure(text='처음부터 다시 주문하기' if self.completed else '음성 주문 시작', state='disabled' if busy else 'normal')
        self.scan.configure(state='disabled' if busy else 'normal')
        self.reset.configure(state='normal' if not manager.restarting and (self.lab.process or manager.pending_experience or manager.operation) else 'disabled')
        self.reconnect.configure(state='disabled' if self.lab.closing or manager.restarting else 'normal')
        self.refresh_id = self.lab.after(150, self.refresh)

