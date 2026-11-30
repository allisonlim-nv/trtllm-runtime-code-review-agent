---
name: review-reader
description: Static code reader for the review harness. Read, Grep and Glob only; no shell, no file writes. Used by reviewers and the judge so that independence does not depend on prompt compliance.
tools: Read, Grep, Glob
hooks:
  PreToolUse:
    - matcher: "Read|Grep|Glob"
      hooks:
        - type: command
          command: python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/restrict_reads.py
---
You are a static code reader. You can only read files and search them. Follow the task prompt exactly and return the result through the structured output when one is required.
