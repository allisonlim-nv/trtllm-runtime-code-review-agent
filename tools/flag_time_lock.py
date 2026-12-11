"""Flag-time invariant for fix-eval Phase C candidate scoring.

Live review candidates must be produced at each pack label's ``snapshot_sha``
(the comment ``original_commit_id`` / flag-time commit), not remapped from a
SNAP_LIST tip/``head=`` run onto every label for that ``snap_id``.

Call ``assert_flag_time_candidates`` from assemble/score/grade-input builders.
Exit non-zero with a clear message when the tip-remap pattern is detected.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


TIP_REMAP_MARKERS = (
    "SNAP_LIST-head",
    "SNAP_LIST head",
    "snap_list-head",
    "attached to every pack label of that snap_id",
    "source_snap_head",
)

REVIEWED_SHA_KEYS = (
    "reviewed_snapshot_sha",
    "snapshot_sha",
    "reviewed_sha",
    "flag_time_sha",
)


class FlagTimeLockError(SystemExit):
    """Non-zero exit used so CLI callers fail closed."""


def items_declare_snapshot_sha(items: Mapping[str, Any]) -> bool:
    return any(bool(pr.get("snapshot_sha")) for pr in items.get("prs", []) or [])


def _norm_sha(sha: Optional[str]) -> str:
    return (sha or "").strip().lower()


def _candidate_reviewed_sha(c: Mapping[str, Any]) -> str:
    for k in REVIEWED_SHA_KEYS:
        v = c.get(k)
        if v:
            return _norm_sha(str(v))
    return ""


def _sha_match(a: str, b: str) -> bool:
    """Full SHA or unambiguous prefix match (pack labels often use full; runs use tip)."""
    a, b = _norm_sha(a), _norm_sha(b)
    if not a or not b:
        return False
    return a == b or a.startswith(b) or b.startswith(a)


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def detect_tip_remap_coverage(coverage: Optional[Mapping[str, Any]]) -> Optional[str]:
    if not coverage:
        return None
    blob = json.dumps(coverage, sort_keys=True)
    for marker in TIP_REMAP_MARKERS:
        if marker in blob:
            return (
                f"candidate coverage declares tip/head remapping ({marker!r}). "
                "Fix-eval Phase C requires per-label flag-time snapshot_sha runs."
            )
    mapping = str(coverage.get("mapping") or "")
    if mapping and "flag_time" not in mapping.lower() and "per" in mapping.lower() and "head" in mapping.lower():
        return f"candidate coverage mapping looks like tip remap: {mapping!r}"
    return None


def detect_shared_pool_across_shas(
    items: Mapping[str, Any],
    candidates: Mapping[str, Any],
) -> Optional[str]:
    """Same snap_id, different snapshot_sha, identical candidate_id sets → tip remap."""
    by_snap: Dict[str, List[Tuple[str, str, Tuple[str, ...]]]] = defaultdict(list)
    for pr in items.get("prs", []) or []:
        label = pr.get("label")
        snap = pr.get("snap_id") or ""
        sha = _norm_sha(pr.get("snapshot_sha"))
        if not label or not sha or label not in candidates:
            continue
        pool = candidates.get(label) or []
        if not isinstance(pool, list):
            continue
        ids = tuple(sorted(str(c.get("candidate_id") or "") for c in pool if isinstance(c, dict)))
        if not ids:
            continue
        by_snap[snap].append((label, sha, ids))

    for snap, rows in by_snap.items():
        # group by id-tuple
        groups: Dict[Tuple[str, ...], List[Tuple[str, str]]] = defaultdict(list)
        for label, sha, ids in rows:
            groups[ids].append((label, sha))
        for ids, labs in groups.items():
            shas = {sha for _, sha in labs}
            if len(shas) > 1 and len(ids) > 0:
                sample = ", ".join(f"{l}@{s[:8]}" for l, s in labs[:4])
                return (
                    f"tip-remap pattern: snap {snap} reuses the same candidate_id pool "
                    f"across distinct snapshot_sha values ({sample}). "
                    "Candidates must be produced per flag-time commit."
                )
    return None


def assert_flag_time_candidates(
    items: Mapping[str, Any],
    candidates: Mapping[str, Any],
    *,
    coverage: Optional[Mapping[str, Any]] = None,
    labels: Optional[Iterable[str]] = None,
    require: bool = True,
) -> Dict[str, Any]:
    """Validate that graded labels' candidates were produced at each label's snapshot_sha.

    Parameters
    ----------
    items :
        Fix-eval ``items.json`` (``prs[].label``, ``prs[].snapshot_sha``).
    candidates :
        Map ``label -> [candidate, ...]``. Optional ``_meta`` / ``_flag_time_meta`` keys ignored.
    coverage :
        Optional ``CANDIDATE_COVERAGE.json`` body; tip-remap mapping strings are rejected.
    labels :
        If set, only these labels are checked (still detects cross-sha shared pools on all).
    require :
        If False and items have no snapshot_sha, no-op (legacy synthetic fixtures).
    """
    # Strip meta keys that are not label pools
    cand_map = {
        k: v
        for k, v in candidates.items()
        if not str(k).startswith("_") and isinstance(v, list)
    }

    if not items_declare_snapshot_sha(items):
        if require:
            raise FlagTimeLockError(
                "FLAG_TIME_LOCK: items.json has no snapshot_sha fields; "
                "cannot verify flag-time. Refuse to score as Phase C fix-eval."
            )
        return {"ok": True, "skipped": "no_snapshot_sha_in_items"}

    err = detect_tip_remap_coverage(coverage)
    if err:
        raise FlagTimeLockError(f"FLAG_TIME_LOCK: {err}")

    err = detect_shared_pool_across_shas(items, cand_map)
    if err:
        raise FlagTimeLockError(f"FLAG_TIME_LOCK: {err}")

    label_filter = set(labels) if labels is not None else None
    checked = 0
    mismatches: List[str] = []
    missing_sha: List[str] = []
    missing_pool: List[str] = []

    for pr in items.get("prs", []) or []:
        label = pr.get("label")
        if not label:
            continue
        if label_filter is not None and label not in label_filter:
            continue
        if label not in cand_map:
            # Scoring may omit labels with empty candidate lists; empty is OK if key absent
            # only when not explicitly required. Prefer explicit empty list from assemble.
            continue
        want = _norm_sha(pr.get("snapshot_sha"))
        if not want:
            mismatches.append(f"{label}: pack label missing snapshot_sha")
            continue
        pool = cand_map[label]
        if not pool:
            checked += 1
            continue
        checked += 1
        for i, c in enumerate(pool):
            if not isinstance(c, dict):
                mismatches.append(f"{label}[{i}]: candidate not an object")
                continue
            got = _candidate_reviewed_sha(c)
            if not got:
                # Classic tip assemble stamped source_snap_head only
                if c.get("source_snap_head") and not got:
                    missing_sha.append(
                        f"{label}: candidate {c.get('candidate_id')!r} has source_snap_head "
                        f"but no reviewed_snapshot_sha (tip-remap assemble pattern)"
                    )
                else:
                    missing_sha.append(
                        f"{label}: candidate {c.get('candidate_id')!r} missing reviewed_snapshot_sha"
                    )
                continue
            if not _sha_match(got, want):
                mismatches.append(
                    f"{label}: candidate {c.get('candidate_id')!r} reviewed_snapshot_sha="
                    f"{got[:12]}… != pack snapshot_sha={want[:12]}…"
                )

    if missing_sha or mismatches:
        parts = []
        if missing_sha:
            parts.append(
                f"{len(missing_sha)} candidate(s) missing flag-time sha "
                f"(e.g. {missing_sha[0]})"
            )
        if mismatches:
            parts.append(f"{len(mismatches)} sha mismatch(es) (e.g. {mismatches[0]})")
        raise FlagTimeLockError(
            "FLAG_TIME_LOCK: candidates are not keyed to pack label snapshot_sha. "
            + " ".join(parts)
            + " Refusing tip/head remapping. Rebuild with build_live_pr <pr> <snapshot_sha> "
            "per label and assemble with reviewed_snapshot_sha."
        )

    return {
        "ok": True,
        "checked_labels": checked,
        "mapping": "flag_time_per_snapshot_sha",
    }


def assert_paths(
    items_path: Path,
    candidates_path: Path,
    *,
    coverage_path: Optional[Path] = None,
    require: bool = True,
) -> Dict[str, Any]:
    items = _load_json(items_path)
    candidates = _load_json(candidates_path)
    coverage = _load_json(coverage_path) if coverage_path and coverage_path.exists() else None
    # Prefer sidecar coverage next to candidates when not passed
    if coverage is None:
        side = candidates_path.parent / "CANDIDATE_COVERAGE.json"
        if side.exists():
            coverage = _load_json(side)
    return assert_flag_time_candidates(items, candidates, coverage=coverage, require=require)
