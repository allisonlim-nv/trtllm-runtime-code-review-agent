# Phase B — PREREG: breakage vs style/nits (binary)

**Status:** Rubric locked (no edits after first label file). Applies to v1 **and** 50pr packs.  
**Packs:** `outputs/fix-eval-corpus-2026-12-09/` (B_LABELED) · `outputs/fix-eval-corpus-50pr-2026-12-09/` (B_LABELED)  
**Date:** 2026-12-09 America/Los_Angeles  

Allison clarification: simple classifier — **breakage** (real bugs) vs **style/nits** (taste). Hold out **breakage** for primary recall; style/nits are not the primary recall set.

---

## Rubric (prereg — no edits after first label file exists)

| Label | Include when |
|-------|----------------|
| **breakage** | Unfixed code can misbehave: wrong results, crash, hang, race, leak, capacity/accounting error, wrong device/context, silent wrong control path, security/safety issue. Product tests added/fixed to catch such failures count as breakage. **Also:** duplicate of an existing path/mechanism (quality/breakage). **Also:** new or changed runtime behavior with no meaningful test (test-coverage path rule). |
| **style_nit** | Docs/docstrings/release notes, naming, formatting, redundant cleanup, confusing-but-correct structure, test hygiene that does not establish product breakage, assert-strengthening without a product defect. |

### Path rules (project + harness; Allison 2026-12-09)

1. **Runtime without meaningful test** → **breakage** (test-coverage): a new or changed runtime behavior with no meaningful test.
2. **Error-propagation happy-path only** → flag when error-propagation changes are covered only by a happy-path test. May still be labeled **style_nit** when the product claim is weak (Allison “nit”); record `path_rules_hit` either way.
3. **Duplicate existing mechanism** → **breakage** / fix-worthy quality issue (not a nit).

**Tie-break:** if unsure → **breakage** + `uncertain=true` for Allison spot-check.

**Out of band:** do not use Opus-divergence or `isResolved` alone.

---

## Holdout policy

1. Keep fix-eval PR split (`tuning` / `heldout`) from Phase A.  
2. **Primary recall denominator** = items with `class=breakage` (optionally intersect `split=heldout` for release scoring).  
3. Style/nits: excluded from primary recall (may still be graded for noise analysis).  
4. Write labels only under `phase-b/` (not mutating A freeze hashes). Link `item_id` → class.

---

## GO line (before first label write)

```
GO FIXEVAL-B-CLASSIFY  pack=fix-eval-corpus-2026-12-09  A_FROZEN=yes  rubric=breakage|style_nit  holdout=breakage  date=2026-12-09 America/Los_Angeles
```

```
GO FIXEVAL-B-CLASSIFY  pack=fix-eval-corpus-50pr-2026-12-09  A_FROZEN=yes  Allison_OK=yes  rubric=breakage|style_nit  holdout=breakage  date=2026-12-09 America/Los_Angeles
```

After labels: freeze `phase-b/CLASSIFICATION.json` + sha256 separately as **B_LABELED** (do not mutate A freeze).
