# v19 rules layer: development measurement spec (written 2026-11-23, BEFORE the rules were run on any snapshot)

Status: development on seen v18 data. NOT a gate; no adoption evidence. Question: how noisy are cheap deterministic rules on added lines, and do they fire on the lintable ground-truth items?
No agents, no PR code executed: stdlib `ast` over the post-PR tree files, findings kept only if on an added line of the snapshot diff. ruff/flake8/pyflakes are not installed (installing from PyPI needs a download approval); R1 and R6 are stdlib approximations of ruff F821 and E701.

## Rules (frozen when work/lint_rules_v19.py is written)
- R1 undefined-name: a Name load whose id is bound nowhere in the module (imports, defs, assignments, args, comprehension/with/except/for targets, globals) and is not a builtin; files with `import *` skipped. Targets 16609-CR-3662453757.
- R2 hand-built URL: an f-string or `+` concatenation that starts with "http://" or "https://" and adds a variable. Targets 21187-H05, 21187-H06.
- R3 pytest-default: a `test_*` function in a test file with a parameter that has a default value. Targets 22006-CR-4526044940.
- R4 decode-unguarded: `.decode()` / `.decode("utf-8")` without `errors=` outside any try that catches Exception or UnicodeDecodeError. Targets 21716-CR-4479017452, 21187-H01, 21187-CR-4409827433.
- R5 broad-except-swallow: `except Exception/BaseException/bare` whose body has no `raise`. Targets 13872-CR-3256042026 (partially) and 19045 items (partially); expected to be noisy.
- R6 one-line-compound: if/for/while/with/try/def whose first body statement is on the same line as its header (E701-like). Targets 15727-CR-3493692895.

## Measurement (fixed now)
1. Findings per rule and per snapshot over all 39 snapshots (mean, max; share of snapshots with >=1).
2. Recall check: for each of the 8 lintable items, whether the matching rule fires in that item's snapshot on a line I can tie to the claim by reading the finding (item to snapshot map: 16609@f49b42d1, 21187@f6cc2eb6, 21187@ea4e552d, 22006@0a4d66f6, 21716@0df89db5, 21187@6bdebabd, 15727@9aed65c6).
3. Precision proxy: for each rule, read up to 20 findings and classify as plausible concern or noise; report counts. This is my judgment, single reader.
Decision (dev only): rules R1-R4,R6 are "worth a gate" if they fire correctly on >= 4 of the 8 lintable items and the combined rate for those rules is <= 3 findings per snapshot on average. R5 is judged separately and likely too noisy to publish as comments.
Limits stated in advance: recall target set is 8 seen items; rules written knowing them (fit to seen data); fresh PRs are the only valid test; stdlib approximations are weaker than ruff.

## Result (2026-11-23; work/lint_rules_v19_stage1.py = rules as pre-registered, work/lint_rules_v19.py = refined; no agents)
Stage 1 (rules exactly as written above), 39 snapshots: 55 findings (R4 15, R5 25, R6 9, R2 6, R1 0, R3 0); R1-R4+R6 mean 0.77 per snapshot, max 4.
Recall on the 8 lintable items, stage 1, checked by reading the flagged code: R6 hit 15727-CR-3493692895 (transceiver.py:648, the one-line `return` after an `if`); R4 hit 21716-CR-4479017452 (cluster_storage.py:731,754,755), 21187-H01 (metadata_server.py:120 decodes before verification) and 21187-CR-4409827433 (same line, other snapshot) = 4 of 8. R2 hit none (its two findings are the _server_base_url helper itself; the offending `"http://" if not server.startswith(...)` in openai_disagg_server.py:716 was not matched). R1 missed 16609-CR-3662453757 because the call is on an unchanged line (restricting to added lines is wrong when a PR removes a definition). R3 missed 22006-CR-4526044940 (rule too narrow; also not fixed by the widening below).
Pre-written decision (>= 4 of 8 and <= 3 findings per snapshot): MET at stage 1 (4 of 8; 0.77 per snapshot).
Precision proxy, stage 1, read by me: R6 1 of 9 real (8 were `def ...: ...` protocol stubs); R4 5 of 15 tied to ground truth, 3 clear noise (b64 .decode(), a positional errors argument, a test body decode), 7 unjudged; R2 0 of 6; R5 not read (25 findings, expected noisy).
Post-hoc refinements (fit to seen data, development only): R1 scans the whole touched file (now hits 16609 model_engine.py:3787 and also 16 other findings in 5 snapshots, of which 13872@e4a99e25 py_executor.py:214 `@functools.cache` with no import is a real break in that intermediate commit; the 12 hits in 17532@ec8c5c75 fused_moe_trtllm_gen.py and the get_sysinfo.py and triton conftest hits are unverified or pre-existing), R6 ignores `...` stubs (1 finding left, the true one), R4 ignores b64 receivers and positional errors (10 left), R3 widened to parameters shadowing a module fixture (still 0), R2 not fixed.
Reading: five of the 8 lintable items are catchable (R1 after refinement, R4 x3, R6), but all five were already shown by Base; the only lintable misses of Base (21187-H06, 19045-CR-4010392047) were not caught. So the rules layer adds no recall on this set; its value is cost and determinism (comments Base spends agents on, at zero cost) and catching broken intermediate commits.
No adoption evidence. A gate would need fresh PRs and a rule set frozen first. ruff itself is not installed; installing it (PyPI download) needs approval and would replace R1/R6 approximations.
