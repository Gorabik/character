import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.getenv("DB_PATH", "character.db")

DEFAULTS = {
    "initiative": 0.55, "humor": 0.5, "directness": 0.55,
    "news_weight": 0.5, "personal_weight": 0.5,
    "practical_weight": 0.5, "empathy_weight": 0.6,
}


def now():
    return datetime.now(timezone.utc).isoformat()


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL, text TEXT NOT NULL,
            mood TEXT, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS memories (
            key TEXT PRIMARY KEY, value TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            mood_valence INTEGER NOT NULL DEFAULT 10,
            mood_energy INTEGER NOT NULL DEFAULT 55,
            mood_reason TEXT NOT NULL DEFAULT 'Обычный день',
            initiative REAL NOT NULL DEFAULT 0.55,
            humor REAL NOT NULL DEFAULT 0.5,
            directness REAL NOT NULL DEFAULT 0.55,
            news_weight REAL NOT NULL DEFAULT 0.5,
            personal_weight REAL NOT NULL DEFAULT 0.5,
            practical_weight REAL NOT NULL DEFAULT 0.5,
            empathy_weight REAL NOT NULL DEFAULT 0.6,
            story_index INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signal TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS adaptation_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            parameter TEXT NOT NULL, old_value REAL NOT NULL,
            new_value REAL NOT NULL, reason TEXT NOT NULL,
            source TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS news_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL, link TEXT NOT NULL,
            summary TEXT, published TEXT, fetched_at TEXT NOT NULL);
        """)
        conn.execute("INSERT OR IGNORE INTO state (id, updated_at) VALUES (1, ?)", (now(),))
    ensure_columns()


def ensure_columns():
    """Миграция для баз, созданных до добавления весов."""
    new_cols = {
        "news_weight": "REAL NOT NULL DEFAULT 0.5",
        "personal_weight": "REAL NOT NULL DEFAULT 0.5",
        "practical_weight": "REAL NOT NULL DEFAULT 0.5",
        "empathy_weight": "REAL NOT NULL DEFAULT 0.6",
    }
    with get_conn() as conn:
        existing = {r["name"] for r in conn.execute("PRAGMA table_info(state)")}
        for name, definition in new_cols.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE state ADD COLUMN {name} {definition}")


def get_state():
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM state WHERE id = 1").fetchone()
    return dict(row) if row else {}


def update_state(**kwargs):
    allowed = {"mood_valence", "mood_energy", "mood_reason", "story_index", *DEFAULTS}
    fields = {k: v for k, v in kwargs.items() if k in allowed}
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        with get_conn() as conn:
            conn.execute(f"UPDATE state SET {sets}, updated_at = ? WHERE id = 1",
                         (*fields.values(), now()))
    return get_state()


def add_message(role, text, mood=None):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO messages (role, text, mood, created_at) VALUES (?, ?, ?, ?)",
            (role, text, mood, now()))
        return cur.lastrowid


def get_messages(limit=50):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in reversed(rows)]


def count_messages(role=None):
    with get_conn() as conn:
        if role:
            r = conn.execute("SELECT COUNT(*) n FROM messages WHERE role = ?", (role,)).fetchone()
        else:
            r = conn.execute("SELECT COUNT(*) n FROM messages").fetchone()
    return r["n"]


def last_message_time():
    with get_conn() as conn:
        r = conn.execute("SELECT created_at FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    return r["created_at"] if r else None


def add_memory(key, value):
    with get_conn() as conn:
        conn.execute("""INSERT INTO memories (key, value, created_at) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, created_at = excluded.created_at""",
                     (key, value, now()))


def list_memories():
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value, created_at FROM memories ORDER BY created_at").fetchall()
    return [dict(r) for r in rows]


def add_feedback(signal):
    with get_conn() as conn:
        conn.execute("INSERT INTO feedback (signal, created_at) VALUES (?, ?)", (signal, now()))


def recent_feedback(limit=10):
    with get_conn() as conn:
        rows = conn.execute("SELECT signal, created_at FROM feedback ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def record_adaptation(parameter, old_value, new_value, reason, source="behavior"):
    with get_conn() as conn:
        conn.execute("""INSERT INTO adaptation_log
        (parameter, old_value, new_value, reason, source, created_at) VALUES (?, ?, ?, ?, ?, ?)""",
                     (parameter, old_value, new_value, reason, source, now()))


def adaptation_history(limit=12):
    with get_conn() as conn:
        rows = conn.execute("""SELECT parameter, old_value, new_value, reason, source, created_at
        FROM adaptation_log ORDER BY id DESC LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def cache_news(items):
    with get_conn() as conn:
        conn.execute("DELETE FROM news_cache")
        for i in items:
            conn.execute("""INSERT INTO news_cache (title, link, summary, published, fetched_at)
            VALUES (?, ?, ?, ?, ?)""", (i.get("title", ""), i.get("link", ""),
                                        i.get("summary", ""), i.get("published", ""), now()))


def get_cached_news(limit=6):
    with get_conn() as conn:
        rows = conn.execute("SELECT title, link, summary, published FROM news_cache LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def reset_adaptation():
    state = get_state()
    for key, new_value in DEFAULTS.items():
        if abs(state[key] - new_value) > 0.001:
            record_adaptation(key, state[key], new_value, "Ручной сброс адаптации", source="reset")
    return update_state(**DEFAULTS)


def reset_all():
    with get_conn() as conn:
        for t in ("messages", "memories", "feedback", "adaptation_log"):
            conn.execute(f"DELETE FROM {t}")
        conn.execute("""UPDATE state SET mood_valence = 10, mood_energy = 55,
        mood_reason = 'Обычный день', story_index = 0 WHERE id = 1""")
    update_state(**DEFAULTS)