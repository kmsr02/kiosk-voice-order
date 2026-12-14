# 외부 구성요소

이 공개용 스냅샷은 음성 모델과 네이티브 실행 파일을 재배포하지 않습니다.
설치 스크립트가 참조하는 고정 버전·다운로드 주소·체크섬과 각 공급자의 이용 조건을 확인하세요.

- Node.js 패키지: [package-lock.json](AI-Clerk/package-lock.json).
- Python ASR 패키지: [pyproject.toml](KIOSK_ASR/pyproject.toml).
- ASR 모델·네이티브 런타임: [설치 구현](KIOSK_ASR/src/kiosk_asr/provision.py), [ASR 설명](KIOSK_ASR/README.md).
- TTS/STT 엔진·모델과 개별 이용 조건: [음성 모델 문서](AI-Clerk/speech-models.md).
- 메뉴 데이터의 출처와 복사 범위: [메뉴 출처](AI-Clerk/docs/menu-source.md).

각 구성요소의 라이선스는 해당 공급자의 조건을 따릅니다. 저장소 전체에 임의의 오픈소스 라이선스를 새로 부여하지 않았습니다.
