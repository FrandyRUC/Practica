import subprocess
from pathlib import Path


class TranscriptionError(Exception):
    pass


def run_whisper(video_path, output_dir, model="base", language="en"):
    video_path = Path(video_path)
    output_dir = Path(output_dir)
    srt_path = output_dir / (video_path.stem + ".srt")

    if srt_path.exists():
        return srt_path

    cmd = [
        "whisper", str(video_path),
        "--model", model,
        "--language", language,
        "--output_format", "srt",
        "--output_dir", str(output_dir),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except FileNotFoundError:
        raise TranscriptionError(
            "'whisper' command not found. Install: pip install openai-whisper"
        )
    except subprocess.CalledProcessError as e:
        raise TranscriptionError(
            f"Whisper failed (exit {e.returncode}): {e.stderr}"
        )

    return srt_path
