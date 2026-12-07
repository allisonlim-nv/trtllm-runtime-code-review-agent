"""Fix-patch eval: input builder and scorer, on synthetic data in tools/testdata/fix_eval."""
import json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_fix_grading_inputs as B
import score_fix_eval as S

D = ROOT / "tools/testdata/fix_eval"
items = json.load(open(D / "items.json")); cands = json.load(open(D / "candidates.json"))


def test_grader_input_hides_harness_verdict_and_controls():
    chunks = B.build(D / "items.json", cands, chunk_size=3, mode="patch", split="all")
    text = json.dumps(chunks)
    assert len(chunks) == 1 and [p["label"] for p in chunks[0]["prs"]] == ["fixA", "fixB"]  # controls never graded
    for hidden in ("kept", "published", "rank", "priority"):
        assert f'"{hidden}"' not in text
    assert "saved_reported" in text  # fix patch is shown


def test_scorer_recall_stages_and_controls():
    r = S.score(items, cands, S.load_grades(D / "grades.json"))
    assert r["graded_items"] == 2 and r["ungraded_items"] == []
    assert r["recall"]["exact/lenient/raised"]["hit"] == 2
    assert r["recall"]["exact/strict/raised"]["hit"] == 1      # graders split exact/partial on fixA
    assert r["recall"]["exact+partial/strict/raised"]["hit"] == 2
    assert r["recall"]["exact+partial/lenient/published"]["hit"] == 1  # fixB match was kept but not published
    assert r["stages"] == {"published": 1, "kept, cut off": 1}
    assert r["controls"]["published_per_pr"]["mean"] == 0.5
    assert r["controls"]["published_per_pr"]["with_any"] == 1
    assert r["grader_agreement"] == 0.5 and len(r["disagreements"]) == 1


def test_missing_grade_is_reported_not_silently_dropped():
    g = S.load_grades(D / "grades.json")
    g.pop(("fixB", "fixB-1"))
    r = S.score(items, cands, g)
    assert r["ungraded_items"] == [("fixB", "fixB-1")] and r["graded_items"] == 1


def test_cli_runs_under_isolated_mode():
    for cmd in (["tools/build_fix_grading_inputs.py", "--items", str(D / "items.json"), "--candidates", str(D / "candidates.json"), "--out", "/tmp/fix_eval_inputs_test", "--mode", "patch", "--split", "all"],
                ["tools/score_fix_eval.py", "--items", str(D / "items.json"), "--candidates", str(D / "candidates.json"), "--grades", str(D / "grades.json"), "--split", "all", "--release"]):
        r = subprocess.run([sys.executable, "-I", str(ROOT / cmd[0]), *cmd[1:]], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    assert "control/fix mean ratio" in r.stdout


def _grade(label, item, m, ids=()):
    return {"label": label, "item_id": item, "match_type": m, "candidate_ids": list(ids), "evidence": "", "reason": ""}


def _two(*gs):  # same grades from graders a and b
    return {"outputs": {"1a": {"grades": list(gs)}, "1b": {"grades": list(gs)}}}


def test_comment_mode_audit_and_trusted_only_items(tmp_path):
    its = {"prs": [{"label": "p1", "kind": "fix", "split": "tuning", "fix_items": [
        {"item_id": "i1", "tier": "trusted_comment", "fix_patch_file": "x.diff", "reviewer_comment": {"body": "b"}},
        {"item_id": "i2", "tier": "trusted_comment", "reviewer_comment": {"body": "c"}}]}]}
    cs = {"p1": [{"candidate_id": "c1", "kept": True, "published": True}, {"candidate_id": "c2", "kept": True, "published": True}]}
    patch = tmp_path / "p.json"; comm = tmp_path / "c.json"
    patch.write_text(json.dumps(_two(_grade("p1", "i1", "exact", ["c1"]))))
    comm.write_text(json.dumps(_two(_grade("p1", "i1", "none"), _grade("p1", "i2", "partial", ["c2"]))))
    r = S.score(its, cs, S.load_grades(patch), comment_grades=S.load_grades(comm))
    assert r["graded_items"] == 2                       # i1 from patch mode, i2 (no patch) from comment mode
    assert r["mode_audit"]["items_with_both"] == 1 and r["mode_audit"]["disagree_on_hit"] == 1
    assert r["recall"]["exact+partial/lenient/published"]["hit"] == 2


def test_comment_mode_builder_never_shows_the_patch_and_patch_mode_never_shows_the_comment(tmp_path):
    (tmp_path / "x.diff").write_text("PATCHTEXT")
    its = {"prs": [{"label": "p1", "kind": "fix", "split": "tuning", "fix_items": [
        {"item_id": "i1", "tier": "t", "fix_patch_file": "x.diff", "reviewer_comment": {"path": "a", "line": 1, "body": "COMMENTTEXT", "diff_hunk": "h"}}]}]}
    (tmp_path / "items.json").write_text(json.dumps(its))
    pm = json.dumps(B.build(tmp_path / "items.json", {}, mode="patch")); cm = json.dumps(B.build(tmp_path / "items.json", {}, mode="comment"))
    assert "PATCHTEXT" in pm and "COMMENTTEXT" not in pm and "COMMENTTEXT" in cm and "PATCHTEXT" not in cm


def test_split_filter_and_heldout_requires_release():
    its = {"prs": [{"label": "a", "kind": "control", "split": "tuning"}, {"label": "b", "kind": "control", "split": "heldout"}]}
    r = S.score(its, {"a": [], "b": [{"candidate_id": "x", "published": True}]}, {}, split="tuning")
    assert list(r["published_by_pr"]["control"]) == ["a"]
    p = subprocess.run([sys.executable, "-I", str(ROOT / "tools/score_fix_eval.py"), "--items", str(D / "items.json"), "--candidates", str(D / "candidates.json"),
                        "--grades", str(D / "grades.json"), "--split", "heldout"], capture_output=True, text=True)
    assert p.returncode != 0 and "--release" in p.stderr


def test_paired_comparison_reports_interval_and_says_when_indistinguishable():
    import compare_fix_eval as C
    mk = lambda hits, ctl: {"item_hits": hits, "published_by_pr": {"fix": {f"p{i}": 1 for i in range(6)}, "control": ctl}}
    A = mk({f"p{i}/x": i < 2 for i in range(6)}, {"c1": 1, "c2": 1, "c3": 1})
    B2 = mk({f"p{i}/x": i < 5 for i in range(6)}, {"c1": 2, "c2": 2, "c3": 2})
    r = C.compare(A, B2, n=500)
    pt, lo, hi = r["recall_diff_b_minus_a"]
    assert abs(pt - 0.5) < 1e-9 and lo > 0                               # +3 of 6 items, consistently across PRs
    assert r["published_per_control_pr_diff_b_minus_a"][0] == 1          # trade-off visible: more control comments
    same = C.compare(A, A, n=500)["recall_diff_b_minus_a"]
    assert same[0] == 0 and "not distinguishable" in C.fmt(C.compare(A, A, n=500))


def test_style_nits_leave_the_recall_denominator():
    its = {"prs": [{"label": "p1", "kind": "fix", "split": "tuning", "fix_items": [
        {"item_id": "real", "tier": "trusted_comment", "reviewer_comment": {"body": "b"}},
        {"item_id": "nit", "tier": "trusted_comment", "reviewer_comment": {"body": "rename"}},
        {"item_id": "half", "tier": "trusted_comment", "reviewer_comment": {"body": "x"}}]}]}
    cs = {"p1": [{"candidate_id": "c1", "kept": True, "published": True}]}
    g = {"outputs": {"1a": {"grades": [_grade("p1", "real", "exact", ["c1"]), _grade("p1", "nit", "excluded"), _grade("p1", "half", "none")]},
                     "1b": {"grades": [_grade("p1", "real", "exact", ["c1"]), _grade("p1", "nit", "excluded"), _grade("p1", "half", "excluded")]}}}
    f = tmp = Path("/tmp/fix_eval_excl.json"); f.write_text(json.dumps(g))
    r = S.score(its, cs, {}, comment_grades=S.load_grades(f))
    assert r["excluded_items"] == [("p1", "nit")]                      # excluded: removed from recall, not counted as a miss
    assert r["excluded_split_between_graders"] == [("p1", "half")]     # graders split: scored on the grader that did not exclude, flagged
    assert r["graded_items"] == 2 and r["recall"]["exact/lenient/published"]["n"] == 2 and r["recall"]["exact/lenient/published"]["hit"] == 1
    assert "excluded as style/nit (not in recall): 1" in S.fmt(r)
