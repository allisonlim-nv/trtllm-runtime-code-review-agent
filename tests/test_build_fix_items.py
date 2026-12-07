"""build_fix_items.analyze_pr / assemble on a fake GitHub client (no network)."""
import json, sys, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_fix_items as F

OLD = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=100)).strftime("%Y-%m-%dT%H:%M:%SZ")
FIXD = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
R = "o/r"
PATCH = "@@ -10,3 +10,4 @@ def f():\n     a = 1\n-    b = n > cap\n+    b = n >= cap\n     return b"
CMT = "@@ -10,2 +10,2 @@\n-    # old note\n+    # new note"


class Fake:
    def __init__(self, d): self.d = d
    def api(self, path, paginate=False):
        key = path.split("?")[0]
        if key not in self.d: raise RuntimeError("404 " + key)
        return self.d[key]


def pr(n, merged=OLD, user="alice", head="h" * 40, title="t", body=""):
    return {"merged_at": merged, "head": {"sha": head}, "user": {"login": user}, "number": n, "title": title, "body": body, "html_url": f"u/{n}", "merge_commit_sha": f"m{n}"}


def base(n=1, files=None, extra=None):
    files = files or [{"filename": "a.py", "additions": 40, "deletions": 20, "patch": PATCH}]
    d = {f"repos/{R}/pulls/{n}": pr(n), f"repos/{R}/pulls/{n}/files": files, f"repos/{R}/issues/{n}/timeline": [],
         f"repos/{R}/pulls/{n}/comments": [], f"repos/{R}/pulls/{n}/commits": []}
    d.update(extra or {}); return Fake(d)


O = {"window_days": 60, "proximity": 10, "max_patch_lines": 300, "min_control_diff_lines": 50, "post_merge": True, "trusted": []}
xref = lambda n: {"event": "cross-referenced", "source": {"issue": {"number": n, "pull_request": {}, "repository_url": f"https://api/repos/{R}"}}}


def test_post_merge_fix_and_revert_tiers():
    for title, tier in (("Fix off-by-one at cap", "post_merge_fix"), ("Revert \"add a\"", "revert")):
        c = base(extra={f"repos/{R}/issues/1/timeline": [xref(2)], f"repos/{R}/pulls/2": pr(2, FIXD, title=title),
                        f"repos/{R}/pulls/2/files": [{"filename": "a.py", "patch": PATCH}, {"filename": "other.py", "patch": PATCH}]})
        r = F.analyze_pr(c, R, 1, O)
        assert [e["item"]["tier"] for e in r["entries"]] == [tier] and r["control"] is None
        assert "other.py" not in r["entries"][0]["item"]["_diff"] and "n >= cap" in r["entries"][0]["item"]["_diff"]


def test_overlapping_later_pr_without_fix_wording_blocks_control_and_is_not_an_item():
    c = base(extra={f"repos/{R}/issues/1/timeline": [xref(2)], f"repos/{R}/pulls/2": pr(2, FIXD, title="Add feature"),
                    f"repos/{R}/pulls/2/files": [{"filename": "a.py", "patch": PATCH}]})
    r = F.analyze_pr(c, R, 1, {**O, "strict_controls": True})
    assert r["entries"] == [] and r["control"] is None and any("no fix wording" in s["reason"] for s in r["skipped"])
    assert F.analyze_pr(c, R, 1, O)["control"] is not None


def test_fix_outside_window_or_before_merge_or_other_files_is_ignored():
    for merged, fname in (("2000-01-01T00:00:00Z", "a.py"), (FIXD, "unrelated.py")):
        c = base(extra={f"repos/{R}/issues/1/timeline": [xref(2)], f"repos/{R}/pulls/2": pr(2, merged, title="Fix bug"),
                        f"repos/{R}/pulls/2/files": [{"filename": fname, "patch": PATCH}]})
        r = F.analyze_pr(c, R, 1, O)
        assert r["entries"] == [] and r["control"] is not None  # quiet => control


def test_in_pr_change_needs_human_non_author_comment_then_nearby_later_edit():
    cm = lambda **k: {"id": 7, "user": {"login": "bob", "type": "User"}, "path": "a.py", "original_commit_id": "c1", "original_line": 11, **k}
    ex = {f"repos/{R}/pulls/1/commits": [{"sha": "c1"}, {"sha": "c2"}, {"sha": "c3"}],
          f"repos/{R}/commits/c2": {"parents": [1], "files": [{"filename": "a.py", "patch": "@@ -200,1 +200,1 @@\n-x\n+y"}]},
          f"repos/{R}/commits/c3": {"parents": [1], "files": [{"filename": "a.py", "patch": PATCH}]}}
    r = F.analyze_pr(base(extra={**ex, f"repos/{R}/pulls/1/comments": [cm()]}), R, 1, O)
    e = r["entries"][0]; assert e["snapshot_sha"] == "c1" and e["item"]["fix_sha"] == "c3" and e["item"]["reviewer_comment_ids"] == [7]
    assert r["control"] is None
    for bad in (cm(user={"login": "bot[bot]", "type": "Bot"}), cm(user={"login": "alice", "type": "User"})):  # bot, or the PR author
        assert F.analyze_pr(base(extra={**ex, f"repos/{R}/pulls/1/comments": [bad]}), R, 1, O)["entries"] == []


def test_comment_only_fix_is_skipped_and_controls_need_age_and_size():
    assert F.comment_only(F.as_diff([("a.py", CMT)])) and not F.comment_only(F.as_diff([("a.py", PATCH)]))
    young = base(); young.d[f"repos/{R}/pulls/1"] = pr(1, (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert F.analyze_pr(young, R, 1, O)["control"] is None
    tiny = base(files=[{"filename": "a.py", "additions": 1, "deletions": 0, "patch": PATCH}])
    assert F.analyze_pr(tiny, R, 1, O)["control"] is None
    assert F.analyze_pr(base(), R, 1, O)["control"]["kind"] == "control"


def test_assemble_output_feeds_the_grading_input_builder(tmp_path):
    c = base(extra={f"repos/{R}/issues/1/timeline": [xref(2)], f"repos/{R}/pulls/2": pr(2, FIXD, title="Fix off-by-one"),
                    f"repos/{R}/pulls/2/files": [{"filename": "a.py", "patch": PATCH}]})
    spec = F.assemble([F.analyze_pr(c, R, 1, O), F.analyze_pr(base(2), R, 2, O) if False else {"entries": [], "skipped": [], "signals": 0, "control": {"label": "pr9", "pr": 9, "snapshot_sha": "x", "kind": "control", "control_basis": "q"}}], tmp_path)
    (tmp_path / "items.json").write_text(json.dumps(spec))
    import build_fix_grading_inputs as B
    assert all(p["split"] in ("tuning", "heldout") for p in spec["prs"])
    chunks = B.build(tmp_path / "items.json", {"pr1": [{"candidate_id": "c", "path": "a.py", "line": 11, "title": "t", "body": "b"}]}, split="all")
    assert len(chunks) == 1 and "n >= cap" in chunks[0]["prs"][0]["items"][0]["fix_patch"]


def test_post_merge_signal_is_off_by_default_and_does_not_block_control_unless_strict():
    c = base(extra={f"repos/{R}/issues/1/timeline": [xref(2)], f"repos/{R}/pulls/2": pr(2, FIXD, title="Fix off-by-one"),
                    f"repos/{R}/pulls/2/files": [{"filename": "a.py", "patch": PATCH}]})
    r = F.analyze_pr(c, R, 1, {**O, "post_merge": False, "strict_controls": True})
    assert r["entries"] == [] and r["control"] is None and any("signal is off" in s["reason"] for s in r["skipped"])
    r = F.analyze_pr(c, R, 1, {**O, "post_merge": False})
    assert r["entries"] == [] and r["control"] is not None


def _trusted_setup(body="this can overflow when n == cap", edit=True, replies=False):
    cm = {"id": 7, "user": {"login": "MikeIovine", "type": "User"}, "path": "a.py", "original_commit_id": "c1", "original_line": 11,
          "body": body, "diff_hunk": "@@ -10,3 +10,3 @@\n a", **({"in_reply_to_id": 3} if replies else {})}
    ex = {f"repos/{R}/pulls/1/commits": [{"sha": "c1"}, {"sha": "c2"}], f"repos/{R}/pulls/1/comments": [cm],
          f"repos/{R}/commits/c2": {"parents": [1], "files": [{"filename": "a.py", "patch": PATCH if edit else "@@ -200,1 +200,1 @@\n-x\n+y"}]}}
    return base(extra=ex)


def test_trusted_reviewer_comment_is_an_item_even_without_an_edit():
    r = F.analyze_pr(_trusted_setup(edit=False), R, 1, {**O, "trusted": ["mikeiovine"]})
    it = r["entries"][0]["item"]
    assert it["tier"] == "trusted_comment" and it["reviewer_comment"]["body"].startswith("this can overflow") and it["_diff"] is None
    assert r["control"] is None  # a PR with a trusted comment is never a control


def test_trusted_comment_with_a_nearby_edit_carries_both_comment_and_patch():
    it = F.analyze_pr(_trusted_setup(edit=True), R, 1, {**O, "trusted": ["mikeiovine"]})["entries"][0]["item"]
    assert it["reviewer_comment"] and "n >= cap" in it["_diff"] and it["fix_sha"] == "c2"


def test_non_trusted_reviewer_without_edit_and_replies_are_ignored():
    assert F.analyze_pr(_trusted_setup(edit=False), R, 1, O)["entries"] == []          # not in the trusted list, no edit
    assert F.analyze_pr(_trusted_setup(replies=True), R, 1, {**O, "trusted": ["mikeiovine"]})["entries"] == []  # thread reply


def test_split_is_stable_per_pr_and_roughly_proportional():
    o = {"heldout_pct": 25, "split_salt": "s"}
    assert all(F.split_of(n, o) == F.split_of(n, o) for n in range(50))
    assert 150 < sum(F.split_of(n, o) == "heldout" for n in range(1000)) < 350


def test_force_pushed_trusted_comment_is_recovered_as_comment_only_item():
    t = _trusted_setup(edit=False)
    t.d[f"repos/{R}/pulls/1/comments"][0]["original_commit_id"] = "gone"        # not in the PR's commit list any more
    t.d[f"repos/{R}/commits/gone"] = {"parents": [1], "files": []}              # but GitHub still serves it
    r = F.analyze_pr(t, R, 1, {**O, "trusted": ["mikeiovine"]})
    e = r["entries"][0]; assert e["snapshot_sha"] == "gone" and e["item"]["snapshot_orphaned"] and e["item"]["_diff"] is None
    t2 = _trusted_setup(edit=False); t2.d[f"repos/{R}/pulls/1/comments"][0]["original_commit_id"] = "lost"   # not fetchable: skipped with a reason
    r2 = F.analyze_pr(t2, R, 1, {**O, "trusted": ["mikeiovine"]})
    assert r2["entries"] == [] and any("no longer fetchable" in x["reason"] for x in r2["skipped"])


def test_force_pushed_comment_from_untrusted_reviewer_is_still_skipped():
    t = _trusted_setup(edit=False)
    t.d[f"repos/{R}/pulls/1/comments"][0]["original_commit_id"] = "gone"; t.d[f"repos/{R}/commits/gone"] = {"parents": [1], "files": []}
    assert F.analyze_pr(t, R, 1, O)["entries"] == []
