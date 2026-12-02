#!/usr/bin/env python3
"""Annotate / gate speculative cross-file claims without a traced neighbor edge.

Port of store package/speculative-cross-file/annotate.py for the live harness.
Precision gate only (not a recall ADOPT). Flag-gated via apply_publish_gates.py.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

# Frozen heuristic patterns — lock with probe before paid A/B scoring.
SPECULATIVE_PATTERNS: Sequence[re.Pattern[str]] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bother callers?\b",
        r"\bany (?:other |remaining )?callers?\b",
        r"\bcallers? (?:not|never) (?:in|shown|visible)\b",
        r"\bslice does not show\b",
        r"\bnot (?:shown|visible) in (?:the )?slice\b",
        r"\bunless .{0,80}\belsewhere\b",
        r"\brestored elsewhere\b",
        r"\bset elsewhere\b",
        r"\bdepends on caller\b",
        r"\bcaller timing\b",
        r"\bno visible caller\b",
        r"\bwithout tracing callers?\b",
        r"\bin another file\b",
        r"\bother files?\b",
        r"\bcross[- ]file\b",
        r"\boutside (?:this |the )?slice\b",
        r"\bnot in (?:this |the )?unit\b",
        r"\bif a caller\b",
        r"\bany such caller\b",
        r"\bbreak(?:s|ing)? other\b",
    )
)


def _text(c: Dict[str, Any]) -> str:
    parts = [
        c.get("title") or "",
        c.get("body") or "",
        c.get("scenario") or "",
        c.get("evidence") or "",
        c.get("consequence") or "",
        c.get("reason") or "",
    ]
    return "\n".join(parts)


def _neighbor_tokens(c: Dict[str, Any]) -> List[str]:
    """Collect neighbor path/symbol strings from optional unit meta / edge ids."""
    out: List[str] = []
    meta = c.get("unit_meta") or c.get("neighbors") or {}
    if isinstance(meta, dict):
        for key in ("callers", "callees", "siblings", "neighbors"):
            vals = meta.get(key) or []
            if isinstance(vals, list):
                for v in vals:
                    if isinstance(v, dict):
                        for k in ("name", "symbol", "path", "id"):
                            if v.get(k):
                                out.append(str(v[k]))
                    else:
                        out.append(str(v))
        for key in ("neighbor_paths", "neighbor_symbols", "neighbor_edge_ids"):
            vals = meta.get(key) or []
            if isinstance(vals, list):
                out.extend(str(x) for x in vals)
    for key in (
        "neighbor_paths",
        "neighbor_symbols",
        "neighbor_edge_ids",
        "callers",
        "callees",
    ):
        vals = c.get(key) or []
        if isinstance(vals, list):
            out.extend(str(x) for x in vals)
    # Explicit cross_file=false means not a cross-file claim
    seen = set()
    uniq: List[str] = []
    for t in out:
        t = t.strip()
        if t and t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


def _pattern_hits(text: str) -> List[str]:
    hits: List[str] = []
    for pat in SPECULATIVE_PATTERNS:
        m = pat.search(text)
        if m:
            hits.append(m.group(0))
    return hits


def _names_neighbor(text: str, neighbors: Sequence[str]) -> bool:
    if not neighbors:
        return False
    lower = text.lower()
    for n in neighbors:
        token = n.strip()
        if len(token) < 3:
            continue
        base = token.rsplit("/", 1)[-1]
        for piece in (token, base, base.split(".", 1)[0], token.split("::")[-1]):
            if len(piece) >= 3 and piece.lower() in lower:
                return True
    return False


def has_traced_edge(c: Dict[str, Any]) -> bool:
    """True when neighbor_edge_ids (or equivalent) is non-empty."""
    edges = c.get("neighbor_edge_ids")
    if isinstance(edges, list) and any(str(x).strip() for x in edges):
        return True
    neighbors = _neighbor_tokens(c)
    return bool(neighbors)


def annotate_candidate(c: Dict[str, Any]) -> Dict[str, Any]:
    text = _text(c)
    hits = _pattern_hits(text)
    neighbors = _neighbor_tokens(c)
    cites_neighbor = _names_neighbor(text, neighbors)
    # Explicit cross_file flag: if true without edges → speculative
    cross_file = c.get("cross_file")
    if cross_file is True and not neighbors:
        speculative = True
    elif cross_file is False:
        speculative = False
    else:
        speculative = bool(hits) and (not neighbors or not cites_neighbor)
    return {
        "candidate_id": c.get("candidate_id") or c.get("id"),
        "snap_id": c.get("snap_id"),
        "path": c.get("path"),
        "speculative_cross_file": speculative,
        "pattern_hits": hits,
        "n_neighbors": len(neighbors),
        "cites_traced_neighbor": cites_neighbor,
        "has_traced_edge": bool(neighbors),
        "cross_file": cross_file,
    }


def annotate_list(candidates: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    rows = [annotate_candidate(c) for c in candidates]
    n = len(rows)
    n_spec = sum(1 for r in rows if r["speculative_cross_file"])
    return {
        "n_candidates": n,
        "n_speculative_cross_file": n_spec,
        "speculative_rate": (n_spec / n) if n else 0.0,
        "annotations": rows,
    }


def should_reject_without_edge(c: Dict[str, Any], ann: Optional[Dict[str, Any]] = None) -> bool:
    """Precision gate: reject when claim is cross-file/speculative and no traced edge."""
    a = ann or annotate_candidate(c)
    if a.get("has_traced_edge") and a.get("cites_traced_neighbor"):
        return False
    if c.get("cross_file") is True and not a.get("has_traced_edge"):
        return True
    return bool(a.get("speculative_cross_file"))


def load_candidates(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text())
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("candidates", "items", "findings"):
            if isinstance(data.get(key), list):
                return data[key]
    raise ValueError(f"unsupported candidates shape: {path}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidates", type=Path, required=True, help="candidates.json")
    p.add_argument("--json-out", type=Path, help="write full annotation JSON")
    p.add_argument("--summary-only", action="store_true")
    args = p.parse_args(argv)

    cands = load_candidates(args.candidates)
    summary = annotate_list(cands)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(summary, indent=2) + "\n")
    out = {
        "n_candidates": summary["n_candidates"],
        "n_speculative_cross_file": summary["n_speculative_cross_file"],
        "speculative_rate": round(summary["speculative_rate"], 4),
        "source": str(args.candidates),
    }
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
