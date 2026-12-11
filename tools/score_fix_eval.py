#!/usr/bin/env python3
"""Score the fix-patch eval: recall against fixes people implemented, plus negative-control comment volume.

Usage: python3 -I tools/score_fix_eval.py --items items.json --candidates candidates.json --grades grades_patch.json
       [--grades-comment grades_comment.json] [--split tuning|heldout|all] [--release] [--json-out report.json] [--seed 0]
grades*.json = output of workflows/fix_grading.js: {"outputs": {"<chunk><a|b>": {"grades": [{label,item_id,match_type,candidate_ids,...}]}}}
An item with a fix patch is scored from the patch-mode grades; an item with only a trusted reviewer comment from the comment-mode grades.
Items with both are the grader audit: the two modes grade the same defect from independent evidence, and their disagreement rate is
reported (high disagreement means the grader, not the harness, is the noisy part). Use the report to compare configs (compare_fix_eval.py),
not as an absolute score. --split defaults to tuning; heldout needs --release so it is scored once, deliberately.

Reads as a lower bound, not precision: an unmatched comment is unknown (the author may have ignored a real issue).
Recall is reported lenient (either grader matched) and strict (both graders matched), for exact and exact+partial, with a
bootstrap interval over fix PRs. Controls are PRs with no later fix; every published comment there is unvalidated noise
candidates for a human to read, and comments-per-PR is the number to watch against the fix PRs.
"""
import argparse, json, random, statistics, collections, sys
from pathlib import Path

# python3 -I drops the script dir from sys.path in some environments
sys.path.insert(0, str(Path(__file__).resolve().parent))

STAGES = ("never raised", "raised, not kept", "kept, cut off", "published")


def load_grades(path):
    out = json.load(open(path))["outputs"]
    by = collections.defaultdict(dict)  # (label,item_id) -> {grader: grade}
    for key, o in out.items():
        for g in o["grades"]:
            by[(g["label"], g["item_id"])][key[-1]] = g
    return by


def matched(grade, levels):
    return grade["match_type"] in levels


def item_hit(gs, levels, mode):
    """gs = {grader: grade}. lenient: any grader matched; strict: all graders present matched and at least two graders."""
    flags = [matched(g, levels) for g in gs.values()]
    if not flags:
        return None
    return any(flags) if mode == "lenient" else (len(flags) >= 2 and all(flags))


def stage(gs, cands):
    ids = {c for g in gs.values() if g["match_type"] != "none" for c in g["candidate_ids"]}
    cs = [c for c in cands if c["candidate_id"] in ids]
    if not cs:
        return STAGES[0]
    if not any(c.get("kept") or c.get("published") for c in cs):
        return STAGES[1]
    return STAGES[3] if any(c.get("published") for c in cs) else STAGES[2]


def published_hit(gs, cands, levels, mode):
    """Hit counting only matches that were actually published (the comments a PR author would see)."""
    pub = {c["candidate_id"] for c in cands if c.get("published")}
    flags = [any(c in pub for c in g["candidate_ids"]) and matched(g, levels) for g in gs.values()]
    if not flags:
        return None
    return any(flags) if mode == "lenient" else (len(flags) >= 2 and all(flags))


def bootstrap(per_pr, seed, n=2000):
    """per_pr: {label: [bool,...]}. Resample PRs; return (lo, hi) of item-level recall."""
    labels = [l for l, v in per_pr.items() if v]
    if len(labels) < 2:
        return None
    rng = random.Random(seed); vals = []
    for _ in range(n):
        s = [x for l in (rng.choice(labels) for _ in labels) for x in per_pr[l]]
        vals.append(sum(s) / len(s))
    vals.sort()
    return vals[int(0.025 * n)], vals[int(0.975 * n) - 1]


def score(items, cands, grades, seed=0, comment_grades=None, split="all"):
    prs = [p for p in items["prs"] if split == "all" or p.get("split", "tuning") == split]
    fix = [p for p in prs if p["kind"] == "fix"]
    ctl = [p for p in prs if p["kind"] == "control"]
    comment_grades = comment_grades or {}
    tier_of, primary, audit, ungraded = {}, {}, [], []
    for p in fix:
        for it in p["fix_items"]:
            k = (p["label"], it["item_id"]); tier_of[k] = it["tier"]
            pg, cg = grades.get(k), comment_grades.get(k)
            src = pg if it.get("fix_patch_file") else cg
            if src: primary[k] = src
            else: ungraded.append(k)
            if it.get("fix_patch_file") and it.get("reviewer_comment") and pg and cg:
                audit.append(k)
    # `excluded` = the grader judged a trusted comment to be a style/naming/docs nit with no concrete problem. Those items leave the recall
    # denominator (a harness is not penalised for missing a nit). Excluded only if every grader that saw it said so; a split is reported.
    graded, excluded, split_excl = {}, [], []
    for k, gs in primary.items():
        keep = {r: g for r, g in gs.items() if g["match_type"] != "excluded"}
        if not keep: excluded.append(k)
        else:
            graded[k] = keep
            if len(keep) < len(gs): split_excl.append(k)
    audit = [k for k in audit if k in graded and all(g["match_type"] != "excluded" for g in comment_grades[k].values())]
    rep = {"split": split, "excluded_items": excluded, "excluded_split_between_graders": split_excl, "graded_items": len(graded), "ungraded_items": ungraded,
           "recall": {}, "stages": {}, "by_tier": {}}
    
    two = [gs for gs in graded.values() if len(gs) >= 2]
    rep["grader_agreement"] = (sum(len({g["match_type"] for g in gs.values()}) == 1 for gs in two) / len(two)) if two else None
    rep["disagreements"] = [{"item": list(k), **{r: g["match_type"] for r, g in gs.items()}} for k, gs in graded.items() if len({g["match_type"] for g in gs.values()}) > 1]
    hit_any = lambda gs: any(g["match_type"] != "none" for g in gs.values())
    dis = [k for k in audit if hit_any(grades[k]) != hit_any(comment_grades[k])]
    rep["mode_audit"] = {"items_with_both": len(audit), "disagree_on_hit": len(dis),
                         "disagreement_rate": (len(dis) / len(audit)) if audit else None,
                         "disagreeing_items": [{"item": list(k), "patch": sorted({g["match_type"] for g in grades[k].values()}), "comment": sorted({g["match_type"] for g in comment_grades[k].values()})} for k in dis]}
    for lv_name, levels in (("exact", {"exact"}), ("exact+partial", {"exact", "partial"})):
        for mode in ("lenient", "strict"):
            for scope in ("raised", "published"):
                per_pr = collections.defaultdict(list)
                for (l, iid), gs in graded.items():
                    h = item_hit(gs, levels, mode) if scope == "raised" else published_hit(gs, cands.get(l, []), levels, mode)
                    if h is not None:
                        per_pr[l].append(h)
                n = sum(len(v) for v in per_pr.values()); k = sum(sum(v) for v in per_pr.values())
                rep["recall"][f"{lv_name}/{mode}/{scope}"] = {"hit": k, "n": n, "recall": k / n if n else None, "ci95_over_prs": bootstrap(per_pr, seed)}
    rep["stages"] = dict(collections.Counter(stage(gs, cands.get(l, [])) for (l, _), gs in graded.items()))
    tiers = collections.defaultdict(list); item_hits = {}
    for (l, iid), gs in graded.items():
        h = published_hit(gs, cands.get(l, []), {"exact", "partial"}, "lenient")
        if h is not None:
            tiers[tier_of[(l, iid)]].append(h); item_hits[f"{l}/{iid}"] = h
    rep["by_tier"] = {t: {"hit": sum(v), "n": len(v)} for t, v in sorted(tiers.items())}
    rep["item_hits"] = item_hits  # published, exact+partial, lenient: the per-item input of compare_fix_eval.py
    pub = lambda l: sum(1 for c in cands.get(l, []) if c.get("published"))
    raised = lambda l: len(cands.get(l, []))
    rep["published_by_pr"] = {"fix": {p["label"]: pub(p["label"]) for p in fix}, "control": {p["label"]: pub(p["label"]) for p in ctl}}
    summ = lambda v: {"n": len(v), "mean": statistics.mean(v), "median": statistics.median(v), "max": max(v), "with_any": sum(1 for x in v if x)} if v else None
    rep["fix_prs"] = {"published_per_pr": summ(list(rep["published_by_pr"]["fix"].values())), "raised_per_pr": summ([raised(p["label"]) for p in fix])}
    rep["controls"] = {"published_per_pr": summ(list(rep["published_by_pr"]["control"].values())), "raised_per_pr": summ([raised(p["label"]) for p in ctl]),
                       "comments": {p["label"]: [{k: c.get(k) for k in ("candidate_id", "path", "line", "title")} for c in cands.get(p["label"], []) if c.get("published")] for p in ctl}}
    return rep


def fmt(r):
    L = []
    L.append(f"excluded as style/nit (not in recall): {len(r['excluded_items'])}" + (f"; graders split on {r['excluded_split_between_graders']}" if r["excluded_split_between_graders"] else ""))
    L.append(f"graded items {r['graded_items']}, ungraded {len(r['ungraded_items'])}" + (f" {r['ungraded_items']}" if r["ungraded_items"] else ""))
    ag = r["grader_agreement"]; L.append("grader agreement on match_type: " + ("n/a (needs 2 graders)" if ag is None else f"{ag:.2f}"))
    L.append("recall (lenient = either grader, strict = both graders; CI = bootstrap over fix PRs)")
    for k, v in r["recall"].items():
        ci = v["ci95_over_prs"]; L.append(f"  {k:34s} {v['hit']}/{v['n']}" + (f" = {v['recall']:.2f}" if v["n"] else "") + (f"  CI [{ci[0]:.2f}, {ci[1]:.2f}]" if ci else "  CI n/a"))
    L.append(f"where matched items stopped: {r['stages']}")
    L.append(f"published recall by tier (exact+partial, lenient): {r['by_tier']}")
    f, c = r["fix_prs"]["published_per_pr"], r["controls"]["published_per_pr"]
    L.append("published comments per PR")
    L.append(f"  fix PRs     : {f}")
    L.append(f"  controls    : {c}")
    if f and c and f["mean"]:
        L.append(f"  control/fix mean ratio: {c['mean'] / f['mean']:.2f}  (a harness that always finds something stays near 1.0)")
    if not c:
        L.append("  WARNING: no control PRs supplied; false-alarm rate is unmeasured")
    for l, cs in r["controls"]["comments"].items():
        for x in cs:
            L.append(f"  control {l}: {x['path']}:{x['line']} {x['title']}  (read by hand: real issue or noise?)")
    m = r["mode_audit"]
    L.append("grader audit (patch vs trusted-comment grading of the same item): " + (f"{m['disagree_on_hit']}/{m['items_with_both']} disagree on hit/miss" if m["items_with_both"] else "no items with both"))
    for d in m["disagreeing_items"]:
        L.append(f"  audit disagreement {d['item']}: patch {d['patch']} vs comment {d['comment']}  (read by hand)")
    if r["disagreements"]:
        L.append(f"grader a/b disagreements: {r['disagreements']}")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", required=True); ap.add_argument("--candidates", required=True); ap.add_argument("--grades", required=True)
    ap.add_argument("--grades-comment"); ap.add_argument("--split", choices=("tuning", "heldout", "all"), default="tuning"); ap.add_argument("--release", action="store_true")
    ap.add_argument("--json-out"); ap.add_argument("--seed", type=int, default=0)
    ap.add_argument(
        "--skip-flag-time-lock",
        action="store_true",
        help="dangerous: allow scoring without flag-time snapshot_sha checks (synthetic fixtures only)",
    )
    a = ap.parse_args()
    if a.split != "tuning" and not a.release:
        raise SystemExit("--split heldout/all needs --release: the held-out set is scored once, at release, not while tuning")
    items = json.load(open(a.items))
    cands = json.load(open(a.candidates))
    if not a.skip_flag_time_lock:
        # Fail closed for pack items that declare snapshot_sha (fix-eval Phase C).
        from flag_time_lock import assert_flag_time_candidates, items_declare_snapshot_sha
        if items_declare_snapshot_sha(items):
            assert_flag_time_candidates(items, cands, require=True)
    rep = score(items, cands, load_grades(a.grades), a.seed, load_grades(a.grades_comment) if a.grades_comment else None, a.split)
    print(fmt(rep))
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(rep, indent=1, default=list))


if __name__ == "__main__":
    main()
