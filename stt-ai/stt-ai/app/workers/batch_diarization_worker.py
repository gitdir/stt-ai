import json
import sys
import time

from app.stt.diarization_service import DiarizationService
from config.settings import get_client_dirs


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


def get_overlap(
    start1: float,
    end1: float,
    start2: float,
    end2: float,
) -> float:
    """
    두 시간 구간이 실제로 겹치는 시간을 반환한다.
    """

    return max(
        0.0,
        min(end1, end2)
        - max(start1, start2),
    )


def find_speaker(
    segment_start: float,
    segment_end: float,
    diarization: list[dict],
) -> str:
    """
    Whisper segment와 가장 많이 겹치는 화자를 찾는다.
    """

    speaker_overlap = {}

    for diarization_segment in diarization:
        start = float(
            diarization_segment["start"]
        )

        end = float(
            diarization_segment["end"]
        )

        speaker = diarization_segment["speaker"]

        overlap = get_overlap(
            segment_start,
            segment_end,
            start,
            end,
        )

        if overlap <= 0:
            continue

        speaker_overlap[speaker] = (
            speaker_overlap.get(
                speaker,
                0.0,
            )
            + overlap
        )

    if speaker_overlap:
        return max(
            speaker_overlap,
            key=speaker_overlap.get,
        )

    # 겹치는 구간이 전혀 없는 경우
    # segment 중간점과 가장 가까운 화자를 찾는다.
    segment_middle = (
        segment_start
        + segment_end
    ) / 2

    nearest_speaker = "UNKNOWN"
    nearest_distance = float("inf")

    for diarization_segment in diarization:
        diarization_middle = (
            float(diarization_segment["start"])
            + float(diarization_segment["end"])
        ) / 2

        distance = abs(
            segment_middle
            - diarization_middle
        )

        if distance < nearest_distance:
            nearest_distance = distance
            nearest_speaker = (
                diarization_segment["speaker"]
            )

    return nearest_speaker


def build_dialogue(
    whisper_segments: list[dict],
    diarization: list[dict],
) -> list[dict]:
    """
    Whisper word timestamp 기준으로 각 단어에 화자를 배정하고,
    같은 화자의 연속 단어를 하나의 대화 블록으로 합친다.

    words가 없는 기존 데이터는 segment 단위 방식으로 처리한다.
    """

    dialogue = []

    def append_dialogue_item(
        speaker: str,
        start: float,
        end: float,
        item_text: str,
    ):
        item_text = str(item_text).strip()

        if not item_text:
            return

        if (
            dialogue
            and dialogue[-1]["speaker"] == speaker
        ):
            dialogue[-1]["end"] = round(end, 3)
            dialogue[-1]["text"] = (
                dialogue[-1]["text"].rstrip()
                + " "
                + item_text
            )
            return

        dialogue.append({
            "speaker": speaker,
            "start": round(start, 3),
            "end": round(end, 3),
            "text": item_text,
        })

    for segment in whisper_segments:
        words = segment.get("words") or []

        # 새 STT 데이터: 단어별 timestamp를 사용한다.
        if words:
            for word in words:
                word_text = str(
                    word.get("word", "")
                ).strip()

                if not word_text:
                    continue

                word_start = float(
                    word.get(
                        "start",
                        segment.get("start", 0),
                    )
                )

                word_end = float(
                    word.get(
                        "end",
                        word_start,
                    )
                )

                speaker = find_speaker(
                    word_start,
                    word_end,
                    diarization,
                )

                append_dialogue_item(
                    speaker,
                    word_start,
                    word_end,
                    word_text,
                )

            continue

        # 기존 work 데이터 호환:
        # words가 없으면 segment 전체에 화자를 배정한다.
        segment_text = str(
            segment.get("text", "")
        ).strip()

        if not segment_text:
            continue

        segment_start = float(
            segment.get("start", 0)
        )

        segment_end = float(
            segment.get(
                "end",
                segment_start,
            )
        )

        speaker = find_speaker(
            segment_start,
            segment_end,
            diarization,
        )

        append_dialogue_item(
            speaker,
            segment_start,
            segment_end,
            segment_text,
        )

    return dialogue



def main():
    # ------------------------------------------------
    # client_key 확인
    # ------------------------------------------------
    if len(sys.argv) < 2:
        print(
            "[DIARIZATION] client_key가 없습니다."
        )
        print(
            "[DIARIZATION] 사용법: "
            "python -m "
            "app.workers.batch_diarization_worker "
            "<client_key>"
        )
        sys.exit(1)

    client_key = sys.argv[1].strip()

    if not client_key:
        print(
            "[DIARIZATION] "
            "client_key가 올바르지 않습니다."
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
            "[DIARIZATION] "
            f"client_key 오류: {error}"
        )
        sys.exit(1)

    work_dir = dirs["work"]
    status_dir = dirs["status"]

    # ------------------------------------------------
    # 해당 client_key의 work 파일만 조회
    # ------------------------------------------------
    work_files = sorted(
        work_dir.glob("*.json")
    )

    if not work_files:
        print(
            "[DIARIZATION] "
            "처리할 파일이 없습니다. "
            f"(client_key={client_key})"
        )
        return

    print(
        f"[DIARIZATION] client_key: "
        f"{client_key}"
    )

    print(
        f"[DIARIZATION] 처리 대상: "
        f"{len(work_files)}개"
    )

    # 이 worker 안에서만 pyannote를 GPU에 올린다.
    diarization_service = (
        DiarizationService()
    )

    for work_path in work_files:
        customer_key = work_path.stem
        filename = work_path.name

        try:
            with open(
                work_path,
                "r",
                encoding="utf-8",
            ) as file:
                work_data = json.load(file)

            # 다른 client의 work 데이터가
            # 잘못 들어온 경우 처리하지 않는다.
            work_client_key = str(
                work_data.get(
                    "client_key",
                    client_key,
                )
            )

            if work_client_key != client_key:
                print(
                    "[DIARIZATION] 건너뜀: "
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

            filename = str(
                work_data.get(
                    "source_file",
                    filename,
                )
            )

            wav_path = work_data.get(
                "wav_path"
            )

            if not wav_path:
                raise RuntimeError(
                    "WAV 파일 경로가 없습니다."
                )

            from pathlib import Path

            wav_path = Path(wav_path)

            if not wav_path.exists():
                raise FileNotFoundError(
                    f"WAV 파일이 없습니다: "
                    f"{wav_path}"
                )

            print()

            print(
                f"[DIARIZATION] 시작: "
                f"{filename}"
            )

            update_status(
                status_dir,
                client_key,
                customer_key,
                filename,
                "DIARIZATION_PROCESSING",
                "상담원과 고객의 음성을 "
                "구분하고 있습니다.",
            )

            start_time = time.time()

            diarization = (
                diarization_service.diarize(
                    wav_path,
                    min_speakers=1,
                    max_speakers=2,
                )
            )

            dialogue = build_dialogue(
                work_data.get(
                    "segments",
                    [],
                ),
                diarization,
            )

            diarization_seconds = round(
                time.time() - start_time,
                2,
            )

            work_data[
                "diarization"
            ] = diarization

            work_data[
                "dialogue"
            ] = dialogue

            work_data[
                "diarization_seconds"
            ] = diarization_seconds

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
                "DIARIZATION_DONE",
                "화자 분리가 완료되었습니다.",
            )

            print(
                f"[DIARIZATION] 완료: "
                f"{filename} "
                f"({diarization_seconds}초)"
            )

            print(
                f"[DIARIZATION] "
                f"대화 블록: "
                f"{len(dialogue)}개"
            )

        except Exception as error:
            print(
                f"[DIARIZATION] 실패: "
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


if __name__ == "__main__":
    main()