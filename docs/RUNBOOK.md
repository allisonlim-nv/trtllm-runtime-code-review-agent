# v18 runbook (nothing here changes the pre-registration; it only orders the steps)
Run from <ROOT>/work. Agents are static readers (Read/Grep/Glob only). gh calls use only public PR numbers and shas. Concurrency cap about 16 agents. Disk: about 6 GB of repo trees for ~45 snapshots (ctx18).

1. Pull (network, public ids only): `python3 -I pull_v18.py` -> outputs/team-runtime-v18lanes/raw/<pr>.json, candidate_pool.json, prs.txt (freezes the PR list; do not edit afterward). Log the count and exclusions in the pre-registration.
2. Label: one labeler agent per PR using outputs/team-runtime-v18lanes/gt-instructions.md (path-only copy of v14's; labelers get no repo tree) -> gt/<pr>.json. Verify every gt file parses.
3. Items: `python3 -I build_items_v18.py` -> items.json, need.json. Item list is fixed here, before any reviewer runs. Log items, snapshots, and any PR with more than 10% of items.
4. Snapshots: `python3 -I build_ctx18.py` (needs work/TensorRT-LLM clone; git fetch of public shas) -> work/ctx18/<label>/ and bundles/<label>/snapshot.diff.
5. Base arm jobs: `python3 -I build_v18_arm.py base` -> arms/base/jobs.txt, slices, whole/sliced instructions (v14-identical modulo paths, checked).
6. Lane inputs (slow on big snapshots; run label subsets in parallel, e.g. 4 processes): `python3 -I build_v18_lanes.py <labels...>` -> traces/<label>.md, arms/bundle/views/<label>/u1..u8.md, arms/bundle/jobs.txt. Run once more with no labels at the end to rebuild the full job list (it skips nothing; it only re-lists).
7. Prompts and args: `python3 -I prep_v18.py` -> arms/*/judge-instructions.md, arms/test/instructions.md, arms/bundle/instructions.md, workflow args; it prints stale references (must be empty).
8. Run agents (record file counts expected from the job files before launching):
   - Base: one reviewer per line of arms/base/jobs.txt (instructions arms/base/whole-instructions.md or sliced-instructions.md; Sonnet), then one Opus judge per snapshot (arms/base/judge-instructions.md, `<PR>` = label).
   - Test lane: one Sonnet test agent per snapshot (arms/test/instructions.md), one Opus test judge per snapshot (arms/test/judge-instructions.md).
   - Bundle lane: one Opus reviewer per line of arms/bundle/jobs.txt (arms/bundle/instructions.md; job id = `<label>-bu<k>`, view = views/<label>/u<k>.md), one Opus bundle judge per snapshot (arms/bundle/judge-instructions.md).
9. Verify: `python3 -I verify_v18.py all` must print OK (every candidate and judge file present, parsing, one decision per candidate). Reruns only for missing or unparsable files; log them.
10. Grading: `python3 -I build_grading_v18.py` (chunks of at most 700 candidates, two graders a/b per chunk) -> arms/grading/input_<k><a|b>.json; run two Opus graders per chunk with arms/grading/instructions.md; `python3 -I verify_v18.py grading`.
11. Score: `python3 -I score_v18.py` (frozen; prints the decisions for gates T and B). Append the result and the criterion lines to PREREGISTRATION.md; report with and without the largest PR.

Do not edit any frozen file, item, prompt, selector rule, cut or threshold after step 3 produces items.json; log any deviation in the execution log.

## Ground-truth isolation (added 2026-11-20, required for the next gate)
- Pull and build ground truth only under <GT_PRIVATE>/<gate>/ (chmod 700). Nothing with claims, comment text or comment ids may live under outputs/ or work/ while reviewer, test or bundle agents run.
- Grading inputs (they contain claims) are built into gt-private/<gate>/grading_inputs/ and copied to arms/grading/ only for the grading workflow; remove them from arms/grading/ afterwards.
- Every agent prompt must say: run every shell command with an explicit absolute path or `cd` first; never run `ls`/`grep -r` in the lane directory.
- After each workflow and before scoring run: python3 -I work/audit_transcripts.py <gt-private>/<gate>/items.json <workflow_dir>... (reviewer/judge workflows only). Any flagged agent is investigated and logged in PREREGISTRATION.md; a hit that touched ground truth is reported with the score.

## Sandboxed agent run (added 2026-11-20; use for the next gate)
1. Build the sandbox after snapshots, traces, bundle views and slices exist and before any agent launches:
   python3 -I work/make_sandbox.py <lane_dir> <ctx_dir> <PRIVATE items.json> <WORKSPACE>/sandbox/<gate> <labels...>
   It clones (APFS copy-on-write, originals never touched) only agent-visible inputs into <sandbox>/lane and <sandbox>/ctx, rewrites absolute paths inside instruction files, then scans for ground-truth ids/claims, escaping symlinks and forbidden names (gt, raw, items, need, grading, frozen). Exit 1 = do not launch.
2. Point every Workflow prompt at <sandbox>/lane and <sandbox>/ctx (the instruction files are already rewritten); agents write candidates and judge files under <sandbox>/lane/arms/*/candidates and judge/. Copy those back into the lane directory afterwards for verify/grading/scoring.
3. .claude/settings.local.json denies Read and Edit on gt-private/** (confirmed to block Read in the main session; not yet confirmed for Workflow subagents, so treat it as a second layer). A Bash deny rule was tried and dropped: it also blocks the scorer and audit commands and is trivially bypassed by variables.
4. After the run: python3 -I work/audit_transcripts.py <PRIVATE items.json> <workflow_dir>... must exit 0.
Limit: agents still have an unrestricted shell as the same OS user, so this makes ground truth undiscoverable from every path an agent starts in or lists, but is not an OS-level jail.
