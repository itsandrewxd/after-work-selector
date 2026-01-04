import math
import random
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import (
    fetch_user,
    get_recent_completed_sessions,
    get_recent_subcategory_picks,
    get_weekly_days_done,
    get_weekly_minutes_done,
    list_activities,
)
from .utils import day_date_str, week_start_date_str, weighted_choice


def _activity_candidates(
    activities: List[Dict[str, Any]],
    time_available_min: int,
    energy_level: int,
    rejected_activity_ids: Optional[List[int]],
) -> List[Dict[str, Any]]:
    candidates = []
    for act in activities:
        if not act.get("enabled", 1):
            continue
        if act.get("energy_min") is not None and energy_level < act["energy_min"]:
            continue
        durations = [d for d in act.get("durations", []) if d <= time_available_min]
        if not durations:
            continue
        act = dict(act)
        act["eligible_durations"] = durations
        if rejected_activity_ids and act["activity_id"] in rejected_activity_ids:
            act["reroll_penalty"] = True
        candidates.append(act)
    return candidates


def _compute_activity_weight(
    act: Dict[str, Any],
    minutes_done: int,
    days_done: int,
    day_index: int,
) -> Dict[str, Any]:
    behind = max(0, act["weekly_target_min"] - minutes_done)
    weight = behind + act.get("base_bias_min", 30)
    anchor_at_risk = False

    min_days = act.get("min_days_per_week")
    if min_days is not None:
        expected_by_now = math.ceil(min_days * (day_index + 1) / 7)
        if days_done < expected_by_now:
            weight *= 2.0
            anchor_at_risk = True

    if act.get("reroll_penalty"):
        weight *= 0.5

    return {
        "weight": weight,
        "behind": behind,
        "anchor_at_risk": anchor_at_risk,
    }


def _select_subcategory(
    conn,
    user_id: str,
    activity: Dict[str, Any],
    energy_level: int,
    rejected_subcategory_ids: Optional[List[int]],
    rng: random.Random,
) -> Dict[str, Any]:
    subcats = [
        s
        for s in activity.get("subcategories", [])
        if s.get("enabled", 1) and (s.get("energy_min") is None or energy_level >= s["energy_min"])
    ]
    if not subcats:
        return {"subcategory_id": None, "subcategory_name": None, "reroll_penalty": False}

    recent_ids = get_recent_subcategory_picks(
        conn, user_id=user_id, activity_id=activity["activity_id"], limit=5
    )

    weighted: List[tuple] = []
    reroll_penalty_applied = False
    for sub in subcats:
        weight = sub.get("base_weight", 1.0)
        sub_id = sub["subcategory_id"]
        count = recent_ids.count(sub_id)
        weight *= 1 / (1 + count)
        if recent_ids and recent_ids[0] == sub_id:
            weight *= 0.7
        if rejected_subcategory_ids and sub_id in rejected_subcategory_ids:
            weight *= 0.5
            reroll_penalty_applied = True
        weighted.append((sub, weight))

    chosen = weighted_choice(weighted, rng)
    return {
        "subcategory_id": chosen["subcategory_id"],
        "subcategory_name": chosen["name"],
        "reroll_penalty": reroll_penalty_applied,
    }


def _select_duration(
    conn,
    user_id: str,
    durations: List[int],
    duration_history_window: int,
    long_threshold_min: int,
    max_longs_in_window: int,
    energy_level: int,
    rng: random.Random,
) -> Dict[str, Any]:
    recent_sessions = get_recent_completed_sessions(
        conn, user_id=user_id, limit=duration_history_window
    )
    longs = 0
    for session in recent_sessions:
        minutes = session["actual_minutes"] if session["actual_minutes"] is not None else session[
            "suggested_minutes"
        ]
        if minutes is not None and minutes >= long_threshold_min:
            longs += 1

    weights = []
    duration_balanced = False
    for minutes in durations:
        weight = float(minutes)
        if longs >= max_longs_in_window and minutes >= long_threshold_min:
            weight *= 0.5
            duration_balanced = True
        if energy_level == 1 and minutes >= long_threshold_min:
            weight *= 0.8
        weights.append((minutes, weight))

    chosen_minutes = weighted_choice(weights, rng)
    return {
        "minutes": chosen_minutes,
        "duration_balanced": duration_balanced,
    }


def suggest_next(
    conn,
    user_id: str,
    time_available_min: int,
    energy_level: int,
    reroll_index: int = 0,
    rejected_activity_ids: Optional[List[int]] = None,
    rejected_subcategory_ids: Optional[List[int]] = None,
    rng_seed: Optional[int] = None,
) -> Dict[str, Any]:
    """Suggest the next activity/subcategory/duration without mutating the DB."""
    user = fetch_user(conn, user_id)
    if not user:
        raise ValueError(f"User {user_id} not found.")

    rng = random.Random(rng_seed)
    now = datetime.now()
    day_index = (now.weekday() - user.get("week_start", 0)) % 7
    week_start_date = week_start_date_str(now, week_start=user.get("week_start", 0))
    day_date = day_date_str(now)

    minutes_done_by_activity = get_weekly_minutes_done(conn, user_id, week_start_date)
    days_done_by_activity = get_weekly_days_done(conn, user_id, week_start_date)

    activities = list_activities(conn, user_id)
    candidates = _activity_candidates(
        activities, time_available_min, energy_level, rejected_activity_ids
    )
    if not candidates:
        raise ValueError("No eligible activities to suggest.")

    weighted_activities: List[tuple] = []
    activity_meta: Dict[int, Dict[str, Any]] = {}

    for act in candidates:
        aid = act["activity_id"]
        minutes_done = minutes_done_by_activity.get(aid, 0)
        days_done = days_done_by_activity.get(aid, 0)
        meta = _compute_activity_weight(act, minutes_done, days_done, day_index)
        weight = meta["weight"]
        activity_meta[aid] = {
            **meta,
            "activity": act,
        }
        weighted_activities.append((act, weight))

    chosen_activity = weighted_choice(weighted_activities, rng)
    chosen_meta = activity_meta[chosen_activity["activity_id"]]

    subcat_choice = _select_subcategory(
        conn,
        user_id=user_id,
        activity=chosen_activity,
        energy_level=energy_level,
        rejected_subcategory_ids=rejected_subcategory_ids,
        rng=rng,
    )

    duration_choice = _select_duration(
        conn,
        user_id=user_id,
        durations=chosen_activity["eligible_durations"],
        duration_history_window=user.get("duration_history_window", 5),
        long_threshold_min=user.get("long_threshold_min", 60),
        max_longs_in_window=user.get("max_longs_in_window", 3),
        energy_level=energy_level,
        rng=rng,
    )

    reasons: List[str] = []
    if chosen_meta["behind"] > 0:
        reasons.append("behind_target")
    if chosen_meta["anchor_at_risk"]:
        reasons.append("anchor_at_risk")
    reroll_penalty_applied = False
    if chosen_activity.get("reroll_penalty"):
        reroll_penalty_applied = True
    if subcat_choice["reroll_penalty"]:
        reroll_penalty_applied = True
    if reroll_penalty_applied:
        reasons.append("reroll_penalty")
    if duration_choice["duration_balanced"]:
        reasons.append("duration_balanced")

    return {
        "activity_id": chosen_activity["activity_id"],
        "activity_name": chosen_activity["name"],
        "subcategory_id": subcat_choice["subcategory_id"],
        "subcategory_name": subcat_choice["subcategory_name"],
        "minutes": duration_choice["minutes"],
        "reasons": reasons,
        "debug": {
            "week_start_date": week_start_date,
            "day_date": day_date,
            "activity_weight": chosen_meta["weight"],
        },
    }
