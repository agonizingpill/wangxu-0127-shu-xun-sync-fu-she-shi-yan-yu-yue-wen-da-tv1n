#!/usr/bin/env python3
"""Run the booking acceptance scenario (100 proposals x 8 editions, 8 ms SLA).

Usage:
    python3 scripts/verify_booking.py [path/to/scenario.sqlite3]

Without a path the scenario runs in a disposable temporary database.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from domain import booking_scenario  # noqa: E402


def main():
    database = sys.argv[1] if len(sys.argv) > 1 else None
    report = booking_scenario.run_check(database)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
