#!/usr/bin/env python3
"""CLI: fail closed if candidates look like SNAP_LIST tip/head remapping.

Usage:
  python3 -I tools/assert_flag_time.py --items gt/items.json --candidates candidates.json
  python3 -I tools/assert_flag_time.py --items ... --candidates ... --coverage CANDIDATE_COVERAGE.json

Exit 0 on flag-time OK; non-zero with FLAG_TIME_LOCK: ... otherwise.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flag_time_lock import FlagTimeLockError, assert_paths  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--items", required=True, type=Path)
    ap.add_argument("--candidates", required=True, type=Path)
    ap.add_argument("--coverage", type=Path, help="optional CANDIDATE_COVERAGE.json")
    ap.add_argument(
        "--allow-legacy-no-sha",
        action="store_true",
        help="skip when items lack snapshot_sha (synthetic fixtures only)",
    )
    a = ap.parse_args()
    try:
        result = assert_paths(
            a.items,
            a.candidates,
            coverage_path=a.coverage,
            require=not a.allow_legacy_no_sha,
        )
    except FlagTimeLockError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
