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

## Trust pipeline

`workflows/run_live_trust.js` and `tools/trust_gate.py` replace the single judge and the publish cut. The reviewers are the same; everything after them changes.

```mermaid
flowchart TD
    P["Planning step (default, mode: plan)<br/>Opus orchestrator plans review units over the hunks<br/>code checks every hunk is covered; mode: slices uses fixed ~500-line slices instead"] --> A
    A["Candidates from the review phase<br/>3 whole-diff specialists + planned unit reviewers"] --> B["Judge panel: 3 independent judges<br/>loose, strict, maintainer<br/>fold duplicates, vote confident / doubtful<br/>judges cannot reject"]
    B --> C["Claim verifier, one per non-duplicate finding<br/>each claim: supported / refuted / unverifiable<br/>with a quoted line from the repo"]
    C --> L

    subgraph L ["Exchange: one loop per finding, up to 3 rounds"]
        direction TB
        K["Critic (Opus), sees the judges' doubts as context<br/>AGREE / DISAGREE_EVIDENCE / DISAGREE_CONCERN<br/>must quote code"]
        V["Advocate (Opus)<br/>MAINTAIN / WITHDRAW<br/>must quote code"]
        K -- "disagrees" --> V
        V -- "MAINTAIN: next round" --> K
    end

    K -- "AGREE: loop ends" --> W
    V -- "WITHDRAW: loop ends" --> W
    W["Question rewrite<br/>every reviewed finding also gets a question form"] --> G["trust_gate.py, offline<br/>re-checks every quote against the repo tree"]
    G --> D["Dropped<br/>folded duplicate (2+ judges agree), verified refuted claim,<br/>verified WITHDRAW, or unanswered verified critic quote"]
    G --> Q["Published as a question<br/>contested, unverifiable, cross-file without edge,<br/>or too few confident judges"]
    G --> S["Published as an assertion<br/>critic agrees, enough votes, no flags"]
```

Nothing in the loop edits code. The agents only exchange quotes, and the gate makes the final call from the verified ones. No judge can remove a finding: only a duplicate fold or verified evidence does.
