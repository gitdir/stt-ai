import json
import shutil
import sys
import time

from app.stt.audio_service import AudioService
from app.stt.whisper_service import WhisperService
from config.settings import (
    SUPPORTED_AUDIO_EXTENSIONS,
    get_client_dirs,
)


def update_status(
    status_dir,
    client_key: str,
    customer_key: str,
    filename: str,
    status: str,
    message: str,
):
    status_path = (
        status_dir
        / f"{customer_key}.json"
    )

    data = {
        "client_key": client_key,
        "customer_key": customer_key,
        "filename": filename,
        "status": status,
        "message": message,
    }

    with open(
        status_path,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2,
        )


def main():
    # ------------------------------------------------
    # client_key 확인
    # ------------------------------------------------
    if len(sys.argv) < 2:
        print(
            "[STT] client_key가 없습니다."
        )
        print(
            "[STT] 사용법: "
            "python -m app.workers.batch_stt_worker "
            "<client_key>"
        )
        sys.exit(1)

    client_key = sys.argv[1].strip()

    if not client_key:
        print(
            "[STT] client_key가 올바르지 않습니다."
        )
        sys.exit(1)

    # ------------------------------------------------
    # client_key별 디렉터리
    # ------------------------------------------------
    try:
        dirs = get_client_dirs(
            client_key
        )
    except ValueError as error:
        print(
            f"[STT] client_key 오류: {error}"
        )
        sys.exit(1)

    ready_dir = dirs["ready"]
    processing_dir = dirs["processing"]
    work_dir = dirs["work"]
    failed_dir = dirs["failed"]
    status_dir = dirs["status"]

    # ------------------------------------------------
    # 해당 client_key의 대기 파일만 조회
    # ------------------------------------------------
    audio_files = sorted(
        [
            path
            for path in ready_dir.iterdir()
            if (
                path.is_file()
                and path.suffix.lower()
                in SUPPORTED_AUDIO_EXTENSIONS
            )
        ]
    )

    if not audio_files:
        print(
            f"[STT] 처리할 음성파일이 없습니다. "
            f"(client_key={client_key})"
        )
        return

    print(
        f"[STT] client_key: {client_key}"
    )

    print(
        f"[STT] 처리 대상: "
        f"{len(audio_files)}개"
    )

    # Whisper는 이 worker 프로세스에서
    # 한 번만 GPU에 로드한다.
    whisper = WhisperService()

    for source_path in audio_files:
        customer_key = source_path.stem
        filename = source_path.name

        processing_path = (
            processing_dir
            / filename
        )

        # 화자분리에서도 사용할
        # 표준 작업용 WAV
        wav_path = (
            work_dir
            / f"{customer_key}.wav"
        )

        work_path = (
            work_dir
            / f"{customer_key}.json"
        )

        start_time = time.time()

        try:
            print()

            print(
                f"[STT] 시작: {filename}"
            )

            update_status(
                status_dir,
                client_key,
                customer_key,
                filename,
                "STT_PROCESSING",
                "음성을 텍스트로 변환하고 있습니다.",
            )

            # ready -> processing
            shutil.move(
                str(source_path),
                str(processing_path),
            )

            # ------------------------------------------------
            # 원본 음성을 16kHz / mono / PCM WAV로 표준화
            # ------------------------------------------------
            print(
                f"[STT] WAV 변환: {filename}"
            )

            AudioService.convert_to_wav(
                processing_path,
                wav_path,
            )

            # ------------------------------------------------
            # Whisper STT
            # ------------------------------------------------
            print(
                f"[STT] 음성 인식: {filename}"
            )

            stt_result = whisper.transcribe(
                str(wav_path)
            )

            stt_seconds = round(
                time.time() - start_time,
                2,
            )

            # ------------------------------------------------
            # 다음 worker가 사용할 중간 데이터
            # ------------------------------------------------
            work_data = {
                "client_key": client_key,
                "customer_key": customer_key,
                "source_file": filename,

                # 원본 파일
                "audio_path": str(
                    processing_path
                ),

                # 화자분리용 WAV
                "wav_path": str(
                    wav_path
                ),

                "transcript": stt_result.get(
                    "text",
                    "",
                ),

                "segments": stt_result.get(
                    "segments",
                    [],
                ),

                "stt_seconds": stt_seconds,

                # 다음 단계에서 채움
                "diarization": [],
                "dialogue": [],
            }

            with open(
                work_path,
                "w",
                encoding="utf-8",
            ) as file:
                json.dump(
                    work_data,
                    file,
                    ensure_ascii=False,
                    indent=2,
                )

            update_status(
                status_dir,
                client_key,
                customer_key,
                filename,
                "STT_DONE",
                "STT 처리가 완료되었습니다.",
            )

            print(
                f"[STT] 완료: "
                f"{filename} "
                f"({stt_seconds}초)"
            )

        except Exception as error:
            print(
                f"[STT] 실패: "
                f"{filename}: {error}"
            )

            update_status(
                status_dir,
                client_key,
                customer_key,
                filename,
                "FAILED",
                str(error),
            )

            # 작업용 WAV가 만들어졌다면 제거
            if wav_path.exists():
                wav_path.unlink()

            # processing으로 이동된 경우
            if processing_path.exists():
                failed_path = (
                    failed_dir
                    / processing_path.name
                )

                # 동일 이름의 실패 파일이 있다면 제거
                if failed_path.exists():
                    failed_path.unlink()

                shutil.move(
                    str(processing_path),
                    str(failed_path),
                )

            # ready에 그대로 남아있는 경우
            elif source_path.exists():
                failed_path = (
                    failed_dir
                    / source_path.name
                )

                # 동일 이름의 실패 파일이 있다면 제거
                if failed_path.exists():
                    failed_path.unlink()

                shutil.move(
                    str(source_path),
                    str(failed_path),
                )


if __name__ == "__main__":
    main()