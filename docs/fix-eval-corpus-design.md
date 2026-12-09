# Fix-eval corpus design — breakage holdout (structured phases)

**When:** 2026-12-09 America/Los_Angeles  
**Priority:** Build rigorous evals first. **Defer** Neon / cross-family seat matrix until Phases A–C are done.  
**Hard rules:** GT = implemented fix landed + evidence. Breakage vs style/nits is a **binary** classifier. No TRT-LLM PR posts. No parallel eval framework — extend **fix-eval** + trust bridge only.  
**Plan:** [plans/fix-eval-corpus.plan.md](../plans/fix-eval-corpus.plan.md)

---

## Phase map (freeze gates)

| Phase | Work | Freeze gate | Paid LLM / matrix? |
|-------|------|-------------|-------------------|
| **0** | Inventory tools + packs; gap list | none | No |
| **A** | PR snapshots + implemented human_runtime + CodeRabbit GT → fix-eval `items.json` + patches | **A_FROZEN** = SNAP_LIST + hashes **before** any class labels | No scored model matrix |
| **B** | Prereg binary rubric → label breakage \| style_nit → hold out **breakage** | **B_LABELED** | Classifier may be human/agent; not seat matrix |
| **C** | Wire `score_fix_eval` / fix-grading E2E; document heldout/`--release` | **C_WIRED** | Graders when scoring runs; still no Neon matrix |
| **Defer** | Neon orch + cross-family trust seats | after C_WIRED | Later |

---

## Phase 0 — Inventory

See [docs/fix-eval/PHASE-0-INVENTORY.md](./fix-eval/PHASE-0-INVENTORY.md).

Harness already has full fix-eval (build → grade → score → compare → heldout/`--release`) and `trust_gate --eval-candidates`. Store has reconstructed implemented issues (I11 export, Dec-8 pack). Gaps: items not in fix-eval schema; no breakage pre-labels; scoring path not wired on this corpus.

---

## Phase A — Snapshots + implemented GT

**Goal:** Materialize a fix-eval pack from public PR evidence.

**Include an issue iff all hold:**

1. Discovery source ∈ `{human_runtime, coderabbit}` (exclude harness bots).
2. `implemented=yes` with non-empty `implementation_evidence` (prefer commit SHA; author “fixed in …” allowed with weaker-evidence flag).
3. Fix repairs behavior (skip pure whitespace/comment-only patches when building diffs — same as `build_fix_items.comment_only`).

**Outputs (pack `outputs/fix-eval-corpus-2026-12-09/`):**

- `SNAP_LIST.txt` — frozen PR snap ids  
- `gt/items.json` — fix-eval shape (`prs[]` with `kind`, `split`, `snapshot_sha`, `fix_items[]`)  
- `patches/*.diff` — when a fix SHA resolves  
- `gt/IMPLEMENTED_INDEX.json` — issue_id ↔ evidence (no class field)  
- `frozen_sha256.txt`, `MANIFEST.json`, `METHOD.md`

**Freeze rule:** Hash the above **before** Phase B writes any `class` / breakage labels. Classification files must not be in the A freeze set.

**Split:** Use fix-eval PR-hash split (`heldout_pct=25`, salt `fix-eval-corpus-v1`) on PR numbers so `--split heldout --release` works unchanged. Phase B further restricts the **primary recall denominator** to breakage items (style_nit excluded from primary set even if graded).

Checklist: [docs/fix-eval/PHASE-A-FREEZE-CHECKLIST.md](./fix-eval/PHASE-A-FREEZE-CHECKLIST.md)

---

## Phase B — Breakage vs style/nits (binary)

**Prereg rubric before any labels** (see Phase B checklist):

| Label | Meaning |
|-------|---------|
| **breakage** | Behavioral / correctness / safety / resource / concurrency failure if unfixed (wrong results, race, leak, crash, silent wrong path, wrong device, capacity bug, etc.). Tests that catch such failures count as breakage. **Path rules:** (1) new/changed runtime behavior with no meaningful test; (2) duplicate of an existing path/mechanism. |
| **style_nit** | Docs, naming, formatting, redundant/cleanup, docstring, release-note wording, test hygiene that does not establish product breakage, confusing-but-correct structure. |

**Also flag (may remain style_nit):** error-propagation changes covered only by a happy-path test — record `path_rules_hit`.

No third class for the primary filter. If unsure, label **breakage** + `uncertain=yes` for Allison review. Spot-check applied 2026-12-09 → see `phase-b/RESULTS.md`.

**Holdout policy:** Primary recall set = items with `class=breakage` on the **heldout** PR split (and optionally report tuning breakage separately). Style/nits are **not** the primary recall set (aligns with grader `excluded` spirit).

---

## Phase C — Wire scoring

1. Candidates from trust (`trust_gate --eval-candidates`) or any harness arm in fix-eval candidate shape.  
2. `build_fix_grading_inputs.py` → `fix_grading.js` → `score_fix_eval.py`.  
3. Tuning: `--split tuning`. Heldout: `--split heldout --release` **once**.  
4. Metrics: published/raised recall (exact, exact+partial; lenient/strict); stages; controls if present; compare via `compare_fix_eval.py`.  
5. Filter score reports to breakage denominator (post-process or item filter documented in Phase C checklist).

---

## Deferred

Cross-family trust seat matrix (Neon orch; varied critic/advocate/judges; favoritism). No runs until **C_WIRED**. Prior notes in [cross-family-trust-eval-design.md](./cross-family-trust-eval-design.md) are background only.

---

## Status (2026-12-09 America/Los_Angeles)

### v1 (10-PR) — complete

| Phase | Status |
|-------|--------|
| 0 | **Done** — [PHASE-0-INVENTORY.md](./fix-eval/PHASE-0-INVENTORY.md) |
| A | **A_FROZEN** — pack `outputs/fix-eval-corpus-2026-12-09/` · Allison OK |
| B | **B_LABELED** + spot-check — **47** breakage / **14** style_nit; heldout breakage **17** · [PHASE-B-LABELED-CHECKLIST.md](./fix-eval/PHASE-B-LABELED-CHECKLIST.md) · `phase-b/RESULTS.md` |
| C | **C_WIRED** — heldout `--release` on breakage; see `phase-c/RESULTS.md` · [PHASE-C-WIRED-CHECKLIST.md](./fix-eval/PHASE-C-WIRED-CHECKLIST.md) |
| Defer matrix | Confirmed — no Neon / cross-family runs until after C |

### v2 (~50 independent PRs)

| Phase | Status |
|-------|--------|
| A | **A_FROZEN** (Allison OK) — pack `outputs/fix-eval-corpus-50pr-2026-12-09/` · **50** snaps · **457** implemented · [PHASE-A-FREEZE-CHECKLIST-50PR.md](./fix-eval/PHASE-A-FREEZE-CHECKLIST-50PR.md) |
| B | **B_LABELED** — **302** breakage / **155** style_nit; heldout breakage **54**; uncertain **45** for spot-check · [PHASE-B-LABELED-CHECKLIST-50PR.md](./fix-eval/PHASE-B-LABELED-CHECKLIST-50PR.md) · `phase-b/RESULTS.md` |
| C | Optional after spot-check |

**Split salt (50pr):** `fix-eval-corpus-50pr-v1` (distinct from v1 salt so heldout membership is recomputed on the larger PR set).
