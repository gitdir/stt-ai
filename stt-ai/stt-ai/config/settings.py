from pathlib import Path


BASE_DIR = Path("/opt/stt-ai")
AUDIO_DIR = BASE_DIR / "audio"
STATUS_DIR = BASE_DIR / "status"

# 여러 PC의 분석 요청을 순차 처리하기 위한 큐
QUEUE_DIR = BASE_DIR / "queue"

QUEUE_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


SUPPORTED_AUDIO_EXTENSIONS = {
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".ogg",
    ".aac",
}


def validate_client_key(
    client_key: str,
) -> str:
    """
    client_key를 정리하고 경로에 안전하게 사용할 수 있는지 확인한다.
    """

    client_key = str(
        client_key
    ).strip()

    if not client_key:
        raise ValueError(
            "client_key가 없습니다."
        )

    # 경로 조작 방지
    if (
        "/" in client_key
        or "\\" in client_key
        or client_key in {".", ".."}
    ):
        raise ValueError(
            "올바르지 않은 client_key입니다."
        )

    return client_key


def get_client_dirs(
    client_key: str,
) -> dict[str, Path]:
    """
    client_key별 작업 디렉터리를 반환한다.

    예:
    /opt/stt-ai/audio/{client_key}/ready
    /opt/stt-ai/status/{client_key}
    """

    client_key = validate_client_key(
        client_key
    )

    client_audio_dir = (
        AUDIO_DIR
        / client_key
    )

    client_status_dir = (
        STATUS_DIR
        / client_key
    )

    directories = {
        "audio":
            client_audio_dir,

        "incoming":
            client_audio_dir
            / "incoming",

        "ready":
            client_audio_dir
            / "ready",

        "processing":
            client_audio_dir
            / "processing",

        "work":
            client_audio_dir
            / "work",

        "completed":
            client_audio_dir
            / "completed",

        "failed":
            client_audio_dir
            / "failed",

        "status":
            client_status_dir,
    }

    for directory in directories.values():
        directory.mkdir(
            parents=True,
            exist_ok=True,
        )

    return directories