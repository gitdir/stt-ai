import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from pydantic import BaseModel

from config.settings import (
    QUEUE_DIR,
    SUPPORTED_AUDIO_EXTENSIONS,
    get_client_dirs,
)


app = FastAPI(
    title="STT AI Server",
    version="1.1.0",
)


class DeleteFilesRequest(BaseModel):
    client_key: str
    customer_keys: list[str]


def get_dirs(client_key: str):
    """
    client_key를 검증하고 해당 PC의 작업 디렉터리를 반환한다.
    """
    try:
        return get_client_dirs(
            client_key
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )


def is_queue_runner_running() -> bool:
    """Queue Runner가 이미 실행 중인지 확인한다."""
    check = subprocess.run(
        ["pgrep", "-f", "app.workers.queue_runner"],
        capture_output=True,
        text=True,
    )
    return check.returncode == 0


def enqueue_analysis(client_key: str) -> Path:
    """client_key 분석 요청을 큐에 등록한다. 동일 client_key 중복 큐는 만들지 않는다."""
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)

    for queue_path in QUEUE_DIR.glob("*.json"):
        try:
            with open(queue_path, "r", encoding="utf-8") as file:
                queue_data = json.load(file)
            if str(queue_data.get("client_key", "")) == client_key:
                return queue_path
        except Exception:
            continue

    created_at_ns = time.time_ns()
    queue_path = QUEUE_DIR / f"{created_at_ns}_{client_key}.json"
    with open(queue_path, "w", encoding="utf-8") as file:
        json.dump(
            {"client_key": client_key, "created_at_ns": created_at_ns},
            file,
            ensure_ascii=False,
            indent=2,
        )
    return queue_path


def launch_queue_runner() -> bool:
    """Queue Runner가 실행 중이 아니면 시작한다."""
    if is_queue_runner_running():
        return False

    log_path = Path("/opt/stt-ai/queue_runner.log")

    with open(log_path, "a", encoding="utf-8") as log_file:
        subprocess.Popen(
            [sys.executable, "-u", "-m", "app.workers.queue_runner"],
            cwd="/opt/stt-ai",
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return True

def find_audio(
    directory: Path,
    customer_key: str,
):
    for extension in SUPPORTED_AUDIO_EXTENSIONS:
        path = (
            directory
            / f"{customer_key}{extension}"
        )

        if path.exists():
            return path

    return None


def remove_customer_files(
    dirs: dict,
    customer_key: str,
):
    incoming_dir = dirs["incoming"]
    ready_dir = dirs["ready"]
    processing_dir = dirs["processing"]
    work_dir = dirs["work"]
    completed_dir = dirs["completed"]
    failed_dir = dirs["failed"]
    status_dir = dirs["status"]

    # 업로드 중인 .part 파일
    for path in incoming_dir.glob(
        f"{customer_key}.*.part"
    ):
        path.unlink(
            missing_ok=True
        )

    # 각 단계의 원본 음성
    for directory in (
        ready_dir,
        processing_dir,
        completed_dir,
        failed_dir,
    ):
        for extension in (
            SUPPORTED_AUDIO_EXTENSIONS
        ):
            (
                directory
                / f"{customer_key}{extension}"
            ).unlink(
                missing_ok=True
            )

    # 완료 결과 JSON
    (
        completed_dir
        / f"{customer_key}.json"
    ).unlink(
        missing_ok=True
    )

    # 작업 JSON
    (
        work_dir
        / f"{customer_key}.json"
    ).unlink(
        missing_ok=True
    )

    # 상태 JSON
    (
        status_dir
        / f"{customer_key}.json"
    ).unlink(
        missing_ok=True
    )

    # 화자분리 과정에서 남을 수 있는 임시 WAV
    for path in work_dir.glob(
        f"{customer_key}*.wav"
    ):
        path.unlink(
            missing_ok=True
        )


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "stt-ai",
    }


# ============================================================
# 파일 업로드
# ============================================================
@app.post("/upload")
def upload_audio(
    client_key: str = Form(...),
    files: list[UploadFile] = File(...),
):
    dirs = get_dirs(
        client_key
    )

    incoming_dir = dirs["incoming"]
    ready_dir = dirs["ready"]

    results = []

    for upload_file in files:
        filename = Path(
            upload_file.filename
        ).name

        extension = Path(
            filename
        ).suffix.lower()

        if (
            extension
            not in SUPPORTED_AUDIO_EXTENSIONS
        ):
            results.append({
                "filename": filename,
                "success": False,
                "message":
                    "지원하지 않는 파일 형식입니다.",
            })
            continue

        customer_key = Path(
            filename
        ).stem

        incoming_path = (
            incoming_dir
            / f"{filename}.part"
        )

        ready_path = (
            ready_dir
            / filename
        )

        if ready_path.exists():
            results.append({
                "filename": filename,
                "success": False,
                "message":
                    "동일한 파일이 이미 대기 중입니다.",
            })
            continue

        try:
            with open(
                incoming_path,
                "wb",
            ) as output:
                shutil.copyfileobj(
                    upload_file.file,
                    output,
                )

            shutil.move(
                str(incoming_path),
                str(ready_path),
            )

            # 업로드가 끝난 파일은
            # 분석 대기 상태로 기록한다.
            status_path = (
                dirs["status"]
                / f"{customer_key}.json"
            )

            with open(
                status_path,
                "w",
                encoding="utf-8",
            ) as file:
                json.dump(
                    {
                        "client_key":
                            client_key,

                        "customer_key":
                            customer_key,

                        "filename":
                            filename,

                        "status":
                            "WAITING",

                        "message":
                            "분석 대기 중입니다.",
                    },
                    file,
                    ensure_ascii=False,
                    indent=2,
                )

            results.append({
                "filename": filename,
                "success": True,
                "message": "업로드 완료",
            })

        except Exception as error:
            if incoming_path.exists():
                incoming_path.unlink()

            results.append({
                "filename": filename,
                "success": False,
                "message": str(error),
            })

        finally:
            upload_file.file.close()

    return {
        "client_key": client_key,
        "count": len(results),
        "files": results,
    }


# ============================================================
# 분석 시작
# ============================================================
@app.post("/analyze")
def start_analysis(client_key: str = Query(...)):
    dirs = get_dirs(client_key)
    ready_dir = dirs["ready"]

    has_ready_file = any(
        path.is_file() and path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS
        for path in ready_dir.iterdir()
    )
    if not has_ready_file:
        return {
            "success": False,
            "client_key": client_key,
            "message": "분석 대기 중인 음성파일이 없습니다.",
        }

    try:
        queue_path = enqueue_analysis(client_key)
        runner_started = launch_queue_runner()
        return {
            "success": True,
            "client_key": client_key,
            "queued": True,
            "runner_started": runner_started,
            "queue_id": queue_path.stem,
            "message": "분석 요청이 대기열에 등록되었습니다.",
        }
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error))

# ============================================================
# 재분석
# ============================================================
@app.post("/retry/{customer_key}")
def retry_analysis(
    customer_key: str,
    client_key: str = Query(...),
):
    customer_key = Path(
        customer_key
    ).name

    if not customer_key:
        raise HTTPException(
            status_code=400,
            detail=
                "고객키가 올바르지 않습니다.",
        )

    dirs = get_dirs(
        client_key
    )

    ready_dir = dirs["ready"]
    processing_dir = dirs["processing"]
    work_dir = dirs["work"]
    completed_dir = dirs["completed"]
    failed_dir = dirs["failed"]
    status_dir = dirs["status"]

    # 현재 처리 중인 파일은 재실행하지 않는다.
    if find_audio(
        processing_dir,
        customer_key,
    ):
        raise HTTPException(
            status_code=409,
            detail=
                "현재 처리 중인 파일은 "
                "재실행할 수 없습니다.",
        )

    source_path = (
        find_audio(
            completed_dir,
            customer_key,
        )
        or
        find_audio(
            failed_dir,
            customer_key,
        )
    )

    if source_path is None:
        raise HTTPException(
            status_code=404,
            detail=
                "재실행할 원본 음성파일을 "
                "찾을 수 없습니다.",
        )

    ready_path = (
        ready_dir
        / source_path.name
    )

    if ready_path.exists():
        raise HTTPException(
            status_code=409,
            detail=
                "이미 재분석 대기 중인 파일입니다.",
        )

    # 이전 분석 결과 제거
    (
        completed_dir
        / f"{customer_key}.json"
    ).unlink(
        missing_ok=True
    )

    # 이전 작업 JSON 제거
    (
        work_dir
        / f"{customer_key}.json"
    ).unlink(
        missing_ok=True
    )

    # 임시 WAV 제거
    for path in work_dir.glob(
        f"{customer_key}*.wav"
    ):
        path.unlink(
            missing_ok=True
        )

    status_path = (
        status_dir
        / f"{customer_key}.json"
    )

    status_path.unlink(
        missing_ok=True
    )

    shutil.move(
        str(source_path),
        str(ready_path),
    )

    with open(
        status_path,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            {
                "client_key":
                    client_key,

                "customer_key":
                    customer_key,

                "filename":
                    ready_path.name,

                "status":
                    "WAITING",

                "message":
                    "재분석 대기 중입니다.",
            },
            file,
            ensure_ascii=False,
            indent=2,
        )

    try:
        queue_path = enqueue_analysis(client_key)
        runner_started = launch_queue_runner()
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=(
                "재분석 파일은 ready에 등록했지만 "
                "분석 대기열 등록에 실패했습니다: "
                f"{error}"
            ),
        )

    return {
        "success": True,
        "client_key": client_key,
        "customer_key": customer_key,
        "queued": True,
        "runner_started": runner_started,
        "queue_id": queue_path.stem,
        "message": "재분석 요청이 대기열에 등록되었습니다.",
    }


# ============================================================
# 파일 삭제
# ============================================================
@app.delete("/files")
def delete_files(
    request: DeleteFilesRequest,
):
    client_key = request.client_key

    dirs = get_dirs(
        client_key
    )

    processing_dir = dirs["processing"]

    deleted = []
    failed = []

    for raw_key in request.customer_keys:
        customer_key = Path(
            str(raw_key)
        ).name

        if not customer_key:
            continue

        # 실제 worker가 사용 중인 파일 삭제 방지
        if find_audio(
            processing_dir,
            customer_key,
        ):
            failed.append({
                "customer_key":
                    customer_key,

                "message":
                    "현재 처리 중인 파일은 "
                    "삭제할 수 없습니다.",
            })
            continue

        try:
            remove_customer_files(
                dirs,
                customer_key,
            )

            deleted.append(
                customer_key
            )

        except Exception as error:
            failed.append({
                "customer_key":
                    customer_key,

                "message":
                    str(error),
            })

    return {
        "success":
            len(failed) == 0,

        "client_key":
            client_key,

        "deleted":
            deleted,

        "failed":
            failed,
    }


# ============================================================
# 전체 상태
# ============================================================
@app.get("/status")
def get_all_status(
    client_key: str = Query(...),
):
    dirs = get_dirs(
        client_key
    )

    status_dir = dirs["status"]

    items = []

    for status_path in sorted(
        status_dir.glob("*.json")
    ):
        try:
            with open(
                status_path,
                "r",
                encoding="utf-8",
            ) as file:
                items.append(
                    json.load(file)
                )

        except Exception as error:
            items.append({
                "client_key":
                    client_key,

                "customer_key":
                    status_path.stem,

                "filename":
                    "",

                "status":
                    "ERROR",

                "message":
                    str(error),
            })

    return {
        "client_key": client_key,
        "count": len(items),
        "items": items,
    }


# ============================================================
# 개별 상태
# ============================================================
@app.get("/status/{customer_key}")
def get_status(
    customer_key: str,
    client_key: str = Query(...),
):
    customer_key = Path(
        customer_key
    ).name

    dirs = get_dirs(
        client_key
    )

    status_path = (
        dirs["status"]
        / f"{customer_key}.json"
    )

    if not status_path.exists():
        raise HTTPException(
            status_code=404,
            detail=
                "작업 상태를 찾을 수 없습니다.",
        )

    try:
        with open(
            status_path,
            "r",
            encoding="utf-8",
        ) as file:
            return json.load(file)

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=str(error),
        )


# ============================================================
# 분석 결과
# ============================================================
@app.get("/result/{customer_key}")
def get_result(
    customer_key: str,
    client_key: str = Query(...),
):
    customer_key = Path(
        customer_key
    ).name

    dirs = get_dirs(
        client_key
    )

    result_path = (
        dirs["completed"]
        / f"{customer_key}.json"
    )

    if not result_path.exists():
        raise HTTPException(
            status_code=404,
            detail=
                "분석 결과를 찾을 수 없습니다.",
        )

    try:
        with open(
            result_path,
            "r",
            encoding="utf-8",
        ) as file:
            return json.load(file)

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=str(error),
        )
