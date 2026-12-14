# 한국어 키오스크 음성 주문 시스템

USB 수화기의 한국어 음성을 주문으로 연결하는 Windows 기반 시제품입니다.
음성 인식·합성은 로컬에서 처리하고, Claude가 해석한 주문 의도는 서버의 메뉴·상태 규칙으로 검증합니다.

## 주요 구현

- **주문 서버:** 메뉴·옵션·수량, 확인 질문, 장바구니 변경, 중복 요청과 지연 응답 처리.
- **음성 입력:** Nemotron 기반 한국어 ASR, 말끝 판정, 짧은 발화의 선택적 재인식.
- **대화 연결:** 안내 중 발화 감지와 안내 중단, 첫 음절 보존용 메모리 버퍼.
- **로컬 TTS:** 교체 가능한 음성 백엔드와 Ppaso 프로필.
- **테스트 도구:** 주문 API 모의 시연, ASR Lab, 수화기 주문 체험 GUI.

## 구성

```text
USB 수화기 → KIOSK_ASR → AI-Clerk 주문 API
                             ↓
                    Claude 주문 의도 해석
                             ↓
                 메뉴·대화 상태 검증 → 로컬 TTS
```

`AI-Clerk/`는 Node.js 서버와 음성 합성 어댑터, `KIOSK_ASR/`는 Python 음성 입력·연동 모듈입니다.
두 폴더를 형제 경로로 유지하세요.

## API 키 없이 확인하기

Node.js 22.15 이상에서 저장소 루트 기준으로 실행합니다.

```powershell
cd AI-Clerk
npm.cmd ci
npm.cmd test
npm.cmd run demo
```

모의 데모는 임시 로컬 HTTP 서버로 주문·옵션·결제 안내·주문번호 흐름을 확인합니다.
실제 음성 모델이나 마이크·Claude API는 사용하지 않습니다.
텍스트 주문 화면은 `npm.cmd run test:chat:mock`으로 열 수 있습니다.

## 음성 기능 설치

ASR에는 Python 3.11 이상이 필요합니다. 실제 음성 주문 GUI는 Windows를 대상으로 합니다.

```powershell
cd KIOSK_ASR
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\kiosk-asr.exe download
```

위 명령은 저장소 루트에서 시작합니다. AI-Clerk의 TTS 환경과 `.env`는
[서버 설치 안내](AI-Clerk/README.md)와 [음성 모델 안내](AI-Clerk/speech-models.md)에 따라 별도로 준비합니다.
`.env.example`을 `.env`로 복사한 뒤 자신의 키와 키오스크 토큰을 입력하세요.
모델 준비 뒤 `KIOSK_ASR/Start-Voice-Order-Test.cmd`를 실행합니다.
실제 주문 해석에는 Claude API 사용료가 발생합니다.

## 검증과 범위

[공개 준비 검증 결과](VALIDATION.md)에 실행한 검사와 한계를 기록합니다.
실제 카드 결제·포인트 적립·영수증 출력은 모의 처리이며 상용 결제 시스템이 아닙니다.
화자 분리, 주변 사람의 말 차단, 서버 재시작 후 주문 복원은 구현 범위 밖입니다.

## 문서

- [주문 서버 상세 설명](AI-Clerk/README.md)
- [ASR 설치·실행·제약](KIOSK_ASR/README.md)
- [연동 규약](AI-Clerk/docs/integration.md)
- [외부 구성요소와 출처](THIRD_PARTY.md)

이 저장소는 개발 폴더의 공개용 소스 스냅샷입니다. 모델·녹음·비밀키·가상환경·기존 팀 저장소 이력은 포함하지 않습니다.
