# Phase B — B_LABELED (50-PR pack)

**When:** 2026-12-09 America/Los_Angeles  
**Pack:** `outputs/fix-eval-corpus-50pr-2026-12-09/`  
**A freeze:** verified intact (not mutated)  
**Rubric:** docs/fix-eval/PHASE-B-PREREG-RUBRIC.md (path rules applied)

## Counts

| Set | N |
|-----|--:|
| All labeled | 457 |
| **breakage** (primary recall) | 302 |
| style_nit (not primary) | 155 |
| breakage ∩ tuning | 248 |
| **breakage ∩ heldout** (release recall) | 54 |
| uncertain (Allison spot-check) | 45 |
| seed labels reused | 61 |
| Hub-labeled new | 396 |

```
B_LABELED=yes  date=2026-12-09 America/Los_Angeles  pack=fix-eval-corpus-50pr-2026-12-09  breakage=302  style_nit=155  breakage_heldout=54  uncertain=45
```

## Notes

- Split uses Phase A salt `fix-eval-corpus-50pr-v1`.
- Seed overlap issue_ids reuse v1 post-spot-check classes.
- Path-rule hits `runtime_no_meaningful_test` / `duplicate_mechanism` forced to breakage.
- Uncertain shortlist: `phase-b/UNCERTAIN_SPOTCHECK.md`.
- Labels only under `phase-b/`; A `frozen_sha256.txt` untouched.
