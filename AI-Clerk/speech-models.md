# 로컬 음성 모델과 목소리 교체

서버 CPU에서 한국어 음성 인식과 합성을 실행한다. Whisper 공개 모델을 이용하지만 OpenAI API와 키는 사용하지 않는다. Claude API에는 인식한 텍스트와 메뉴·주문 문맥만 전달한다.

| 용도 | 실행 엔진·모델 | 출처 |
| --- | --- | --- |
| 음성 인식 | faster-whisper 1.2.1, Whisper small, CPU int8 | [엔진](https://github.com/SYSTRAN/faster-whisper), [모델](https://huggingface.co/Systran/faster-whisper-small) |
| 기본 한국어 음성 합성 | Ppaso, 한국어 단일 여성, CPU ONNX, 22,050Hz PCM16 WAV | [모델](https://huggingface.co/akamotaco/ppaso-tts-v1) |
| 보류·이전 음색 비교 | Supertonic 3 F2 보류 / F1 이전 기본 | [모델](https://huggingface.co/Supertone/supertonic-3) |
| 고품질 비교 후보 | Qwen3-TTS 1.7B CustomVoice Q8, 한국어 여성 Sohee, qwen3-tts.cpp CPU, 24,000Hz PCM16 WAV | [원본 모델](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice), [변환 가중치](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF), [실행기](https://github.com/Danmoreng/qwen3-tts.cpp) |
| 예전 음성 비교 | Piper 1.8.0, ko_KR-kss-medium, 22,050Hz WAV | [엔진](https://github.com/OHF-Voice/piper1-gpl), [모델 카드](https://huggingface.co/rhasspy/piper-voices/blob/main/ko/ko_KR/kss/medium/MODEL_CARD) |

Supertonic 코드는 MIT, 모델 가중치는 사용 제한이 포함된 [OpenRAIL-M](https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE)이다. 제한 없는 오픈소스 가중치와 동일하지 않다. 배포 시 모델의 LICENSE와 모델 카드를 유지하고 AI 생성 음성임을 알리는 등 해당 조건을 검토해야 한다. 공식 저장소는 2026년 9월 보관 처리되어 개발·지원이 종료된 상태다. 이 프로젝트는 SDK와 모델 리비전을 고정하고 교체 경계를 분리했다. 실제 20~30대 아나운서의 음성을 보증하는 모델이 아니며, 여성 F1~F5 중 원하는 톤은 현장 청취로 선택한다.

faster-whisper는 MIT, 예전 Piper 엔진은 GPL-3.0이다. 한국어 KSS 모델 카드에 기재된 학습 데이터 출처는 [Korean Single Speaker Speech Dataset](https://www.kaggle.com/datasets/bryanpark/korean-single-speaker-speech-dataset)이며 데이터셋 라이선스는 CC-BY-NC-SA-4.0이다. 기존 Piper는 명시적으로 선택하는 비교용으로만 남겼고 자동 대체하지 않는다. Piper를 상업용 기본 음성으로 간주하지 않는다.

모델과 Python 실행 환경은 Git·배포 패키지에서 제외한다. 새 서버에서는 README의 설치 절차로 준비한다. 엔진을 함께 재배포하는 경우 해당 엔진의 라이선스 고지와 소스 제공 조건도 따라야 한다.

음성 작업은 하나씩 처리해 모델 메모리를 재사용한다. 초기화·시간 초과 시 활성 작업 프로세스를 종료하고 다음 작업에서 다시 로딩한다. 초기값은 CPU 4스레드, 음성 작업 제한 시간 120초다. 실제 수화기의 잡음·발화 속도·발음과 서버 성능을 기준으로 별도 사용성 검증이 필요하다.

## 설치와 GUI 미리듣기

### 금액·수량의 한국어 읽기

`server/korean_speech_text.py`가 모델에 전달할 문장만 변환한다. 모든 `create_backend` 엔진과 주문 서버·미리듣기에 공통으로 적용한다. 화면 안내, 주문 데이터, 가격 계산과 모델 프로필은 변경하지 않는다.

| 원래 표시 | 음성 모델 입력 |
| --- | --- |
| 아메리카노 1잔, 3,000원입니다. | 아메리카노 한 잔, 삼천 원입니다. |
| 2개, 3잔, 4개 | 두 개, 세 잔, 네 개 |
| 20잔, 21개, 99개 | 스무 잔, 스물한 개, 아흔아홉 개 |
| 장바구니 1번, 2번 | 장바구니 일 번, 이 번 |
| 1~99개 | 한 개에서 아흔아홉 개 |

정수 원화는 십·백·천·만·억·조 단위, 잔·개는 1~99에서 고유어 수사로 읽는다. 항목 번호 `번`은 한자어 수사를 사용한다. 소수·음수·잘못된 쉼표·코드처럼 이 주문에서 지원하지 않는 표현은 임의로 일부 숫자만 고치지 않는다. 최대 4,000자의 합성 입력 제한은 변환 후에도 검사한다.

미리듣기 기록에는 표시용 `text`, 변환된 `spoken_text`, `normalization_version`을 함께 저장한다. `이 설정의 최근 음성`은 이전 규칙으로 만든 숫자 안내를 건너뛴다. 기존 WAV는 그대로 남아 있으므로 음성 선택 창을 다시 열어 `① 음성 생성`으로 새로 만든다. 실행 중인 주문 서버도 재시작해야 새 변환 규칙이 적용된다.

`.venv-speech\Scripts\python.exe -m unittest discover -s tests -p test_speech_text.py`는 금액·수량·범위·번호와 모든 엔진의 입력 계약을 확인한다. `node scripts/check-speech.js`는 숫자 표기 문장을 실제 TTS→STT로 검사한다. 자동 인식은 청취 확인의 보조 수단이며, 변환된 문장과 합성 WAV를 함께 확인한다.

### Ppaso 기본 전환 및 수화기 통합 (2026-10-28)

사용자의 선택에 따라 `server/tts_profiles/default.json`을 Ppaso로 전환했다.
`ppaso.json`은 명시적 선택용이며, 이전 기본 F1은 `before-ppaso-20261028.json`으로 보존했다.
F2 프로필과 보류 샘플은 수정하지 않았다. 프로필별 엔진 경계는 그대로 유지한다.

`PpasoBackend`는 설치된 고정 SDK/G2P만 읽고 CPU ONNX 세션 4개를 한 번 로드한다.
각 요청에서는 문장별 음성을 합쳐 실제 22,050Hz PCM16 WAV를 반환한다. 요청마다 모델을 다시 읽거나
새 Python 프로세스를 만들지 않는다. 고객 문장 길이 캐시는 요청 종료 시 비운다.
프로필은 ONNX 가중치 폴더만 지정하며 다른 폴더의 Python/G2P 코드를 선택해 실행하지 않는다.
Ppaso는 고정 화자로 `voice_path`, 말투 지시, 속도 변경은 허용하지 않는다.

새 PC에서 `.venv-speech`의 `server/speech-requirements.txt`를 설치하고 `setup-speech.py`를 실행하면
Whisper와 기본 Ppaso 자산을 준비한다. TTS만 필요한 경우:

```powershell
.\.venv-speech\Scripts\python.exe -m pip install -r server\speech-requirements.txt
.\.venv-speech\Scripts\python.exe scripts\setup-tts-candidates.py --model ppaso --assets-only
```

실제 사용자 체험은 **`C:\labs\KIOSK_ASR\Start-Voice-Order-Test.cmd`**에서 시작한다.
전용 서버 8788은 기존 `.env`의 인증·Claude 설정을 사용하지만, 자식 실행에 Ppaso 프로필과
`.venv-speech`를 명시적으로 지정한다. `.env`에 저장된 예전 모델 설정 자체는 바꾸지 않았다.
일반 `npm start`는 기존 `LOCAL_TTS_PROFILE` 환경 설정이 있으면 여전히 그 설정이 우선한다.
이미 실행 중인 서버는 자동 종료하지 않으며 새 기본 프로필은 서버 재시작 후 적용된다.

통합 호스트는 세션 생성 전 짧은 Ppaso 안내를 합성하고 결과를 폐기해 첫 요청 준비를 한다.
사용자 화면은 시작 버튼을 누르기 전 마이크·주문 세션을 열지 않는다. API 사용 확인 후
Nemotron ASR의 확정 텍스트를 기존 주문 API로 전송하고, 안내 재생 종료를 확인한 뒤 다시 듣는다.
사용자 창을 닫으면 자신이 실행한 연결과 서버만 정리한다. 실제 결제·출력은 수행하지 않는다.

실제 서버 환경(ONNX Runtime 1.30.0) 직접 시험에서 모델 로딩 약 0.753초,
7.52초 길이 첫 안내 합성 0.462초, 다음 안내 합성 0.150초였다. 단일 실행 참고치이며
ASR/Claude/장치 재생을 포함한 전체 대화 지연 수치는 아니다.
자동 통합 검사는 실제 Ppaso WAV를 Nemotron/GTCRN으로 인식하여 실제 HTTP 주문 모듈로 보내고
다시 Ppaso WAV를 받는다. 의도 해석은 MockProvider로 대체하여 API 비용과 실제 마이크 사용을 피한다.

아래 음색 비교 기록의 '기본 적용하지 않음'은 각 비교 당시 상태이며 현재 기본은 Ppaso다.

### Audio8 청취·속도 비교 (2026-10-28)

Audio8은 **테스트 GUI에만 추가**했다. 주문 서버 기본 프로필, ASR, 마이크,
Supertonic F2 프로필·보류 샘플은 변경하지 않았다.
`Start-Candidate-Voices.cmd`를 다시 열면 Audio8의 저장된 샘플을 선택해 들을 수 있다.
상단 비교는 동일 문장·CPU 4스레드에서 초기 합성 1회를 제외한 2회 중앙값이다.
표의 행은 가장 최근 개별 결과이며, 상세 화면에는 반복 중앙값과 초기 로딩도 나온다.

공식 기본 참조 코드를 사용한다. 참조 문장은 중국어이며, 한국어 전용 여성 아나운서 음색으로
검증된 것은 아니다. 외부 개인 음성을 복제하거나 사용자 녹음을 업로드하지 않는다.
원래 44,100Hz 모노 출력을 PCM16 WAV로 저장하며 피치/속도 조작은 하지 않는다.

개발 PC **Intel Core Ultra 7 155U / Windows / CPU 4스레드**, 같은 안내 문장으로 순차 측정:

| 모델·방식 | 반복 전체 합성 중앙값 | 출력 길이 | 초기 모델 로딩 |
| --- | --- | --- | --- |
| Ppaso, 문장별 합성 | 0.152초 | 5.805초 | 0.432초 |
| Audio8 0.1B INT8, 전체 합성 | 26.832초 | 5.851초 | 7.419초 |
| Audio8 0.1B INT8, 12프레임 스트리밍 | 60.873초 | 5.851초 | 6.183초 |

Audio8 반복 측정은 26.429 / 27.236초, Ppaso는 0.147 / 0.157초다.
로컬 Whisper small 보조 검사에서 Audio8 전체/스트리밍과 Ppaso 모두 위 문장의 단어가
일치했다(띄어쓰기 차이 제외). 결과는 GUI 상세에 표시하며, 음색·자연스러움 청취 평가는 별도다.
Audio8은 이 설정에서 약 **176.5배의 합성 시간**이 걸리므로 Ppaso 동급의 저지연 대체품으로
추천하지 않는다. 엔진 시간이며 프로세스 시작·전송·장치 재생 및 ASR/LLM 대기 시간은 제외한다.
최종 저전력 배포 PC 성능을 보증하지 않는다. 추가 1스레드 측정은 300초 예산을 초과한
비정상 지연으로 중단했고, 해당 기록은 삭제하지 않고 `measurement_valid: false`로 제외했다.

설치·재현:

```powershell
.\.venv-speech\Scripts\python.exe scripts\setup-audio8.py
.\.runtimes\tts-candidates-python\Scripts\python.exe scripts\audition-low-latency.py --model ppaso --threads 4 --trials 3
.\.runtimes\audio8-python\Scripts\python.exe scripts\audition-low-latency.py --model audio8 --threads 4 --trials 3
.\.runtimes\audio8-python\Scripts\python.exe scripts\audition-low-latency.py --model audio8-stream --threads 4 --trials 3
.\Start-Candidate-Voices.cmd
```

`audio8-stream`은 공식 12프레임 조각 출력을 저장한 별도 비교 항목이다.
반복 첫 조각 준비는 7.581~7.912초, 전체 생성은 60.195~61.551초였다.
이 실행의 무중단 시작 최소 지연도 54.669~56.025초이므로 빠른 대화용으로 적합하지 않다.
공식 구현은 조각마다 문맥 구간을 다시 파형으로 변환하므로 전체 합성보다 계산량이 늘어난다.
첫 조각 시간은 실제 사용자가 음성을 듣는 시간과 다르며, 전체 처리량이 느리면 바로 재생할 때
끊길 수 있다. 주문 서버 스트리밍 연결은 이번 범위에 포함하지 않는다.

고정 자산과 출처:

- [모델](https://huggingface.co/Edge0/audio8-TTS-0.1B-ONNX-INT8):
  `317c12d4e0da83847b594fcf8bd74bf2c76615ec`, `.models/audio8-0.1b-int8`.
- [공식 실행기](https://github.com/Edge0-AI/Audio8_TTS/tree/7d3702b4668b22334f0044e668ab9377f274522f/onnx_runtime_0_1b_int8):
  `7d3702b4668b22334f0044e668ab9377f274522f`, `.runtimes/audio8-source`.
- 별도 `.runtimes/audio8-python`: numpy 2.2.6, ONNX Runtime 1.23.2, tokenizers 0.22.1.
  기존 TTS 환경에 추가 의존성을 설치하지 않는다. 실행 중 다운로드 없음.
- 모델 약 443MB와 공식 기본 참조 코드를 해시 검증하여 설치한다. 음성 등록용 인코더는 받지 않는다.
  공식 Apache-2.0 표기와 LICENSE/NOTICE를 보관하며, 개별 화자 사용 권리는 상용 적용 전 별도 검토한다.

### 저지연 신규 후보 비교 / F2 보류 (2026-10-27)

사용자 피드백: Supertonic **F2는 상대적으로 괜찮은 보류 후보**다. 기존 F2 프로필과
음성 파일을 보존했고 기본 프로필은 바꾸지 않았다. 새 후보도 주문 서버에 적용하지 않았다.
`Start-Candidate-Voices.cmd` 또는 기존 Voice Lab의 **새 모델 저지연 샘플 비교**를 연다.
이 창은 재생·측정 확인만 가능하며 기본 적용 기능은 없다.

연구에 따라 두 새 모델 계열을 실제 설치했다:

- [Ppaso-TTS](https://huggingface.co/akamotaco/ppaso-tts-v1): 한국어 단일 여성 화자,
  ONNX CPU. 제작자가 자연스러움보다 속도를 우선하고 기계적인 음색이 남는다고 명시한다.
- [MOSS-TTS-Nano](https://github.com/OpenMOSS/MOSS-TTS-Nano): 한국어 지원, 100M급,
  ONNX CPU 오디오 프레임 스트리밍. 공식 내장 Ava/Bella(영어 여성), Yuewen(중국어 여성)으로
  한국어를 합성했다. 한국어 전용 화자가 아니며 자동 인식에서 일부 단어 차이도 발견했다.
- [Pocket-TTS Korean 300M](https://huggingface.co/seastar105/pocket-tts-korean-300m)은
  공식 100M 학생 모델이 아니라 336M/24층 커뮤니티 모델이고 CPU에서 더 느릴 수 있다고
  모델 카드에 명시되어 있어 우선 설치에서 제외했다. 공식 영어 모델의 지연 수치를 한국어판에 적용하지 않는다.

동일 문장: “안내 말씀 드리겠습니다. 화면에서 주문하실 메뉴를 선택해 주세요.”
현재 개발 PC에서 순차 실행하고 모델을 유지한 반복 측정 결과다. 마이크·외부 API는 사용하지 않았다.

| 후보 | 첫 오디오 조각 준비 | 전체 생성 | 출력 길이 | 비고 |
| --- | --- | --- | --- | --- |
| Ppaso, CPU 4스레드 | 0.074~0.079초 | 0.160~0.161초 | 5.805초 | 문장 단위 출력, 한국어 단일 화자 |
| MOSS Ava, CPU 4스레드 | 0.316~0.317초 | 5.576~6.141초 | 6.32초 | 프레임 스트리밍, RTF 0.88~0.97 |
| MOSS Yuewen, CPU 2스레드 | 0.416초 | 5.303초 | 5.76초 | 반복 1회, RTF 0.92 |
| MOSS Bella, CPU 4스레드 | 0.289~0.326초 | 12.355~13.938초 | 13.76초 | 긴 발화·여유 부족으로 후순위 |

초기 엔진 로딩은 Ppaso 약 0.414초, MOSS 약 5.5~5.6초로 별도다.
첫 조각은 **엔진 내부 PCM 준비 시간**이지 사용자가 실제 소리를 듣기까지의 시간이나
ASR/LLM을 포함한 대화 응답 시간이 아니다. 첫 조각에 무음이 포함될 수도 있다.
MOSS 2스레드 Ava도 약 0.382초/5.672초로 크게 개선되지 않았다.
`continuous_start_s`는 조각별 생성 시각과 재생 길이로 계산한 해당 실행의
최소 무중단 시작 지연이며, 다른 작업과 동시 실행하는 배포 PC의 보장은 아니다.
기존 AI-Clerk HTTP 계약은 완성된 WAV 방식이므로 MOSS의 첫 조각 이점을 실제 주문에
사용하려면 취소·버퍼링을 포함한 스트리밍 전송/재생 연결이 추가로 필요하다.

보조 Whisper small 검사에서 Ppaso는 띄어쓰기/문장부호 외 문장이 일치했다.
MOSS는 Ava의 “메뉴→맹류”, Yuewen의 “주문하실→주문하신”, Bella의 여러 단어 차이가
나왔다. 이는 TTS 발음 또는 ASR 오류일 수 있으므로 청취 없이 모델 발음 오류로 단정하지 않는다.
결과는 `data/tts-candidates/asr-check.json`에 있고 비교 창에도 표시한다.

```powershell
.\.venv-speech\Scripts\python.exe scripts\setup-tts-candidates.py
.\.runtimes\tts-candidates-python\Scripts\python.exe scripts\audition-low-latency.py --model ppaso --threads 4
.\.runtimes\tts-candidates-python\Scripts\python.exe scripts\audition-low-latency.py --model moss --threads 4
.\.runtimes\tts-candidates-python\Scripts\python.exe scripts\audition-low-latency.py --model moss --threads 2 --voices Yuewen --trials 2
.\.venv-speech\Scripts\python.exe scripts\check-candidate-speech.py
.\Start-Candidate-Voices.cmd
```

후보는 `.runtimes/tts-candidates-python`의 별도 ONNX 전용 환경에서 실행하며 Torch를
설치하지 않는다. 기존 ASR·Melo·Qwen·Supertonic 환경은 변경하지 않았다.
모델 리비전/해시를 고정하고 기존 파일이 다르면 덮어쓰지 않는다. 실행 중 모델 다운로드는 없다.
MOSS의 상위 래퍼 대신 공식 `ort_cpu_runtime.py`를 사용하고 내장 화자 코드와 공식
SentencePiece tokenizer를 입력한다. ORT 스레드 수를 제한하고 유휴 spinning을 끈다.
한국어 추가 텍스트 정규화나 새 보이스 복제는 하지 않았다. 스테레오는 같은 48kHz에서 모노 평균으로 변환한다.
두 모델의 공개 표기는 Apache-2.0이지만 모델 코드 라이선스가 개별 화자의 배포 권리를
자동 보증하지 않으므로, MOSS 내장 화자는 우선 청취·성능 평가용으로 제한한다.

### 다른 여성 화자 F2~F5 안내 비교

Melo KR 음색이 안내방송 목적에 맞지 않는다는 피드백으로, 기존 Supertonic F1과
다른 여성 화자 F2~F5를 동일 문장·속도 1.0·8단계 설정으로 비교할 수 있게 했다.
`scripts/audition-guide-voices.py`는 설치된 모델만 사용해 비교 WAV와 측정 정보를
`data/tts-previews`에 저장한다. 기본 서버 프로필은 변경하지 않는다.
GUI의 `다른 여성 음성 F2~F5 · 안내 비교` 선택 시 해당 설정의 최근 음성을 불러온다.
모델 계열은 기존 Supertonic이며, 아나운서 톤의 적합성은 사용자의 청취로 판단한다.
이번 개발 PC 측정은 5.3~6.4초 음성 합성에 약 2.3~3.6초였으며 최초 로딩은 별도다.

### MeloTTS 한국어 KR / CPU ONNX 비교 (2026-10-27)

속도를 우선해 공식 `myshell-ai/MeloTTS-Korean`의 단일 `KR` 화자를 추가했다.
화자 나이·직업·안내방송 적합성은 보증하지 않으며 청취 평가가 필요하다.
기본 속도는 합성 단계의 1.05배이며, WAV 주파수를 속여 피치를 바꾸지 않는다.
모델 카드의 라이선스는 MIT다. 배포 전 모델 및 한국어 처리 의존성의 고지를 함께 검토한다.

```powershell
.\.venv-speech\Scripts\python.exe scripts\setup-melo-tts.py
.\.runtimes\melo-python\Scripts\python.exe scripts\export-melo-onnx.py
.\.venv-speech\Scripts\python.exe scripts\benchmark-melo.py --onnx
.\Start-Voice-Lab.cmd
```

설치는 `.runtimes/melo-python`에 분리하며 `.venv-speech`나 ASR 환경의 패키지를 변경하지 않는다.
공식 모델 리비전 `0207e5adfc90129a51b6b03d89be6d84360ed323`,
공식 코드 `209145371cff8fc3bd60d7be902ea69cbdb7965a`,
한국어 BERT `1779cc0982ada0216dd6de0dd4e86fb78201926d`를 고정해 해시를 검증한다.
원본 가중치 약 208MB + BERT 약 476MB 외에 CPU Torch 실행 환경과 ONNX 변환본 공간이 필요하다.
설치 파일이 다르면 덮어쓰지 않는다. ONNX 재변환도 기존 결과를 덮어쓰지 않는다.

한국어 전용 어댑터는 upstream 음소·빈 토큰·BERT 피처·합성 파라미터를 유지한다.
Windows에서는 g2pkk의 자동 eunjeon 설치를 막고 미리 설치한 python-mecab-ko를 사용한다.
공식 코드 변경은 한국어 tokenizer 경로를 로컬 BERT 폴더로 고정하는 한 곳뿐이다.
실행 중에는 사전·모델 다운로드가 없으며, 모델은 별도 작업 프로세스에 상주한다.
어댑터는 자격 증명을 전달하지 않고 최대 90초에 작업 프로세스를 중단한다.
ONNX는 한국어 BERT 피처를 생략하지 않은 float32 변환본이다.

개발 PC에서 CPU 4스레드, 2.9~4.3초 길이의 짧은 안내 5개로 측정한 결과:

| 방식 | 문장 합성 시간 | 최초 모델 초기화 |
| --- | --- | --- |
| Melo PyTorch | 약 4.4~6.2초 | 약 20.7초 |
| Melo ONNX | 첫 합성 4.30초, 이후 약 2.75~3.70초 | 약 21.7초 |

짧은 응답 “네.”는 1.185초 음성 생성에 0.567초, 초기 로딩에 19.691초가 걸렸다.
실제 AI-Clerk Node 음성 경로의 Melo ONNX TTS→로컬 STT 검사도 통과했으며
초기화와 전체 문장 인식을 포함한 검사 전체 시간은 39초였다.

1스레드 PyTorch 비교는 8~13초로 더 느렸다. 모두 현재 개발 PC에서의 소수 표본이며
배포 PC 성능이나 전체 ASR→주문 해석→재생 지연을 뜻하지 않는다.
ONNX도 아직 무지연 대화 수준이 아니므로 주문 서버 기본 프로필은 자동 변경하지 않았다.
GUI는 설치된 Melo ONNX를 우선 선택하고 최근 샘플을 불러온다. 적용 버튼을 눌러야 기본값이 바뀐다.
`LOCAL_TTS_PROFILE`이 별도로 지정되어 있으면 해당 설정이 우선한다.
비교용 PyTorch는 `melo-kr.json`, ONNX는 `melo-kr-onnx.json`이다.
미리듣기는 매번 별도 프로세스이므로 초기 로딩도 표시한다. 실제 서버는 대화 사이에 엔진을 재사용한다.
현재 전송은 완성된 WAV 방식이다. 시작 시 사전 준비, 고정 안내 사전 생성/캐시,
문장 단위 조기 재생은 아직 구현하지 않았으며 속도 우선 배포 전 추가 작업이 필요하다.

### Qwen Sohee 고품질 비교 (2026-10-27 추가)

Supertonic의 미리듣기에서도 억양·음색이 인위적이라는 사용자 피드백에 따라 별도 모델을 추가했다. Qwen 공식 문서는 Sohee를 한국어 여성 화자로 소개하고, 1.7B CustomVoice는 말투 지시를 지원한다. 원본 모델은 Apache-2.0, qwen3-tts.cpp와 GGML은 MIT다. 실제 자연스러움의 개선 여부는 동일 문장으로 청취 평가해야 하며 모델 크기나 자동 인식 성공만으로 단정하지 않는다.

**CPU 지연 주의:** 개발 PC Intel Core Ultra 7 155U, CPU 4스레드에서 “안녕하세요. 주문을 도와드릴게요.”는 4.64초 음성 생성에 19.793초, 최초 로딩에 3.52초가 걸렸다. 한 번의 측정이며 배포 PC의 성능 보증이 아니다. 실제 Node 음성 경로의 TTS→STT 검사도 통과했지만 전체 37초가 걸렸다. 따라서 **주문 서버의 기본 설정은 자동 교체하지 않았다.** GUI는 설치된 Qwen을 먼저 보여주며, 청취 후 사용자가 `기본 안내로 적용`을 누를 때만 저장한다. 적용 전 지연 경고를 다시 표시한다. 서버 제한 시간은 기존 120초로 유지하며 긴 안내는 시간 초과할 수 있다.

```powershell
.\.venv-speech\Scripts\python.exe scripts\setup-qwen-tts.py
.\Start-Voice-Lab.cmd
```

모델 2개 약 2.33GB와 실행기 ZIP 약 663MB를 내려받고 SHA256을 검증한다. 임시·추출 파일을 위해 총 5GB 이상의 여유 공간을 권장한다. 모델은 `.models/qwen3-tts-1.7b`, 실행기는 `.runtimes/qwen3-tts-0.2.9`에 저장한다. 시스템 CUDA 설치나 GPU는 필요 없다. 공개 Windows 배포 묶음의 네이티브 DLL만 사용하며, 그 묶음에는 NVIDIA CUDA 의존 DLL도 포함되어 있다. **추론은 CPU로 명시적으로 고정**한다. CUDA 초기화 실패 진단이 나와도 CPU 동작에는 영향이 없는 것을 이번 실행에서 확인했다. Java 앱/MSI는 설치·실행하지 않는다. DLL·모델·샘플은 프로젝트 소스 배포에서 제외하며 런타임을 별도로 재배포한다면 NVIDIA 구성요소를 포함한 각 배포 조건을 추가 검토해야 한다.

고정 버전:

- GGUF: `Serveurperso/Qwen3-TTS-GGUF@b7ee2e8c7459c3bea99da23e3d178125a7d1713c` (Qwen 공식 배포가 아닌 커뮤니티 변환본)
- Windows runtime: `Danmoreng/qwen-tts-studio v0.2.9`에 포함된 `qwen3-tts.cpp@16bb5afcd06311031c72a8488f8d59660dc2fb46`
- 모델·실행기 라이선스, 해시 manifest, 연결용 C 헤더를 해당 폴더에 보관한다. 실행 시 다운로드하거나 임의 프로필 DLL을 불러오지 않는다.

`server/tts_profiles/qwen-sohee.json`은 `engine: qwen_cpp`, 모델 폴더, `model_file`, `speaker: sohee`, `instruction`을 사용한다. Supertonic의 목소리 JSON과는 호환되지 않는다. 새 엔진에 맞는 GGUF를 사용하되 결과 WAV 계약은 동일하다. 속도는 1.0을 유지하며 말투 지시로 편안한 속도와 자연스러운 호흡을 요청한다. 지시는 모델이 해석하는 입력으로 효과를 보증하지 않는다. 0.6B CustomVoice 파일명도 어댑터에서 허용하지만 현재 설치·검증한 모델은 1.7B이며, 0.6B에서는 말투 지시를 비워야 한다.

GUI의 모델 선택 목록에서 Qwen과 기존 Supertonic을 전환한다. `이 설정의 최근 음성`으로 동일 설정의 저장된 결과를 다시 불러올 수 있고, 첫 실행 시 Qwen 샘플이 있으면 자동으로 불러오지만 자동 재생하지 않는다. 미리듣기는 최대 300초 기다린 후 자신이 실행한 합성 프로세스만 종료한다. 실제 서버의 모델은 프로세스 안에서 재사용한다. C/C++ 진단 출력이 JSON 통신을 깨뜨리지 않도록 별도 출력 경로를 확보했다.

고정 안내 사전 생성·캐시나 별도 고성능 합성 서버는 향후 지연 개선 선택지이며, **이번 변경에 자동 캐시/원격 서버/네트워크 음성 전송은 포함하지 않는다.** 기존 Nemotron ASR, 마이크 설정, 주문 규칙과 API 키 설정은 변경하지 않았다.

### 기존 Supertonic 설치

기존 개발 PC에는 모델과 여성 F1~F5가 준비되어 있다. 새 PC에서 TTS만 준비하려면 다음을 실행한다. 마이크 녹음, Claude 호출 또는 주문은 발생하지 않는다.

```powershell
.\.venv-speech\Scripts\python.exe -m pip install -r server\speech-requirements.txt
.\.venv-speech\Scripts\python.exe scripts\setup-tts.py
.\Start-Voice-Lab.cmd
```

설치 스크립트는 공식 모델 리비전 `3cadd1ee6394adea1bd021217a0e650ede09a323`의 약 400MB 파일을 해시 검증하여 저장한다. 기존 파일이 다르면 덮어쓰지 않고 중단한다. LICENSE, 모델 카드, 해시 manifest도 `.models/supertonic-3`에 보관한다. 실행 중에는 다운로드하지 않는다. STT까지 준비하는 기존 `setup-speech.py`도 이제 Supertonic을 기본 설치한다. 기존 Piper까지 새로 받으려면 `--legacy-piper`를 추가한다.

GUI에서 여성 음성 선택 → `① 음성 생성` → `② 미리듣기` → `③ 기본 안내로 적용` 순서로 사용한다. Windows 기본 출력 장치로 재생하므로 수화기로 듣고 싶으면 Windows 출력 장치를 수화기로 지정한다. 생성 파일과 문장은 `data/tts-previews`에 보관되며 Git·배포 패키지에서 제외한다. 민감한 문장은 입력하지 않는 것을 권장한다. 이 화면은 테스트용이고 실제 주문 서버와 별도로 실행된다.

적용은 `server/tts_profiles/default.json`을 변경하고 이전 설정 하나를 `default.json.previous`에 보존한다. 실행 중인 서버는 자동 종료하지 않는다. **ASR 수화기 연동 중지 → AI-Clerk 서버 종료 → 서버 실행 → 수화기 연동 시작** 순서로 다시 연결한다. `.env`에 `LOCAL_TTS_PROFILE`을 별도로 지정했다면 그 파일이 우선하며, GUI의 기본 프로필 변경만으로는 별도 프로필을 바꾸지 않는다.

## 모델 파일 형식과 교체 계약

모든 TTS가 공유하는 단일 보이스 파일 표준은 없다. 여기서는 CPU 추론에 널리 쓰이는 ONNX를 기본 모델 형식으로 선택했다. Supertonic은 ONNX 4개와 토큰·모델 설정 JSON 묶음이며, 목소리 스타일은 **해당 모델과 호환되는 JSON**이다. 다른 계열의 ONNX나 임의의 JSON을 이름만 바꾸어 쓸 수는 없다. WAV는 모델이 아니라 합성 결과다.

```json
{
  "name": "Korean female guide",
  "engine": "supertonic",
  "model": "supertonic-3",
  "model_path": "../../.models/supertonic-3",
  "voice_path": "../../.models/supertonic-3/voice_styles/F1.json",
  "language": "ko",
  "speed": 1.0,
  "steps": 8
}
```

프로필 내부 경로는 **프로필 파일 위치 기준**이다. `.env`의 `LOCAL_TTS_PROFILE` 상대 경로만 프로젝트 루트 기준이다. `speed`는 0.7~1.5, `steps`는 2~16으로 검증한다. 같은 계열의 새 모델은 호환 모델 폴더·목소리를 프로필에 지정하고 GUI에서 검증한다. 예전 Piper는 `server/tts_profiles/piper-legacy.json`을 명시적으로 선택한다. 기존 `LOCAL_TTS_MODEL_PATH` 값만으로는 새 기본 엔진을 바꾸지 않는다.

다른 엔진 계열을 추가할 때는 `server/tts_backends`에 `synthesize(text) -> (1차원 float32 음성, 실제 sample_rate)` 어댑터를 작성하고 `load_profile` 검증과 `create_backend`에 등록한다. 프로필에서 임의 Python 코드나 외부 URL을 실행하지 않는다. 서버는 엔진에 관계없이 기존 `{mimeType: "audio/wav", base64: ...}` 계약을 유지하므로 ASR·주문 처리 코드를 변경하지 않는다. WAV 헤더는 실제 샘플링 주파수를 사용하며 피치·속도를 바꾸기 위해 헤더만 조작하지 않는다.

## 검증과 음질 문제 구분

`npm test`는 서버 회귀 검사, `.venv-speech\Scripts\python.exe -m unittest discover -s tests -p test_tts.py`는 프로필·오디오·엔진 재사용 검사다. `node scripts/check-speech.js`는 API 없이 실제 로컬 TTS→STT를 확인한다. 이는 수화기 음질이나 사용자가 선호하는 음색을 보증하지 않는다.

미리듣기의 원본 WAV는 정상인데 수화기 연동에서만 왜곡된다면 모델 문제가 아니라 출력 장치·리샘플링·재생 경로를 추가 점검해야 한다. 새 모델의 기본 출력을 직접 Windows로 재생하는 GUI는 이 구분에도 사용한다. 실제 저전력 배포 PC의 지연과 메모리는 별도 측정한다.
