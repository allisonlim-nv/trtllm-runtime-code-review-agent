#!/usr/bin/env python3
"""Backfill `load_bearing` (claims) and `withdraw_kind` (advocate WITHDRAW turns) into trust-pipeline runs saved before those fields existed.

Usage: python3 -I tools/backfill_trust_kinds.py cases --runs run1.json run2.json ... --tree-root-for CTX --out DIR
       (run workflows/classify_trust_kinds.js with args {dir: DIR, n: <count>}, save its result as kinds.json)
       python3 -I tools/backfill_trust_kinds.py merge --runs run1.json ... --kinds kinds.json --index DIR/index.json --out-suffix .kinds
Only items that could drop a finding are classified: a refuted claim whose quote verifies, and an advocate WITHDRAW whose quote verifies.
A case file holds the finding and that one claim or exchange; it never holds the reviewer's ground truth or the gate's decision.
"""
import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trust_gate import verify_quote


def cases(runs, ctx, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); n = 0; index = []
    for rp in runs:
        run = json.load(open(rp)); run = run.get("result", run); tree = Path(ctx) / run["label"] / "tree"
        by = {c["candidate_id"]: c for c in run["candidates"]}
        for cid, cl in run.get("claims", {}).items():
            for i, k in enumerate(cl["claims"]):
                if k["status"] == "refuted" and verify_quote(tree, k.get("evidence_path"), k.get("evidence_quote")):
                    cf = out / f"case{n}.json"; cf.write_text(json.dumps({"type": "claim", "finding": show(by[cid]), "claim": k["claim"], "note": k.get("note", ""), "evidence_quote": k.get("evidence_quote", "")}, indent=1))
                    index.append({"file": str(cf), "run": rp, "cid": cid, "type": "claim", "i": i}); n += 1
        for cid, turns in run.get("exchanges", {}).items():
            for i, t in enumerate(turns):
                if t["role"] == "advocate" and t.get("response") == "WITHDRAW" and verify_quote(tree, t.get("quote_path"), t.get("quote_text")):
                    cf = out / f"case{n}.json"; cf.write_text(json.dumps({"type": "withdraw", "finding": show(by[cid]), "exchange": [{k: v for k, v in x.items() if k in ("role", "round", "verdict", "target_claim", "concern", "argument", "response")} for x in turns]}, indent=1))
                    index.append({"file": str(cf), "run": rp, "cid": cid, "type": "withdraw", "i": i}); n += 1
    json.dump(index, open(out / "index.json", "w"), indent=1); print(n, "cases ->", out)


def show(c):
    return {k: c.get(k) for k in ("title", "body", "scenario", "evidence", "consequence", "uncertainty")}


def merge(runs, kinds, suffix, index_path):
    index = json.load(open(index_path)); res = kinds["results"]
    for rp in runs:
        raw = json.load(open(rp)); run = raw.get("result", raw); hit = 0
        for e, r in zip(index, res):
            if e["run"] != rp or not r: continue
            if e["type"] == "claim": run["claims"][e["cid"]]["claims"][e["i"]]["load_bearing"] = bool(r["load_bearing"])
            else: run["exchanges"][e["cid"]][e["i"]]["withdraw_kind"] = r["withdraw_kind"]
            hit += 1
        # every claim not classified (supported, unverifiable, unverified quote) cannot drop a finding; mark True so the gate's old rule applies unchanged
        for cl in run["claims"].values():
            for k in cl["claims"]: k.setdefault("load_bearing", True)
        p = Path(rp); p.with_name(p.stem + suffix + p.suffix).write_text(json.dumps(raw)); print(rp, hit, "classified")


def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("cases"); a.add_argument("--runs", nargs="+", required=True); a.add_argument("--ctx", required=True); a.add_argument("--out", required=True)
    b = sub.add_parser("merge"); b.add_argument("--runs", nargs="+", required=True); b.add_argument("--kinds", required=True); b.add_argument("--index", required=True); b.add_argument("--out-suffix", default=".kinds")
    x = ap.parse_args()
    if x.cmd == "cases": cases(x.runs, x.ctx, x.out)
    else: merge(x.runs, json.load(open(x.kinds)), x.out_suffix, x.index)


if __name__ == "__main__":
    main()
