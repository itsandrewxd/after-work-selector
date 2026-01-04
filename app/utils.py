import random
from datetime import datetime, timedelta
from typing import Any, Iterable, List, Tuple


def energy_str_to_int(s: str) -> int:
    """Convert energy string (low/med/high or L/M/H) to integer 1-3."""
    normalized = s.strip().lower()
    mapping = {
        "l": 1,
        "low": 1,
        "m": 2,
        "med": 2,
        "medium": 2,
        "h": 3,
        "high": 3,
    }
    if normalized not in mapping:
        raise ValueError(f"Unknown energy string: {s}")
    return mapping[normalized]


def energy_int_to_str(n: int) -> str:
    """Convert numeric energy level to string label."""
    mapping = {1: "low", 2: "med", 3: "high"}
    if n not in mapping:
        raise ValueError(f"Unknown energy int: {n}")
    return mapping[n]


def week_start_date_str(dt: datetime, week_start: int = 0) -> str:
    """
    Return ISO date string for the start of the week.

    week_start: 0=Monday (aligns with datetime.weekday()).
    """
    current_weekday = dt.weekday()
    offset = (current_weekday - week_start) % 7
    start_date = (dt - timedelta(days=offset)).date()
    return start_date.isoformat()


def day_date_str(dt: datetime) -> str:
    """Return ISO date string for the given datetime."""
    return dt.date().isoformat()


def weighted_choice(options: List[Tuple[Any, float]], rng: random.Random) -> Any:
    """Return a value chosen by weight; ignores non-positive weights."""
    filtered = [(value, weight) for value, weight in options if weight > 0]
    if not filtered:
        raise ValueError("No options with positive weight to choose from.")

    total = sum(weight for _, weight in filtered)
    pick = rng.uniform(0, total)
    cumulative = 0.0
    for value, weight in filtered:
        cumulative += weight
        if pick <= cumulative:
            return value

    # Fallback due to floating point rounding: return last element.
    return filtered[-1][0]
