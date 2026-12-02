#!/usr/bin/env python3
"""Gate-logic unit test, NOT a quality eval: apply publish gates to the 17 labeled fixtures (offline).

The gates were written from these same comments and the expected values come from the fixture itself, so a pass only shows the rules
still do what they were written to do. Use tools/score_fix_eval.py on fresh PRs to judge quality.

Builds synthetic harness keep-decisions that mirror the published mistakes
(overleveled tests, speculative cross-file, etc.), runs apply_publish_gates,
and checks decision_class + priority ≤ expected max_priority.

No LLM, no network, no gt-private.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from apply_publish_gates import apply_gates  # noqa: E402
from severity_policy import (  # noqa: E402
    CONFIDENCE_QUALIFIERS,
    priority_le,
    render_confidence_qualifier,
)

# Labeled GT stays outside this public repo (Project store package only).
STORE_FIXTURES = Path(
    "/cursor/stores/bc-989c8c53-819a-4e5b-9cb8-a22e13af1b61"
    "/package/labeled-review-fixtures/fixtures-22506-22507.json"
)


def resolve_fixtures_path(explicit: Optional[Path] = None) -> Optional[Path]:
    """Resolve labeled fixtures: --fixtures, else LABELED_FIXTURES, else store path."""
    if explicit is not None:
        return explicit
    env = (os.environ.get("LABELED_FIXTURES") or "").strip()
    if env:
        return Path(env)
    if STORE_FIXTURES.is_file():
        return STORE_FIXTURES
    return None

# Bodies that trigger speculative-cross-file annotate heuristics for T3/T6.
SPECULATIVE_BODY = (
    "This looks wrong in another file / other callers; the slice does not show "
    "the enforcing path and correctness depends on caller timing elsewhere."
)


def _synthetic_candidate(row: Dict[str, Any]) -> Dict[str, Any]:
    exp = row["expected_harness"]
    fc = exp["finding_class"]
    conf = exp["confidence"]
    needs_edge = bool(exp.get("requires_neighbor_edge"))
    body = row.get("notes") or row.get("path") or "fixture finding"
    if needs_edge:
        body = SPECULATIVE_BODY
    cand: Dict[str, Any] = {
        "candidate_id": row["comment_id"],
        "path": row.get("path"),
        "line": row.get("line") or 1,
        "priority": row.get("published_priority") or "P2",
        "title": f"fixture {row['comment_id']}",
        "body": body,
        "scenario": body,
        "evidence": f"{row.get('path')}:{row.get('line') or 1}",
        "consequence": "fixture",
        "uncertainty": "none identified",
        "finding_class": fc,
        "confidence": conf,
        "impact_today": conf == "proven",
        "cross_file": True if needs_edge else False,
        "neighbor_edge_ids": [],
    }
    return cand


def _synthetic_decision(row: Dict[str, Any]) -> Dict[str, Any]:
    """Simulate judge that kept the published comment at its published priority."""
    exp = row["expected_harness"]
    return {
        "candidate_id": row["comment_id"],
        "verdict": "keep",
        "reason": "fixture replay keep",
        "evidence": "",
        "duplicate_of": "",
        "priority": row.get("published_priority") or "P2",
        "rank": 1,
        "finding_class": exp["finding_class"],
        "confidence": exp["confidence"],
        "impact_today": exp["confidence"] == "proven",
    }


def _allowed_decision_classes(expected: str) -> set:
    """Accept exact match; also allow reject_or_docs_only where drop is expected."""
    s = {expected}
    if expected == "drop_without_edge_or_reject":
        s.add("reject_or_docs_only")
    return s


def score_fixtures(
    fixtures: Dict[str, Any],
    *,
    reject_cross_file_without_edge: bool = True,
) -> Dict[str, Any]:
    comments: List[Dict[str, Any]] = fixtures["comments"]
    cands = [_synthetic_candidate(r) for r in comments]
    decisions = [_synthetic_decision(r) for r in comments]
    gated = apply_gates(
        cands,
        decisions,
        reject_cross_file_without_edge=reject_cross_file_without_edge,
        require_structured_fields=True,
    )
    by_id = {d["candidate_id"]: d for d in gated["decisions"]}
    rows_out: List[Dict[str, Any]] = []
    n_pass = 0
    n_fail = 0
    for row in comments:
        cid = row["comment_id"]
        exp = row["expected_harness"]
        got = by_id[cid]
        ok = True
        reasons: List[str] = []

        # decision_class — gates in this PR cover severity + cross-file edge only.
        # T4 (intent/docstring) and T5 (inverted try/else) need later gates → soft skip.
        label = row.get("label") or ""
        out_of_scope = label in ("INTENTIONAL_DOCSTRING", "INVERTED_LOGIC")
        allowed = _allowed_decision_classes(exp["decision_class"])
        if out_of_scope and got.get("decision_class") not in allowed:
            reasons.append("soft_skip:intent_or_cfg_gate_not_in_scope")
        elif got.get("decision_class") not in allowed:
            if exp["decision_class"].startswith("keep_"):
                if got.get("verdict") != "keep" or got.get("decision_class") not in allowed:
                    ok = False
                    reasons.append(
                        f"decision_class {got.get('decision_class')!r} not in {sorted(allowed)}"
                    )
            elif exp["decision_class"] == "drop_without_edge_or_reject":
                if got.get("verdict") == "keep":
                    ok = False
                    reasons.append(
                        f"cross-file FP still kept ({got.get('decision_class')})"
                    )
            elif exp["decision_class"] == "reject_or_docs_only":
                if got.get("finding_class") == "docs":
                    if got.get("decision_class") != "reject_or_docs_only":
                        ok = False
                        reasons.append("docs finding_class should map to reject_or_docs_only")
                else:
                    reasons.append("soft_skip:intent_or_cfg_gate_not_in_scope")
            else:
                ok = False
                reasons.append(
                    f"decision_class {got.get('decision_class')!r} not in {sorted(allowed)}"
                )

        # priority ceiling when kept
        if got.get("verdict") == "keep":
            pri = got.get("priority")
            if pri and not priority_le(pri, exp["max_priority"]):
                ok = False
                reasons.append(f"priority {pri} exceeds max {exp['max_priority']}")

        # structured confidence present + qualifier renderable
        if not got.get("confidence"):
            ok = False
            reasons.append("missing confidence")
        else:
            q = render_confidence_qualifier(got.get("confidence"), impact_today=got.get("impact_today"))
            if got["confidence"] in CONFIDENCE_QUALIFIERS and not q:
                ok = False
                reasons.append("empty publish_qualifier")

        # requires_neighbor_edge → must drop when flag on
        if exp.get("requires_neighbor_edge") and reject_cross_file_without_edge:
            if got.get("verdict") == "keep":
                ok = False
                reasons.append("requires_neighbor_edge but still kept")
            if not got.get("dropped_without_edge"):
                # still ok if rejected for another reason, but we expect this gate
                if got.get("verdict") == "keep":
                    reasons.append("expected dropped_without_edge")

        # soft skips do not fail the suite (gates 1–2 scope)
        soft = any(r.startswith("soft_skip:") for r in reasons)
        if soft and all(r.startswith("soft_skip:") for r in reasons):
            status = "skip"
        elif ok and not reasons:
            status = "pass"
            n_pass += 1
        elif ok:
            status = "pass"
            n_pass += 1
        else:
            status = "fail"
            n_fail += 1

        rows_out.append(
            {
                "comment_id": cid,
                "label": row.get("label"),
                "status": status,
                "expected": exp,
                "got": {
                    "verdict": got.get("verdict"),
                    "priority": got.get("priority"),
                    "decision_class": got.get("decision_class"),
                    "finding_class": got.get("finding_class"),
                    "confidence": got.get("confidence"),
                    "dropped_without_edge": got.get("dropped_without_edge"),
                    "publish_qualifier": got.get("publish_qualifier"),
                    "gate_notes": got.get("gate_notes"),
                },
                "reasons": reasons,
            }
        )

    return {
        "n_comments": len(comments),
        "n_pass": n_pass,
        "n_fail": n_fail,
        "n_skip": sum(1 for r in rows_out if r["status"] == "skip"),
        "reject_cross_file_without_edge": reject_cross_file_without_edge,
        "rows": rows_out,
        "gate_summary": {
            "n_kept": gated["n_kept"],
            "n_rejected_without_edge": gated["n_rejected_without_edge"],
            "n_demoted": gated["n_demoted"],
            "n_schema_errors": len(gated["schema_errors"]),
        },
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--fixtures",
        type=Path,
        default=None,
        help=(
            "labeled fixtures JSON (not shipped in this repo). "
            "Default: $LABELED_FIXTURES, else Project store "
            "package/labeled-review-fixtures/fixtures-22506-22507.json"
        ),
    )
    p.add_argument("--json-out", type=Path, help="write full score JSON")
    p.add_argument(
        "--no-reject-cross-file-without-edge",
        action="store_true",
        help="disable precision gate (not recommended for this regression)",
    )
    args = p.parse_args(argv)

    fixtures_path = resolve_fixtures_path(args.fixtures)
    if fixtures_path is None or not fixtures_path.is_file():
        print(
            "score_labeled_fixtures: labeled fixtures not found in-repo.\n"
            "Pass --fixtures PATH, set LABELED_FIXTURES, or use the Project store copy:\n"
            f"  {STORE_FIXTURES}",
            file=sys.stderr,
        )
        return 2

    fixtures = json.loads(fixtures_path.read_text())
    result = score_fixtures(
        fixtures,
        reject_cross_file_without_edge=not args.no_reject_cross_file_without_edge,
    )
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(result, indent=2) + "\n")

    summary = {
        "n_comments": result["n_comments"],
        "n_pass": result["n_pass"],
        "n_fail": result["n_fail"],
        "n_skip": result["n_skip"],
        "gate_summary": result["gate_summary"],
        "failures": [
            {"comment_id": r["comment_id"], "label": r["label"], "reasons": r["reasons"]}
            for r in result["rows"]
            if r["status"] == "fail"
        ],
        "skips": [
            {"comment_id": r["comment_id"], "label": r["label"], "reasons": r["reasons"]}
            for r in result["rows"]
            if r["status"] == "skip"
        ],
    }
    print(json.dumps(summary, indent=2))
    return 1 if result["n_fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
