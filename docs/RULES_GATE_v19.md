# v19 gate: deterministic rules layer on a refreshed PR pool (REGISTERED 2026-11-23; CLOSED 2026-11-23: NO DECISION, underpowered)

STATUS: REGISTERED 2026-11-23 (see execution log). Nothing in this file has been run on fresh data. Rule changes after this point must be logged as deviations.

Background: RULES_SPEC.md (development measurement on seen v18 data, rules hit 5 of 8 lintable items, 0 new recall over Base), RULES_CLASSIFICATION.md, FORMAL_PROBE_SPEC.md (TLA+ dropped), outputs/team-runtime-v18lanes/PREREGISTRATION.md (Base 51 of 62; test lane +0; bundle lane +1).

## Claim being tested (narrow on purpose)
A frozen set of deterministic rules, run on added lines with no agents, finds a useful share of the lintable review items at low noise. It is tested STANDALONE. It does NOT claim more P0/P1 items shown than Base; that needs a Base run on the same PRs and is a separate, later decision (see Optional extension).

## Data (fresh pool)
- The v18 gate used order_v2.json positions 232-267, the last of the 268-PR pool, and the pool's latest comment is 2026-11-13. There are NO unused PRs left in it. The fresh pool is therefore PRs of NVIDIA/TensorRT-LLM with at least one top-level review comment by a runtime-team member (work/team-sample/members.txt, author excluded) created after 2026-11-15, not in any earlier prs*.txt, same filters as v14/v18 (no bot author, under 300 files and 300,000 bytes of diff).
- Trigger: pull when the pool can yield >= 45 qualifying P0/P1 implemented items (built by the same labelers, instructions copied from v18 with paths changed only, labelers get no repo tree). Expected lintable share is about 13% (8 of 62 seen), so 45 items gives about 6 lintable items. If the trigger date passes with fewer, run on what exists and report the result as underpowered with no decision.
- Ground truth, raw PR data and claims live only in <GT_PRIVATE>/v19rules/. Rules and graders are the only readers; no review agents run in this gate.

## Frozen before any fresh data (freeze checklist, sha256 in frozen_sha256.txt)
- work/lint_rules_v19.py (current refined version: R1 undefined name over the whole touched file, R3 parameter default shadowing a module pytest fixture, R4 unguarded .decode, R6 one-line compound statement excluding `...` stubs). R2 (hard-coded URL scheme, 0 true hits) and R5 (broad except, 25 noisy findings) are EXCLUDED from the decision and reported only. Draft-time sha256: lint_rules_v19.py 53af8e5957f5383022cc1ea9fefa4f6c15e18b55a68bd398f4a0c9dae99cdf48 (recompute at freeze; the draft hash is not authoritative).
- Lintable-item rubric (frozen text, applied by two blind Opus labelers to the claim only, no rules output, no diff): A = an existing linter (ruff/flake8 default or the repo's configured rules) would flag it; B = a deterministic pattern check over added code (AST or regex) could detect it with a concrete rule you can state; N = otherwise. Primary denominator = items BOTH labelers call A or B ("lintable"); disagreements reported separately.
- Snapshot method, grading instructions and chunking: as v18 (one snapshot per distinct frozen commit, two Opus graders per chunk, either grader exact/partial = hit, candidates = rule findings only).
- This file's decision rule (below).

## Procedure
1. Pull the pool and build items and snapshots with the v18 scripts (path-parametrized; GT to gt-private/v19rules). 2. Two labelers classify items (rubric above). 3. Run frozen lint_rules_v19.py on all snapshots; write findings as candidate files (id <label>-lint-<n>). 4. Two Opus graders per chunk match findings to ALL items of the snapshot. 5. Score with a script written and hashed before step 1.

## Measurements
- M1 recall = lintable items hit by any rule finding / lintable items.
- M2 noise = mean per snapshot of rule findings (R1,R3,R4,R6) not matched to any item.
- M3 (reported only) = all items hit by any rule finding; hits by rule; R2 and R5 findings.
- M4 (reported only) = per-rule counts of findings; any file the rules failed to parse.

## Decision rule (fixed now)
- ADOPT as a deterministic pre-filter (claim: removes lintable comments from agent budget at no agent cost; no recall claim over Base) if ALL: lintable items >= 6; M1 >= 50%; M2 <= 1.5; and R1,R3,R4,R6 crash on none of the snapshots.
- NOT ADOPTED if lintable items >= 6 and any criterion fails.
- NO DECISION (underpowered) if lintable items < 6.
- Regardless: report M3, and for every R1 finding with no matching item, read it and classify true break or noise (single reader, flagged as such).

## Optional extension (separate registration needed)
A Base run on the same snapshots (about 321 Sonnet reviewers and 39 Opus judges at v18 scale) to test whether Base plus rules shows more items or fewer comments than Base. Not part of this gate and not authorized by it.

## Decisions (answered 2026-11-23, user: "freeze with defaults")
1. ruff installed: pinned 0.17.6; R1 = ruff F821, R6 = ruff E701/E702 (see log). R3, R4 stay stdlib. Decision runner: work/gate_rules_v19.py; scorer: work/score_gate_v19.py. The earlier mention of lint_rules_v19.py as the frozen decision implementation is superseded by these, except that gate_rules_v19.py executes its check() for R2-R5.
2. Trigger: pull on the first day the fresh pool can supply >= 45 items; otherwise run what exists (underpowered, no decision).
3. Rename-only files are not linted.

## (superseded draft questions)
1. Install ruff (PyPI download, needs approval) so R1/R6 become real ruff F821/E701 and the repo's own config can be used? If yes, freeze the ruff version and re-measure on seen data first.
2. Trigger date and minimum item count (default: pull on the first day the pool can supply >= 45 items; otherwise run what exists).
3. Whether the rules should also run on files only touched by renames (default: no).

## Execution log
- 2026-11-23: draft written. Nothing pulled, run or frozen.

## Log 2026-11-23: ruff installed, re-measured on seen data (development, not the gate)
- Installed ruff 0.17.6 (PyPI wheel ruff-0.17.6-py3-none-macosx_11_0_arm64.whl, sha256 9fbddc08577592e283c265d865e0182de6e33db185494db7b06290d989d888e5; binary venv/bin/ruff sha256 d0ee7b66ee25be92e61ac281f1ea31a012b5b62608297c15c2cb96a4fa575eb5) into <WORKSPACE>/ruff-tools/ after the user's explicit approval. Run with `--isolated --select F821,E701,E702` (E704 is preview-only in this version, so one-line defs are not covered).
- Script work/ruff_compare_v19.py (added-line filter for E70x, whole-file for F821, same as the stdlib R1/R6 design). 39 snapshots: ruff F821 23 findings vs stdlib R1 16 (ruff is a superset: all 16 overlap; 7 extra in 13872 py_executor.py and tests/unittest/llmapi/test_llm_pytorch.py, unverified); ruff E701 1 vs stdlib R6 1 (same line, the 15727-CR-3493692895 hit).
- Decision for the gate: replace stdlib R1 and R6 with ruff F821 and E701/E702 at the pinned version; keep stdlib R3 and R4 (no ruff equivalent). Recall on seen data is unchanged (4 of 8 lintable items); only the implementation changes. The 7 extra F821 findings are unverified and count as noise until graded.
- Still open before freezing: trigger date, rename handling, final sha256s.

## Execution log (continued)
- REGISTERED 2026-11-23. Frozen files and sha256 in frozen_sha256.txt (PREREGISTRATION.md hash is of the file immediately before this line was appended). Dry run of gate_rules_v19.py on seen v18 snapshots: 39 snapshots, 66 findings (all rules incl. reported-only R2/R5), 0 errors; score_gate_v19.py compiles but has not run (no labels or grader output exist). No fresh PR has been pulled.
- 2026-11-23 PULL: discovery via GitHub list of PR review comments updated since 2026-11-15 (public read): 61 unused PRs with a member top-level comment created >= 2026-11-15. work/pull_v19.py (copy of pull_v18.py; sha256 9fe2a977...8e5d; changes: PR list from fresh_pr_list.json, comments fetched per PR via gh, first member comment must be >= 2026-11-15, no 36-PR cap, output to gt-private/v19rules/raw) pulled 53 PRs; 8 excluded as too large (21113, 21639, 22204, 22415, 22434, 22512, 22614, 22656). Raw comment counts (member / CodeRabbit) are in the section below. No labeling, rules run or grading done yet. Deviation: taking all qualifying PRs instead of the v18 cap of 36 (the trigger needs the items). The gt-private/v19rules mkdir needed the user to run it by hand (deny rule).
- 2026-11-23 SIZE OVERRIDE (user: "don't drop any because of the size filter"): work/pull_v19b.py (sha256 73728aaf...c942; pull_v19.py with the 300-file/300,000-byte filter disabled, run on only the 8 excluded PRs; writes prs_sizeoverride.txt and candidate_pool_sizeoverride.json) pulled all 8 (largest 169 files, 946,107 bytes; all under 300 files). Full fresh pool: prs_all.txt, 61 PRs. Deviation from the v14/v18 filters; it only adds PRs. Rules are offline so large snapshots cost nothing extra, but grader chunks for those snapshots will be larger.
- 2026-11-23 DEVIATION (user instruction "don't drop any because of the size filter"): the 8 PRs excluded as too large were pulled with the size filter disabled (work/pull_v19b.py, same code with the size check off; list in prs_sizeoverride.txt). All 61 discovered PRs are now in gt-private/v19rules/raw (prs_all.txt). The 300-file cap never applied to these 8 (max 169 files). Large diffs mean larger snapshots for the rules and graders; no other change.
- 2026-11-23: labelers launched for all 61 PRs (one Opus agent each, wf_940acf00-35b, concurrency cap about 16; gt-instructions.md = v18 text with the raw/gt paths changed to gt-private/v19rules and the repo-tree allowance removed; sha256 f22eb022...1767; no repo tree). gt-private/v19rules/{raw,gt} were created by the user by hand because of the deny rule. Outputs, deviations and parse check to follow.
- 2026-11-23: labeler workflow wf_940acf00-35b finished in 53 s: all 61 agents were refused by the deny rule Read(/<GT_PRIVATE>/**), so no gt file was written and the returned zero counts are placeholders, not results. This confirms the deny rule is enforced for workflow subagents (previously unverified). No data was read or changed. Decision needed on how labelers get raw input.
- 2026-11-23: user chose staging copy (option 3). Labelers will read outputs/team-runtime-v19rules/stage/raw/<pr>.json (copied by the user from gt-private/v19rules/raw) and write stage/gt/<pr>.json; the labeled files are then moved to gt-private/v19rules/gt and stage/ deleted before any grader or review agent runs. gt-instructions.md paths changed to stage/ (otherwise identical). No review agents run in this gate, so the exposure is limited to the labelers.
- 2026-11-23: labeler run wf_77cce582-4ac (61 Opus agents, stage/ paths): 60 of 61 gt files written and parsed by script (required fields present). Preliminary count from those 60: 81 human + 81 CodeRabbit = 162 qualifying items (substantive/runtime, implemented=yes, P0/P1) in 42 PRs; trigger (>=45) met. PR 22614 failed (raw file 1.5 MB on one line; Read refuses; agents forbidden code). Relabeling 22614 with a single-agent exception allowing read-only jq/python to read that file (deviation; other labelers: 21113 also used read-only jq/grep to read its large file; several labelers hand-checked JSON without a parser). Item count will be final after 22614.
- 2026-11-23: 22614 relabeled (stage/gt/22614.json, parses; 1 human issue, 34 CodeRabbit of which 24 runtime-related and 13 implemented; many patches truncated so 17 comments "unclear"). Deviation: the agent saved one inspection command's stdout to a scratch file (a diff summary, nothing else written). All 61 gt files now present. work/build_items_v19.py (sha256 32ce1aa0...469f; v18 builder with stage/ paths; items.json to stage/, need.json to outputs/team-runtime-v19rules) built 174 items in 82 snapshots (trigger >= 45 met). Two blind Opus lintable labelers (lint-label-instructions.md sha256 b5dc0b6f...032; claims text only) launched in parallel, outputs stage/labels_A.json and labels_B.json.
- 2026-11-23 LINTABLE LABELS: labeler A = 1 A, 4 B, 169 N; labeler B = 1 A, 2 B, 171 N (174 claims each, parsed). Primary denominator (both call A or B) = 3 of 174 (19848-H01 getattr by string; 22204-CR-4558525955 asm clobber in C++/CUDA; 22512-CR-4661946384 import of nonexistent names). Either-labeler = 5 (adds 22481-H05, 22481-CR-4645971341, both C++). Pre-registered rule: lintable < 6 => NO DECISION (underpowered). Observation: none of the 3 primary items are covered by the frozen rules (R1 ruff F821, R3, R4, R6; the nonexistent-import item is not an undefined name, the other two are string/getattr and C++ asm), and the blind lintable share (1.7%) is far below the 13% (8 of 62) from my earlier non-blind classification of seen items. Stage files labels_A/B.json and claims remain in stage/ pending the move into gt-private.

## CLOSED 2026-11-23: NO DECISION (underpowered), user instruction "close the gate"
- Outcome by the pre-registered rule: lintable items 3 (< 6) => NO DECISION. The frozen rules were NOT run on the fresh pool; M1-M4 were not computed. No adoption claim for the rules layer, and no claim against it either.
- Reason: the blind lintable share was 1.7% (3 of 174), against the 13% assumed from non-blind classification of seen items; none of the 3 primary items falls under the frozen rules, so a run would not have changed the verdict.
- Not done (intentionally): 82-snapshot build (~11 GB), gate_rules_v19.py run, Opus grading of rule findings, score_gate_v19.py run.
- Left for the user: move stage/gt, stage/items.json, stage/labels_A.json, stage/labels_B.json, stage/claims_for_labelers.json into gt-private/v19rules/ and delete stage/ (including stage/raw, a copy of raw GT) — Bash in this session is denied writes under gt-private. Until then the staged copy sits in the project tree.
- The frozen files (frozen_sha256.txt) stay as the record; the rules can be run later at no agent cost if a larger lintable pool appears.
- 2026-11-23: user ran the cleanup: stage/ contents moved into gt-private/v19rules/ and stage/ deleted. Gate closed.
- 2026-11-23: user moved grading/ (formal-probe grading inputs with GT claims) into gt-private/v19rules/. No GT claims remain in outputs/team-runtime-v19rules.

## 2026-11-23: hazard mining pass (development, seen data only; not a gate)
User: "we still need to add rules instead of having so many prompts", then "yes" to a mining pass. mine/MINE_SPEC.md (sha256 9d09f5e1...5573) written before agent output. Data: 335 implemented P0/P1 claims from 139 PRs in the project-tree gt dirs (v2-v8, v14); v18 (36 PRs) and the v19 fresh pool (174 items) are held out for a later gate. Two independent Opus clusterers (cluster-instructions.md) list hazards recurring in >= 3 PRs with a deterministic or partial check; a hazard goes to rule writing only if both list it. Outputs: mine/clusters_1.json, clusters_2.json.
- 2026-11-23 mining result: clusters_1.json 25 recurring (1 yes, 14 partial, 10 no); clusters_2.json 21 recurring (2 yes, 12 partial, 7 no); each also lists 15 single-claim checkable hazards. Intersection by claim-id overlap (>=3 shared claims, Jaccard >= 0.3, both yes/partial): 12 hazards (mine/intersection.json). Strongest: missing range/sign validation (11 claims, 9 PRs), stale reference after rename/removal (9, 8), global/under-keyed cache (9, 7), silent fallback (8, 8), unsynchronized shared state (7, 7), cleanup not on all exit paths (7, 7), exception-type contract (7, 3 PRs), rank-divergent collectives (6, 6), test double missing attribute (5, 5), streaming vs non-streaming parser divergence (5, 5), new test not in CI list (5, 5, only deterministic in both), unbounded cache growth (5, 4). Only 1 of 12 is deterministic in both; the rest are heuristic candidates.
- 2026-11-23 hazard rules written and measured on seen data (development): work/hazard_rules_v19.py, run_hazard_dev.py, mine/HAZARD_RULES_SPEC.md, mine/hazard_dev_findings.json. Summary: H1 13 findings/9 of 218 snapshots (0.06/snap), 1 verified hit of 5 targeted claims; H2 140 findings (repeats), 0 verified hits; H3 1,666 findings (7.6/snap), 2-3 hits of 5; H4 156 findings (0.72/snap), 1-2 hits of 7; 0 crashes. Held-out v18/v19 data untouched.
