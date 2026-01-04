import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional


def get_conn(db_path: str) -> sqlite3.Connection:
    """Return a SQLite connection with sensible defaults enabled."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create the database schema if it does not already exist."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY NOT NULL,
            week_start INTEGER DEFAULT 0,
            reroll_limit INTEGER DEFAULT 2,
            long_threshold_min INTEGER DEFAULT 60,
            duration_history_window INTEGER DEFAULT 5,
            max_longs_in_window INTEGER DEFAULT 3,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS activities (
            activity_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            weekly_target_min INTEGER NOT NULL,
            min_days_per_week INTEGER NULL,
            energy_min INTEGER NULL,
            base_bias_min INTEGER DEFAULT 30,
            cooldown_blocks INTEGER DEFAULT 0,
            enabled INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS activity_durations (
            activity_id INTEGER NOT NULL REFERENCES activities(activity_id) ON DELETE CASCADE,
            minutes INTEGER NOT NULL,
            PRIMARY KEY (activity_id, minutes)
        );

        CREATE TABLE IF NOT EXISTS subcategories (
            subcategory_id INTEGER PRIMARY KEY AUTOINCREMENT,
            activity_id INTEGER NOT NULL REFERENCES activities(activity_id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            base_weight REAL NOT NULL DEFAULT 1.0,
            energy_min INTEGER NULL,
            enabled INTEGER DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS session_log (
            session_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            ts TEXT NOT NULL,
            week_start_date TEXT NOT NULL,
            day_date TEXT NOT NULL,
            time_available_min INTEGER NOT NULL,
            energy_level INTEGER NOT NULL,
            suggested_activity_id INTEGER NOT NULL REFERENCES activities(activity_id),
            suggested_subcategory_id INTEGER NULL REFERENCES subcategories(subcategory_id),
            suggested_minutes INTEGER NOT NULL,
            action TEXT NOT NULL,
            reroll_index INTEGER DEFAULT 0,
            actual_minutes INTEGER NULL,
            completed INTEGER DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_session_user_week ON session_log(user_id, week_start_date);
        CREATE INDEX IF NOT EXISTS idx_session_user_ts ON session_log(user_id, ts);
        """
    )
    conn.commit()


def _now() -> str:
    return datetime.now().isoformat()


def create_default_user(conn: sqlite3.Connection, user_id: str = "local") -> Dict[str, Any]:
    """Ensure a user exists and return it."""
    existing = fetch_user(conn, user_id)
    if existing:
        return existing

    conn.execute(
        """
        INSERT INTO users (user_id, created_at)
        VALUES (?, ?)
        """,
        (user_id, _now()),
    )
    conn.commit()
    return fetch_user(conn, user_id)


def fetch_user(conn: sqlite3.Connection, user_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()
    return dict(row) if row else None


def insert_activity(
    conn: sqlite3.Connection,
    user_id: str,
    name: str,
    weekly_target_min: int,
    min_days_per_week: Optional[int] = None,
    energy_min: Optional[int] = None,
    base_bias_min: int = 30,
    cooldown_blocks: int = 0,
    enabled: int = 1,
) -> int:
    """Insert a new activity and return its id."""
    cur = conn.execute(
        """
        INSERT INTO activities (
            user_id, name, weekly_target_min, min_days_per_week, energy_min,
            base_bias_min, cooldown_blocks, enabled, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            name,
            weekly_target_min,
            min_days_per_week,
            energy_min,
            base_bias_min,
            cooldown_blocks,
            enabled,
            _now(),
        ),
    )
    conn.commit()
    return cur.lastrowid


def insert_subcategory(
    conn: sqlite3.Connection,
    activity_id: int,
    name: str,
    base_weight: float = 1.0,
    energy_min: Optional[int] = None,
    enabled: int = 1,
) -> int:
    """Insert a subcategory for an activity and return its id."""
    cur = conn.execute(
        """
        INSERT INTO subcategories (activity_id, name, base_weight, energy_min, enabled)
        VALUES (?, ?, ?, ?, ?)
        """,
        (activity_id, name, base_weight, energy_min, enabled),
    )
    conn.commit()
    return cur.lastrowid


def insert_duration(conn: sqlite3.Connection, activity_id: int, minutes: int) -> None:
    """Add an allowed duration option for an activity."""
    conn.execute(
        """
        INSERT OR IGNORE INTO activity_durations (activity_id, minutes)
        VALUES (?, ?)
        """,
        (activity_id, minutes),
    )
    conn.commit()


def list_activities(conn: sqlite3.Connection, user_id: str) -> List[Dict[str, Any]]:
    """Return activities for a user with durations and subcategories attached."""
    activities = conn.execute(
        "SELECT * FROM activities WHERE user_id = ? ORDER BY activity_id",
        (user_id,),
    ).fetchall()

    if not activities:
        return []

    activity_ids = [row["activity_id"] for row in activities]
    placeholders = ", ".join("?" for _ in activity_ids)

    durations = conn.execute(
        f"""
        SELECT activity_id, minutes
        FROM activity_durations
        WHERE activity_id IN ({placeholders})
        ORDER BY minutes
        """,
        activity_ids,
    ).fetchall()

    subcategories = conn.execute(
        f"""
        SELECT *
        FROM subcategories
        WHERE activity_id IN ({placeholders})
        ORDER BY subcategory_id
        """,
        activity_ids,
    ).fetchall()

    duration_map: Dict[int, List[int]] = {aid: [] for aid in activity_ids}
    for row in durations:
        duration_map[row["activity_id"]].append(row["minutes"])

    subcat_map: Dict[int, List[Dict[str, Any]]] = {aid: [] for aid in activity_ids}
    for row in subcategories:
        subcat_map[row["activity_id"]].append(dict(row))

    result: List[Dict[str, Any]] = []
    for row in activities:
        entry = dict(row)
        entry["durations"] = duration_map.get(row["activity_id"], [])
        entry["subcategories"] = subcat_map.get(row["activity_id"], [])
        result.append(entry)

    return result


def get_weekly_minutes_done(
    conn: sqlite3.Connection, user_id: str, week_start_date: str
) -> Dict[int, int]:
    """Return total minutes completed per activity for a given week."""
    rows = conn.execute(
        """
        SELECT suggested_activity_id, SUM(actual_minutes) AS total_minutes
        FROM session_log
        WHERE user_id = ?
          AND week_start_date = ?
          AND completed = 1
          AND actual_minutes IS NOT NULL
        GROUP BY suggested_activity_id
        """,
        (user_id, week_start_date),
    ).fetchall()
    return {row["suggested_activity_id"]: row["total_minutes"] for row in rows}


def get_weekly_days_done(
    conn: sqlite3.Connection, user_id: str, week_start_date: str
) -> Dict[int, int]:
    """Return count of distinct days with completions per activity for a given week."""
    rows = conn.execute(
        """
        SELECT suggested_activity_id, COUNT(DISTINCT day_date) AS days_done
        FROM session_log
        WHERE user_id = ?
          AND week_start_date = ?
          AND completed = 1
          AND actual_minutes > 0
        GROUP BY suggested_activity_id
        """,
        (user_id, week_start_date),
    ).fetchall()
    return {row["suggested_activity_id"]: row["days_done"] for row in rows}


def get_recent_completed_sessions(
    conn: sqlite3.Connection, user_id: str, limit: int = 5
) -> List[Dict[str, Any]]:
    """Return recent completed sessions for a user."""
    rows = conn.execute(
        """
        SELECT *
        FROM session_log
        WHERE user_id = ?
          AND completed = 1
        ORDER BY ts DESC
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def get_recent_subcategory_picks(
    conn: sqlite3.Connection, user_id: str, activity_id: int, limit: int = 5
) -> List[int]:
    """Return recent subcategory picks for a given activity."""
    rows = conn.execute(
        """
        SELECT suggested_subcategory_id
        FROM session_log
        WHERE user_id = ?
          AND completed = 1
          AND suggested_activity_id = ?
          AND suggested_subcategory_id IS NOT NULL
        ORDER BY ts DESC
        LIMIT ?
        """,
        (user_id, activity_id, limit),
    ).fetchall()
    return [row["suggested_subcategory_id"] for row in rows]


def log_suggestion(
    conn: sqlite3.Connection,
    user_id: str,
    week_start_date: str,
    day_date: str,
    time_available_min: int,
    energy_level: int,
    activity_id: int,
    subcategory_id: Optional[int],
    suggested_minutes: int,
    action: str,
    reroll_index: int,
) -> int:
    """Log a suggestion event and return the session id."""
    cur = conn.execute(
        """
        INSERT INTO session_log (
            user_id, ts, week_start_date, day_date,
            time_available_min, energy_level,
            suggested_activity_id, suggested_subcategory_id,
            suggested_minutes, action, reroll_index
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            _now(),
            week_start_date,
            day_date,
            time_available_min,
            energy_level,
            activity_id,
            subcategory_id,
            suggested_minutes,
            action,
            reroll_index,
        ),
    )
    conn.commit()
    return cur.lastrowid


def log_done(conn: sqlite3.Connection, session_id: int, actual_minutes: int) -> None:
    """Mark a session as completed."""
    conn.execute(
        """
        UPDATE session_log
        SET actual_minutes = ?, completed = 1, action = 'done'
        WHERE session_id = ?
        """,
        (actual_minutes, session_id),
    )
    conn.commit()
