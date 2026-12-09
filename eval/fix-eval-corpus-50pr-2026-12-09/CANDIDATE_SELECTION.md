# Candidate selection — 50pr Phase A

**When:** 2026-12-09 America/Los_Angeles

## Seed (kept)

10 snaps from `outputs/fix-eval-corpus-2026-12-09/` / i11 export:

`21111, 22370, 22396, 22662, 22694, 22742, 22873, 22878, 22894, 22947`

## Discovery

- Scanned **364** recently updated merged `NVIDIA/TensorRT-LLM` PRs via `gh api` (org `gh search` blocked).
- Hits with CodeRabbit or known human_runtime reviewers: **261** new.
- Prefilter (author reply to eligible **or** commits after first CR/human comment): **82 STRONG**.
- Hub-labeled **~48** new PRs; selected **40** with ≥1 implemented (prefer single-shot labels; parked chunked mega-thread PRs).

## Frozen new PRs (40)

```
17206 20836 21052 21373 21473 21915 21973 22205 22291 22383
22400 22468 22577 22614 22625 22626 22652 22832 22840 22847
22896 22922 22946 23019 23033 23084 23090 23121 23152 23187
23203 23278 23287 23322 23324 23368 23379 23474 23477 23555
```

## Parked (not in freeze)

See `gt-export/labeled-extra/` — includes over-extracted chunked labels (e.g. 22204, 22635, 22866, 23067) and low-yield / zero-impl candidates.

## Human_runtime logins

`heyuhhh, lori-ren, longcheng-nv, brnguyen2, zongfeijing, farazkh80, Wanli-Jiang` + CodeRabbit.
