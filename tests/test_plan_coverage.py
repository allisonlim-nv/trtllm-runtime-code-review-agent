"""Plan coverage: hunk parsing (Python) and the coverage function embedded in workflows/run_live_trust.js (run with macOS JavaScriptCore via osascript).
There is no Node here, so the JS tests skip where osascript is unavailable."""
import json, re, shutil, subprocess, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import hunks as H

DIFF = """# PR 1 at commit abc
# base def

=== FILE: a.py (modified) ===
@@ -10,3 +10,4 @@ def f(x):
     a = 1
-    b = 2
+    b = 3
+    c = 4
@@ -40,2 +41,2 @@ class K:
-    old
+    new

=== FILE: img.png (modified) ===
[no textual patch]

=== FILE: new.py (added) ===
@@ -0,0 +1,2 @@
+x = 1
+y = 2
"""


def test_parse_hunks_ids_ranges_counts_and_no_patch_files():
    hs = H.parse_hunks(DIFF)
    assert [h["id"] for h in hs] == ["H1", "H2", "H3", "H4"]
    assert (hs[0]["path"], hs[0]["new_start"], hs[0]["new_end"], hs[0]["add"], hs[0]["del"], hs[0]["context"]) == ("a.py", 10, 13, 2, 1, "def f(x):")
    assert (hs[1]["new_start"], hs[1]["add"], hs[1]["del"]) == (41, 1, 1)
    assert hs[2]["note"] == "no textual patch" and hs[2]["add"] == 0
    assert hs[3]["status"] == "added" and hs[3]["add"] == 2
    assert hs[0]["text"].startswith("=== FILE: a.py (modified) ===\n@@ -10,3")
    idx = H.render_index(hs)
    assert "H1  a.py  new 10-13  +2 -1  | def f(x):" in idx and "[no textual patch]" in idx and "- new.py (added) +2 -0" in idx


JXA = shutil.which("osascript")


def run_cov(hunks, plan, max_lines):
    src = (ROOT / "workflows/run_live_trust.js").read_text()
    block = re.search(r"// BEGIN coverage.*?// END coverage", src, re.S).group(0)
    code = block + f"\nJSON.stringify(checkCoverage({json.dumps(hunks)}, {json.dumps(plan)}, {max_lines}))"
    r = subprocess.run([JXA, "-l", "JavaScript", "-e", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def hk(i, path="a.py", n=10): return {"id": f"H{i}", "path": path, "add": n, "del": 0}
def unit(uid, ids): return {"unit_id": uid, "title": uid, "hunk_ids": ids, "follow_paths": [], "questions": [], "brief": "b"}


@pytest.mark.skipif(not JXA, reason="needs osascript (JavaScriptCore)")
def test_every_hunk_is_covered_and_orphans_get_fallback_units_per_file():
    hs = [hk(1), hk(2), hk(3, "b.py"), hk(4, "b.py")]
    r = run_cov(hs, {"units": [unit("core", ["H1", "H3"])]}, 600)
    covered = sorted({i for u in r["units"] for i in u["hunk_ids"]})
    assert covered == ["H1", "H2", "H3", "H4"]
    assert r["report"]["orphan_hunks"] == ["H2", "H4"] and r["report"]["plan_units"] == 1 and r["report"]["fallback_units"] == 2
    assert {u["origin"] for u in r["units"] if u["unit_id"].startswith("orphan_")} == {"fallback"}


@pytest.mark.skipif(not JXA, reason="needs osascript (JavaScriptCore)")
def test_planner_failure_falls_back_to_per_file_units():
    r = run_cov([hk(1), hk(2, "b.py")], None, 600)
    assert r["report"]["fallback_units"] == 2 and r["report"]["plan_units"] == 0 and r["report"]["orphan_hunks"] == ["H1", "H2"]


@pytest.mark.skipif(not JXA, reason="needs osascript (JavaScriptCore)")
def test_unknown_ids_dropped_duplicates_allowed_and_ids_made_unique():
    hs = [hk(1), hk(2)]
    r = run_cov(hs, {"units": [unit("u", ["H1", "H9", "H1"]), unit("u", ["H1", "H2"]), unit("empty", ["H77"])]}, 600)
    assert r["report"]["unknown_hunk_ids"] == [{"unit": "u", "id": "H9"}, {"unit": "empty", "id": "H77"}]
    assert [u["hunk_ids"] for u in r["units"]] == [["H1"], ["H1", "H2"]]            # the all-unknown unit is dropped; H1 deduped inside a unit
    assert len({u["unit_id"] for u in r["units"]}) == 2 and r["report"]["hunks_in_several_units"] == 1


@pytest.mark.skipif(not JXA, reason="needs osascript (JavaScriptCore)")
def test_oversize_units_split_at_hunk_boundaries_and_single_big_hunk_is_reported():
    hs = [hk(1, n=400), hk(2, n=400), hk(3, n=400), hk(4, n=5000, path="b.py")]
    r = run_cov(hs, {"units": [unit("big", ["H1", "H2", "H3"]), unit("huge", ["H4"])]}, 600)
    parts = [u["hunk_ids"] for u in r["units"] if u["unit_id"].startswith("big_p")]
    assert parts == [["H1"], ["H2"], ["H3"]] and r["report"]["split_units"] == ["big"]
    assert r["report"]["oversize_single_hunks"] == ["H4"]


@pytest.mark.skipif(not JXA, reason="needs osascript (JavaScriptCore)")
def test_all_workflow_scripts_parse():
    """Syntax check without running: the script body is compiled as an async function with the workflow globals."""
    for f in ("run_live_trust.js", "fix_grading.js", "run_live_isolated.js"):
        src = (ROOT / "workflows" / f).read_text().replace("export const meta", "const meta", 1)
        code = ("const AF = Object.getPrototypeOf(async function(){}).constructor;\n"
                f"AF('args','agent','parallel','pipeline','phase','log','budget', {json.dumps(src)}); 'ok'")
        r = subprocess.run([JXA, "-l", "JavaScript", "-e", code], capture_output=True, text=True)
        assert r.returncode == 0 and "ok" in r.stdout, f"{f}: {r.stderr[:300]}"
