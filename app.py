import json
import os
import re
import shutil
import threading
from pathlib import Path

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from config import Config
from models import cycle_reset, delete_movie, get_or_create_movie, get_progress, init_db, reset_progress, update_segment_status

app = Flask(__name__)
app.config.from_object(Config)

_db_initialized = False
_processing_status = {}
_processing_lock = threading.Lock()


@app.before_request
def ensure_db():
    global _db_initialized
    if not _db_initialized:
        init_db()
        Config.DATA_DIR.mkdir(exist_ok=True)
        _db_initialized = True


def list_movies():
    data_dir = Config.DATA_DIR
    if not data_dir.is_dir():
        return []
    movies = []
    for d in sorted(data_dir.iterdir()):
        if not d.is_dir():
            continue
        video_files = [f for f in d.iterdir() if f.suffix.lower() in ('.mp4', '.mkv', '.avi', '.mov', '.webm')]
        if not video_files:
            continue
        segments_file = d / "segments.json"
        slug = d.name
        seg_count = 0
        if segments_file.exists():
            try:
                segs = json.loads(segments_file.read_text())
                seg_count = len(segs)
            except Exception:
                pass
        with _processing_lock:
            status = _processing_status.get(slug, {})
        if segments_file.exists():
            state = "ready"
        elif status.get("running"):
            state = "processing"
        else:
            state = "uploaded"
        movies.append({
            "slug": slug,
            "title": slug.replace("_", " ").replace("-", " "),
            "state": state,
            "segments": seg_count,
            "error": status.get("error", ""),
            "progress_msg": status.get("message", ""),
        })
    return movies


VIDEO_EXTS = {'.mp4', '.mkv', '.avi', '.mov', '.webm'}


def find_video(slug):
    movie_dir = Config.DATA_DIR / slug
    # Prefer MP4 (browser-compatible) over other formats
    mp4 = list(movie_dir.glob("*.mp4"))
    if mp4:
        return mp4[0]
    for f in movie_dir.iterdir():
        if f.suffix.lower() in VIDEO_EXTS:
            return f
    return None


def slugify(name):
    name = Path(name).stem
    name = re.sub(r'[^\w\s-]', '', name)
    name = re.sub(r'[\s]+', '_', name.strip())
    return name.lower() or "video"


def _convert_to_mp4(video_path, movie_dir, progress_callback=None):
    """Convert non-MP4 video to MP4 using ffmpeg."""
    mp4_path = movie_dir / (video_path.stem + ".mp4")
    if mp4_path.exists():
        return mp4_path
    if progress_callback:
        progress_callback("Converting to MP4...")
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-ac", "2",
        "-movflags", "+faststart",
        "-loglevel", "error",
        str(mp4_path),
    ]
    import subprocess
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr}")
    return mp4_path


def _run_processing(slug):
    from processing.chunker import process_srt
    from processing.transcribe import TranscriptionError, run_whisper

    movie_dir = Config.DATA_DIR / slug
    video = find_video(slug)
    if not video:
        with _processing_lock:
            _processing_status[slug] = {"running": False, "error": "No video file found"}
        return

    def on_progress(msg):
        with _processing_lock:
            _processing_status[slug] = {"running": True, "message": msg}

    # Convert non-MP4 to MP4 for browser playback
    if video.suffix.lower() != ".mp4":
        with _processing_lock:
            _processing_status[slug] = {"running": True, "message": "Converting to MP4..."}
        try:
            video = _convert_to_mp4(video, movie_dir, progress_callback=on_progress)
        except RuntimeError as e:
            with _processing_lock:
                _processing_status[slug] = {"running": False, "error": str(e)}
            return

    with _processing_lock:
        _processing_status[slug] = {"running": True, "message": "Transcribing with Whisper..."}

    try:
        srt_path = run_whisper(
            video, movie_dir,
            model=app.config["WHISPER_MODEL"],
            language=app.config["WHISPER_LANGUAGE"],
            progress_callback=on_progress,
        )
    except TranscriptionError as e:
        with _processing_lock:
            _processing_status[slug] = {"running": False, "error": str(e)}
        return

    with _processing_lock:
        _processing_status[slug] = {"running": True, "message": "Chunking into segments..."}

    segments = process_srt(
        srt_path,
        output_path=movie_dir / "segments.json",
        target_min=app.config["CHUNK_TARGET_MIN"],
        target_max=app.config["CHUNK_TARGET_MAX"],
        merge=app.config["CHUNK_MERGE"],
    )

    get_or_create_movie(slug, total_segments=len(segments))

    with _processing_lock:
        _processing_status[slug] = {
            "running": False,
            "message": f"Done! {len(segments)} segments created.",
        }


# ─── Pages ───────────────────────────────────────────────────────────────

@app.route("/")
def index():
    movies = list_movies()
    return render_template("index.html", movies=movies)


@app.route("/movie/<slug>")
def player(slug):
    movie_dir = Config.DATA_DIR / slug
    if not movie_dir.is_dir():
        abort(404)

    segments_file = movie_dir / "segments.json"
    if not segments_file.exists():
        return redirect(url_for("index"))

    segments = json.loads(segments_file.read_text(encoding="utf-8"))
    title = slug.replace("_", " ").replace("-", " ")

    chapters_file = movie_dir / "chapters.json"
    chapters = json.loads(chapters_file.read_text(encoding="utf-8")) if chapters_file.exists() else []

    video = find_video(slug)
    video_filename = video.name if video else ""
    mime_map = {
        '.mp4': 'video/mp4', '.mkv': 'video/x-matroska', '.avi': 'video/x-msvideo',
        '.mov': 'video/quicktime', '.webm': 'video/webm',
    }
    video_mimetype = mime_map.get(video.suffix.lower(), 'video/mp4') if video else 'video/mp4'

    movie = get_or_create_movie(slug, title=title, total_segments=len(segments))

    return render_template(
        "player.html",
        slug=slug,
        title=title,
        segments=segments,
        chapters=chapters,
        total=len(segments),
        video_filename=video_filename,
        video_mimetype=video_mimetype,
        cycles=movie.get("cycles", 0),
    )


# ─── Upload ──────────────────────────────────────────────────────────────

@app.route("/api/upload", methods=["POST"])
def upload_video():
    if "video" not in request.files:
        return jsonify({"error": "No video file provided"}), 400

    file = request.files["video"]
    if not file.filename:
        return jsonify({"error": "No file selected"}), 400

    ext = Path(file.filename).suffix.lower()
    if ext not in (".mp4", ".mkv", ".avi", ".mov", ".webm"):
        return jsonify({"error": "Unsupported format. Use MP4, MKV, AVI, MOV, or WebM."}), 400

    slug = slugify(file.filename)
    movie_dir = Config.DATA_DIR / slug
    counter = 1
    while movie_dir.exists():
        slug = slugify(file.filename) + f"_{counter}"
        movie_dir = Config.DATA_DIR / slug
        counter += 1

    movie_dir.mkdir(parents=True)
    safe_name = secure_filename(file.filename)
    if not safe_name:
        safe_name = slug + ext
    dest = movie_dir / safe_name
    file.save(str(dest))

    # Auto-start processing
    thread = threading.Thread(target=_run_processing, args=(slug,), daemon=True)
    thread.start()

    return jsonify({"slug": slug, "message": "Upload complete, processing started."})


# ─── Processing ──────────────────────────────────────────────────────────

@app.route("/api/movies/<slug>/process", methods=["POST"])
def process_movie(slug):
    movie_dir = Config.DATA_DIR / slug
    if not movie_dir.is_dir():
        abort(404)

    with _processing_lock:
        status = _processing_status.get(slug, {})
        if status.get("running"):
            return jsonify({"message": "Already processing"}), 409

    thread = threading.Thread(target=_run_processing, args=(slug,), daemon=True)
    thread.start()
    return jsonify({"message": "Processing started"})


@app.route("/api/movies/<slug>/status")
def processing_status(slug):
    movie_dir = Config.DATA_DIR / slug
    if not movie_dir.is_dir():
        abort(404)

    segments_file = movie_dir / "segments.json"
    if segments_file.exists():
        segs = json.loads(segments_file.read_text())
        return jsonify({"state": "ready", "segments": len(segs)})

    with _processing_lock:
        status = _processing_status.get(slug, {})

    if status.get("running"):
        return jsonify({"state": "processing", "message": status.get("message", "")})
    if status.get("error"):
        return jsonify({"state": "error", "error": status["error"]})

    return jsonify({"state": "uploaded"})


@app.route("/api/movies/<slug>", methods=["DELETE"])
def delete_video(slug):
    movie_dir = Config.DATA_DIR / slug
    if movie_dir.is_dir():
        shutil.rmtree(movie_dir)
    delete_movie(slug)
    with _processing_lock:
        _processing_status.pop(slug, None)
    return jsonify({"ok": True})


# ─── Media serving ───────────────────────────────────────────────────────

@app.route("/media/<slug>/<filename>")
def serve_media(slug, filename):
    if ".." in filename or "/" in filename:
        abort(403)
    file_path = Config.DATA_DIR / slug / filename
    if not file_path.exists() or not file_path.is_file():
        abort(404)
    mimetypes = {
        '.mp4': 'video/mp4', '.mkv': 'video/x-matroska', '.avi': 'video/x-msvideo',
        '.mov': 'video/quicktime', '.webm': 'video/webm',
    }
    mime = mimetypes.get(file_path.suffix.lower(), 'video/mp4')
    return send_file(file_path, mimetype=mime, conditional=True)


# ─── Progress API ────────────────────────────────────────────────────────

@app.route("/api/movies/<slug>/progress")
def get_movie_progress(slug):
    movie = get_or_create_movie(slug)
    progress = get_progress(movie["id"])
    return jsonify(progress)


@app.route("/api/movies/<slug>/progress/<int:segment_id>", methods=["PUT"])
def update_progress(slug, segment_id):
    data = request.get_json()
    status = data.get("status", "pending")
    if status not in ("done", "review", "pending", "drop"):
        abort(400, description="Invalid status")
    plays = data.get("plays", 0)
    movie = get_or_create_movie(slug)
    update_segment_status(movie["id"], segment_id, status, plays)
    return jsonify({"ok": True})


@app.route("/api/movies/<slug>/progress", methods=["DELETE"])
def reset_movie_progress(slug):
    movie = get_or_create_movie(slug)
    reset_progress(movie["id"])
    return jsonify({"ok": True})


@app.route("/api/movies/<slug>/cycle", methods=["POST"])
def cycle_movie(slug):
    movie = get_or_create_movie(slug)
    cycles = cycle_reset(movie["id"])
    return jsonify({"ok": True, "cycles": cycles})


if __name__ == "__main__":
    init_db()
    Config.DATA_DIR.mkdir(exist_ok=True)
    app.run(host="0.0.0.0", port=9090)
