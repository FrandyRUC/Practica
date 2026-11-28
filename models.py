import sqlite3
from config import Config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS movies (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    slug            TEXT UNIQUE NOT NULL,
    title           TEXT NOT NULL,
    total_segments  INTEGER DEFAULT 0,
    cycles          INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS progress (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    movie_id    INTEGER NOT NULL REFERENCES movies(id),
    segment_id  INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    attempts    INTEGER DEFAULT 0,
    updated_at  TEXT DEFAULT (datetime('now')),
    UNIQUE(movie_id, segment_id)
);

CREATE INDEX IF NOT EXISTS idx_progress_movie ON progress(movie_id);
"""


def get_db():
    db = sqlite3.connect(str(Config.DATABASE))
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db():
    db = get_db()
    db.executescript(SCHEMA_SQL)
    try:
        db.execute("ALTER TABLE movies ADD COLUMN cycles INTEGER DEFAULT 0")
        db.commit()
    except sqlite3.OperationalError:
        pass
    db.close()


def get_or_create_movie(slug, title=None, total_segments=0):
    db = get_db()
    row = db.execute("SELECT * FROM movies WHERE slug=?", (slug,)).fetchone()
    if row:
        if total_segments and not row["total_segments"]:
            db.execute("UPDATE movies SET total_segments=? WHERE id=?", (total_segments, row["id"]))
            db.commit()
            row = db.execute("SELECT * FROM movies WHERE slug=?", (slug,)).fetchone()
        db.close()
        return dict(row)
    if title is None:
        title = slug.replace("_", " ").replace("-", " ")
    db.execute(
        "INSERT INTO movies (slug, title, total_segments) VALUES (?, ?, ?)",
        (slug, title, total_segments),
    )
    db.commit()
    row = db.execute("SELECT * FROM movies WHERE slug=?", (slug,)).fetchone()
    db.close()
    return dict(row)


def delete_movie(slug):
    db = get_db()
    row = db.execute("SELECT id FROM movies WHERE slug=?", (slug,)).fetchone()
    if row:
        db.execute("DELETE FROM progress WHERE movie_id=?", (row["id"],))
        db.execute("DELETE FROM movies WHERE id=?", (row["id"],))
        db.commit()
    db.close()


def get_progress(movie_id):
    db = get_db()
    rows = db.execute(
        "SELECT segment_id, status, attempts FROM progress WHERE movie_id=?",
        (movie_id,),
    ).fetchall()
    db.close()
    return {
        str(r["segment_id"]): {"status": r["status"], "attempts": r["attempts"]}
        for r in rows
    }


def update_segment_status(movie_id, segment_id, status, plays=0):
    db = get_db()
    db.execute(
        """INSERT INTO progress (movie_id, segment_id, status, attempts, updated_at)
           VALUES (?, ?, ?, ?, datetime('now'))
           ON CONFLICT(movie_id, segment_id)
           DO UPDATE SET status=excluded.status, attempts=excluded.attempts,
                         updated_at=excluded.updated_at""",
        (movie_id, segment_id, status, plays),
    )
    db.commit()
    db.close()


def reset_progress(movie_id):
    db = get_db()
    db.execute("DELETE FROM progress WHERE movie_id=?", (movie_id,))
    db.commit()
    db.close()


def cycle_reset(movie_id):
    db = get_db()
    db.execute(
        "UPDATE progress SET status='pending', attempts=0, updated_at=datetime('now') "
        "WHERE movie_id=? AND status IN ('done', 'review')",
        (movie_id,),
    )
    db.execute("UPDATE movies SET cycles = cycles + 1 WHERE id=?", (movie_id,))
    db.commit()
    row = db.execute("SELECT cycles FROM movies WHERE id=?", (movie_id,)).fetchone()
    db.close()
    return row["cycles"] if row else 0
