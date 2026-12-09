# Reconstructed implemented-issue GT (50-PR pack)

**Evidence label:** `RECONSTRUCTED_PUBLIC_PR` — not laptop `gt-private`.

## How built

1. Keep seed 10 PRs from `outputs/i11-neighborhood-probe/gt-export/`.
2. Discover additional merged NVIDIA/TensorRT-LLM PRs with human_runtime + CodeRabbit activity and author follow-ups (`scripts/fetch_raw_prs.py`).
3. Hub Claude (`azure/anthropic/eccn-claude-sonnet-5-5`) extracts issues and marks `implemented` from author follow-up commits/replies (`scripts/label_implemented_issues.py`).
4. Pack Phase A keeps only `source ∈ {human_runtime,coderabbit}` with `implemented=yes` + non-empty `implementation_evidence`.

## Files

| Path | Role |
|------|------|
| `raw/nv-pr*.json` | Fetched threads + commits |
| `labeled/nv-pr*.json` | Per-snap issue labels |
| `items.json` | Aggregated implemented issues for Phase A builder |
