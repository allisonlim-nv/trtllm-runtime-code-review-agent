#!/usr/bin/env python3
"""Post-judge publish gates: severity ceiling + optional reject-without-edge.

Reads candidates + judge decisions, writes gated publish set with:
  - finding_class → max priority (test_gap/hardening/docs ≤ P2; bugs can be P1)
  - structured confidence + impact_today → publish_qualifier line
  - optional: reject speculative cross-file claims lacking a traced neighbor edge

Usage:
  python3 -I tools/apply_publish_gates.py \\
    --candidates cands.json --judge judge.json --out gated.json \\
    [--reject-cross-file-without-edge]

$input shapes match isolated workflow output or production file-mode JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from severity_policy import (  # noqa: E402
    apply_severity_ceiling,
    decision_class_for,
    normalize_priority,
    render_confidence_qualifier,
    validate_structured_fields,
)
from speculative_cross_file import (  # noqa: E402
    annotate_candidate,
    should_reject_without_edge,
)


def _load(path: Path) -> Any:
    return json.loads(path.read_text())


def _load_candidates_arg(path: Path) -> List[Dict[str, Any]]:
    """Load candidates from a JSON file, or merge all *.json in a directory."""
    if path.is_dir():
        cands: List[Dict[str, Any]] = []
        for f in sorted(path.glob("*.json")):
            data = _load(f)
            if isinstance(data, dict) and isinstance(data.get("findings"), list):
                for i, finding in enumerate(data["findings"], 1):
                    cid = finding.get("candidate_id") or finding.get("id") or f"{f.stem}-{i}"
                    cands.append({**finding, "candidate_id": cid})
            else:
                cands.extend(_as_candidates(data))
        return cands
    return _as_candidates(_load(path))


def _as_candidates(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("candidates", "findings", "items"):
            if isinstance(data.get(key), list):
                items = data[key]
                # production file-mode: findings may use "id"
                out = []
                for i, item in enumerate(items, 1):
                    if isinstance(item, dict):
                        cid = item.get("candidate_id") or item.get("id")
                        out.append({**item, "candidate_id": cid or f"anon-{i}"})
                    else:
                        out.append(item)
                return out
        if "judge" in data and "candidates" in data:
            return data["candidates"]
    raise ValueError("could not find candidates list")


def _as_decisions(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("decisions"), list):
            return data["decisions"]
        judge = data.get("judge")
        if isinstance(judge, dict) and isinstance(judge.get("decisions"), list):
            return judge["decisions"]
    raise ValueError("could not find decisions list")


def _cid(obj: Dict[str, Any]) -> str:
    return str(obj.get("candidate_id") or obj.get("id") or "")


def apply_gates(
    candidates: List[Dict[str, Any]],
    decisions: List[Dict[str, Any]],
    *,
    reject_cross_file_without_edge: bool = False,
    require_structured_fields: bool = False,
) -> Dict[str, Any]:
    by_id = {_cid(c): c for c in candidates if _cid(c)}
    out_decisions: List[Dict[str, Any]] = []
    publish: List[Dict[str, Any]] = []
    gate_log: List[Dict[str, Any]] = []
    schema_errors: List[Dict[str, Any]] = []

    for d in decisions:
        cid = _cid(d)
        cand = by_id.get(cid, {})
        merged = {**cand, **{k: v for k, v in d.items() if v is not None}}
        finding_class = d.get("finding_class", cand.get("finding_class"))
        confidence = d.get("confidence", cand.get("confidence"))
        impact_today = d.get("impact_today", cand.get("impact_today"))
        essential = bool(
            d.get("essential_for_new_api", cand.get("essential_for_new_api", False))
        )
        test_edge = bool(d.get("test_edge_case", cand.get("test_edge_case", False)))

        field_errs = validate_structured_fields(
            {
                "finding_class": finding_class,
                "confidence": confidence,
                "impact_today": impact_today,
            },
            require=require_structured_fields,
        )
        if field_errs:
            schema_errors.append({"candidate_id": cid, "errors": field_errs})

        verdict = (d.get("verdict") or "").strip().lower()
        priority = normalize_priority(d.get("priority") or cand.get("priority"))
        dropped_without_edge = False
        notes: List[str] = []

        if reject_cross_file_without_edge and verdict == "keep":
            ann = annotate_candidate(merged)
            if should_reject_without_edge(merged, ann):
                verdict = "reject"
                dropped_without_edge = True
                notes.append(
                    "reject_without_edge: speculative cross-file claim lacks traced neighbor"
                )
                priority = None
                gate_log.append(
                    {
                        "candidate_id": cid,
                        "gate": "reject_cross_file_without_edge",
                        "annotation": ann,
                    }
                )

        if verdict == "keep" and finding_class:
            capped, demote_note = apply_severity_ceiling(
                priority,
                finding_class,
                essential_for_new_api=essential,
                test_edge_case=test_edge,
            )
            if demote_note:
                notes.append(demote_note)
                gate_log.append(
                    {
                        "candidate_id": cid,
                        "gate": "severity_ceiling",
                        "from": priority,
                        "to": capped,
                        "finding_class": finding_class,
                    }
                )
            priority = capped

        qualifier = render_confidence_qualifier(confidence, impact_today=impact_today)
        gated = {
            **d,
            "verdict": verdict,
            "priority": priority if verdict == "keep" else None,
            "finding_class": finding_class,
            "confidence": confidence,
            "impact_today": impact_today,
            "publish_qualifier": qualifier,
            "gate_notes": notes,
            "decision_class": decision_class_for(
                verdict, finding_class, dropped_without_edge=dropped_without_edge
            ),
            "dropped_without_edge": dropped_without_edge,
        }
        if verdict != "keep" and "rank" in gated:
            gated["rank"] = None
        out_decisions.append(gated)

        if verdict == "keep":
            body = cand.get("body") or d.get("reason") or ""
            title = cand.get("title") or ""
            publish_body = body
            if qualifier:
                publish_body = f"{qualifier}\n\n{body}".strip() if body else qualifier
            publish.append(
                {
                    "candidate_id": cid,
                    "path": cand.get("path") or d.get("path"),
                    "line": cand.get("line") or d.get("line"),
                    "priority": priority,
                    "rank": d.get("rank"),
                    "finding_class": finding_class,
                    "confidence": confidence,
                    "impact_today": impact_today,
                    "publish_qualifier": qualifier,
                    "title": title,
                    "body": publish_body,
                    "decision_class": gated["decision_class"],
                }
            )

    pri_order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    publish.sort(
        key=lambda x: (
            pri_order.get(x.get("priority") or "P3", 9),
            x.get("rank") if isinstance(x.get("rank"), int) else 10**9,
            x.get("candidate_id") or "",
        )
    )

    return {
        "decisions": out_decisions,
        "publish": publish,
        "gate_log": gate_log,
        "schema_errors": schema_errors,
        "n_kept": len(publish),
        "n_rejected_without_edge": sum(
            1 for d in out_decisions if d.get("dropped_without_edge")
        ),
        "n_demoted": sum(1 for g in gate_log if g.get("gate") == "severity_ceiling"),
        "reject_cross_file_without_edge": reject_cross_file_without_edge,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidates", type=Path, help="candidates JSON (or full isolated result)")
    p.add_argument("--judge", type=Path, help="judge JSON (decisions); optional if --run has both")
    p.add_argument("--run", type=Path, help="isolated workflow result with candidates+judge")
    p.add_argument("--out", type=Path, required=True, help="write gated JSON")
    p.add_argument(
        "--reject-cross-file-without-edge",
        action="store_true",
        help="precision gate: drop keep verdicts that are speculative cross-file without neighbor edge",
    )
    p.add_argument(
        "--require-structured-fields",
        action="store_true",
        help="record schema errors when finding_class/confidence missing",
    )
    args = p.parse_args(argv)

    if args.run:
        run = _load(args.run)
        cands = _as_candidates(run)
        decisions = _as_decisions(run)
    else:
        if not args.candidates or not args.judge:
            p.error("need --run, or both --candidates and --judge")
        cands = _load_candidates_arg(args.candidates)
        decisions = _as_decisions(_load(args.judge))

    result = apply_gates(
        cands,
        decisions,
        reject_cross_file_without_edge=args.reject_cross_file_without_edge,
        require_structured_fields=args.require_structured_fields,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    summary = {
        "n_kept": result["n_kept"],
        "n_rejected_without_edge": result["n_rejected_without_edge"],
        "n_demoted": result["n_demoted"],
        "n_schema_errors": len(result["schema_errors"]),
        "out": str(args.out),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
