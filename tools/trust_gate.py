#!/usr/bin/env python3
"""Offline publish decisions for the trust pipeline (workflows/run_live_trust.js). Code decides, from verified evidence; no model gets the last word.

Usage: python3 -I tools/trust_gate.py --run result.json --tree-root <CTX>/<label>/tree --out gated.json
       [--assert-votes 2] [--max-comments 30] [--eval-candidates cands.json]

Design rules (agreement is not validation, so dissent must survive unless evidence kills it):
  * No tiers and no ranking. Every candidate a judge kept goes through claim verification and the critic/advocate exchange; the reviewer's own
    finding_class is only a label on the published comment ("nit:", "hardening:", "test:"), never a routing decision.
  * Every quote a model gives (claims, critic, advocate) is checked against the tree here. An unverified quote counts for nothing.
  * A finding is DROPPED only by: no judge keeping it, a verified refuted claim, a verified WITHDRAW by the advocate, or a verified critic
    quote that the advocate did not answer with a verified quote. A bare objection or a vote count never drops a finding.
  * Anything contested, unverifiable, not adversarially checked, cross-file without an edge, or kept by fewer than --assert-votes judges is
    published as a QUESTION (the rewrite from the workflow), so a real bug is not lost and a wrong premise costs little trust.
  * Only agreement of the critic's final turn plus enough judge votes and no flags is published as an assertion.
  * Output order is by file and line. --max-comments is a safety valve, not a quality filter: if it binds, the summary says so (assertions are
    kept before questions, then more judge votes, then file order) and the number that were cut is reported, so the cap can be raised or removed.
"""
import argparse, json, math, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

LABELS = {"bug": "", "latent_bug": "", "hardening": "hardening: ", "test_gap": "test: ", "docs": "nit: "}  # from the reviewer's own class


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def verify_quote(tree, path, text):
    """True if `text` (whitespace-normalised) occurs in tree/<path>. Rejects empty quotes and paths that leave the tree."""
    if not norm(text) or not path:
        return False
    root = os.path.realpath(tree); p = os.path.realpath(os.path.join(root, path.lstrip("/")))
    if not (p == root or p.startswith(root + os.sep)) or not os.path.isfile(p):
        return False
    try:
        return norm(text) in norm(Path(p).read_text(errors="replace"))
    except OSError:
        return False


def exchange_outcome(turns, vq):
    """-> (state, detail). state: survived | refuted | contested | unchecked. vq(path, text) -> bool verifies a quote."""
    if not turns:
        return "unchecked", "no exchange ran"
    for t in turns:  # a verified withdrawal by the advocate ends it, whatever else was said
        if t["role"] == "advocate" and t.get("response") == "WITHDRAW" and vq(t.get("quote_path"), t.get("quote_text")):
            return "refuted", f"advocate withdrew with verified code (round {t['round']})"
    last_c = next((t for t in reversed(turns) if t["role"] == "critic"), None)
    last_a = next((t for t in reversed(turns) if t["role"] == "advocate"), None)
    if last_c["verdict"] == "AGREE":
        return "survived", f"critic agreed (round {last_c['round']})"
    if last_c["verdict"] == "DISAGREE_EVIDENCE" and vq(last_c.get("quote_path"), last_c.get("quote_text")):
        answered = last_a and last_a["round"] >= last_c["round"] and last_a.get("response") == "MAINTAIN" and vq(last_a.get("quote_path"), last_a.get("quote_text"))
        return ("contested", "critic's verified evidence was answered with verified code") if answered else ("refuted", "critic quoted verified code; no verified answer")
    why = "critic's concern has no code" if last_c["verdict"] == "DISAGREE_CONCERN" else "critic's quote did not verify"
    return "contested", why


def decide(run, tree, o):
    judges = run["judges"]; n = len(judges)
    decs = {name: {d["candidate_id"]: d for d in j["decisions"]} for name, j in judges.items()}
    vq = lambda p, t: verify_quote(tree, p, t)
    pub, dropped, problems, evalc = [], [], [], []
    for c in run["candidates"]:
        cid = c["candidate_id"]
        kv = sum(1 for d in decs.values() if cid in d and d[cid]["verdict"] == "keep")
        label = LABELS.get(c.get("finding_class"), "")
        rec = {"candidate_id": cid, "path": c["path"], "line": c["line"], "title": c["title"], "votes": f"{kv}/{n}", "label": label.strip(": ")}
        ev = {k: c.get(k) for k in ("candidate_id", "path", "line", "title", "body", "scenario", "evidence")} | {"kept": kv > 0, "published": False}
        evalc.append(ev)
        if kv == 0:
            dropped.append({"candidate_id": cid, "reason": "no judge kept it"}); continue
        flags, drop = [], None
        cl = run.get("claims", {}).get(cid)
        if cl is None: flags.append("claims not verified")
        else:
            for k in cl["claims"]:
                ok = vq(k.get("evidence_path"), k.get("evidence_quote"))
                if k["status"] == "refuted" and ok: drop = f"claim refuted by verified code: {norm(k['claim'])[:100]}"
                elif k["status"] == "refuted": flags.append("a refuted claim had no verified quote")
                elif k["status"] == "unverifiable": flags.append(f"unverifiable claim: {norm(k['claim'])[:80]}")
        state, detail = exchange_outcome(run.get("exchanges", {}).get(cid), vq)
        if state == "refuted" and not drop: drop = detail
        elif state == "contested": flags.append("contested: " + detail)
        elif state == "unchecked": flags.append("not adversarially checked")
        if c.get("cross_file") and not c.get("neighbor_edge_ids"): flags.append("cross-file claim without a traced edge")
        if drop:
            dropped.append({"candidate_id": cid, "reason": drop}); continue
        if kv >= o["assert_votes"] and not flags:
            pub.append(rec | {"mode": "assert", "body": label + c["body"], "why": f"{kv}/{n} judges, critic agreed, claims checked"})
            continue
        q = (run.get("rewrites", {}).get(cid) or {}).get("question_text", "")
        if not norm(q).endswith("?"):
            problems.append({"candidate_id": cid, "problem": "needs a question form but the rewrite is missing or not a question", "flags": flags}); continue
        pub.append(rec | {"mode": "question", "body": label + q, "why": "; ".join(flags) if flags else f"only {kv}/{n} judges kept it"})
    cut = 0
    if o["max_comments"] is not None and len(pub) > o["max_comments"]:
        keep = sorted(pub, key=lambda r: (r["mode"] != "assert", -int(r["votes"].split("/")[0]), r["path"], r["line"]))[:o["max_comments"]]
        kept_ids = {r["candidate_id"] for r in keep}
        for r in pub:
            if r["candidate_id"] not in kept_ids: dropped.append({"candidate_id": r["candidate_id"], "reason": "over the safety cap"})
        cut = len(pub) - len(keep); pub = keep
    pub.sort(key=lambda r: (r["path"], r["line"]))
    pubids = {r["candidate_id"] for r in pub}
    for ev in evalc: ev["published"] = ev["candidate_id"] in pubids
    funnel = {"candidates": len(run["candidates"]), "kept_by_a_judge": sum(1 for e in evalc if e["kept"]),
              "dropped_by_evidence": sum(1 for d in dropped if d["reason"] not in ("no judge kept it", "over the safety cap")),
              "published": len(pub), "assertions": sum(1 for r in pub if r["mode"] == "assert"), "questions": sum(1 for r in pub if r["mode"] == "question"),
              "cut_by_safety_cap": cut, "problems": len(problems)}
    return {"publish": pub, "dropped": dropped, "problems": problems, "eval_candidates": evalc, "funnel": funnel}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True); ap.add_argument("--tree-root", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--assert-votes", type=int, default=2); ap.add_argument("--max-comments", type=int, default=30)
    ap.add_argument("--eval-candidates", help="also write {label: [candidates with kept/published]} for tools/score_fix_eval.py")
    a = ap.parse_args()
    run = json.load(open(a.run)); run = run.get("result", run)
    o = {"assert_votes": a.assert_votes, "max_comments": a.max_comments}
    res = decide(run, a.tree_root, o); res["options"] = o
    Path(a.out).write_text(json.dumps(res, indent=1))
    if a.eval_candidates: Path(a.eval_candidates).write_text(json.dumps({run["label"]: res["eval_candidates"]}, indent=1))
    print(json.dumps(res["funnel"]))
    for p in res["problems"]: print("PROBLEM", p["candidate_id"], p["problem"], file=sys.stderr)


if __name__ == "__main__":
    main()
