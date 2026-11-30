# Agent-driven code review harness (v2, frozen 2026-11-29)

A multi-agent review system for runtime-team PRs in NVIDIA/TensorRT-LLM, plus the measurement setup used to evaluate it. This directory is a frozen, exportable snapshot of the design, prompts, orchestration scripts, rules layer and evaluation tooling. Nothing here contains ground truth, raw PR data or review comments.

## Structure

```mermaid
flowchart TD
    S["PR snapshot<br/>diff + full repo checkout at frozen commit"]
    R["Rules layer (no agents)<br/>ruff F821/E701/E702 + stdlib R3, R4<br/>status: gate registered, not yet run"]
    B["Base reviewers (Sonnet)<br/>3 whole-diff specialists: lifecycle, memory, distributed<br/>+ 500-line slice reviewers (3 replicates if one slice)"]
    T["Test lane (Sonnet) - experimental<br/>static tracer, then agent, then Opus judge, top 3"]
    U["Bundle lane (Opus) - experimental<br/>one function bundle per reviewer, top 8 units, Opus judge, top 3"]
    J["Opus judge, one per snapshot<br/>keep / reject / duplicate / uncertain, P0-P2, rank"]
    C["Publish cut<br/>N = 8 + floor(diff_lines / 250)"]
    O["Review comments shown"]
    S --> B
    S --> T
    S --> U
    S -.-> R
    B --> J
    T --> J
    U --> J
    J --> C --> O
```

Agents are meant to be static readers (Read, Grep, Glob) over the checkout. In practice they also use Bash, mostly for lookups and for writing their output file (see `docs/V18_LOG.md`, 2026-11-23 entry).

## Production configuration (config v2)

`workflows/run_live_base.js` is the production run: 3 Sonnet specialists, Sonnet slice reviewers, one Opus judge. The test and bundle lanes are not part of production (see results).

| Part | Prompt | Notes |
|---|---|---|
| Whole-diff specialists | `prompts/base-whole-instructions.md` | Specialty passed per agent |
| Slice reviewers | `prompts/base-sliced-instructions.md` | 500-line slices |
| Judge | `prompts/base-and-bundle-judge-template.md` | One per snapshot |
| Test lane agent / judge | `prompts/test-agent-instructions.md`, `prompts/test-judge-instructions.md` | Experimental |
| Bundle reviewer | `prompts/bundle-reviewer-instructions.md` | Experimental |

## Measured results (fresh-PR gates, P0/P1 items the author implemented)

| Arm | Items shown | Result |
|---|---|---|
| Base (v18, 62 items, 39 snapshots) | 51 of 62 | Reference |
| Test lane | +0 | No evidence (noise is about plus or minus 2-3) |
| Bundle lane | +1 | No evidence; adds about 3 comments per snapshot |

Where the 11 misses went: 6 never raised, 4 kept but cut off by the publish cut, 1 dropped by the judge. A formal-verification probe (TLA+, blind and with the unit named) found 0 of 4 primary misses and was dropped. Enforcement replays (judge rejection needs evidence; priority-ordered cut) did not change the shown count on seen data.

## Rules layer (pending gate)

`rules/gate_rules_v19.py` runs pinned ruff 0.17.6 (`F821` as R1, `E701/E702` as R6) plus two stdlib `ast` rules (R3 pytest-default shadowing, R4 unguarded `.decode`) on the added lines. R2 and R5 are reported only. On seen data it hit 4 of 8 lintable items, all already shown by Base, so it claims no extra recall. The standalone gate and its decision rule are in `docs/RULES_GATE_v19.md`; `rules/score_gate_v19.py` is the frozen scorer.

## Evaluation discipline

- Develop on seen data, pre-register a gate on fresh PRs before any output, score with a script written and hashed before the run, log deviations.
- A gain of 3 items or less is treated as no evidence.
- Ground truth stays outside the working tree (`<GT_PRIVATE>`); agents run from a sandbox copy (`tools/make_sandbox.py`); every gate runs `tools/audit_transcripts.py` and a hit fails the gate.
- Matching uses two Opus graders per chunk, either exact or partial counts as a hit.

## Known limits

- Recall funnel: roughly 10% of items are never raised and about 6% are cut off after being kept.
- 7 of the 11 Base misses are state, protocol or concurrency bugs; no static reader found them. A runtime-verification pilot is planned, not run.
- The "static tools only" instruction is a prompt rule, not enforced; agents also use Bash.
- Sample sizes are small (62 items), so differences of 3 or fewer are not distinguishable from noise.

## Reproducing

Scripts contain placeholders for local paths: `<ROOT>` (working root), `<GT_PRIVATE>` (private ground truth), `<WORKSPACE>` (tools and sandboxes), `<CLAUDE_SESSION_DIR>`. Set these before running. The orchestration scripts target the Claude Code Workflow tool (`agent()`, `parallel()`). Steps are listed in `docs/RUNBOOK.md`. Snapshot building (`tools/build_ctx18.py`) needs a TensorRT-LLM clone and public git fetches.

## Layout

- `prompts/` frozen agent instructions
- `workflows/` orchestration scripts (production run, v18 lanes, grading)
- `tools/` snapshot, decomposition, test tracing, sandbox, audit, scoring, Bash classification
- `rules/` rules layer runner, rules, scorer
- `docs/` runbook, v18 log, rules spec and classification, v19 gate registration
- `MANIFEST.sha256` file hashes
