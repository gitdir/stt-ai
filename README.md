# STT AI

음성 파일을 텍스트로 변환하고 화자를 구분한 뒤, LLM으로 상담 내용을 분석하는 STT 프로젝트입니다. FastAPI 서버와 PySide6 데스크톱 클라이언트로 구성되어 있습니다.

## 주요 기능

- Faster Whisper 기반 음성 인식
- 화자 구분 및 발화 구간 처리
- Qwen 기반 상담 내용 분석
- 작업 큐를 이용한 배치 처리
- 음성 업로드 및 분석 결과 확인용 데스크톱 클라이언트

## 구성

- `stt-ai/stt-ai/`: API 서버, STT·화자 구분·LLM 처리 워커
- `stt-ai-client/stt-ai-client/`: PySide6 클라이언트 및 설치 프로그램 설정

## 실행 전 준비

서버는 Python 의존성 외에 Whisper 모델, Ollama의 Qwen 모델, Oracle 접속 설정 등 실행 환경이 필요합니다. 현재 서버 경로는 `/opt/stt-ai`를 기준으로 설정되어 있습니다. 환경별 경로와 `.env` 설정을 확인한 뒤 실행하세요.

```bash
cd stt-ai/stt-ai
pip install -r requirements.txt
uvicorn app.api.server:app --host 0.0.0.0 --port 8000
```

클라이언트는 PySide6가 설치된 Python 환경에서 `stt-ai-client/stt-ai-client/main.py`를 실행합니다. API 접속 주소는 배포 환경에 맞게 설정해야 합니다.

실제 음성, 분석 결과, 로그, 환경 변수와 빌드 산출물은 저장소에서 제외합니다.
