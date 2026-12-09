# Phase A — freeze checklist (50-PR pack)

**Pack:** `outputs/fix-eval-corpus-50pr-2026-12-09/`  
**Design:** [fix-eval-corpus-design.md](../fix-eval-corpus-design.md)  
**Date:** 2026-12-09 America/Los_Angeles  

**Hard gate:** SNAP_LIST + hashes frozen **before** Phase B classification outputs.

Do in order. Stop on first fail.

---

## 1. Sources

| # | Check | Record |
|---|--------|--------|
| 1.1 | Store export | pack `gt-export/` (seed from i11 + Hub-labeled new PRs) |
| 1.2 | Sources allowed | `human_runtime`, `coderabbit` only |
| 1.3 | GT definition | `implemented_fix_landed` + non-empty `implementation_evidence` |
| 1.4 | No class labels in freeze set | YES — `class` absent from `IMPLEMENTED_INDEX` |
| 1.5 | No TRT-LLM PR posts | YES (read-only `gh api`) |
| 1.6 | Independent PR concentration | seed **10** + **40** new PRs = **50** snaps |

## 2. Artifacts

| # | Path |
|---|------|
| 2.1 | `SNAP_LIST.txt` |
| 2.2 | `gt/items.json` (fix-eval shape) |
| 2.3 | `gt/IMPLEMENTED_INDEX.json` |
| 2.4 | `gt/patches/*.diff` |
| 2.5 | `METHOD.md`, `MANIFEST.json`, `frozen_sha256.txt` |
| 2.6 | Builders: `scripts/fetch_raw_prs.py`, `scripts/label_implemented_issues.py`, `scripts/build_phase_a.py` |

## 3. Counts (at freeze)

| Metric | Value |
|--------|------:|
| snaps | 50 |
| snaps with ≥1 implemented | 46 |
| implemented issues | 457 |
| with patch | 374 |
| human_runtime | 195 |
| coderabbit | 262 |
| tuning / heldout issues | 359 / 98 |
| split salt | `fix-eval-corpus-50pr-v1` |

## 4. Hash freeze

```
HASH_FROZEN=yes  manifest=outputs/fix-eval-corpus-50pr-2026-12-09/frozen_sha256.txt  date=2026-12-09 America/Los_Angeles
```

Verify from pack root: `sha256sum -c frozen_sha256.txt` (or python check).

## 5. Phase A complete → Phase B gate

| # | Box | Status |
|---|-----|--------|
| 5.1 | SNAP_LIST written | YES |
| 5.2 | items.json in fix-eval schema | YES |
| 5.3 | frozen_sha256 written | YES |
| 5.4 | No classification files in A freeze | YES |
| 5.5 | Ready for Phase B prereg rubric | YES (after Allison OK) |

```
PHASE_A_PACK_FROZEN=yes  date=2026-12-09 America/Los_Angeles  pack=fix-eval-corpus-50pr-2026-12-09  n_snaps=50  n_issues=457  n_patches=374
```

**Allison review:** confirm SNAP_LIST + item inventory before Phase B labeling.

### Caveats for review

- Hub-reconstructed GT (`RECONSTRUCTED_PUBLIC_PR`), not laptop `gt-private`.
- Seed keeps 4 snaps with 0 implemented (same as v1): 22396, 22873, 22894, 22947.
- Over-extracted / chunked mega-thread PRs were **excluded** from the frozen 40 (parked under `gt-export/labeled-extra/`).
- New pack uses a **new** split salt (`fix-eval-corpus-50pr-v1`); do not mix heldout with v1 scores.
