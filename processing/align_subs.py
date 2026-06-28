"""Align official SRT subtitles to Whisper-generated timestamps.

Strategy: Whisper gives accurate timestamps but noisy text. Official SRT gives
clean text but wrong timestamps. We keep Whisper's timing and replace its text
with the best-matching official text.

Step 1: Build anchor points by matching long concatenated blocks.
Step 2: Use anchors to estimate per-entry offset (official_time → whisper_time).
Step 3: For each Whisper entry, find the official entry closest in (offset-adjusted) time.
Step 4: Use Whisper timing + official text.
"""
import json
import re
from pathlib import Path

from processing.rebuild_segments import parse_srt_raw, clean_text, is_noise


def parse_whisper_srt(srt_path):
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
        entries.append({"start": start, "end": end, "text": subtitle_text})
    return entries


def normalize(text):
    text = text.lower()
    text = re.sub(r'[^a-z0-9\s]', '', text)
    return re.sub(r'\s+', ' ', text).strip()


def find_anchors(whisper_entries, official_entries, block_size=10, num_probes=30):
    """Find offset anchors by matching concatenated text blocks."""

    def concat_block(entries, start_idx, size):
        end_idx = min(start_idx + size, len(entries))
        texts = [normalize(clean_text(e["text"])) for e in entries[start_idx:end_idx]]
        combined = " ".join(t for t in texts if t)
        avg_time = entries[start_idx]["start"]
        return combined, avg_time

    anchors = []
    step = max(1, len(official_entries) // num_probes)

    for probe_idx in range(0, len(official_entries), step):
        off_block, off_time = concat_block(official_entries, probe_idx, block_size)
        if len(off_block) < 30:
            continue

        best_score = 0
        best_w_time = None

        # Search all Whisper positions
        for w_idx in range(0, len(whisper_entries), max(1, block_size // 2)):
            w_block, w_time = concat_block(whisper_entries, w_idx, block_size)
            if len(w_block) < 20:
                continue

            # Compare overlapping subsequences for speed
            shorter = off_block[:120]
            longer = w_block[:150]
            from difflib import SequenceMatcher
            score = SequenceMatcher(None, shorter, longer).ratio()

            if score > best_score:
                best_score = score
                best_w_time = w_time

        if best_score > 0.4 and best_w_time is not None:
            offset = best_w_time - off_time
            anchors.append((off_time, offset, best_score))

    # Filter outliers using median
    if len(anchors) > 3:
        offsets = sorted(a[1] for a in anchors)
        median = offsets[len(offsets) // 2]
        # Keep only anchors within reasonable range of median
        anchors = [a for a in anchors if abs(a[1] - median) < 60]

    anchors.sort(key=lambda x: x[0])
    return [(t, off) for t, off, _ in anchors]


def interpolate_offset(anchors, t):
    if not anchors:
        return 0
    if len(anchors) == 1:
        return anchors[0][1]
    if t <= anchors[0][0]:
        return anchors[0][1]
    if t >= anchors[-1][0]:
        return anchors[-1][1]
    for i in range(len(anchors) - 1):
        t0, off0 = anchors[i]
        t1, off1 = anchors[i + 1]
        if t0 <= t <= t1:
            frac = (t - t0) / (t1 - t0) if t1 != t0 else 0
            return off0 + frac * (off1 - off0)
    return anchors[-1][1]


def build_aligned_segments(whisper_entries, official_entries, anchors):
    """For each Whisper entry, find the closest official entry (by offset-adjusted time)
    and use the official text with Whisper timing."""

    # Pre-filter official entries
    off_cleaned = []
    for e in official_entries:
        ct = clean_text(e["text"])
        if ct and not is_noise(e["text"]):
            off_cleaned.append({"start": e["start"], "end": e["end"], "text": ct})

    result = []
    used_official = set()

    for w_e in whisper_entries:
        w_time = w_e["start"]

        # Find best matching official entry by time proximity
        best_dist = float("inf")
        best_off = None
        best_idx = None

        for i, off_e in enumerate(off_cleaned):
            if i in used_official:
                continue
            # Adjust official time to Whisper time space
            offset = interpolate_offset(anchors, off_e["start"])
            adjusted_time = off_e["start"] + offset
            dist = abs(adjusted_time - w_time)
            if dist < best_dist:
                best_dist = dist
                best_off = off_e
                best_idx = i

        if best_off and best_dist < 10:
            result.append({
                "start": w_e["start"],
                "end": w_e["end"],
                "text": best_off["text"],
            })
            used_official.add(best_idx)
        else:
            # No good match - skip this Whisper entry (likely noise/music)
            pass

    return result


def smart_chunk(entries, target_min=4, target_max=12, max_gap=1.0):
    if not entries:
        return []
    chunks = []
    current = entries[0].copy()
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
            current = e.copy()
    chunks.append(current)
    return [c for c in chunks if (c["end"] - c["start"]) >= 0.3]


def match_zh(segments, zh_entries, anchors):
    zh_adjusted = []
    for zh in zh_entries:
        cleaned = clean_text(zh["text"])
        if not cleaned:
            continue
        offset = interpolate_offset(anchors, zh["start"])
        zh_adjusted.append({
            "start": zh["start"] + offset,
            "end": zh["end"] + offset,
            "text": cleaned,
        })
    for seg in segments:
        matched = []
        for zh in zh_adjusted:
            overlap_start = max(seg["start"], zh["start"])
            overlap_end = min(seg["end"], zh["end"])
            if overlap_end > overlap_start:
                matched.append(zh["text"])
        seg["zh"] = " ".join(matched) if matched else ""
    return segments


def run_alignment(movie_dir, target_min=4, target_max=12):
    movie_dir = Path(movie_dir)

    whisper_srt = official_srt = zh_srt = None
    for f in movie_dir.iterdir():
        if f.suffix != ".srt":
            continue
        if "official" in f.stem:
            official_srt = f
        elif ".zh" in f.stem:
            zh_srt = f
        else:
            whisper_srt = f

    if not whisper_srt or not official_srt:
        print(f"Missing SRT files. Whisper: {whisper_srt}, Official: {official_srt}")
        return

    print(f"Whisper: {whisper_srt.name} | Official: {official_srt.name} | ZH: {zh_srt.name if zh_srt else 'None'}")

    whisper_entries = parse_whisper_srt(whisper_srt)
    official_entries = parse_srt_raw(official_srt)
    print(f"Whisper: {len(whisper_entries)} entries | Official: {len(official_entries)} entries")

    print("Finding anchor offsets...")
    anchors = find_anchors(whisper_entries, official_entries)
    print(f"  {len(anchors)} anchors, offset range: {min(a[1] for a in anchors):.1f}s to {max(a[1] for a in anchors):.1f}s")
    for a in anchors:
        print(f"    @{a[0]:.0f}s -> offset {a[1]:+.1f}s")

    print("Aligning...")
    aligned = build_aligned_segments(whisper_entries, official_entries, anchors)
    print(f"  {len(aligned)} aligned entries")

    segments = smart_chunk(aligned, target_min=target_min, target_max=target_max)

    if zh_srt:
        zh_raw = parse_srt_raw(zh_srt)
        segments = match_zh(segments, zh_raw, anchors)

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
    print(f"\n=> {len(result)} segments written to {out}")

    print("\n--- Samples ---")
    for s in [result[0], result[5], result[len(result)//2], result[-3], result[-1]]:
        print(f"#{s['id']} [{s['start']:.1f}-{s['end']:.1f}s] {s['text'][:70]}")
        if s.get('zh'):
            print(f"   ZH: {s['zh'][:60]}")

    return result


if __name__ == "__main__":
    import sys
    run_alignment(sys.argv[1] if len(sys.argv) > 1 else ".")
