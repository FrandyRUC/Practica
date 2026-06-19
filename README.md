# Practica

Upload English videos, auto-transcribe with Whisper, practice listening sentence by sentence.

## Features

- **Video Upload** — Drag & drop or click to upload MP4/MKV/AVI/MOV/WebM files
- **Auto Transcription** — Uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper) with real-time progress display
- **Sentence-by-Sentence Practice** — Video auto-split into 8-22 second segments
- **Progress Tracking** — Mark segments as "Got it" or "Review", progress saved in SQLite
- **Review Mode** — Filter to only practice segments you haven't mastered
- **Playback Controls** — Loop, speed adjustment (0.5x-1.25x), show/hide subtitles
- **Keyboard Shortcuts** — Space (pause), Enter (got it), R (review), T (toggle text), L (loop), etc.

## Quick Start

```bash
# Install dependencies
pip install flask faster-whisper

# Run
python app.py
```

Open http://localhost:9090, upload a video, and start practicing.

## How It Works

1. Upload a video file
2. faster-whisper transcribes audio to subtitles (base model, int8 quantization, VAD filter)
3. Subtitles are smart-chunked into practice segments (merging short entries, splitting long ones)
4. Practice page plays each segment, pauses, and waits for your input
5. "Got it" marks the segment as done; "Review" flags it for another round

## Configuration

Environment variables:

| Variable | Default | Description |
|---|---|---|
| `WHISPER_MODEL` | `base` | Whisper model: tiny, base, small, medium, large |
| `WHISPER_LANGUAGE` | `en` | Audio language |
| `CHUNK_TARGET_MIN` | `8` | Min segment duration (seconds) |
| `CHUNK_TARGET_MAX` | `22` | Max segment duration (seconds) |

## Tech Stack

- **Backend** — Flask, SQLite, faster-whisper
- **Frontend** — Vanilla HTML/CSS/JS
- **Transcription** — faster-whisper (CTranslate2, int8 quantization)
