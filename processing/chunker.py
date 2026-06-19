import json
import re
from pathlib import Path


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
        if subtitle_text:
            entries.append({"start": start, "end": end, "text": subtitle_text})
    return entries


def smart_chunk(entries, target_min=8, target_max=22, merge_threshold=5, split_threshold=28):
    if not entries:
        return []

    chunks = []
    current = {
        "start": entries[0]["start"],
        "end": entries[0]["end"],
        "texts": [entries[0]["text"]],
    }

    for e in entries[1:]:
        cur_dur = current["end"] - current["start"]
        gap = e["start"] - current["end"]
        would_be = e["end"] - current["start"]

        if cur_dur < target_min or (gap < 0.5 and would_be <= target_max):
            current["end"] = e["end"]
            current["texts"].append(e["text"])
        else:
            chunks.append(current)
            current = {"start": e["start"], "end": e["end"], "texts": [e["text"]]}
    chunks.append(current)

    merged = []
    i = 0
    while i < len(chunks):
        c = chunks[i]
        if (c["end"] - c["start"]) < merge_threshold and i + 1 < len(chunks):
            nxt = chunks[i + 1]
            merged.append({
                "start": c["start"],
                "end": nxt["end"],
                "texts": c["texts"] + nxt["texts"],
            })
            i += 2
        else:
            merged.append(c)
            i += 1

    final = []
    for c in merged:
        dur = c["end"] - c["start"]
        if dur <= split_threshold or len(c["texts"]) <= 1:
            final.append(c)
        else:
            n = len(c["texts"])
            split_at = n // 2
            t_per = dur / n
            split_time = c["start"] + split_at * t_per
            final.append({"start": c["start"], "end": round(split_time, 3), "texts": c["texts"][:split_at]})
            final.append({"start": round(split_time, 3), "end": c["end"], "texts": c["texts"][split_at:]})

    segments = []
    for i, c in enumerate(final):
        segments.append({
            "id": i,
            "start": round(c["start"], 2),
            "end": round(c["end"], 2),
            "duration": round(c["end"] - c["start"], 2),
            "text": " ".join(c["texts"]),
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
