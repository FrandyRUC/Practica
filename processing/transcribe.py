from pathlib import Path


class TranscriptionError(Exception):
    pass


def run_whisper(video_path, output_dir, model="base", language="en", progress_callback=None):
    video_path = Path(video_path)
    output_dir = Path(output_dir)
    srt_path = output_dir / (video_path.stem + ".srt")

    if srt_path.exists():
        return srt_path

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise TranscriptionError(
            "faster-whisper not installed. Run: pip install faster-whisper"
        )

    if progress_callback:
        progress_callback("Loading model...")

    whisper_model = WhisperModel(model, device="cpu", compute_type="int8")

    if progress_callback:
        progress_callback("Transcribing... 0%")

    segments_iter, info = whisper_model.transcribe(
        str(video_path), language=language, vad_filter=True,
        word_timestamps=True,
    )

    duration = info.duration or 1
    # Split into fine-grained entries using word-level pauses
    srt_entries = []
    idx = 0
    PAUSE_THRESHOLD = 0.4

    for seg in segments_iter:
        words = seg.words or []
        if not words:
            idx += 1
            srt_entries.append({
                "id": idx, "start": seg.start, "end": seg.end,
                "text": seg.text.strip(),
            })
        else:
            # Group words into sub-sentences by pauses
            group_start = words[0].start
            group_words = [words[0].word]

            for i in range(1, len(words)):
                gap = words[i].start - words[i - 1].end
                if gap >= PAUSE_THRESHOLD:
                    idx += 1
                    srt_entries.append({
                        "id": idx,
                        "start": group_start,
                        "end": words[i - 1].end,
                        "text": "".join(group_words).strip(),
                    })
                    group_start = words[i].start
                    group_words = [words[i].word]
                else:
                    group_words.append(words[i].word)

            if group_words:
                idx += 1
                srt_entries.append({
                    "id": idx,
                    "start": group_start,
                    "end": words[-1].end,
                    "text": "".join(group_words).strip(),
                })

        if progress_callback:
            pct = min(99, int(seg.end / duration * 100))
            progress_callback(f"Transcribing... {pct}%  ({_fmt_ts(seg.end)} / {_fmt_ts(duration)})")

    with open(srt_path, "w", encoding="utf-8") as f:
        for entry in srt_entries:
            f.write(f"{entry['id']}\n")
            f.write(f"{_srt_ts(entry['start'])} --> {_srt_ts(entry['end'])}\n")
            f.write(f"{entry['text']}\n\n")

    if progress_callback:
        progress_callback(f"Transcription done! {len(srt_entries)} subtitle entries.")

    return srt_path


def _fmt_ts(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _srt_ts(seconds):
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds % 1) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
