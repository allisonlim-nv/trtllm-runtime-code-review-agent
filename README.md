# TensorRT-LLM runtime code-review agent

A multi-agent reviewer for public NVIDIA TensorRT-LLM PRs. Sonnet specialists and slice reviewers read a read-only snapshot of the PR, one Opus judge decides what to keep, and offline scripts apply the publish gates and cut.

## How a review runs

```mermaid
flowchart TD
    A["Public TensorRT-LLM PR<br/>PR number + head SHA"] --> B["build_live_pr.py --isolated<br/>Snapshot diff, full repo tree at PR commit<br/>Base copies of changed files, slices"]

    subgraph R ["run_live_isolated.js: review phase, all in parallel"]
        direction LR
        C["3 whole-diff specialists<br/>Sonnet, each sees the full PR<br/>lifecycle, memory, distributed"]
        D["Sliced reviewers<br/>Sonnet, ~500-line slices<br/>Replicates per slice"]
    end

    B --> R
    N["review-reader agent: Read, Grep, Glob only<br/>Hook blocks reads outside allowed roots"] -.-> R

    R --> E["Candidates merged by script<br/>Script assigns IDs; priority and notes stripped<br/>Structured finding_class and confidence kept"]
    E --> F["One Opus judge<br/>keep / reject / duplicate / uncertain + own priority"]
    F --> G["apply_publish_gates.py<br/>Severity ceiling by class<br/>Reject cross-file without edge"]
    G --> H["publish_cut.py<br/>Top N = 8 + floor(lines / 250)<br/>Ranked PR comments"]
```

## Trust pipeline (current harness)

`workflows/run_live_trust.js` and `tools/trust_gate.py` replace the single judge and the publish cut. Teal boxes are Sonnet, purple boxes are Opus, gray boxes are plain code with no model.

```mermaid
flowchart TD
    B0["build_live_pr.py --trust<br/>Code: snapshot, tree, hunks"]

    subgraph R ["Review phase, in parallel"]
        direction LR
        S["Specialists x3<br/>Sonnet, whole diff"]
        O["Orchestrator<br/>Opus, plans review units"]
        U["Unit reviewers<br/>Sonnet, one per unit"]
        O --> U
    end

    F["Deduplicate<br/>Code: clusters by file, within 80 lines, max 12<br/>Sonnet: same defect only; singletons skip model"]
    CV["Claim verifier<br/>Opus, checks claims and confirms proposed folds"]

    subgraph X ["Exchange: up to 3 rounds per finding"]
        direction LR
        K["Critic<br/>Opus, must quote code"]
        V["Advocate<br/>Opus, quotes code, says why"]
        K -- "objects" --> V
        V -- "maintains" --> K
    end

    W["Question rewrite<br/>Sonnet, one per finding"]
    G["trust_gate.py<br/>Code only: re-checks every quote"]
    D["Dropped<br/>Folded or proven false"]
    Q["Question<br/>Contested or intent-based"]
    A["Assertion<br/>Critic agrees, no flags"]

    B0 --> R --> F --> CV --> X --> W --> G
    G --> D
    G --> Q
    G --> A

    classDef sonnet fill:#E1F5EE,stroke:#0F6E56,color:#085041
    classDef opus fill:#EEEDFE,stroke:#534AB7,color:#3C3489
    classDef code fill:#F1EFE8,stroke:#5F5E5A,color:#444441
    class S,U,F,W sonnet
    class O,CV,K,V opus
    class B0,G,D,Q,A code
```

- **Planning:** plan mode is the default review split. Code adds a unit for any hunk the plan misses. `mode: slices` uses fixed ~500-line slices instead.
- **Deduplication:** code groups candidates by file in spans of at most 80 lines and at most 12 findings. Only groups with multiple candidates get one Sonnet call. It folds reports of the same defect into an original representative; proximity alone never folds findings. Missing or malformed results keep the whole group. Unknown targets, self links, cycles and links to another duplicate stay separate. Clustering is conservative: duplicates in different files or groups may survive. Sonnet proposes folds; the existing Opus claim verifier receives every original report, including alternate scenarios, evidence and traced edges, and must independently confirm each fold. Missing, ambiguous, distinct or uncertain assessments restore the report for its own verification and exchange. Confirmed alternatives also reach the critic, advocate and question rewrite. The run saves clusters and raw decisions under `dedup` (version 2) and verifier assessments under `claims` for offline revalidation; no confidence votes are generated. Saved version 1 dedup runs retain their prior behavior.
- **Exchange:** the critic and advocate must back every objection or defense with a code quote. Nothing in the loop edits code.
- **Gate:** it drops a finding only for a folded duplicate, a verified refuted load-bearing claim, a verified false-premise withdrawal, or a verified critic quote that went unanswered. Intent-based concessions, incidental claim errors, contested or unverifiable findings are published as questions. Only a finding the critic agrees with, with checked claims and no flags, is asserted. Saved panel runs still use their original voting rules; `--assert-votes` applies only to those legacy runs.

The extra verifier check reduces the risk of a mistaken fold but does not establish recall or cost savings. Keep the change in draft until both workflows have been replayed on identical saved candidate pools and source snapshots. Compare unique bugs retained, incorrect folds, downstream review counts, total model cost and end-to-end latency; model-call counts alone are not a cost benchmark.

## Offline smoke / labeled fixtures

`tools/smoke_publish_gates.sh` always runs the speculative cross-file sample and **passes when labeled fixtures are absent**. The 17 labeled comments are not in this public repo; they live only in the Project store at `package/labeled-review-fixtures/fixtures-22506-22507.json`. To score them: `LABELED_FIXTURES=/path/to/fixtures-22506-22507.json python3 -I tools/score_labeled_fixtures.py` (or pass `--fixtures`). Severity / confidence / reject-without-edge tools stay in `tools/`.
