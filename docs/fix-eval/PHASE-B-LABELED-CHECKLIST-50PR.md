# Phase B — B_LABELED checklist (50-PR pack)

**Pack:** `outputs/fix-eval-corpus-50pr-2026-12-09/phase-b/`  
**Date:** 2026-12-09 America/Los_Angeles  
**Rubric:** [PHASE-B-PREREG-RUBRIC.md](./PHASE-B-PREREG-RUBRIC.md) (same binary + path rules; GO line for 50pr pack)

| # | Check | Status |
|---|--------|--------|
| 1 | A `frozen_sha256.txt` intact (not mutated) | YES |
| 2 | GO line written before labels | YES — `phase-b/GO_LINE.txt` |
| 3 | All 457 items labeled `breakage` \| `style_nit` | YES |
| 4 | Primary recall = breakage only | YES — `PRIMARY_RECALL_BREAKAGE.json` |
| 5 | Heldout primary = breakage ∩ heldout split | YES — **54** issues |
| 6 | B hash freeze separate from A | YES — `phase-b/frozen_sha256.txt` |
| 7 | Uncertain flagged for spot-check | YES — **45** ids in `UNCERTAIN_SPOTCHECK.md` |
| 8 | Seed v1 labels reused where issue_id overlaps | YES — 61 |

```
B_LABELED=yes  date=2026-12-09 America/Los_Angeles  pack=fix-eval-corpus-50pr-2026-12-09  breakage=302  style_nit=155  breakage_heldout=54  uncertain=45
```

**Counts:** breakage **302** / style_nit **155**; breakage∩heldout **54**; seed reused **61**; Hub-labeled **396**.

**Next:** Allison spot-check of uncertain shortlist (optional before Phase C); then Phase C wire/`--release` on breakage denominator.
