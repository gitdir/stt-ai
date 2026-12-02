import json
import shutil
import sys
import time
from pathlib import Path

from app.llm.qwen_service import QwenService
from config.settings import get_client_dirs


def update_status(
    status_dir: Path,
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
            "[QWEN] client_key가 없습니다."
        )
        print(
            "[QWEN] 사용법: "
            "python -m "
            "app.workers.batch_qwen_worker "
            "<client_key>"
        )
        sys.exit(1)

    client_key = sys.argv[1].strip()

    if not client_key:
        print(
            "[QWEN] client_key가 올바르지 않습니다."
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
            f"[QWEN] client_key 오류: {error}"
        )
        sys.exit(1)

    work_dir = dirs["work"]
    completed_dir = dirs["completed"]
    failed_dir = dirs["failed"]
    status_dir = dirs["status"]

    # ------------------------------------------------
    # 해당 client_key의 work 파일만 조회
    # ------------------------------------------------
    work_files = sorted(
        work_dir.glob("*.json")
    )

    if not work_files:
        print(
            "[QWEN] 처리할 파일이 없습니다. "
            f"(client_key={client_key})"
        )
        return

    print(
        f"[QWEN] client_key: {client_key}"
    )

    print(
        f"[QWEN] 처리 대상: "
        f"{len(work_files)}개"
    )

    qwen = QwenService()

    for work_index, work_path in enumerate(
        work_files,
        start=1,
    ):
        customer_key = work_path.stem
        source_file = work_path.name

        audio_path = None
        wav_path = None

        try:
            # ------------------------------------------
            # STT + 화자분리 중간 데이터 읽기
            # ------------------------------------------
            with open(
                work_path,
                "r",
                encoding="utf-8",
            ) as file:
                work_data = json.load(file)

            # 다른 client의 데이터가 잘못 들어온 경우
            # 분석하지 않는다.
            work_client_key = str(
                work_data.get(
                    "client_key",
                    client_key,
                )
            )

            if work_client_key != client_key:
                print(
                    "[QWEN] 건너뜀: "
                    f"{work_path.name} "
                    "(client_key 불일치)"
                )
                continue

            customer_key = str(
                work_data.get(
                    "customer_key",
                    customer_key,
                )
            )

            source_file = str(
                work_data.get(
                    "source_file",
                    source_file,
                )
            )

            audio_path_value = work_data.get(
                "audio_path"
            )

            if audio_path_value:
                audio_path = Path(
                    audio_path_value
                )

            wav_path_value = work_data.get(
                "wav_path"
            )

            if wav_path_value:
                wav_path = Path(
                    wav_path_value
                )

            transcript = str(
                work_data.get(
                    "transcript",
                    "",
                )
            )

            dialogue = work_data.get(
                "dialogue",
                [],
            )

            # 화자분리 worker가 정상적으로
            # 처리되었는지 확인한다.
            if not dialogue:
                raise RuntimeError(
                    "화자 분리 대화 데이터가 없습니다."
                )

            print()

            print(
                f"[QWEN] 시작 "
                f"({work_index}/{len(work_files)}): "
                f"{source_file}"
            )

            update_status(
                status_dir,
                client_key,
                customer_key,
                source_file,
                "LLM_PROCESSING",
                "AI가 상담 내용을 분석하고 있습니다.",
            )

            start_time = time.time()

            # ==========================================
            # 1. SPEAKER_00 / SPEAKER_01 역할 판별
            # ==========================================
            print(
                "[QWEN] 화자 역할 판별 중..."
            )

            speaker_mapping = (
                qwen.detect_speakers(
                    dialogue
                )
            )

            print(
                "[QWEN] 화자 역할:",
                speaker_mapping,
            )

            # ==========================================
            # 2. 화자 대화 2차 보정
            #
            # Pyannote 결과를 기본으로 사용하되,
            # 짧은 맞장구 등 문맥상 명백한 화자 배정 오류만
            # Qwen이 보정한다.
            # 원문 텍스트와 대화 순서는 변경하지 않는다.
            # ==========================================
            print(
                "[QWEN] 화자 대화 보정 중..."
            )

            mapped_dialogue = (
                qwen.refine_dialogue(
                    dialogue,
                    speaker_mapping,
                )
            )

            # ==========================================
            # 3. 상담 내용 분석
            # ==========================================
            print(
                "[QWEN] 상담 내용 분석 중..."
            )

            analysis_error = None
            analysis = None

            # qwen.analyze() 자체의 재시도와 별개로
            # 한 파일의 최종 분석이 실패했을 경우
            # 해당 파일만 다시 분석한다.
            max_analysis_attempts = 3

            for analysis_attempt in range(
                1,
                max_analysis_attempts + 1,
            ):
                try:
                    print(
                        "[QWEN] 상담 분석 시도 "
                        f"{analysis_attempt}/"
                        f"{max_analysis_attempts}"
                    )

                    analysis = qwen.analyze(
                        transcript=transcript,
                        dialogue=mapped_dialogue,
                    )

                    analysis_error = None

                    print(
                        "[QWEN] 상담 분석 성공"
                    )

                    break

                except Exception as error:
                    analysis_error = str(error)

                    print(
                        "[QWEN] 상담 분석 실패 "
                        f"({analysis_attempt}/"
                        f"{max_analysis_attempts}): "
                        f"{analysis_error}"
                    )

                    if (
                        analysis_attempt
                        < max_analysis_attempts
                    ):
                        print(
                            "[QWEN] 3초 후 "
                            "상담 분석을 다시 시도합니다."
                        )

                        time.sleep(3)

            # 모든 상담 분석 재시도가 실패한 경우
            # 상담 분석만 실패 처리하고
            # 화자분리 결과는 그대로 보존한다.
            if analysis is None:
                print(
                    "[QWEN] 상담 분석 최종 실패 "
                    "(화자 결과는 보존)"
                )

                analysis = {
                    "summary": "",
                    "category": "",
                    "sentiment": "",
                    "keywords": [],
                    "issues": [],
                    "follow_up_required": False,
                    "follow_up_reason": "",
                    "error": (
                        analysis_error
                        or "상담 분석 실패"
                    ),
                }

            llm_seconds = round(
                time.time() - start_time,
                2,
            )

            # ==========================================
            # 4. 최종 결과 생성
            # ==========================================
            result_data = {
                "client_key": client_key,

                "customer_key":
                    customer_key,

                "source_file":
                    source_file,

                "transcript":
                    transcript,

                "segments":
                    work_data.get(
                        "segments",
                        [],
                    ),

                # pyannote의 원본 화자 구간
                "diarization":
                    work_data.get(
                        "diarization",
                        [],
                    ),

                # SPEAKER -> agent/customer 매핑
                "speaker_mapping":
                    speaker_mapping,

                # PySide6 채팅 UI에서 사용할 데이터
                "dialogue":
                    mapped_dialogue,

                # 상담 내용 분석 결과
                "analysis":
                    analysis,

                "processing_time": {
                    "stt_seconds":
                        work_data.get(
                            "stt_seconds",
                            0,
                        ),

                    "diarization_seconds":
                        work_data.get(
                            "diarization_seconds",
                            0,
                        ),

                    "llm_seconds":
                        llm_seconds,
                },
            }

            result_path = (
                completed_dir
                / f"{customer_key}.json"
            )

            with open(
                result_path,
                "w",
                encoding="utf-8",
            ) as file:
                json.dump(
                    result_data,
                    file,
                    ensure_ascii=False,
                    indent=2,
                )

            # ==========================================
            # 5. 원본 음성 processing -> completed
            # ==========================================
            if (
                audio_path
                and audio_path.exists()
            ):
                completed_audio_path = (
                    completed_dir
                    / audio_path.name
                )

                # 동일 파일이 이미 있으면
                # 기존 파일을 제거한다.
                if completed_audio_path.exists():
                    completed_audio_path.unlink()

                shutil.move(
                    str(audio_path),
                    str(completed_audio_path),
                )

            # ==========================================
            # 6. 임시 WAV 삭제
            # ==========================================
            if (
                wav_path
                and wav_path.exists()
            ):
                wav_path.unlink()

            # ==========================================
            # 7. 중간 work JSON 삭제
            # ==========================================
            if work_path.exists():
                work_path.unlink()

            update_status(
                status_dir,
                client_key,
                customer_key,
                source_file,
                "COMPLETED",
                "분석이 완료되었습니다.",
            )

            print(
                f"[QWEN] 완료: "
                f"{source_file} "
                f"({llm_seconds}초)"
            )

            if analysis_error:
                print(
                    "[QWEN] 참고: "
                    "상담 내용 분석에는 오류가 있었지만 "
                    "화자 구분 결과는 정상 저장되었습니다."
                )

        except Exception as error:
            print(
                f"[QWEN] 실패: "
                f"{source_file}: {error}"
            )

            update_status(
                status_dir,
                client_key,
                customer_key,
                source_file,
                "FAILED",
                str(error),
            )

            # Qwen 전체 단계가 실패한 경우
            # 원본 음성을 failed로 이동한다.
            if (
                audio_path
                and audio_path.exists()
            ):
                failed_audio_path = (
                    failed_dir
                    / audio_path.name
                )

                # 동일 이름의 실패 파일이 있다면
                # 덮어쓸 수 있도록 제거한다.
                if failed_audio_path.exists():
                    failed_audio_path.unlink()

                shutil.move(
                    str(audio_path),
                    str(failed_audio_path),
                )

            # 실패 원인을 확인하고 재실행할 수 있도록
            # work JSON과 WAV는 삭제하지 않는다.

        # 마지막 파일 뒤에는 기다릴 필요가 없다.
        if work_index < len(work_files):
            print(
                "[QWEN] 다음 파일 처리 전 "
                "3초 대기..."
            )

            time.sleep(3)


if __name__ == "__main__":
    main()