#!/usr/bin/env python3
"""finding_class → severity ceiling + structured confidence (code, not prose).

Enforcement lives here so prompts cannot silently ignore the policy.
See docs/labeled-review-improvement-plan.md (store) M3/M5.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

FINDING_CLASSES = ("bug", "latent_bug", "hardening", "test_gap", "docs")
CONFIDENCES = ("proven", "latent", "plausible_hardening", "speculative")
PRIORITIES = ("P0", "P1", "P2", "P3")

# Max publishable priority by finding_class. Bugs may be P1; test suggestions ≤P2
# unless essential_for_new_api=true with a cited uncovered path.
MAX_PRIORITY: Dict[str, str] = {
    "bug": "P1",
    "latent_bug": "P1",
    "hardening": "P2",
    "test_gap": "P2",
    "docs": "P2",
}

# Optional lower default when a test_gap is an "extra edge case" (not essential).
DEFAULT_TEST_GAP_EDGE_CASE = "P3"

CONFIDENCE_QUALIFIERS: Dict[str, str] = {
    "proven": "Proven bug in the changed code.",
    "latent": "Latent today — may not fire on the current path, but the defect is real.",
    "plausible_hardening": "Plausible hardening, not a proven bug.",
    "speculative": "Speculative — needs a traced edge or stronger evidence before treating as a bug.",
}

PRIORITY_RANK = {p: i for i, p in enumerate(PRIORITIES)}


def normalize_priority(p: Optional[str]) -> Optional[str]:
    if p is None:
        return None
    s = str(p).strip().upper()
    if s in PRIORITY_RANK:
        return s
    return None


def priority_le(a: str, b: str) -> bool:
    """True if priority a is at most as severe as b (P3 ≤ P2 ≤ P1 ≤ P0)."""
    na, nb = normalize_priority(a), normalize_priority(b)
    if na is None or nb is None:
        return False
    return PRIORITY_RANK[na] >= PRIORITY_RANK[nb]


def priority_min_severity(a: str, b: str) -> str:
    """Return the less severe (higher number) of two priorities."""
    na, nb = normalize_priority(a), normalize_priority(b)
    if na is None:
        return nb or "P2"
    if nb is None:
        return na
    return na if PRIORITY_RANK[na] >= PRIORITY_RANK[nb] else nb


def max_priority_for(
    finding_class: Optional[str],
    *,
    essential_for_new_api: bool = False,
    test_edge_case: bool = False,
) -> Optional[str]:
    if not finding_class:
        return None
    fc = str(finding_class).strip().lower()
    if fc not in MAX_PRIORITY:
        return None
    if fc == "test_gap":
        if essential_for_new_api:
            return "P1"
        if test_edge_case:
            return DEFAULT_TEST_GAP_EDGE_CASE
        return "P2"
    return MAX_PRIORITY[fc]


def apply_severity_ceiling(
    priority: Optional[str],
    finding_class: Optional[str],
    *,
    essential_for_new_api: bool = False,
    test_edge_case: bool = False,
) -> Tuple[Optional[str], Optional[str]]:
    """Return (capped_priority, demotion_note_or_None)."""
    cur = normalize_priority(priority)
    ceiling = max_priority_for(
        finding_class,
        essential_for_new_api=essential_for_new_api,
        test_edge_case=test_edge_case,
    )
    if cur is None or ceiling is None:
        return cur, None
    if PRIORITY_RANK[cur] < PRIORITY_RANK[ceiling]:
        # cur is more severe than allowed (e.g. P1 vs ceiling P2)
        return ceiling, f"demoted {cur}->{ceiling} by finding_class={finding_class}"
    return cur, None


def render_confidence_qualifier(
    confidence: Optional[str],
    *,
    impact_today: Optional[bool] = None,
) -> str:
    conf = (confidence or "").strip().lower()
    base = CONFIDENCE_QUALIFIERS.get(conf, "")
    if impact_today is False and conf in ("proven", "latent"):
        if base:
            return f"{base} No impact on today's default path."
        return "No impact on today's default path."
    if impact_today is True and conf == "latent":
        return "Latent defect that can already affect a reachable path."
    return base


def validate_structured_fields(obj: Dict[str, Any], *, require: bool = True) -> List[str]:
    """Return list of schema errors for finding_class / confidence / impact_today."""
    errs: List[str] = []
    fc = obj.get("finding_class")
    conf = obj.get("confidence")
    if require or fc is not None:
        if fc is None or str(fc).strip().lower() not in FINDING_CLASSES:
            errs.append(f"finding_class must be one of {FINDING_CLASSES}, got {fc!r}")
    if require or conf is not None:
        if conf is None or str(conf).strip().lower() not in CONFIDENCES:
            errs.append(f"confidence must be one of {CONFIDENCES}, got {conf!r}")
    if "impact_today" in obj and obj["impact_today"] is not None:
        if not isinstance(obj["impact_today"], bool):
            errs.append(f"impact_today must be bool, got {type(obj['impact_today']).__name__}")
    return errs


def decision_class_for(
    verdict: str,
    finding_class: Optional[str],
    *,
    dropped_without_edge: bool = False,
) -> str:
    """Map gated outcome to labeled-fixture decision_class stubs."""
    v = (verdict or "").strip().lower()
    if dropped_without_edge or v in ("reject", "uncertain"):
        fc = (finding_class or "").lower()
        if fc == "docs":
            return "reject_or_docs_only"
        if dropped_without_edge:
            return "drop_without_edge_or_reject"
        if fc in ("docs",) or v == "reject":
            # keep reject_or_docs_only for intentional/docs-style rejects
            if fc in ("docs", "hardening") or fc == "":
                return "reject_or_docs_only"
            return "reject_or_docs_only"
    if v != "keep":
        return "reject_or_docs_only"
    fc = (finding_class or "").lower()
    if fc in ("bug", "latent_bug"):
        return "keep_bug"
    if fc == "hardening":
        return "keep_hardening"
    if fc == "test_gap":
        return "keep_test_gap"
    if fc == "docs":
        return "reject_or_docs_only"
    return "keep_bug"
