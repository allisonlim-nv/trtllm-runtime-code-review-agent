#!/usr/bin/env python3
"""Build grader inputs for the fix-patch eval.

Usage: python3 -I tools/build_fix_grading_inputs.py --items items.json --candidates candidates.json --out DIR --mode patch|comment [--split tuning|heldout|all] [--chunk-size 3] [--seed 0]

items.json      {"prs": [{"label", "kind": "fix"|"control", "split", "fix_items": [{"item_id", "tier", "fix_patch_file"?, "reviewer_comment"?}], "control_basis"}]}
                fix_patch_file is relative to items.json. Control PRs have no fix_items and are never graded.
--mode patch    grade against the fix patch (items that have one). The reviewer comment is never shown.
--mode comment  grade against a trusted reviewer's comment (items that have one). The fix patch is never shown.
                Items with both are graded in both modes, independently, which is the grader audit (see score_fix_eval.py).
candidates.json {"<label>": [{"candidate_id", "path", "line", "title", "body", "scenario"?, "evidence"?, "kept"?, "published"?}]}
Writes DIR/input_<n>.json. The grader sees fix patches and candidate text only. The harness's own verdict
(kept/published/rank/priority) is withheld, and candidate order is shuffled, so grading cannot be anchored on it.
"""
import argparse, json, random, sys
from pathlib import Path

# python3 -I drops the script dir from sys.path in some environments
sys.path.insert(0, str(Path(__file__).resolve().parent))

SHOWN = ("candidate_id", "path", "line", "title", "body", "scenario", "evidence")


def build(items_path, cands, chunk_size=3, seed=0, mode="patch", split="all"):
    base = Path(items_path).resolve().parent
    spec = json.load(open(items_path))
    prs = []
    for pr in spec["prs"]:
        if pr.get("kind") != "fix" or (split != "all" and pr.get("split", "tuning") != split):
            continue
        its = []
        for it in pr.get("fix_items", []):
            if mode == "patch" and it.get("fix_patch_file"):
                its.append({"item_id": it["item_id"], "tier": it["tier"], "fix_patch": (base / it["fix_patch_file"]).read_text()})
            elif mode == "comment" and it.get("reviewer_comment"):
                rc = it["reviewer_comment"]
                its.append({"item_id": it["item_id"], "tier": it["tier"], "reviewer_comment": {k: rc.get(k) for k in ("path", "line", "body", "diff_hunk")}})
        if not its:
            continue
        cs = [{k: c[k] for k in SHOWN if k in c} for c in cands.get(pr["label"], [])]
        random.Random(f"{seed}:{pr['label']}").shuffle(cs)
        prs.append({"label": pr["label"], "items": its, "candidates": cs})
    return [{"chunk": str(i // chunk_size + 1), "prs": prs[i:i + chunk_size]} for i in range(0, len(prs), chunk_size)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", required=True); ap.add_argument("--candidates", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--chunk-size", type=int, default=3); ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--mode", choices=("patch", "comment"), required=True); ap.add_argument("--split", choices=("tuning", "heldout", "all"), default="tuning")
    ap.add_argument(
        "--skip-flag-time-lock",
        action="store_true",
        help="dangerous: allow grade inputs without flag-time snapshot_sha checks",
    )
    a = ap.parse_args()
    cands = json.load(open(a.candidates))
    items = json.load(open(a.items))
    if not a.skip_flag_time_lock:
        from flag_time_lock import assert_flag_time_candidates, items_declare_snapshot_sha
        if items_declare_snapshot_sha(items):
            assert_flag_time_candidates(items, cands, require=True)
    chunks = build(a.items, cands, a.chunk_size, a.seed, a.mode, a.split)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    for c in chunks:
        (out / f"input_{c['chunk']}.json").write_text(json.dumps(c, indent=1))
    print(f"{len(chunks)} chunk(s), {sum(len(c['prs']) for c in chunks)} fix PR(s) -> {out}")


if __name__ == "__main__":
    main()
