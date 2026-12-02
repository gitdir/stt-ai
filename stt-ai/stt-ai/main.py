import subprocess
import sys
import time


OLLAMA_MODEL = "qwen3.5:35b"


def stop_qwen():
    print()
    print("=" * 60)
    print("[MAIN] Qwen GPU 메모리 해제")
    print("=" * 60)

    result = subprocess.run(
        [
            "ollama",
            "stop",
            OLLAMA_MODEL,
        ],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(
            "[MAIN] Qwen 종료 명령 실패: "
            f"{result.stderr.strip()}"
        )
    else:
        print(
            "[MAIN] Qwen 종료 요청 완료"
        )

    time.sleep(2)


def run_worker(
    module_name: str,
    client_key: str,
):
    print()
    print("=" * 60)
    print(
        f"[MAIN] {module_name} 시작"
    )
    print(
        f"[MAIN] client_key: {client_key}"
    )
    print("=" * 60)

    subprocess.run(
        [
            sys.executable,
            "-m",
            module_name,
            client_key,
        ],
        check=True,
    )

    print()
    print(
        f"[MAIN] {module_name} 종료"
    )


def main():
    # ------------------------------------------------
    # client_key 확인
    # ------------------------------------------------
    if len(sys.argv) < 2:
        print(
            "[MAIN] client_key가 없습니다."
        )
        print(
            "[MAIN] 사용법: "
            "python /opt/stt-ai/main.py "
            "<client_key>"
        )
        sys.exit(1)

    client_key = sys.argv[1].strip()

    if not client_key:
        print(
            "[MAIN] client_key가 올바르지 않습니다."
        )
        sys.exit(1)

    print()
    print("=" * 60)
    print(
        f"[MAIN] 분석 시작 "
        f"(client_key={client_key})"
    )
    print("=" * 60)

    # Qwen이 GPU에 올라가 있다면 먼저 해제
    stop_qwen()

    # 1. WAV 변환 + Whisper STT
    run_worker(
        "app.workers.batch_stt_worker",
        client_key,
    )

    # Whisper worker 프로세스가 종료되므로
    # Whisper GPU 메모리도 반환된다.

    # 2. 화자 분리
    run_worker(
        "app.workers.batch_diarization_worker",
        client_key,
    )

    # Diarization worker 프로세스가 종료되므로
    # pyannote GPU 메모리도 반환된다.

    # 3. Qwen 상담 분석
    run_worker(
        "app.workers.batch_qwen_worker",
        client_key,
    )

    print()
    print("=" * 60)
    print(
        f"[MAIN] 전체 처리 완료 "
        f"(client_key={client_key})"
    )
    print("=" * 60)


if __name__ == "__main__":
    main()