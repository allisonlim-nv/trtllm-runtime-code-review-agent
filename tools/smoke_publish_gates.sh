#!/usr/bin/env bash
# $0 smoke (gate-logic unit test, not a quality eval): speculative annotate sample + labeled 17-fixture regression.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 -I tools/speculative_cross_file.py \
  --candidates tools/testdata/speculative_cross_file_sample.json \
  --json-out /tmp/speculative_cross_file_smoke.json
python3 -I tools/score_labeled_fixtures.py \
  --fixtures tools/fixtures/labeled-22506-22507.json \
  --json-out /tmp/labeled_fixtures_score.json
echo "smoke_publish_gates: OK"
