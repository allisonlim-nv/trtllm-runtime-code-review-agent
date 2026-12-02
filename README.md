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

## Quick start: review one PR

Needs Claude Code with the Workflow tool, `gh` logged in, and a local clone of NVIDIA/TensorRT-LLM.

```bash
export TRTLLM_CLONE=/path/to/TensorRT-LLM   # local clone; public shas are fetched into it
export HARNESS_RUNS=$PWD/runs               # output root (default ./runs)
python3 -I tools/build_live_pr.py <pr-number> <head-sha>
# optional Arm B / I3 packing (off by default — production stays path-order <=500):
python3 -I tools/build_live_pr.py <pr-number> <head-sha> --function-slices
# or: HARNESS_FUNCTION_SLICES=1 python3 -I tools/build_live_pr.py <pr> <head-sha>
```

This writes `runs/live<pr>/` (diff, slices, instruction files, `workflow_args.json`) and `runs/ctx/<label>/` (repo checkout at the PR commit plus the base version of changed files). Then, in Claude Code, ask it to run `workflows/run_live_base.js` with `runs/live<pr>/workflow_args.json` as the args. Results land in `runs/live<pr>/arms/base/judge/<label>.json`. Before publishing, run the code gates:

```bash
python3 -I tools/apply_publish_gates.py \
  --candidates runs/live<pr>/arms/base/candidates \
  --judge runs/live<pr>/arms/base/judge/<label>.json \
  --out runs/live<pr>/arms/base/gated/<label>.json \
  --reject-cross-file-without-edge
```

That caps priority by `finding_class` (test suggestions ≤ P2; bugs can be P1), attaches a `publish_qualifier` from structured `confidence` / `impact_today`, and (with the flag) rejects speculative cross-file keeps that lack a traced neighbor edge. Then publish the gated `publish` list in rank order, cut at `8 + floor(diff_lines / 250)`. Nothing posts comments automatically.

Offline $0 regression on the frozen 17 labeled comments: `tools/smoke_publish_gates.sh` (or `python3 -I tools/score_labeled_fixtures.py`).

**Function slices (I3, flagged):** default packing is Arm A — whole files in path order into ≤500-line slices (oversized file alone). Pass `--function-slices` or set `HARNESS_FUNCTION_SLICES=1` for Arm B: files >500 diff lines split at hunk/function boundaries into ≤~400-line units (`tools/function_slicer.py`). Pack/smoke only so far; the STRUCTURAL-ARM reviewer gate is still required before ADOPT.

Change models in `workflows/run_live_base.js` (`model: 'sonnet'` for reviewers, `model: 'opus'` for the judge). Changing a model changes the system: re-gate before trusting the v18 numbers.

## Isolated mode (config v2.1, enforced instead of requested)

Independence between reviewers and the judge should not depend on prompt compliance, so this mode removes the channels instead of forbidding them:

- **No shared files.** Reviewers return findings through the workflow's `schema` option (structured output). No agent writes or reads candidate files.
- **Judge gets candidates inline.** `workflows/run_live_isolated.js` assigns candidate ids itself, puts the candidates in the judge's prompt, and checks the judge returned exactly one decision per id (`missingDecisions`, `unknownDecisionIds`).
- **Judge input is stripped.** The judge does not see the reviewers' own `priority` or `uncertainty` fields (it assigns its own priority); the full candidates are still returned in the run result. Pass `stripJudgeInput: false` in the workflow args to include them. Verified 2026-11-29 on PR 23032: the judge's prompt had no `priority` or `uncertainty` keys and said they were withheld; 13 candidates, 13 decisions, 2 keep, 9 reject, 2 duplicate. Reviewer write-ups can still carry confidence wording in their body text, and candidate ids still reveal the reviewer's tag. This is a change to the judge's inputs and has not been gated on fresh PRs.
- **Tool allowlist.** Every agent runs as `review-reader` (`.claude/agents/review-reader.md`: Read, Grep, Glob only; no Bash, no Write). Run Claude Code from this repo so the agent type resolves.

```bash
python3 -I tools/build_live_pr.py <pr> <head-sha> --isolated
# then run workflows/run_live_isolated.js with runs/live<pr>/workflow_args.json
```

Status (tested 2026-11-29 on public PR 23032, 95 diff lines, 7 agents per run):
- Layer 1 (structured output, inline judge input): works. Run without the restricted type: 27 candidates, 27 decisions, no files created, no Write or Edit.
- Layer 2 (tool-restricted `review-reader` agent type): works. Canary: the two restricted agents listed only Read, Grep, Glob and StructuredOutput and reported no shell and no write tool (self-reported); a default-type control had Bash, Write and Edit and used both. The type was "not found" until the agent file loaded into the running session, then resolved without a restart. Run with the restricted type: 7 agents, 0 failed, 11 candidates, 11 decisions (4 keep, 4 duplicate, 3 reject), no missing or unknown ids, tool calls were 50 Read, 22 Grep, 2 Glob and 7 StructuredOutput, with no Bash, Write or Edit. Without the restriction, agents used Bash in 7 of 62 calls (grep and cd lookups).
- Not enforced: the judge's "a rejection must cite file:line" rule (2 of 3 rejections did in the restricted run; 8 of 8 in the first). The candidate count varied between runs (27 vs 11); two runs are not enough to say whether removing Bash changed recall, so do not treat the restricted type as equivalent to v2 without a gate.
- Path restriction (layer 2b, tested 2026-11-29): `.claude/hooks/restrict_reads.py` is a PreToolUse hook declared in `review-reader.md`, so it applies only to those agents. It allows Read, Grep and Glob only under the folders in `.claude/allowed_roots.txt` (`tools/build_live_pr.py` appends the run folder; the file is local and gitignored) and fails closed. First canary: BLOCKED NOTHING, because the running session still used the older agent definition without the hook (agents read an outside canary file, /etc/hosts and another workflow's transcript journal). Second canary after the definition reloaded: 2 agents, 6 attempts each, the one in-root read succeeded and all 5 outside reads were blocked (outside canary file, /etc/hosts, Grep over a parent folder, Grep with no path, the transcript journal); the canary token appeared in no tool result; 12 hook calls were logged, one per attempt, with `agent_type: review-reader`. **After any edit to the agent file or the hook, rerun `workflows/canary_read_restriction.js`; a stale definition fails open.**
- Limits: the allowed root is the whole run folder (all PRs built there), so one agent can read another PR's files. Symlinks are resolved, but a symlink planted inside the root pointing out would be followed only to the real path, which is then checked. The judge still reads every candidate by design, so it can anchor on them. This is a hook, not an OS sandbox: it relies on the harness running hooks for subagents, which the canary confirms for this version only. Pass `agentType: null` in the workflow args to run without the restricted type.

## Production configuration (config v2)

`workflows/run_live_base.js` is the production run: 3 Sonnet specialists, Sonnet slice reviewers, one Opus judge. The production prompts are in `prompts/production/` (`prompt.txt`, `judge.txt` and the whole, sliced and judge instruction templates, with `{LANE}` and `{CTX}` filled in by the builder). The test and bundle lanes are not part of production (see results). The other files in `prompts/` are the frozen v18 experiment prompts.

| Part | Prompt | Notes |
|---|---|---|
| Whole-diff specialists | `prompts/production/whole-instructions.md` | Specialty passed per agent |
| Slice reviewers | `prompts/production/sliced-instructions.md` | ≤500-line path-order slices (default); `--function-slices` → I3 ≤~400 units |
| Judge | `prompts/production/judge-instructions.md` | One per snapshot |
| Core review and judge text | `prompts/production/prompt.txt`, `judge.txt` | Read by all agents |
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

The experiment scripts (v18 lanes, grading, gate tooling) still contain placeholders for local paths: `<ROOT>` (working root), `<GT_PRIVATE>` (private ground truth), `<WORKSPACE>` (tools and sandboxes), `<CLAUDE_SESSION_DIR>`. Set these before running. The orchestration scripts target the Claude Code Workflow tool (`agent()`, `parallel()`). Steps are listed in `docs/RUNBOOK.md`. Snapshot building (`tools/build_ctx18.py`) needs a TensorRT-LLM clone and public git fetches.

## Layout

- `.claude/hooks/restrict_reads.py` path-restriction hook; `workflows/canary_read_restriction.js` its canary
- `prompts/isolated/` prompts for isolated mode; `.claude/agents/` tool-restricted agent type
- `prompts/production/` production prompts; `prompts/` frozen v18 experiment prompts
- `workflows/` orchestration scripts (production run, v18 lanes, grading)
- `tools/` snapshot, decomposition, test tracing, sandbox, audit, scoring, Bash classification; `function_slicer.py` (I3, flagged from `build_live_pr.py`)
- `rules/` rules layer runner, rules, scorer
- `docs/` runbook, v18 log, rules spec and classification, v19 gate registration
- `MANIFEST.sha256` file hashes
