# USB 수화기 한국어 ASR

USB 수화기 원음 → **16kHz 변환 → Nemotron 3.5 Q8 / NeMo-Speech.cpp → AI-Clerk 텍스트 API**.

현재 기본은 **원음 그대로 ASR**이다(2026-10-28 변경). GTCRN/DPDFNet은 비교 옵션으로만 남겨 둔다.
듣기 시작부터 원음을 순서대로 ASR에 보내며, VAD가 발화를 찾을 때까지 기다렸다가 앞부분을
320ms로 잘라 보내지 않는다. Silero는 말끝/무응답과 안내 중 사용자 발화 시작을 판정한다. 기본 gain은 0dB이며
모델에 필요한 16kHz 리샘플링 외에 잡음 제거·음량 증폭·피치 변경을 하지 않는다.
서버가 지정한 안내 문구까지 재생하면 입력을 연다. 직전 0.3초를 메모리에서 붙여 첫 음절을 보존하고, 발화가 감지되면 남은 안내를 멈춘다. 서버 대기 중 입력은 폐기한다.
주변 사람의 말도 들어올 수 있으며, 화자 분리와 주변 담화 차단은 후속 작업이다.

64-bit Python 3.11+, Windows x64 CPU 기준이다. 마이크 입력은 이 프로그램만 담당한다. AI-Clerk의 `kiosk/handset.py`는 동시에 실행하지 않는다. AI-Clerk에는 Ppaso TTS 어댑터를 연결했으며 기존 세션·안내 재생 확인·주문 처리 API를 그대로 사용한다.

## 테스트 GUI

### 사용자 체험 · Nemotron ASR + Ppaso 안내 (2026-10-28)

**`Start-Voice-Order-Test.cmd`를 더블클릭**하면 사용자용 음성 주문 화면이 열린다.

1. 기존에 실행하던 수화기/ASR 테스트를 중지한다. 입력과 안내 출력 모두 USB 수화기를 선택한다.
   POP Phone의 WASAPI 장치를 우선 선택하지만, USB 재연결로 번호가 달라질 수 있으므로 이름을 확인한다.
2. **음성 주문 시작**을 누른다. 전용 로컬 서버(우선 `127.0.0.1:8791`, 점유 시 빈 포트 자동 선택)와 Ppaso를 준비하고,
   실제 AI API 사용 확인 후 Nemotron을 준비하여 첫 안내를 재생한다. 지정 문구부터 말씀할 수 있으며 화면도 듣기 상태로 바뀐다.
3. 화면에서 **안내 말씀 / 내가 말한 내용 / 담긴 메뉴 / 서버 응답 시간**을 확인한다.
   **중지 / 처음으로**는 현재 세션을 초기화한다. 정리가 끝나면 다시 시작할 수 있다.
4. **상세 설정 · 로그**에서 기존 ASR Lab과 연동 모니터를 연다. 사용자 창을 닫으면 직접 실행한
   서버와 ASR 연결을 정리한다. 다른 프로세스가 점유한 포트는 뺏거나 종료하지 않는다.
5. 서버 코드를 수정했거나 연결이 막히면 사용자 화면의 **연결 초기화 / 재시작**을 누른다.
   현재 음성 입력/주문을 중지한 뒤 이 창이 실행한 서버와 TTS를 종료하고 새로 준비한다.
   완료 후 **음성 주문 시작**을 눌러 새 주문을 시작한다. 초기화 자체는 마이크·유료 AI 호출을 시작하지 않는다.

AI-Clerk의 문자 테스트(`scripts/text-chat.js`)는 8788을 사용하므로 음성 체험과 분리했다.
브라우저를 닫아도 별도로 실행한 문자 테스트 서버는 종료되지 않는다. 해당 서버는 음성 API가
아니므로 연결 확인만으로 재사용할 수 없다. 음성 체험은 기존 서버를 건드리지 않고 다른 포트를
선택하며, 실제 주소는 화면 하단에 표시하고 ASR 연결 주소도 자동 갱신한다.

정상 종료 시 세션/서버를 정리한다. 음성 worker가 8초간 종료되지 않으면 이 창의 worker만
종료하고 서버 정리를 계속한다. Windows에서는 테스트 서버를 자식 TTS까지 포함한 Job Object로
관리하여 GUI가 강제 종료/충돌해도 소유한 서버 트리가 남지 않도록 했다. 별도 터미널에서
실행한 문자 테스트/운영 서버는 보호하며, 포트 번호만 보고 프로세스를 종료하는 기능은 없다.
수정 전부터 실행 중인 UI에는 새 코드가 소급 적용되지 않으므로 한 번 닫고 다시 실행해야 한다.

첫 시작 때 모델을 준비하며, 테스트 서버는 사용자 세션을 만들기 전에 Ppaso로 짧은 안내를
합성하되 재생하지 않고 결과를 폐기한다. 이후 동일 서버/음성 worker에서 Ppaso를 재사용한다.
서버의 기존 `.env` 인증·Claude 설정을 사용하지만 비밀 값은 UI에 표시하지 않는다.
자식 테스트 서버에는 `ppaso.json`, CPU 4스레드, `.venv-speech`를 명시적으로 전달하므로
`.env`에 예전 TTS 모델이 설정돼 있어도 이 체험은 Ppaso를 사용한다. `.env` 자체는 수정하지 않는다.
일반 서버 기본 프로필도 Ppaso로 바꿨으며 F2 프로필·샘플은 보류 상태로 보존했다.

음성은 로컬에서 인식하고 **확정된 텍스트만 AI-Clerk에 전달**한다. Nemotron 모델은 유지하고
기본 전처리는 원음 전체 입력으로 변경했다. 사용자 화면 상단과 이벤트의 `asr_input: raw_full`에서
실제 경로를 확인할 수 있다. 지정 시점 이후에는 안내 중에도 입력을 처리하며, 출력은 Ppaso 원래 22,050Hz에서
USB 장치가 지원하는 출력 주파수로 정상 리샘플링한다. 녹음 자동 저장은 기본으로 꺼져 있다.
결제·영수증·직원 호출은 기존 데모 응답이며 실제 거래/장치 실행이 아니다.

자동 검증은 **실제 Ppaso WAV → 원음/Nemotron → 실제 AI-Clerk HTTP 주문 모듈 → Ppaso WAV**를
통과시킨다. 주문 해석만 MockProvider로 대체하여 유료 API와 실제 마이크를 사용하지 않는다.
실제 사용자 발화의 인식률, 음색, Claude 응답 시간은 이 화면에서 직접 확인한다.

#### 안내 재생 음질 수정 (2026-10-28)

Ppaso의 운영 합성 결과와 기존 후보 미리듣기를 같은 문장으로 비교했으며, 길이가 같고
파형 상관계수는 0.99999996이었다. 첫 안내 합성에서도 클리핑은 없었다. 합성 어댑터가
다른 모델/음높이로 바뀐 증거는 없지만, 이것이 모델의 자연스러움을 보증하지는 않는다.

주문 안내에는 기존 `float32` 모노 출력·20ms 단위 쓰기가 남아 있었고, A/B에서 수정한
호환 재생 설정과 달랐다. 이제 두 경로 모두 `kiosk_asr.playback`을 사용한다.
전체 WAV를 미리 실제 출력 주파수로 변환하고 PCM16·지원 채널 수(스테레오에는 모노 복제)·
여유 버퍼·WASAPI 공유 모드 변환을 사용한다. 음높이 변경이나 음량 증폭은 하지 않는다.
출력 주파수 불일치와 underflow는 오류로 처리하여 정상 재생 완료로 보고하지 않는다.
`상세 설정 · 로그`의 연동 로그에서 `playback_format`, `playback_fault`를 확인할 수 있다.

수정 적용에는 기존 체험 창을 완전히 닫고 `Start-Voice-Order-Test.cmd`를 다시 실행한다.
실제 수화기 청취 확인은 별도 필요하다. 원본 WAV도 같은 장치에서 기계적으로 들리면
모델 음색/장치 음향 효과를 추가로 구분해야 하며, 자동 파형 검증만으로 해결을 단정하지 않는다.

### ASR + AI-Clerk 두 창 연동 테스트

**`Start-Clerk-Integration.cmd`를 더블클릭**하면 ASR Lab과 별도 **AI-Clerk 연동 모니터**가 함께 열린다. 기존 `Start-ASR-Lab.cmd` 화면에서도 상단 **AI-Clerk 연동 창** 버튼으로 같은 창을 열 수 있다. 테스트 UI는 계속 `tools/asr_lab/`에만 있고 운영 ASR 패키지와 분리되어 있다.

1. 기존 ASR/수화기 프로그램을 중지한다. ASR 창에서 USB 수화기 **입력과 안내 출력** 장치를 확인한다. 이전의 Nemotron·GTCRN·VAD 설정은 동일하게 사용한다.
2. 연동 모니터에서 프로젝트 `C:\labs\AI-Clerk`, `.env` 경로, 서버 주소, 키오스크 ID를 확인한다. **① AI-Clerk 서버 실행**을 누르고 준비 완료를 기다린다. 이미 다른 창에서 서버를 실행했다면 **연결 확인**만 누른다.
3. **② 수화기 연동 시작**을 누르고 실제 서버/API 사용 확인에 동의한다. 서버 응답을 확인한 뒤 ASR 모델을 준비하고 세션을 시작한다. 서버 실행이나 창 열기만으로는 녹음·주문 세션을 시작하지 않는다.
4. 수화기로 AI-Clerk 안내를 듣고 말한다. **ASR 창**에는 부분/최종 인식, 레벨, RTF가 보인다. **연동 모니터 → 음성 → 응답**에는 실제 전송한 문장과 서버 안내 문장이 순서대로 표시된다. **주문 상태**에는 단계·장바구니·신호 상태, **서버 / 연동 로그**에는 요청 경로·응답 시간·오류·소유한 서버의 로그가 표시된다.
5. **연동 중지 / 세션 초기화**를 누르고 ASR 처리가 종료될 때까지 기다린다. 새 테스트는 다시 **②**를 누른다. 서버를 끝내려면 그다음 **서버 종료**를 누른다.

두 창은 이동·크기 변경이 가능하며 보조 화면에도 놓을 수 있다. 연동 모니터의 ×는 숨기기이고, 상단 버튼으로 다시 연다. **ASR 주 창을 종료하면 세션 정리를 기다린 뒤 이 도구가 직접 실행한 서버도 종료**한다. 다른 터미널/프로그램에서 실행한 서버는 종료하지 않는다. 포트가 이미 사용 중이면 새 서버를 덮어 실행하거나 기존 프로세스를 죽이지 않는다. 여러 ASR 인스턴스로 같은 수화기/키오스크 ID에 동시에 연결하지 않는다.

서버는 Node.js 22.15+와 AI-Clerk의 기존 설치·`.env`·로컬 TTS 모델을 사용한다. 전용 호스트는 **실제 `readConfig`, `createProvider`, `OrderService`, `createServer` 모듈**을 불러오고, 동일한 API를 루프백(`127.0.0.1`)에만 연다. 시작 버튼은 운영 설정을 바꾸거나 의존성/모델을 설치하지 않는다. 종료 요청 또는 부모 창 종료 시 해당 자식 서버의 세션·음성 worker를 정리한다. 정상 종료가 응답하지 않을 때만 소유한 서버 프로세스를 강제 종료한다.

**주의:** `연결 확인`은 `/health` 확인이며 인증·Claude 권한·TTS 합성의 성공 보장은 아니다. `unauthorized`는 키오스크 ID/토큰 일치를, `tts_unavailable`은 AI-Clerk 음성 환경을 확인한다. 일반 mock 서버는 음성이 없지만, Ppaso 전용 테스트 호스트의 mock 모드는 실제 Ppaso 음성을 사용한다. 자유로운 주문 해석 시험에는 정상적인 `anthropic` 설정이 필요하다. 기존 외부 서버 연결의 TTS 모델은 이 창에서 강제로 바꾸지 않는다. 이 ASR은 서버 STT를 호출하지 않고 **최종 한국어 텍스트만** 전달한다. 서버가 발화 시점 정보를 제공하면 그 시점부터 입력하고, 미지원 안내는 전체 재생 뒤 입력한다.

모니터에 토큰·API 키·TTS base64를 넣지 않는다. 대화/주문 내용은 개인정보가 될 수 있어 로그는 최근 2,000줄까지만 메모리에 표시하며 자동 파일 저장하지 않는다. ASR의 결과/로그 내보내기와 녹음 저장은 별도 사용자 선택이다. 이 도구의 결제·영수증·직원 호출 신호 처리는 기존 **데모 성공 응답**이므로 실제 결제기/프린터 연결 검증이 아니다.

검증에는 실제 AI-Clerk 코드 + `MockProvider`를 사용해 서버 실행/종료, 기존 서버 보호, HTTP 인증 계약, 텍스트 전달, 주문 상태 갱신, 중지 시 초기화를 확인한다. 마이크·유료 Claude 호출·실제 결제는 자동 테스트에 사용하지 않는다.

```powershell
$env:ASR_GUI_TESTS='1'
$env:ASR_MODEL_TESTS='1'
$env:AI_CLERK_DIR='C:\labs\AI-Clerk'
.\.venv\Scripts\python.exe -m pytest -q
```

### 단독 ASR 테스트

Windows 탐색기에서 **`Start-ASR-Lab.cmd`를 더블클릭**하면 테스트 화면이 열린다. 설치가 완료된 이 프로젝트의 `.venv`를 사용한다. Python 파일 연결이 설정되어 있다면 `ASR-Test-GUI.pyw`도 사용할 수 있다.

- 수화기 입력/출력 선택, GTCRN·DPDFNet·원음 전환, gain·VAD·무음 시간 조정
- 입력 탭의 **음성 인식 모델 (ASR)**에서 Nemotron/이전 Zipformer/JSON 프로필 선택. 모델 교체는 중지 후 적용한다.
- 실시간 문장, 최종 결과 이력, 입력 레벨·clipping·RTF 표시
- 종류별 로그 필터, 검색, 자동 스크롤 끄기, 더블클릭 상세 보기, JSONL 내보내기
- 선택적으로 원본/처리 후 음성 저장, **음성 A/B** 화면의 나란한 파형·레벨·연속 재생, 동일 WAV의 세 모드 비교
- 별도로 선택하는 AI-Clerk 연동 테스트 (시작 전 실제 전송 확인)

처음에는 **수화기 인식 테스트 → 입력 장치 확인 → 테스트 시작**으로 사용한다. **공개 샘플 → 테스트 시작**은 마이크를 열지 않고 파일 비교를 수행한다. 설정 변경은 중지 후 가능하며, 녹음 저장은 기본으로 꺼져 있다.

### 원본과 처리 후 음성 비교

1. 입력 탭의 **테스트 음성 저장 (원본 + 처리 후)**을 켠다.
2. 수화기 테스트를 시작하고 여러 문장을 말한 뒤 **중지**한다.
3. **음성 A/B → 최근 녹음** 또는 원하는 녹음 행을 선택한다.
4. **Windows 기본 출력 · WAV 직접 재생 (권장)**을 선택하고 A·B 각각 재생하거나 **A → B 연속 듣기**를 누른다. 정상적으로 들리는 Windows 플레이어와 같은 출력 기기를 사용한다. 이 방식은 왼쪽 출력 장치 선택과 별개로 **Windows 기본 출력**을 쓰며, 앱에서 WAV를 변환하지 않는다. 두 재생 사이에는 0.35초 간격이 있다. 재생 중지로 둘 다 중단한다.
5. 다른 실행에서 저장한 녹음은 **이전 녹음 불러오기**에서 `.raw.wav`, `.clean.wav`, 또는 같은 이름의 `.json`을 선택한다. 같은 폴더의 원본/처리 후 파일을 한 쌍으로 불러온다.

두 파형은 공통 시간축과 진폭 ±1을 사용한다. RMS·peak·clipping·길이·샘플레이트를 나란히 표시하며, 청취 시 자동 음량 보정이나 시간 정렬은 하지 않는다. B는 잡음 제거뿐 아니라 설정한 gain과 16kHz 리샘플링도 적용된 신호다. `none` 모드는 잡음 제거만 생략한다. 녹음에는 발화 전후 무음이 포함될 수 있고 처리 지연 때문에 두 파일 경계가 정확히 일치하지 않을 수 있다. 정확도나 SNR 점수를 표시하는 기능은 아니다.

**왼쪽에서 선택한 출력 장치 · 호환 재생**은 특정 USB 수화기 등으로 들을 때 사용하는 대안이다. 파일 전체를 미리 출력 레이트에 맞춰 변환한 뒤 PCM16과 여유 버퍼로 재생한다. 스테레오 장치에서는 모노를 좌우에 동일하게 보내며 WASAPI는 공유 모드 자동 변환을 허용한다. 공급 끊김(underflow)은 오류로 알리고, 파일/출력 형식은 진단 로그의 `playback_format`에 남긴다. 재생 위치 표시는 두 방식 모두 근사값이다. OS 음향 효과나 물리적 출력 품질까지 자동 검증하는 기능은 아니다.

원본 `.raw.wav`는 입력 레이트의 PCM16으로 gain/리샘플링/잡음 제거 **전**에 저장하며, 기존 파일은 덮어쓰지 않는다. `.clean.wav`는 VAD/ASR에 공급하는 처리 신호의 PCM16 기록이다. A/B 재생을 위해 음정·속도·볼륨을 바꾸어 저장하지 않는다. WAV 저장 시 양자화되므로 메모리의 float 신호와 비트 단위로 같지는 않다. ASR은 재생음이나 저장 파일을 다시 읽는 것이 아니라 처리 중인 메모리 신호를 받는다.

### 잡음 제거가 인식에 미치는 영향 확인

**음성 A/B → 이 원본 3종 비교·저장 시작**을 누르면 선택한 `.raw.wav`를 세 번 처리한다. 녹음 저장을 자동으로 켜고 새 실행 폴더에 `none`, `gtcrn`, `dpdfnet` 각각의 원본/처리 후 WAV와 설정 JSON을 남긴다. 원본 파일·SHA256과 gain/VAD/ASR 설정도 기록한다. 마이크를 다시 녹음하거나 AI-Clerk에 전송하지 않는다.

- **3종 비교** 탭에서 같은 문장의 인식 결과를 나란히 확인한다. ASR 모델은 같고 잡음 제거 모델만 바뀐다. 첫 비교는 gain 0을 권장한다.
- **음성 A/B**의 새 녹음 세 행에서 각 B를 들어 본다. `none`의 B에도 gain과 16kHz 변환은 적용된다.
- `none`에서는 잘 인식하고 특정 잡음 제거에서만 나빠지면 해당 처리의 영향을 의심할 수 있다. 단, 처리된 소리로 VAD도 판단하므로 순수 ASR만의 비교는 아니다.
- 세 모드 모두 비슷하게 나쁘면 입력 음질, 발화 구간 검출(VAD), 한국어 ASR 등을 추가 점검한다. 잡음 제거가 원인이라고 자동 판정하지 않는다.

재생음이 다시 입력되지 않도록 테스트 실행과 녹음 재생은 동시에 할 수 없다. 녹음 저장을 켜지 않은 이전 발화는 사후 복구할 수 없다.

GUI와 실행 보조 코드는 `tools/asr_lab/`에만 있다. 운영 패키지 `src/kiosk_asr/`를 호출하지만 운영 패키지는 GUI를 참조하지 않는다. 기존 서버 API와 Python 의존성은 유지했다. NeMo는 프로젝트 내부 DLL을 직접 사용한다. ASR GUI 자체의 웹 서버/제어 포트는 없으며, 통합 창의 서버 실행 기능만 기존 AI-Clerk API 포트를 사용한다.

단독 인식/파일 비교에서는 AI-Clerk에 전송하지 않는다. 연동 테스트만 실제 서버·외부 API를 사용할 수 있다. 잡음 제거와 VAD는 주변 사람의 말을 대상 사용자와 구분하는 화자 추출 기능이 아니다. 인식률·감도·실제 소음 환경 평가는 수화기로 직접 확인해야 한다.

GUI 회귀 검증(마이크 및 실제 주문 미사용):

```powershell
$env:ASR_GUI_TESTS = "1"
$env:ASR_MODEL_TESTS = "1"
.\.venv\Scripts\python.exe -m pytest tests/test_gui.py -q
```

## 설치 및 모델

현재 개발 폴더에는 `.venv`와 모든 기본 모델을 준비했다. 새 PC에서는 다음을 실행한다.

```powershell
cd C:\labs\KIOSK_ASR
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\kiosk-asr.exe download
```

설정 기준 경로는 현재 작업 폴더이다. 다른 폴더에서 실행하면 `--models C:\labs\KIOSK_ASR\models`를 지정한다. 모델 다운로드 이후 ASR·잡음 제거·VAD는 로컬에서 실행된다. AI-Clerk의 주문 해석은 해당 프로젝트의 기존 Claude 연결을 사용한다.

- GTCRN: `models/gtcrn_simple.onnx`
- DPDFNet: 16kHz `models/dpdfnet2.onnx`
- Silero VAD: `models/silero_vad.onnx`
- 기본 ASR: `models/nemotron-3.5/nemotron-3.5-asr-streaming-0.6b.q8_0.gguf` (742,090,464 bytes)
- CPU 런타임: `runtimes/nemo-speech-0.2.0-windows-x86_64-cpu/` (DLL/라이선스를 함께 보관)
- 이전 ASR: `models/sherpa-onnx-streaming-zipformer-korean-2024-06-16/` (선택 설치)
- 전처리/기존 모델 출처 기록: `models/manifest.json` (제공자 서명 검증이 아닌 다운로드 기록)
- Nemotron 모델 및 런타임: `models/nemotron-3.5/manifest.json`. 공식 파일의 고정 SHA256과 비교 검증한다. 모델 revision `ea30d66debe3740a08b573244286791d423d6b3e`, 런타임 v0.2.0을 고정했다.

`download`는 기본 Nemotron과 전처리 모델을 준비한다. 이전 모델까지 새로 설치하려면 `download --asr all`, Zipformer만 추가하려면 `download --asr zipformer`를 사용한다. 새 런타임은 프로젝트 안에만 설치하며 시스템 PATH, 드라이버, Windows 입력 볼륨은 변경하지 않는다. 기존 파일의 해시가 다르면 덮어쓰지 않고 오류로 알린다.

## ASR 모델 교체

기본값은 **Nemotron 3.5 Q8, 한국어 `ko-KR`, CPU, RNNT right context 3 (320ms 처리 단위)**다. 320ms는 전체 응답 시간 보장이 아니다. VAD 종료 무음 700ms, 처리 시간, 장치 버퍼가 추가된다. NeMo 내부 VAD·masking·endpointing·batching은 끄고 기존 Silero가 발화 경계만 결정한다. 별도 화자 구분이나 클라우드 ASR은 사용하지 않는다.

GUI에서 모델을 바꾸거나 CLI의 `--asr-profile nemotron`, `--asr-profile zipformer`로 전환한다. 선택한 모델 이름은 상단·결과 표에 나타나고, 전체 경로·언어·컨텍스트·런타임 버전은 `asr_ready` 로그와 녹음 JSON의 `asr`에 남는다. 기존 녹음의 메타데이터는 수정하지 않는다.

같은 엔진에 호환되는 새 모델은 **`asr-profiles/nemotron-q8.json`을 복사**해 `name`, `model_path` 등을 바꾼다. JSON의 상대 경로는 실행 폴더가 아닌 **해당 JSON 파일 위치**를 기준으로 한다. GUI 재시작 시 `asr-profiles/*.json`을 목록에 추가하며, 다른 위치의 파일은 **다른 모델 프로필 불러오기…**로 선택한다. JSON은 설정만 읽으며 임의 Python 코드를 실행하지 않는다.

```powershell
.\.venv\Scripts\kiosk-asr.exe file recordings\원본.raw.wav --asr-profile asr-profiles\nemotron-q8.json --denoiser none
.\.venv\Scripts\kiosk-asr.exe file recordings\원본.raw.wav --asr-profile zipformer --denoiser none
```

`nemo_cpp` 프로필은 `name`, `engine`, `model_path`, `runtime_path`가 필수다. 선택 필드는 `language` (기본 `ko-KR`), `rnnt_right_context` (기본 3; 모델이 지원하는 -1/0/1/3/6/13)다. `-1`은 모델의 최대 컨텍스트다. 현재 어댑터는 **NeMo-Speech.cpp 0.2.0 C ABI**만 허용한다. 다른 버전 DLL은 검증·바인딩 업데이트 후 사용해야 한다. 다른 모델을 선택해도 자동으로 모델 파일을 다운로드하지 않는다.

`sherpa_zipformer` 프로필은 `model_path`에 기존 네 개 파일이 있는 폴더를 지정한다. 전혀 다른 실행 엔진은 `src/kiosk_asr/backends/`에 `create_stream / push / text / finish / close` 계약을 구현한 어댑터를 추가하고 `asr.py` 팩토리에 등록한다. 이때 USB 입력, 잡음 제거, VAD, GUI worker, AI-Clerk 전송 코드는 변경하지 않는다. **임의의 GGUF/ONNX 파일을 아무 엔진에 넣을 수 있다는 의미는 아니다.**

모델은 시작 시 한 번 로드하고 발화별 스트림만 생성·정리한다. 연속 입력·잡음 제거 상태는 유지한다. Nemotron은 종료 시 SDK의 `stream_finish`로 남은 오디오를 처리하고 최종 결과를 읽는다. 기존 Zipformer용 800ms 무음 패딩은 Zipformer 어댑터에만 남겼다. 중지·오류 시 미완성 문장을 주문으로 전달하지 않는다.

첫 CPU 추론의 그래프 준비가 개발 노트북에서 약 0.6초 걸리는 것을 확인해, **마이크를 열기 전 별도 무음 스트림으로 warm-up**한다. 해당 스트림과 결과는 폐기하며 녹음·인식 이벤트·AI-Clerk로 보내지 않는다. 사용자 발화에는 새로운 스트림을 사용한다. 준비 시간은 `asr_ready.initialization_s`에 기록하고 RTF에 포함하지 않는다. 입력 큐의 500ms 상한과 과부하 오류 처리는 그대로 유지한다.

동일 4.2초 녹음의 GTCRN 경로 재검증에서는 warm-up 후 가장 긴 `feed` 호출이 약 119ms, RTF가 0.2475였다. 단일 실행 측정이므로 다른 PC나 시스템 부하에서도 같은 값이 나온다는 보장은 없다.

Windows 배포 런타임에는 별도 ITN(숫자/기호 표기 정규화)을 연결하지 않았고, 메뉴 단어 강제 치환도 하지 않는다. `--threads`는 **전처리/VAD와 Zipformer**에만 적용한다. NeMo 0.2.0 공개 C ABI에는 CPU 스레드 설정 항목이 없어 런타임 기본 정책을 쓴다. `--beam`은 Zipformer 전용이며 Nemotron에서 켜면 명시적으로 오류 처리한다.

### 교체 시 확인한 파일 테스트 (2026-10-27)

기존 `20261027-174636-e473703e-gtcrn.raw.wav` 4.2초, gain 0 / VAD 0.5 / 종료 무음 700ms / 한국어 / context 3으로 CPU 처리했다. 아래 수치는 warm-up 분리 전의 최초 검증 기록이다. 정답을 프롬프트나 단어 보정에 넣지 않았다.

| 잡음 제거 | Nemotron 최종 결과 | 처리 시간 | RTF |
|---|---|---:|---:|
| 없음 | 이 선인지 모델입니다. | 1.191초 | 0.2836 |
| GTCRN | 이 선인 주모델입니다. | 1.646초 | 0.3919 |
| DPDFNet | 해요. 엄청 이신 모델입니다. | 2.229초 | 0.5308 |

결과와 A/B 파일은 `recordings/nemotron-migration/`에 별도 저장했다. 정답인 “AI 음성 인식 모델입니다”와 여전히 다르므로 정확도 문제가 해결됐다는 뜻은 아니다. RTF는 현재 개발 노트북의 단일 파일 측정이며 모델 로딩을 제외한다. 목표 저전력 PC의 실시간 처리·최악 지연·수화기 정확도를 보장하지 않는다. 실제 정확도와 감도 평가는 사용자가 진행한다.

## 장치 선택과 단독 인식

```powershell
.\.venv\Scripts\kiosk-asr.exe devices
```

출력에서 USB 수화기의 입력·출력 번호를 확인한다. 구현 시 확인한 `Native Union POP Phone`의 Windows WASAPI 입력은 **17**, 출력은 **16**, 기본 샘플레이트는 48kHz였다. 아래 명령은 이 번호를 사용한다. 재부팅·USB 재연결로 바뀔 수 있으므로 `devices`로 확인한다. 고유한 장치 이름 문자열도 사용할 수 있다. 장치 이름이 중복되면 번호와 Host API를 확인한다.

```powershell
# 기본 GTCRN + Silero VAD, 인식 결과와 입력 레벨 표시
.\.venv\Scripts\kiosk-asr.exe listen --input-device 17 --level-meter

# DPDFNet 비교
.\.venv\Scripts\kiosk-asr.exe listen --input-device 17 --denoiser dpdfnet --level-meter

# 잡음 제거 없이 비교 (Silero VAD는 유지)
.\.venv\Scripts\kiosk-asr.exe listen --input-device 17 --denoiser none --level-meter
```

Ctrl+C로 종료한다. 모드 변경은 실행을 종료한 뒤 `--denoiser`를 바꿔 다시 실행한다. 시작 시 모델을 로딩하고 각 발화 사이에는 재사용한다. 수화기 입력을 다른 마이크로 자동 대체하지 않는다. 장치 변경·분리·입력 overflow는 오류 처리하며 끊긴 오디오로 주문을 보내지 않는다.

단독 `listen`과 GUI 수화기 테스트는 시작부터 중지까지 입력 스트림 하나를 유지한다. 발화 확정·무응답 구간 이후에도 오디오 큐와 잡음 제거·리샘플링·VAD 상태를 유지하고 ASR 문장만 구분한다. 녹음 파일을 닫고 다음 파일을 여는 동안에도 장치 입력은 계속 큐에 들어온다. 큐는 500ms로 제한되며 처리 과부하 시 누락을 숨기지 않고 오류로 종료한다.

입력 기본 샘플레이트는 장치 기본값이다. `--sample-rate 48000` 등으로 직접 지정할 수도 있다. 상태를 유지하는 soxr 리샘플러가 16kHz로 변환하므로 44.1/48kHz 입력을 처리할 수 있다.

## 감도 조정 및 기록

```powershell
.\.venv\Scripts\kiosk-asr.exe listen --input-device 17 --gain-db 6 --level-meter --record-dir recordings
```

`--gain-db`는 소프트웨어 증폭이며 장치의 실제 마이크 감도/Windows 볼륨을 변경하지 않는다. -12~+24 dB를 허용하며 기본은 0이다. gain 이후 값은 포화를 방지하기 위해 범위를 자르므로 clipping이 발생하지 않도록 입력 볼륨을 조정한다. AGC나 대상 화자 추출은 포함하지 않는다.

`level` 이벤트의 `raw`는 gain 전 RMS·peak·clipping, `after_gain`은 gain 후 값이다. VAD 확률이나 SNR로 해석하면 안 된다. 녹음은 `--record-dir`을 지정할 때만 저장한다.

- `*.raw.wav`: 해당 입력 구간 전체, 소프트웨어 gain 전, 장치 샘플레이트
- `*.clean.wav`: gain·리샘플링·선택한 잡음 제거 후 16kHz
- `*.json`: 최종 텍스트, 상태, 처리 시간

라이브 녹음은 입력을 중지한 시점의 처리 출력까지만 저장한다. 처리 필터의 지연으로 두 파일 길이와 시작 위치가 조금 다를 수 있다. 파일 비교 모드는 EOF에서 남은 처리 버퍼를 flush한다. 파일에는 음성과 텍스트가 포함되므로 테스트 기록이 필요할 때만 저장한다.

## 같은 녹음으로 세 모드 비교

라이브 비교는 발화 자체가 달라질 수 있다. 저장한 **raw.wav 한 개**를 재사용하면 동일 입력으로 비교한다. 파일 형식은 16-bit PCM WAV이며 스테레오는 모노로 합친다. 저장 폴더 이름과 비교 폴더를 분리한다.

```powershell
.\.venv\Scripts\kiosk-asr.exe compare recordings\원본.raw.wav --record-dir recordings\comparison
```

`none`, `gtcrn`, `dpdfnet` 순서로 최종 텍스트와 처리된 음성을 제공한다. 한 모드만 확인하려면:

```powershell
.\.venv\Scripts\kiosk-asr.exe file recordings\원본.raw.wav --denoiser dpdfnet
```

출력의 `rtf`는 오디오 길이 대비 처리 시간이다. 모델 로딩 시간과 HTTP·TTS 시간은 제외하며, 첫 partial 또는 발화 종료 지연과 동일하지 않다. 원문 ASR 텍스트를 그대로 보존하며 메뉴명 강제 치환은 하지 않는다.

## AI-Clerk 연결

먼저 별도 PowerShell에서 기존 AI-Clerk 서버를 실행한다.

```powershell
cd C:\labs\AI-Clerk
npm.cmd start
```

ASR PowerShell에서 다음을 실행한다. 로컬 제어 토큰은 이 PowerShell 세션에 유지되며, 원래 AI-Clerk 서버 연결 토큰과 별개다.

```powershell
cd C:\labs\KIOSK_ASR
$env:KIOSK_CONTROL_TOKEN = [guid]::NewGuid().ToString('N')
.\.venv\Scripts\kiosk-asr.exe bridge `
  --input-device 17 --output-device 16 `
  --clerk-env C:\labs\AI-Clerk\.env `
  --denoiser gtcrn --level-meter --start
```

`--clerk-env`는 해당 파일의 `KIOSK_TOKENS_JSON`에서 `--kiosk`(기본 `demo-kiosk`)에 맞는 연결 토큰을 읽는다. ASR이 Claude API 키를 사용하거나 파일을 변경하지 않는다. 대신 `KIOSK_API_TOKEN` 환경변수를 지정해도 된다. 서버 주소는 `--server` 또는 `CLERK_SERVER_URL`로 지정한다(기본 `http://127.0.0.1:8787`).

`--start`를 생략하면 시작 신호를 기다린다. 로컬 제어 API는 AI-Clerk와 동일한 8790 포트의 `POST /start`, `/reset`, `/state`이며 `Authorization: Bearer <KIOSK_CONTROL_TOKEN>`이 필요하다. 실제 USB 들기/내리기 센서는 이 프로그램이 자동 인식하지 않는다. 키오스크 제어부가 API를 호출해야 한다.

다른 PowerShell에 **같은** 제어 토큰을 설정한 뒤 다음으로 제어할 수 있다.

```powershell
.\.venv\Scripts\kiosk-asr.exe control start
.\.venv\Scripts\kiosk-asr.exe control state
.\.venv\Scripts\kiosk-asr.exe control reset
```

주문 흐름:

1. 서버 세션 생성 → 안내 WAV를 수화기로 재생.
2. 전체 재생 성공은 `/playback`에 `played`, 지정 시점 이후 발화로 중단한 경우는 `interrupted`와 `playedMs` 전달.
3. 수화기 입력 → 기본 원음 ASR(잡음 제거는 선택 사항), VAD로 발화 시작·끝 판정.
4. `/turns`에 `{requestId, questionId, text}` 전달. **오디오는 전송하지 않는다.**
5. AI-Clerk의 다음 안내를 재생하고 반복. 입력 장치는 세션 동안 유지한다. 현재 안내의 발화 허용 지점 직전 300ms만 메모리에 보관하고, 지점에 도달하면 이를 후속 입력에 붙여 인식한다. 서버 대기·초기화·새 질문에서는 버퍼와 처리 상태를 비운다.

partial은 화면/콘솔용이며 서버에 보내지 않는다. 무응답은 빈 `text`로 보내 기존 AI-Clerk 재질문 흐름을 사용한다. 전송 재시도는 같은 ID·본문을 사용한다. 초기화 중 나온 결과는 폐기한다. 서버 세션이 없어졌거나 장치 오류가 나면 상태가 `error`로 바뀐다. 연결 복구 후 상태 확인 및 `reset`/`start`를 수행한다.

AI-Clerk의 포인트·영수증·직원 호출 신호는 현재 시연 흐름과 같이 콘솔 `kiosk.signal`로 수신하고 완료 응답한다. 실제 결제·출력·직원 메시지는 실행하지 않는다. 실패 신호의 운영자 재시도는 AI-Clerk의 기존 관리 API 범위이며 여기서 자동 승인하지 않는다.


### 안내 중 발화 시점

이해 실패 시 “잘 이해하지 못했습니다.” 직후부터 “다시 말씀해 주세요”와 선택지 안내 중에도 발화할 수 있다. 결제·포인트·영수증 안내에서 시연 설명은 삭제했고, 질문이 끝나는 시점에서도 직전 300ms를 붙여 입력한다. 나머지 음성이 없으면 빈 구간을 재생하지 않고 정상 재생 완료로 보고한다. 현재 Ppaso는 에이드와 네 가지 에이드 상품명의 ㄷ 발음을 보정한다. 적용에는 창을 닫고 다시 실행하여 주문 서버와 TTS를 새로 준비해야 한다.


포장·매장은 “매장에서”, 카테고리는 “어떤 종류를 원하시나요?”, 메뉴는 두 번째 메뉴 가격까지 읽으면 입력을 연다. 한 개만 남은 메뉴 페이지는 그 메뉴 가격까지 읽는다. 온도는 모든 온도 선택지, 크기·추가 요청은 마지막 옵션과 “도”까지 읽는다. 담은 직후는 “결제 단계로 넘어갈까요?”, 별도 장바구니 조회는 전체 합계, 결제수단은 “선택해 주세요”, 포인트는 “선택하시겠어요?”가 기준이다.

서버가 합성한 실제 PCM 경계에서 앞부분 WAV를 나눠 재생 완료를 기다린다. 그 뒤 마이크 입력과 나머지 재생을 동시에 진행하고 VAD가 발화를 찾으면 나머지를 중단한다. 출력 큐에 쓴 길이를 실제 들린 위치로 간주하지 않는다. 구간 경계에는 짧은 쉼이 생길 수 있다. 입력 시작 로그는 상세 설정의 연동 로그에서 `input_opened`로 확인할 수 있다. 침묵 대기 시간은 나머지 안내 종료 뒤부터 센다.

`question.inputWindow`가 없거나 최종 주문 확인·결제 방송·시연 신호 처리 중이면 기존 전체 재생 방식을 따른다. `interrupted`를 전체 방송 완료로 보고하지 않는다. 명령은 최종 인식 텍스트 한 번만 보내며 초기화된 발화는 버린다. 음향 에코 제거는 포함하지 않았으므로 USB 수화기의 음성 누설과 발화 감지·재생 중단 반응은 실물로 확인한다.

적용 시 실행 중인 창을 닫고 `Start-Voice-Order-Test.cmd`를 다시 실행한다. 구형 AI-Clerk `kiosk/handset.py`와 동시 실행하지 않는다.

## 출력과 튜닝

`listen`, `bridge`, `file`, `compare`의 stdout은 JSON lines이다. `event`로 구분한다.

- `partial`, `final`: 한국어 텍스트. final만 AI-Clerk에 전달.
- `speech_start`, `listening`, `capture_end`: 입력 상태.
- `input_open`, `input_closed`: 입력 장치 스트림의 실제 수명. 단독 테스트 한 번 또는 AI-Clerk 세션 한 번에 각각 한 번 발생한다.
- `artifact`: 닫힌 원본/처리 후 녹음 쌍과 발화별 메타데이터. 음성 저장을 선택한 경우에만 발생한다.
- `level`: 원본/증폭 후 음량.
- `bridge_state`, `bridge_error`, `kiosk.signal`: 연결 및 주문 제어.
- `file_result`: 동일 입력 비교 결과 및 처리 시간.

기본값: 원음 전체 ASR 입력, Nemotron greedy, VAD 1스레드, VAD threshold 0.5, 종료 무음 700ms, 시작 확인 최소 발화 96ms, 최대 발화 20초, 응답 대기 10초. `--threads 2`, `--vad-threshold 0.4`, `--silence-ms 1000`, `--max-speech-seconds 30`, `--wait-seconds 15` 등으로 조정할 수 있다. `--beam`은 Zipformer 전용이다. 최대 발화 길이를 넘으면 문장이 분할될 수 있다.

GTCRN/DPDFNet은 일반 잡음 제거이며 옆 사람 목소리의 완전 제거를 보장하지 않는다. Silero VAD도 사용자 신원을 판별하지 않는다. 무음만, 주변 대화만, 사용자만, 동시 발화 조건을 분리해 평가한다. 인식률·수화기 감도 평가는 사용자가 진행한다.

## 검증

```powershell
.\.venv\Scripts\python.exe -m pytest -q

# 실제 공개 모델 + 48kHz 리샘플링 + 무음 + 연속 두 발화 + EOF 확인
.\.venv\Scripts\kiosk-asr.exe download --asr all
$env:ASR_MODEL_TESTS='1'
# AI-Clerk 실제 서버 코드, 외부 API 호출 없는 MockProvider
$env:AI_CLERK_DIR='C:\labs\AI-Clerk'
.\.venv\Scripts\python.exe -m pytest -q
```

모델 테스트는 배포 모델 포함 시험 WAV를 사용한다. 실제 수화기 녹음이나 인식률 측정이 아니다. API 테스트는 임시 로컬 포트로 AI-Clerk 서버 코드를 실행해 재생 확인·text 입력·중복 방지를 검증하고 종료한다.

## 구현 위치와 참고 자료

- `src/kiosk_asr/pipeline.py`: 잡음 제거, Silero VAD, 공통 스트리밍 흐름
- `src/kiosk_asr/asr.py`, `backends/`: ASR 프로필·인터페이스·Nemotron/Zipformer 구현
- `src/kiosk_asr/provision.py`: 버전·체크섬 고정 Nemotron/런타임 설치
- `src/kiosk_asr/audio.py`: USB 입력·출력, 레벨, 기록
- `src/kiosk_asr/clerk.py`: AI-Clerk API, 주문 세션, 로컬 제어
- `src/kiosk_asr/cli.py`: 실행 및 비교 명령
- [GTCRN](https://github.com/Xiaobin-Rong/gtcrn) · [DPDFNet](https://github.com/ceva-ip/DPDFNet)
- [Silero VAD](https://github.com/snakers4/silero-vad) · [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
- [한국어 Zipformer 모델](https://huggingface.co/k2-fsa/sherpa-onnx-streaming-zipformer-korean-2024-06-16)
- [Nemotron 3.5 모델 및 라이선스](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)
- [NeMo-Speech.cpp v0.2.0](https://github.com/NVIDIA/NeMo-Speech.cpp/releases/tag/v0.2.0) · [C SDK 계약](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/v0.2.0/include/nemo_speech/asr.h)

## 짧은 발화의 빈 인식 결과 재처리

Nemotron이 짧은 발화를 감지하고도 빈 결과를 반환하면 설치된 Zipformer 한국어 모델로 같은 음성을 한 번 더 인식한다. 주 인식 모델은 유지한다. 발화 감지 이후 말끝 대기를 포함해 3.5초 이하인 구간만 재처리하며, 앞부분 보존용 버퍼는 메모리의 최근 4초로 제한한다. 무음·취소·이미 인식된 문장은 재처리하지 않고, 빈 문자열을 네로 치환하지 않는다. 보조 모델은 마이크를 열기 전에 로드·예열하고 재사용하여 첫 재인식 때문에 녹음 큐가 넘치지 않도록 한다. 예열 음성은 주문으로 전달하지 않는다. 모델이 없으면 기존 재질문으로 돌아가며 자동 다운로드하지 않는다. 진단 로그의 asr_retry/asr_recovered/asr_retry_unavailable로 경로를 확인할 수 있다. 보조 모델 파일은 kiosk-asr download --asr zipformer로 별도 설치할 수 있다.


### 음성 주문 체험 화면

`Start-Voice-Order-Test.cmd`는 텍스트 주문 테스트 페이지와 같은 녹색·흰색 구성의 음성 대화 화면을 엽니다. 왼쪽에는 안내와 실제 전송한 주문을 말풍선으로 누적하고, 오른쪽에는 현재 단계·장바구니·합계·완료 주문번호를 표시합니다. 인식 중간 결과는 하단 음성 입력 영역에 표시합니다. 창이 작아지면 보조 예문을 숨겨 장바구니 공간을 확보합니다.

금액은 테스트 서버의 카탈로그 가격 함수로 계산한 표시용 응답을 사용합니다. 해당 정보를 제공하지 않는 기존 서버에 연결한 경우 금액을 추정하지 않고 확인 중으로 표시합니다. 장치 선택·주문 시작·중지·연결 초기화·상세 로그는 기존 기능을 사용하며, 완료 후 처음부터 다시 주문할 수 있습니다. 화면 업데이트를 적용하려면 기존 체험 창을 닫고 실행 파일을 다시 여세요.
