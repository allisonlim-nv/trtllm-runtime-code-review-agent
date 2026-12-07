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

The trust pipeline (`workflows/run_live_trust.js`, `tools/trust_gate.py`) replaces the single judge and the cut with a three-judge panel, claim verification, a critic/advocate exchange and an offline gate that checks every quoted line against the repo tree.
