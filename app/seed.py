import sqlite3
from typing import Dict, Iterable, Optional, Sequence, Tuple

from .db import (
    create_default_user,
    insert_activity,
    insert_duration,
    insert_subcategory,
)


def _get_activity_id(conn: sqlite3.Connection, user_id: str, name: str) -> Optional[int]:
    row = conn.execute(
        "SELECT activity_id FROM activities WHERE user_id = ? AND name = ?",
        (user_id, name),
    ).fetchone()
    return int(row[0]) if row else None


def _ensure_activity(
    conn: sqlite3.Connection,
    user_id: str,
    name: str,
    weekly_target_min: int,
    min_days_per_week: Optional[int],
    energy_min: Optional[int],
) -> int:
    existing_id = _get_activity_id(conn, user_id, name)
    if existing_id is not None:
        return existing_id

    return insert_activity(
        conn=conn,
        user_id=user_id,
        name=name,
        weekly_target_min=weekly_target_min,
        min_days_per_week=min_days_per_week,
        energy_min=energy_min,
    )


def _ensure_durations(conn: sqlite3.Connection, activity_id: int, durations: Iterable[int]) -> None:
    for minutes in durations:
        insert_duration(conn, activity_id=activity_id, minutes=minutes)


def _ensure_subcategories(
    conn: sqlite3.Connection,
    activity_id: int,
    subcategories: Sequence[Tuple[str, float, Optional[int]]],
) -> None:
    if not subcategories:
        return

    existing = conn.execute(
        "SELECT name FROM subcategories WHERE activity_id = ?", (activity_id,)
    ).fetchall()
    existing_names = {row[0] for row in existing}

    for name, base_weight, energy_min in subcategories:
        if name in existing_names:
            continue
        insert_subcategory(
            conn,
            activity_id=activity_id,
            name=name,
            base_weight=base_weight,
            energy_min=energy_min,
        )


def seed_v1(conn: sqlite3.Connection, user_id: str = "local") -> None:
    """Seed initial activities, durations, and subcategories."""
    create_default_user(conn, user_id)

    activities: Sequence[Dict[str, object]] = [
        {
            "name": "Japanese Study",
            "weekly_target_min": 300,
            "min_days_per_week": 7,
            "energy_min": 1,
            "durations": [10, 20, 30, 45, 60, 90],
            "subcategories": [
                ("Flashcards / SRS", 1.2, 1),
                ("Listening (intent)", 1.0, 1),
                ("Grammar drills", 0.9, 2),
                ("Reading (graded)", 0.9, 2),
                ("Writing (sentences/journal)", 0.8, 2),
                ("Speaking (shadowing)", 0.7, 3),
                ("Kanji practice", 0.8, 2),
            ],
        },
        {
            "name": "Exercise",
            "weekly_target_min": 240,
            "min_days_per_week": 4,
            "energy_min": 1,
            "durations": [30, 45, 60, 75, 90],
            "subcategories": [
                ("Zone 2 / Easy cardio", 1.0, 1),
                ("Mobility / Stretching", 0.9, 1),
                ("Core / Stability", 0.9, 1),
                ("Strength", 0.9, 3),
                ("Intervals / Hard cardio", 0.7, 3),
                ("Recovery / Light walk", 0.6, 1),
            ],
        },
        {
            "name": "Reading Books",
            "weekly_target_min": 240,
            "min_days_per_week": None,
            "energy_min": 2,
            "durations": [20, 30, 45, 60],
            "subcategories": [
                ("Fiction", 1.0, 1),
                ("Nonfiction", 0.9, 1),
                ("Deep/technical reading", 0.6, 2),
                ("Audiobook", 0.7, 1),
                ("Light reading", 0.8, 1),
            ],
        },
        {
            "name": "Writing Essays",
            "weekly_target_min": 180,
            "min_days_per_week": None,
            "energy_min": 2,
            "durations": [30, 45, 60, 90],
            "subcategories": [],
        },
        {
            "name": "Project Planning",
            "weekly_target_min": 120,
            "min_days_per_week": None,
            "energy_min": 1,
            "durations": [15, 30, 45, 60],
            "subcategories": [],
        },
    ]

    for activity in activities:
        activity_id = _ensure_activity(
            conn=conn,
            user_id=user_id,
            name=activity["name"],  # type: ignore[arg-type]
            weekly_target_min=int(activity["weekly_target_min"]),  # type: ignore[arg-type]
            min_days_per_week=activity["min_days_per_week"],  # type: ignore[arg-type]
            energy_min=activity["energy_min"],  # type: ignore[arg-type]
        )

        _ensure_durations(
            conn,
            activity_id=activity_id,
            durations=activity["durations"],  # type: ignore[arg-type]
        )
        _ensure_subcategories(
            conn,
            activity_id=activity_id,
            subcategories=activity["subcategories"],  # type: ignore[arg-type]
        )
