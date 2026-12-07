#!/usr/bin/env python3
"""Paired comparison of two harness configs on the same PRs.

Usage: python3 -I tools/compare_fix_eval.py --a report_a.json --b report_b.json [--seed 0] [--n 5000]
Inputs are --json-out reports of score_fix_eval.py, each graded on the same items.json (candidates differ per config).
Reports B minus A for (1) published recall per item and (2) published comments per control PR and per fix PR, each with a 95% bootstrap
interval that resamples PRs (items of one PR move together). If the interval contains 0 the configs are not distinguishable on this
data; say so, do not pick a winner. Fix-based ground truth cannot measure precision, so a recall gain with more control-PR comments is
a trade-off, not a win.
"""
import argparse, collections, json, random


def by_label(item_hits):
    d = collections.defaultdict(dict)
    for k, v in item_hits.items():
        d[k.split("/", 1)[0]][k] = v
    return d


def boot(values, seed, n):
    """values: [per-PR (sum_b - sum_a, count)] for recall, or [per-PR diff] for means. Returns (point, lo, hi)."""
    rng = random.Random(seed); m = len(values)
    if m < 2:
        return None
    f = lambda vs: sum(v[0] for v in vs) / max(sum(v[1] for v in vs), 1)
    pt = f(values); ds = sorted(f([values[rng.randrange(m)] for _ in range(m)]) for _ in range(n))
    return pt, ds[int(0.025 * n)], ds[int(0.975 * n) - 1]


def compare(a, b, seed=0, n=5000):
    ha, hb = by_label(a["item_hits"]), by_label(b["item_hits"])
    labels = sorted(set(ha) & set(hb)); out = {"prs_compared": len(labels), "only_in_a": sorted(set(ha) - set(hb)), "only_in_b": sorted(set(hb) - set(ha))}
    vals = []
    for l in labels:
        ks = sorted(set(ha[l]) & set(hb[l]))
        if ks: vals.append((sum(hb[l][k] for k in ks) - sum(ha[l][k] for k in ks), len(ks)))
    out["items_compared"] = sum(v[1] for v in vals)
    out["recall_diff_b_minus_a"] = boot(vals, seed, n)
    for grp in ("control", "fix"):
        pa, pb = a["published_by_pr"][grp], b["published_by_pr"][grp]
        ls = sorted(set(pa) & set(pb)); out[f"published_per_{grp}_pr_diff_b_minus_a"] = boot([(pb[l] - pa[l], 1) for l in ls], seed, n)
    return out


def fmt(r):
    L = [f"PRs compared {r['prs_compared']}, items compared {r['items_compared']}"]
    if r["only_in_a"] or r["only_in_b"]:
        L.append(f"WARNING: PR sets differ (only in A: {r['only_in_a']}, only in B: {r['only_in_b']}); unmatched PRs are ignored")
    for k, lab in (("recall_diff_b_minus_a", "published recall"), ("published_per_control_pr_diff_b_minus_a", "published comments per control PR"), ("published_per_fix_pr_diff_b_minus_a", "published comments per fix PR")):
        v = r[k]
        if not v: L.append(f"{lab}: too few PRs for an interval"); continue
        pt, lo, hi = v
        L.append(f"{lab}, B minus A: {pt:+.3f}  95% CI [{lo:+.3f}, {hi:+.3f}]  " + ("not distinguishable from 0" if lo <= 0 <= hi else "interval excludes 0"))
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--a", required=True); ap.add_argument("--b", required=True)
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--n", type=int, default=5000)
    x = ap.parse_args()
    print(fmt(compare(json.load(open(x.a)), json.load(open(x.b)), x.seed, x.n)))


if __name__ == "__main__":
    main()
