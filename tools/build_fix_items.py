#!/usr/bin/env python3
"""Pull fix items (and negative-control PRs) for the fix-patch eval from GitHub. Public GitHub data only; needs `gh` logged in.

Usage: python3 -I tools/build_fix_items.py --out DIR [--trusted-reviewer LOGIN ...] [--include-post-merge] (--prs N [N ...] | --pr-file FILE | --merged-between YYYY-MM-DD YYYY-MM-DD [--limit 50])
       [--repo NVIDIA/TensorRT-LLM] [--window-days 60] [--proximity 10] [--max-patch-lines 300] [--min-control-diff-lines 50]
Writes DIR/items.json (input of build_fix_grading_inputs.py and score_fix_eval.py) and DIR/patches/*.diff.

Default signals (the single cleanest one, plus trusted reviewers):
  in_pr_change     (below)
  trusted_comment  any top-level review comment by a --trusted-reviewer (assumed always correct, no edit required). The item carries
                   the comment text and diff hunk, and also the fix patch when a later PR commit edited nearby lines. Items with both
                   are graded twice (patch mode, comment mode) and the disagreement rate is the grader audit.
Opt-in with --include-post-merge (noisier: file overlap plus title wording only, no proof the PR caused the bug):
  revert           a later merged PR that reverts the PR (title "Revert ...", or body "This reverts"), within the window.
  post_merge_fix   a later merged PR that cross-references the PR, touches a file the PR changed, and has fix wording in its title,
                   within the window. Snapshot = the PR's head at merge. Patch = the follow-up's hunks in the overlapping files.
  in_pr_change     a human (non-author, non-bot) review comment on a commit, then a later PR commit whose hunks land within
                   --proximity lines of the comment's line. Snapshot = the commit the comment was made on. Patch = that commit's hunks.
Controls: PRs merged at least --window-days ago, large enough to review, touching code, with none of the signals above (no trusted comment, no
reviewer-comment-then-edit). Noise on them is judged by reading the published comments. --strict-controls also drops PRs that a later
overlapping PR references. "No later fix" is evidence of quiet, not proof of no bug.
Not pulled: applied suggestion blocks and resolved-thread state (the REST API does not give them cleanly).
A trusted comment on a commit that a force-push removed from the PR is kept (the commit is still fetchable), as a comment-only item
marked snapshot_orphaned. Edit-after-review items from other reviewers need the PR's commit list, so they are skipped in that case.
Comment-only and whitespace-only fixes are skipped (no behavior repaired). Reviewer bots are ignored.
Everything skipped is recorded in items.json under "skipped" with a reason.
"""
import argparse, datetime as dt, hashlib, json, re, subprocess, sys
from pathlib import Path

FIX_RX = re.compile(r"\b(fix(es|ed)?|bug|regression|hotfix|follow-?up|correct(s|ed)?|resolve[sd]?|restore[sd]?|missing|crash|leak|race|deadlock|wrong|incorrect)\b", re.I)
CODE_EXT = (".py", ".cpp", ".cu", ".cc", ".h", ".hpp", ".cuh")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class Gh:
    def api(self, path, paginate=False):
        cmd = ["gh", "api", "-H", "Accept: application/vnd.github+json"] + (["--paginate", "--slurp"] if paginate else []) + [path]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"gh api {path}: {r.stderr.strip()[:200]}")
        d = json.loads(r.stdout)
        return [x for page in d for x in (page if isinstance(page, list) else [page])] if paginate else d


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def is_human(u):
    return bool(u) and u.get("type") != "Bot" and not u.get("login", "").endswith("[bot]")


def hunks(patch):
    """[(old_start, old_len, text)] for each hunk of a file patch (GitHub gives the patch without file headers)."""
    out, cur = [], None
    for ln in (patch or "").split("\n"):
        m = HUNK.match(ln)
        if m:
            cur = [int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1), [ln]]
            out.append(cur)
        elif cur is not None:
            cur[2].append(ln)
    return [(a, b, "\n".join(t)) for a, b, t in out]


def near(h, line, prox):
    a, b, _ = h
    return a <= line + prox and a + max(b, 1) - 1 >= line - prox


def as_diff(files):
    """files = [(path, patch_text)] -> unified diff text."""
    return "".join(f"--- a/{p}\n+++ b/{p}\n{t}\n" for p, t in files)


def nlines(text):
    return sum(1 for l in text.split("\n") if l[:1] in "+-" and not l.startswith(("+++", "---")))


def comment_only(diff):
    """True if every changed line is blank or a comment: such a fix repairs no behavior and makes a poor ground-truth item."""
    ch = [l[1:].strip() for l in diff.split("\n") if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    return bool(ch) and all(not l or l.startswith(("#", "//", "/*", "*", "*/")) for l in ch)


def analyze_pr(c, repo, n, o):
    """Returns {"entries": [...], "skipped": [...], "signals": int, "control": entry|None}. o = options dict."""
    pr = c.api(f"repos/{repo}/pulls/{n}")
    sk = lambda why: {"entries": [], "skipped": [{"pr": n, "reason": why}], "signals": 0, "control": None}
    if not pr.get("merged_at"):
        return sk("not merged")
    merged = ts(pr["merged_at"]); head = pr["head"]["sha"]; author = (pr.get("user") or {}).get("login")
    files = c.api(f"repos/{repo}/pulls/{n}/files?per_page=100", paginate=True)
    mine = {f["filename"] for f in files}
    entries, skipped, signals = [], [], 0

    # post-merge signals: later merged PRs that cross-reference this one
    seen = set(); weak = 0; pm = 0
    timeline = c.api(f"repos/{repo}/issues/{n}/timeline?per_page=100", paginate=True) if (o.get("post_merge") or o.get("strict_controls")) else []  # skipped when unused
    for e in timeline:
        src = (e.get("source") or {}).get("issue") if e.get("event") == "cross-referenced" else None
        if not src or "pull_request" not in src or not str(src.get("repository_url", "")).endswith("/" + repo) or src["number"] in (n, *seen):
            continue
        seen.add(src["number"]); f = c.api(f"repos/{repo}/pulls/{src['number']}")
        if not f.get("merged_at") or not (0 < (ts(f["merged_at"]) - merged).total_seconds() <= o["window_days"] * 86400):
            continue
        ff = c.api(f"repos/{repo}/pulls/{f['number']}/files?per_page=100", paginate=True)
        ov = [(x["filename"], x.get("patch") or "") for x in ff if x["filename"] in mine and x.get("patch")]
        if not ov:
            continue
        pm += 1
        title, body = f.get("title") or "", f.get("body") or ""
        tier = "revert" if re.match(r"\s*revert\b", title, re.I) or "This reverts" in body else "post_merge_fix" if FIX_RX.search(title) else None
        if tier and not o.get("post_merge"):
            weak += 1; skipped.append({"pr": n, "reason": f"later {tier} PR #{f['number']} found but post-merge signal is off (excluded from controls)"}); continue
        if not tier:
            weak += 1; skipped.append({"pr": n, "reason": f"later PR #{f['number']} overlaps files but title has no fix wording (excluded from controls)"}); continue
        d = as_diff(ov)
        if comment_only(d):
            skipped.append({"pr": n, "reason": f"{tier} #{f['number']}: comment/whitespace-only change"}); continue
        if nlines(d) > o["max_patch_lines"]:
            skipped.append({"pr": n, "reason": f"{tier} #{f['number']}: patch {nlines(d)} lines > {o['max_patch_lines']}"}); continue
        entries.append({"label": f"pr{n}", "pr": n, "snapshot_sha": head, "kind": "fix", "_key": f"pr{n}",
                        "item": {"item_id": f"pr{n}-{tier}-{f['number']}", "tier": tier, "fix_pr": f["number"], "fix_sha": f.get("merge_commit_sha"),
                                 "source_url": f.get("html_url"), "_diff": d}})

    # in-PR signal and trusted reviewers: top-level review comments by humans other than the PR author
    trusted = {t.lower() for t in o.get("trusted", [])}
    comments = [x for x in c.api(f"repos/{repo}/pulls/{n}/comments?per_page=100", paginate=True)
                if is_human(x.get("user")) and (x.get("user") or {}).get("login") != author and x.get("path") and x.get("original_commit_id")
                and (x.get("original_line") or x.get("line")) and not x.get("in_reply_to_id")]
    commits = [x["sha"] for x in c.api(f"repos/{repo}/pulls/{n}/commits?per_page=100", paginate=True)]
    cache = {}

    def cfiles(sha):
        if sha not in cache:
            d = c.api(f"repos/{repo}/commits/{sha}")
            cache[sha] = None if len(d.get("parents", [])) > 1 else {f["filename"]: f.get("patch") for f in d.get("files", [])}
        return cache[sha]

    def find_fix(x):
        line = x.get("original_line") or x["line"]
        for sha in commits[commits.index(x["original_commit_id"]) + 1:]:
            hs = [h for h in hunks((cfiles(sha) or {}).get(x["path"])) if near(h, line, o["proximity"])]
            if hs:
                return sha, hs
        return None
    got = {}
    for x in comments:
        o_sha = x["original_commit_id"]; login = (x["user"].get("login") or "").lower()
        is_t = login in trusted and (x.get("body") or "").strip()
        orphan = o_sha not in commits
        if orphan:
            # The PR was force-pushed or rebased, so the commit the reviewer saw is no longer in the PR's commit list. GitHub keeps it,
            # so for a trusted comment it still makes a valid snapshot (comment-only item: no PR commit to pair an edit with).
            if not is_t:
                skipped.append({"pr": n, "reason": f"comment {x['id']}: commit {o_sha[:7]} not in PR (force-push?), reviewer not trusted"}); continue
            try: c.api(f"repos/{repo}/commits/{o_sha}")
            except Exception:
                skipped.append({"pr": n, "reason": f"trusted comment {x['id']}: commit {o_sha[:7]} not in PR and no longer fetchable"}); continue
        fx = None if orphan else find_fix(x)
        if is_t:
            signals += 1
            d = as_diff([(x["path"], "\n".join(h[2] for h in fx[1]))]) if fx else None
            if d and (comment_only(d) or nlines(d) > o["max_patch_lines"]):
                d = None  # keep the trusted comment; drop an unusable patch so patch-mode grading does not see it
            entries.append({"label": f"pr{n}@{o_sha[:7]}", "pr": n, "snapshot_sha": o_sha, "kind": "fix", "_key": f"pr{n}@{o_sha[:7]}",
                            "item": {"item_id": f"pr{n}-trusted-{x['id']}", "tier": "trusted_comment", "reviewer": x["user"]["login"],
                                     "reviewer_comment": {"id": x["id"], "path": x["path"], "line": x.get("original_line") or x["line"], "body": x["body"], "diff_hunk": x.get("diff_hunk")},
                                     "fix_sha": fx[0] if fx else None, "snapshot_orphaned": orphan, "_diff": d}})
        elif fx:
            g = got.setdefault((o_sha, fx[0], x["path"], tuple(h[0] for h in fx[1])), {"hunks": fx[1], "comments": []}); g["comments"].append(x["id"])
    for (o_sha, fsha, path, _), g in got.items():
        signals += 1
        d = as_diff([(path, "\n".join(h[2] for h in g["hunks"]))])
        if comment_only(d):
            skipped.append({"pr": n, "reason": f"in_pr_change {fsha[:7]} {path}: comment/whitespace-only change"}); continue
        if nlines(d) > o["max_patch_lines"]:
            skipped.append({"pr": n, "reason": f"in_pr_change {fsha[:7]}: patch too large"}); continue
        entries.append({"label": f"pr{n}@{o_sha[:7]}", "pr": n, "snapshot_sha": o_sha, "kind": "fix", "_key": f"pr{n}@{o_sha[:7]}",
                        "item": {"item_id": f"pr{n}-inpr-{fsha[:7]}-{path.split('/')[-1]}-{'_'.join(str(h[0]) for h in g['hunks'])}", "tier": "in_pr_change", "fix_sha": fsha, "reviewer_comment_ids": g["comments"], "_diff": d}})

    ctl = None
    code = any(p.endswith(CODE_EXT) for p in mine)
    size = sum(f.get("additions", 0) + f.get("deletions", 0) for f in files)
    age = (dt.datetime.now(dt.timezone.utc) - merged).days
    if signals or entries or (o.get("strict_controls") and (pm or weak)):
        pass  # a reviewer comment or edit flagged it (or, with --strict-controls, a later PR touched its files): not a quiet control
    elif age < o["window_days"]:
        skipped.append({"pr": n, "reason": f"control: merged {age}d ago < window {o['window_days']}d"})
    elif not code or size < o["min_control_diff_lines"]:
        skipped.append({"pr": n, "reason": f"control: no code files or only {size} changed lines"})
    else:
        ctl = {"label": f"pr{n}", "pr": n, "snapshot_sha": head, "kind": "control",
               "control_basis": f"merged {age}d ago; no revert/fix-wording PR, no overlapping cross-referencing PR, and no reviewer-comment-then-edit within {o['window_days']}d; {size} changed lines"}
    return {"entries": entries, "skipped": skipped, "signals": signals, "control": ctl}


def split_of(n, o):
    h = int(hashlib.sha1(f"{o.get('split_salt', 'fix-eval-v1')}:{n}".encode()).hexdigest(), 16) % 100
    return "heldout" if h < o.get("heldout_pct", 25) else "tuning"


def assemble(results, out, o=None):
    o = o or {}
    out = Path(out); (out / "patches").mkdir(parents=True, exist_ok=True)
    prs, byk, skipped = [], {}, []
    for r in results:
        skipped += r["skipped"]
        for e in r["entries"]:
            it = dict(e["item"]); d = it.pop("_diff")
            if d:
                fn = f"patches/{it['item_id']}.diff"; (out / fn).write_text(d); it["fix_patch_file"] = fn
            if e["_key"] not in byk:
                byk[e["_key"]] = {k: v for k, v in e.items() if k not in ("item", "_key")} | {"split": split_of(e["pr"], o), "fix_items": []}; prs.append(byk[e["_key"]])
            byk[e["_key"]]["fix_items"].append(it)
        if r["control"]:
            prs.append({**r["control"], "split": split_of(r["control"]["pr"], o)})
    return {"prs": prs, "skipped": skipped}


def main(argv=None, client=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True); ap.add_argument("--repo", default="NVIDIA/TensorRT-LLM")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--prs", type=int, nargs="+"); g.add_argument("--pr-file"); g.add_argument("--merged-between", nargs=2, metavar=("FROM", "TO"))
    ap.add_argument("--limit", type=int, default=50); ap.add_argument("--window-days", type=int, default=60); ap.add_argument("--proximity", type=int, default=10)
    ap.add_argument("--max-patch-lines", type=int, default=300); ap.add_argument("--min-control-diff-lines", type=int, default=50)
    ap.add_argument("--trusted-reviewer", action="append", default=[], help="GitHub login whose review comments are assumed correct (repeatable)")
    ap.add_argument("--include-post-merge", action="store_true", help="also pull revert / post_merge_fix items (noisier)")
    ap.add_argument("--strict-controls", action="store_true", help="also refuse controls that a later overlapping PR references (shrinks the pool)")
    ap.add_argument("--heldout-pct", type=int, default=25); ap.add_argument("--split-salt", default="fix-eval-v1")
    a = ap.parse_args(argv); c = client or Gh()
    if a.prs: nums = a.prs
    elif a.pr_file: nums = [int(x) for x in Path(a.pr_file).read_text().split()]
    else:
        r = subprocess.run(["gh", "pr", "list", "--repo", a.repo, "--state", "merged", "--search", f"merged:{a.merged_between[0]}..{a.merged_between[1]}", "--limit", str(a.limit), "--json", "number"], capture_output=True, text=True, check=True)
        nums = [x["number"] for x in json.loads(r.stdout)]
    o = {"window_days": a.window_days, "proximity": a.proximity, "max_patch_lines": a.max_patch_lines, "min_control_diff_lines": a.min_control_diff_lines,
         "trusted": a.trusted_reviewer, "post_merge": a.include_post_merge, "strict_controls": a.strict_controls, "heldout_pct": a.heldout_pct, "split_salt": a.split_salt}
    res = []
    for n in nums:
        try: res.append(analyze_pr(c, a.repo, n, o))
        except Exception as e: res.append({"entries": [], "skipped": [{"pr": n, "reason": f"error: {e}"}], "signals": 0, "control": None})
    spec = assemble(res, a.out, o); spec["generated"] = {"repo": a.repo, "options": o, "pulled": dt.date.today().isoformat(), "requested": nums}
    Path(a.out, "items.json").write_text(json.dumps(spec, indent=1))
    k = [p for p in spec["prs"] if p["kind"] == "fix"]
    print(f"{len(k)} fix snapshot(s), {sum(len(p['fix_items']) for p in k)} item(s), {sum(1 for p in spec['prs'] if p['kind'] == 'control')} control(s), {len(spec['skipped'])} skipped -> {a.out}/items.json")
    return spec


if __name__ == "__main__":
    main()
