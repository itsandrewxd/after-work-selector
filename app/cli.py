import argparse
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .db import (
    get_conn, init_db, create_default_user,
    fetch_user, list_activities,
    get_weekly_minutes_done, get_weekly_days_done,
    log_suggestion, log_done,
)
from .seed import seed_v1
from .engine import suggest_next
from .utils import energy_str_to_int, week_start_date_str, day_date_str



def _ensure_db_dir(db_path: str) -> None:
    path = Path(db_path)
    if path.parent:
        os.makedirs(path.parent, exist_ok=True)


def cmd_init(db_path: str) -> None:
    _ensure_db_dir(db_path)
    conn = get_conn(db_path)
    init_db(conn)
    create_default_user(conn, "local")
    print(f"Initialized database at {db_path}")


def cmd_seed(db_path: str) -> None:
    _ensure_db_dir(db_path)
    conn = get_conn(db_path)
    init_db(conn)
    seed_v1(conn, "local")
    print(f"Seeded database at {db_path}")


def _prompt_int(prompt: str) -> int:
    while True:
        raw = input(prompt).strip()
        try:
            return int(raw)
        except ValueError:
            print("Please enter a number.")


def _prompt_energy() -> int:
    while True:
        raw = input("Energy (L/M/H or low/med/high): ").strip()
        try:
            return energy_str_to_int(raw)
        except ValueError:
            print("Please enter L/M/H or low/med/high.")


def _has_time_for_any(conn, user_id: str, remaining: int, energy_level: int) -> bool:
    activities = list_activities(conn, user_id)
    for act in activities:
        if not act.get("enabled", 1):
            continue
        if act.get("energy_min") is not None and energy_level < act["energy_min"]:
            continue
        durations = act.get("durations", [])
        if any(d <= remaining for d in durations):
            return True
    return False


def _command_run(db_path: str) -> None:
    _ensure_db_dir(db_path)
    conn = get_conn(db_path)
    init_db(conn)
    create_default_user(conn, "local")
    user = fetch_user(conn, "local")
    reroll_limit = user.get("reroll_limit", 2) if user else 2

    remaining = _prompt_int("Time available (minutes): ")
    energy_level = _prompt_energy()

    while remaining > 0:
        reroll_index = 0
        rejected_activity_ids: List[int] = []
        rejected_subcategory_ids: List[int] = []

        while True:
            suggestion = suggest_next(
                conn=conn,
                user_id="local",
                time_available_min=remaining,
                energy_level=energy_level,
                reroll_index=reroll_index,
                rejected_activity_ids=rejected_activity_ids or None,
                rejected_subcategory_ids=rejected_subcategory_ids or None,
                rng_seed=None,
            )

            print("\nSuggested:")
            print(f"  Activity:    {suggestion['activity_name']} (#{suggestion['activity_id']})")
            if suggestion["subcategory_name"]:
                print(
                    f"  Subcategory: {suggestion['subcategory_name']} "
                    f"(#{suggestion['subcategory_id']})"
                )
            print(f"  Minutes:     {suggestion['minutes']}")
            if suggestion.get("reasons"):
                print(f"  Reasons:     {', '.join(suggestion['reasons'])}")

            action = input("[A]ccept  [R]eroll  [S]top: ").strip().lower()
            if action.startswith("s"):
                print("Stopping.")
                return
            if action.startswith("r"):
                if reroll_index >= reroll_limit:
                    print("Reroll limit reached.")
                    continue
                rejected_activity_ids.append(suggestion["activity_id"])
                if suggestion["subcategory_id"] is not None:
                    rejected_subcategory_ids.append(suggestion["subcategory_id"])
                reroll_index += 1
                continue

            # Default to accept
            session_id = log_suggestion(
                conn=conn,
                user_id="local",
                week_start_date=suggestion["debug"]["week_start_date"],
                day_date=suggestion["debug"]["day_date"],
                time_available_min=remaining,
                energy_level=energy_level,
                activity_id=suggestion["activity_id"],
                subcategory_id=suggestion["subcategory_id"],
                suggested_minutes=suggestion["minutes"],
                action="accepted",
                reroll_index=reroll_index,
            )

            actual_input = input(
                f"Done. Actual minutes? (enter for {suggestion['minutes']}): "
            ).strip()
            if actual_input:
                try:
                    actual_minutes = int(actual_input)
                except ValueError:
                    print("Invalid number, using suggested minutes.")
                    actual_minutes = suggestion["minutes"]
            else:
                actual_minutes = suggestion["minutes"]

            log_done(conn, session_id, actual_minutes)
            remaining = max(0, remaining - actual_minutes)
            print(f"Remaining time: {remaining} minutes.")

            if remaining <= 0:
                print("No time remaining. Good work!")
                return

            if not _has_time_for_any(conn, "local", remaining, energy_level):
                print("Not enough time for another block. Exiting.")
                return

            next_action = input("[N]ext block  [E]nd: ").strip().lower()
            if next_action.startswith("n"):
                break
            print("Ending session.")
            return


def cmd_status(db_path: str) -> None:
    _ensure_db_dir(db_path)
    conn = get_conn(db_path)
    init_db(conn)
    create_default_user(conn, "local")

    user = fetch_user(conn, "local")
    week_start = user.get("week_start", 0) if user else 0
    week_start_date = week_start_date_str(datetime.now(), week_start)

    minutes_done = get_weekly_minutes_done(conn, "local", week_start_date)
    days_done = get_weekly_days_done(conn, "local", week_start_date)
    activities = list_activities(conn, "local")

    print(f"Status for week starting {week_start_date}:")
    for act in activities:
        aid = act["activity_id"]
        mins = minutes_done.get(aid, 0)
        days = days_done.get(aid, 0)
        target = act.get("weekly_target_min", 0)
        min_days = act.get("min_days_per_week")
        line = f"- {act['name']}: {mins}/{target} min"
        if min_days is not None:
            line += f" | days {days}/{min_days}"
        print(line)


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="After-Work Activity Selector CLI")
    parser.add_argument("--db", required=False, default="data/selector.db", help="Path to DB file")

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Initialize database")
    subparsers.add_parser("seed", help="Seed database with defaults")
    subparsers.add_parser("run", help="Run interactive suggestion loop")
    subparsers.add_parser("status", help="Show weekly status")

    args = parser.parse_args(argv)
    db_path = args.db

    if args.command == "init":
        cmd_init(db_path)
    elif args.command == "seed":
        cmd_seed(db_path)
    elif args.command == "run":
        _command_run(db_path)
    elif args.command == "status":
        cmd_status(db_path)
    else:
        parser.error("Unknown command")


if __name__ == "__main__":
    main()
