"""Rebuild segments.json from official SRT files with Chinese translation alignment."""
import json
import re
from pathlib import Path


def parse_srt_raw(srt_path):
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
        raw_text = " ".join(lines[2:]).strip()
        entries.append({"start": start, "end": end, "text": raw_text})
    return entries


def clean_text(text):
    text = re.sub(r'\{\\an\d+\}', '', text)
    text = re.sub(r'</?[ibu]>', '', text)
    text = text.replace('-', '').strip()
    # Remove bracketed annotations like [chuckles], [sheep bleats], [George]
    text = re.sub(r'\[[^\]]*\]\s*', '', text)
    # Remove leading dashes (dialogue markers)
    text = re.sub(r'^-\s*', '', text)
    # Collapse whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    # Remove trailing/leading punctuation artifacts
    text = re.sub(r'^\.\.\.\s*', '', text)
    return text


NOISE_PATTERN = re.compile(
    r'^\[.*\]$|^\(.*\)$|^♪|^#|^music$|^applause$',
    re.IGNORECASE,
)


def is_noise(text):
    cleaned = clean_text(text)
    return not cleaned or NOISE_PATTERN.match(cleaned)


def smart_chunk(entries, target_min=4, target_max=12, max_gap=1.0):
    if not entries:
        return []

    chunks = []
    current = {
        "start": entries[0]["start"],
        "end": entries[0]["end"],
        "text": entries[0]["text"],
    }

    for e in entries[1:]:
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

    chunks = [c for c in chunks if (c["end"] - c["start"]) >= 0.3]
    return chunks


def match_zh(segments, zh_entries):
    for seg in segments:
        matched = []
        for zh in zh_entries:
            overlap_start = max(seg["start"], zh["start"])
            overlap_end = min(seg["end"], zh["end"])
            if overlap_end > overlap_start:
                matched.append(zh["text"])
        seg["zh"] = " ".join(matched) if matched else ""
    return segments


def rebuild(movie_dir, target_min=4, target_max=12):
    movie_dir = Path(movie_dir)

    en_srt = None
    zh_srt = None
    for f in movie_dir.iterdir():
        if f.suffix == ".srt" and ".zh" not in f.stem:
            en_srt = f
        elif f.suffix == ".srt" and ".zh" in f.stem:
            zh_srt = f

    if not en_srt:
        print("No English SRT found")
        return

    en_raw = parse_srt_raw(en_srt)
    en_entries = []
    for e in en_raw:
        if not is_noise(e["text"]):
            en_entries.append({**e, "text": clean_text(e["text"])})

    segments = smart_chunk(en_entries, target_min=target_min, target_max=target_max)

    if zh_srt:
        zh_raw = parse_srt_raw(zh_srt)
        zh_entries = []
        for e in zh_raw:
            cleaned = clean_text(e["text"])
            if cleaned:
                zh_entries.append({**e, "text": cleaned})
        segments = match_zh(segments, zh_entries)

    result = []
    for i, seg in enumerate(segments):
        entry = {
            "id": i,
            "start": round(seg["start"], 2),
            "end": round(seg["end"], 2),
            "duration": round(seg["end"] - seg["start"], 2),
            "text": seg["text"],
        }
        if seg.get("zh"):
            entry["zh"] = seg["zh"]
        result.append(entry)

    out = movie_dir / "segments.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated {len(result)} segments -> {out}")
    return result


if __name__ == "__main__":
    import sys
    movie_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    rebuild(movie_dir)
