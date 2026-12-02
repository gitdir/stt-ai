import json
import shutil
import time
from pathlib import Path

from app.llm.qwen_service import QwenService
from app.stt.whisper_service import WhisperService
from config.settings import (
    READY_DIR,
    PROCESSING_DIR,
    COMPLETED_DIR,
    FAILED_DIR,
    SUPPORTED_AUDIO_EXTENSIONS,
)


class STTWorker:
    def __init__(self):
        self.stt = WhisperService()
        self.qwen = QwenService()

    def run(self):
        files = self.get_ready_files()

        print(f"[WORKER] 처리 대상: {len(files)}개")

        for source_path in files:
            self.process_file(source_path)

    def get_ready_files(self):
        return sorted(
            path
            for path in READY_DIR.iterdir()
            if path.is_file()
            and path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS
        )

    def process_file(self, source_path: Path):
        customer_key = source_path.stem
        processing_path = PROCESSING_DIR / source_path.name

        print()
        print("=" * 60)
        print(f"[START] {source_path.name}")
        print(f"[CUSTOMER] {customer_key}")

        total_start = time.time()

        try:
            # 처리 시작 전에 ready -> processing 이동
            shutil.move(str(source_path), str(processing_path))

            # 1. STT
            print("[STT] 시작")
            stt_start = time.time()

            stt_result = self.stt.transcribe(str(processing_path))

            stt_seconds = round(time.time() - stt_start, 2)

            print(f"[STT] 완료 ({stt_seconds}초)")

            # -------------------------------------------------
            # TODO:
            # 다음 단계에서 customer_key로 회사 DB를 조회합니다.
            #
            # 예:
            # 상담원
            # 계약 성공/실패
            # 기타 상담 관련 정보
            # -------------------------------------------------

            # 2. Qwen 분석
            # 현재는 STT 내용만 전달합니다.
            # DB 연동 후 STT + DB 정보를 함께 전달하도록 변경합니다.
            print("[QWEN] 시작")
            qwen_start = time.time()

            analysis = self.qwen.analyze(stt_result["text"])

            qwen_seconds = round(time.time() - qwen_start, 2)

            print(f"[QWEN] 완료 ({qwen_seconds}초)")

            total_seconds = round(time.time() - total_start, 2)

            # DB 연동 전 임시 결과
            result = {
                "customer_key": customer_key,
                "source_file": source_path.name,
                "transcript": stt_result["text"],
                "segments": stt_result["segments"],
                "analysis": analysis,
                "processing": {
                    "stt_seconds": stt_seconds,
                    "llm_seconds": qwen_seconds,
                    "total_seconds": total_seconds,
                },
            }

            # DB 연동 전 확인용 임시 JSON
            result_path = COMPLETED_DIR / f"{customer_key}.json"

            with open(result_path, "w", encoding="utf-8") as file:
                json.dump(
                    result,
                    file,
                    ensure_ascii=False,
                    indent=2,
                )

            # 정상 처리 완료
            completed_audio = COMPLETED_DIR / processing_path.name

            shutil.move(
                str(processing_path),
                str(completed_audio),
            )

            print(f"[SUCCESS] {source_path.name}")
            print(f"[TOTAL] {total_seconds}초")

        except Exception as error:
            print(f"[FAILED] {source_path.name}")
            print(f"[ERROR] {error}")

            if processing_path.exists():
                failed_path = FAILED_DIR / processing_path.name

                shutil.move(
                    str(processing_path),
                    str(failed_path),
                )
