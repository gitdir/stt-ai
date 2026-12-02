import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path

from config.settings import (
    QUEUE_DIR,
    get_client_dirs,
    validate_client_key,
)


MAIN_PATH = Path("/opt/stt-ai/main.py")
LOCK_PATH = QUEUE_DIR / "queue_runner.lock"

# 큐 파일을 너무 빠르게 연속 생성했을 때도
# 파일명이 겹치지 않도록 nanosecond 값을 사용한다.
QUEUE_FILE_SUFFIX = ".json"


def get_queue_files() -> list[Path]:
    """
    생성 순서대로 큐 파일을 반환한다.

    큐 파일명:
    {time_ns}_{client_key}.json
    """

    return sorted(
        QUEUE_DIR.glob(
            f"*{QUEUE_FILE_SUFFIX}"
        )
    )


def has_ready_files(
    client_key: str,
) -> bool:
    """
    해당 client_key에 실제 분석 대기 음성파일이
    존재하는지 확인한다.
    """

    dirs = get_client_dirs(
        client_key
    )

    ready_dir = dirs["ready"]

    for path in ready_dir.iterdir():
        if path.is_file():
            return True

    return False


def run_analysis(
    client_key: str,
) -> bool:
    """
    main.py를 실행하고 종료될 때까지 기다린다.

    subprocess.run()을 사용하므로
    현재 client 분석이 끝나기 전에는
    다음 client 분석이 실행되지 않는다.
    """

    print()
    print("=" * 60)
    print(
        "[QUEUE] 분석 시작: "
        f"{client_key}"
    )
    print("=" * 60)

    result = subprocess.run(
        [
            sys.executable,
            str(MAIN_PATH),
            client_key,
        ],
        cwd="/opt/stt-ai",
    )

    if result.returncode != 0:
        print(
            "[QUEUE] 분석 실패: "
            f"{client_key} "
            f"(returncode={result.returncode})"
        )
        return False

    print()
    print("=" * 60)
    print(
        "[QUEUE] 분석 완료: "
        f"{client_key}"
    )
    print("=" * 60)

    return True


def process_queue_file(
    queue_path: Path,
):
    """
    큐 파일 하나를 처리한다.
    """

    try:
        with open(
            queue_path,
            "r",
            encoding="utf-8",
        ) as file:
            queue_data = json.load(
                file
            )

        client_key = validate_client_key(
            queue_data.get(
                "client_key",
                "",
            )
        )

    except Exception as error:
        print(
            "[QUEUE] 잘못된 큐 파일: "
            f"{queue_path.name}: "
            f"{error}"
        )

        # 잘못된 큐 파일이 계속 runner를
        # 방해하지 않도록 제거한다.
        queue_path.unlink(
            missing_ok=True
        )

        return

    print()
    print(
        "[QUEUE] 요청 발견: "
        f"{queue_path.name}"
    )

    print(
        "[QUEUE] client_key: "
        f"{client_key}"
    )

    # 큐에 들어온 뒤 사용자가 파일을 삭제했거나
    # 이미 다른 요청에서 처리한 경우에는 건너뛴다.
    if not has_ready_files(
        client_key
    ):
        print(
            "[QUEUE] 처리할 ready 파일이 없습니다. "
            f"건너뜀: {client_key}"
        )

        queue_path.unlink(
            missing_ok=True
        )

        return

    success = run_analysis(
        client_key
    )

    if success:
        # main.py가 정상 종료된 경우
        # 큐 요청을 제거한다.
        queue_path.unlink(
            missing_ok=True
        )

        return

    # main.py 자체가 비정상 종료한 경우에도
    # 같은 요청을 무한 반복하지 않는다.
    #
    # 실제 파일별 오류는 worker에서 FAILED로
    # 기록하므로 해당 큐 요청은 제거한다.
    queue_path.unlink(
        missing_ok=True
    )


def run_queue():
    QUEUE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    print()
    print("=" * 60)
    print("[QUEUE] Queue Runner 시작")
    print(f"[QUEUE] Queue: {QUEUE_DIR}")
    print("=" * 60)

    while True:
        queue_files = get_queue_files()

        if not queue_files:
            print(
                "[QUEUE] 대기 중인 요청이 없습니다."
            )
            break

        # 반드시 가장 오래된 요청 하나만 처리한다.
        queue_path = queue_files[0]

        process_queue_file(
            queue_path
        )

        # 다음 요청으로 넘어가기 전에
        # 짧게 쉬어준다.
        time.sleep(1)

    print()
    print("=" * 60)
    print("[QUEUE] Queue Runner 종료")
    print("=" * 60)



def main():
    """
    Queue Runner 중복 실행 방지.

    여러 클라이언트가 동시에 분석을 요청하더라도
    flock을 획득한 하나의 runner만 실제 큐를 처리한다.
    프로세스가 종료되면 운영체제가 lock을 자동 해제한다.
    """
    QUEUE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    with open(
        LOCK_PATH,
        "w",
        encoding="utf-8",
    ) as lock_file:
        try:
            fcntl.flock(
                lock_file.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )
        except BlockingIOError:
            print(
                "[QUEUE] 다른 Queue Runner가 "
                "이미 실행 중입니다."
            )
            return

        run_queue()


if __name__ == "__main__":
    main()
