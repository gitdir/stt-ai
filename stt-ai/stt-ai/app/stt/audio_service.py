import subprocess
from pathlib import Path


class AudioService:
    @staticmethod
    def convert_to_wav(
        source_path: str | Path,
        output_path: str | Path,
    ) -> Path:
        source_path = Path(source_path)
        output_path = Path(output_path)

        if not source_path.exists():
            raise FileNotFoundError(
                f"음성파일을 찾을 수 없습니다: {source_path}"
            )

        output_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        command = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(source_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(output_path),
        ]

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            raise RuntimeError(
                "WAV 변환 실패: "
                + result.stderr.strip()
            )

        if not output_path.exists():
            raise RuntimeError(
                "WAV 파일이 생성되지 않았습니다."
            )

        return output_path