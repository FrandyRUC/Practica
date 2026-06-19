import json
import math
import re
from pathlib import Path

NOISE_PATTERN = re.compile(
    r'^\[.*\]$|^\(.*\)$|^♪|^#|^music$|^applause$',
    re.IGNORECASE,
)

SENTENCE_SPLIT = re.compile(r'(?<=[.!?])\s+')


def parse_srt(srt_path):
    text = Path(srt_path).read_text(encoding="utf-8", errors="replace")
    blocks = re.split(r"\n\s*\n", text.strip())
    entries = []
    for block in blocks:
        lines = block.strip().split("\n")
        if len(lines) < 3:
            continue
        time_match = re.match(
            r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})",
            lines[1].strip(),
        )
        if not time_match:
            continue
        g = [int(x) for x in time_match.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        subtitle_text = " ".join(lines[2:]).strip()
        if subtitle_text and not NOISE_PATTERN.match(subtitle_text):
            entries.append({"start": start, "end": end, "text": subtitle_text})
    return entries


def _clip_duration(entry, target_max):
    """Clip entries where Whisper assigned way too much time for the text."""
    dur = entry["end"] - entry["start"]
    word_count = len(entry["text"].split())
    # ~2.5 words/sec average speaking rate, with some padding
    estimated = max(word_count / 2.5 + 1.0, 3.0)
    if dur > target_max and dur > estimated * 2:
        return {**entry, "end": entry["start"] + min(estimated, target_max)}
    return entry


def _split_long_entry(entry, target_max):
    """Split a single long SRT entry into multiple pieces by sentence boundaries."""
    entry = _clip_duration(entry, target_max)
    dur = entry["end"] - entry["start"]
    if dur <= target_max:
        return [entry]

    sentences = SENTENCE_SPLIT.split(entry["text"])
    sentences = [s.strip() for s in sentences if s.strip()]
    if len(sentences) <= 1:
        return [entry]

    total_chars = sum(len(s) for s in sentences)
    parts = []
    t = entry["start"]
    for s in sentences:
        frac = len(s) / total_chars if total_chars else 1 / len(sentences)
        s_dur = dur * frac
        parts.append({"start": t, "end": t + s_dur, "text": s})
        t += s_dur

    merged = []
    cur = parts[0].copy()
    for p in parts[1:]:
        would_be = p["end"] - cur["start"]
        if would_be <= target_max:
            cur["end"] = p["end"]
            cur["text"] = cur["text"] + " " + p["text"]
        else:
            merged.append(cur)
            cur = p.copy()
    merged.append(cur)
    return merged


def smart_chunk(entries, target_min=4, target_max=12, max_gap=0.8):
    if not entries:
        return []

    # Pre-split: break long SRT entries into smaller pieces
    split_entries = []
    for e in entries:
        split_entries.extend(_split_long_entry(e, target_max))

    # Pass 1: merge consecutive entries, but never across large gaps
    chunks = []
    current = {
        "start": split_entries[0]["start"],
        "end": split_entries[0]["end"],
        "text": split_entries[0]["text"],
    }

    for e in split_entries[1:]:
        cur_dur = current["end"] - current["start"]
        gap = e["start"] - current["end"]
        would_be = e["end"] - current["start"]

        if gap < max_gap and cur_dur < target_min and would_be <= target_max:
            current["end"] = e["end"]
            current["text"] = current["text"] + " " + e["text"]
        elif gap < 0.3 and would_be <= target_max:
            current["end"] = e["end"]
            current["text"] = current["text"] + " " + e["text"]
        else:
            chunks.append(current)
            current = {"start": e["start"], "end": e["end"], "text": e["text"]}
    chunks.append(current)

    # Filter out tiny fragments with no real speech (< 0.3s)
    chunks = [c for c in chunks if (c["end"] - c["start"]) >= 0.3]

    segments = []
    for i, c in enumerate(chunks):
        segments.append({
            "id": i,
            "start": round(c["start"], 2),
            "end": round(c["end"], 2),
            "duration": round(c["end"] - c["start"], 2),
            "text": c["text"],
        })
    return segments


def process_srt(srt_path, output_path=None, **kwargs):
    entries = parse_srt(srt_path)
    segments = smart_chunk(entries, **kwargs)
    if output_path:
        Path(output_path).write_text(
            json.dumps(segments, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return segments
