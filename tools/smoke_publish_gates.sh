#!/usr/bin/env bash
# $0 smoke (gate-logic unit test, not a quality eval): speculative annotate sample
# (+ optional labeled-fixture regression). Labeled GT is store-only; smoke passes
# when that file is absent.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 -I tools/speculative_cross_file.py \
  --candidates tools/testdata/speculative_cross_file_sample.json \
  --json-out /tmp/speculative_cross_file_smoke.json

# Optional labeled regression: LABELED_FIXTURES, else Project store package path.
LABELED="${LABELED_FIXTURES:-}"
if [[ -z "$LABELED" ]]; then
  STORE_DEFAULT="/cursor/stores/bc-989c8c53-819a-4e5b-9cb8-a22e13af1b61/package/labeled-review-fixtures/fixtures-22506-22507.json"
  if [[ -f "$STORE_DEFAULT" ]]; then
    LABELED="$STORE_DEFAULT"
  fi
fi
if [[ -n "${LABELED}" && -f "$LABELED" ]]; then
  python3 -I tools/score_labeled_fixtures.py \
    --fixtures "$LABELED" \
    --json-out /tmp/labeled_fixtures_score.json
  echo "smoke_publish_gates: labeled fixtures scored ($LABELED)"
else
  echo "smoke_publish_gates: labeled fixtures skipped (set LABELED_FIXTURES or use store package path)"
fi
echo "smoke_publish_gates: OK"
