# Fix-eval corpus — 50 PR (2026-12-09)

Frozen reconstructed public-PR ground truth for fix-eval (`RECONSTRUCTED_PUBLIC_PR`, `implemented_fix_landed`).

## Included

- `SNAP_LIST.txt`, `METHOD.md`, `MANIFEST.json`, `frozen_sha256.txt` (Phase A)
- `gt/items.json`, `gt/IMPLEMENTED_INDEX.json`, `gt/patches/*.diff`
- `phase-b/` — breakage|style_nit labels, heldout breakage primary recall (Phase B)
- `gt-export/labeled/` + `gt-export/items.json` — Hub-labeled issue grain (no raw thread dumps)
- `scripts/` — fetch / label / Phase A build / Phase B classify helpers
- `CANDIDATE_SELECTION.md`

## Excluded from this stash

- `gt-export/raw/` and extras (large PR thread dumps)
- Hub working caches / discovery logs

## Related docs (repo)

See `docs/fix-eval-corpus-design.md` and `docs/fix-eval/PHASE-*-50PR.md`.

## Note

GT is reconstructed from public NVIDIA/TensorRT-LLM review threads (human_runtime + CodeRabbit). Not laptop `gt-private`.
