# METHOD — Phase A fix-eval corpus (50 PR)

**Freeze date:** 2026-12-09 America/Los_Angeles  
**Evidence label:** `RECONSTRUCTED_PUBLIC_PR`  
**gt_definition:** `implemented_fix_landed`  
**Phase:** **A only** — no breakage / style_nit class labels in this freeze

## Discovery → items

1. Seed: keep 10 snaps from `outputs/fix-eval-corpus-2026-12-09/` / i11 `gt-export`.  
2. New: scan merged NVIDIA/TensorRT-LLM PRs for human_runtime + CodeRabbit activity with author follow-ups; fetch raw threads (`scripts/fetch_raw_prs.py`).  
3. Hub Claude (`azure/anthropic/eccn-claude-sonnet-5-5`) extracts issues and marks implemented from commits/author replies (`scripts/label_implemented_issues.py`).  
4. Keep `source ∈ {human_runtime, coderabbit}`, `implemented=yes`, non-empty `implementation_evidence`.  
5. Emit fix-eval `gt/items.json` + patches when fix SHA resolves (`scripts/build_phase_a.py`).  
6. Split: PR-hash `tuning`/`heldout` with salt `fix-eval-corpus-50pr-v1`, `heldout_pct=25`.

## Counts at freeze

See `MANIFEST.json` and `gt/IMPLEMENTED_INDEX.json`.

## Not in Phase A

- Breakage vs style/nits labels (Phase B, after this freeze).  
- Model / seat matrix runs.  
- Posts to NVIDIA/TensorRT-LLM PRs.
