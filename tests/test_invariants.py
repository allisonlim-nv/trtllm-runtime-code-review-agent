"""Executable replacements for the rules that used to live in README/RUNBOOK prose."""
import hashlib, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import severity_policy as sp
from publish_cut import publish_cut
from apply_publish_gates import apply_gates


def test_frozen_files_unchanged():
    """Frozen scorer and v18 prompts must never be edited (pre-registration).

    Labeled GT fixtures live in the Project store only and are not frozen in-repo.
    """
    lines = (ROOT / "tests/frozen.sha256").read_text().splitlines()
    assert len(lines) >= 8
    for line in lines:
        digest, name = line.split(None, 1)
        assert hashlib.sha256((ROOT / name.strip()).read_bytes()).hexdigest() == digest, f"frozen file edited: {name}"


def test_publish_cut_formula():
    assert [publish_cut(n) for n in (0, 249, 250, 500, 1000)] == [8, 8, 9, 10, 12]


def test_severity_ceiling_by_class():
    assert sp.MAX_PRIORITY["bug"] == "P1" and sp.MAX_PRIORITY["latent_bug"] == "P1"
    for c in ("hardening", "test_gap", "docs"):
        assert sp.MAX_PRIORITY[c] == "P2"
    assert set(sp.MAX_PRIORITY) == set(sp.FINDING_CLASSES)


def test_gate_demotes_over_ceiling():
    cands = [{"candidate_id": "a", "finding_class": "test_gap"}]
    dec = [{"candidate_id": "a", "verdict": "keep", "priority": "P0", "rank": 1,
            "finding_class": "test_gap", "confidence": "latent", "impact_today": False}]
    assert apply_gates(cands, dec)["publish"][0]["priority"] == "P2"


def _prompt_files():
    return [p for d in ("production", "isolated") for p in (ROOT / "prompts" / d).glob("*") if p.is_file()]


def test_prompt_enums_match_code():
    """Every prompt that lists finding_class values must list exactly the code's enum."""
    for p in _prompt_files():
        m = re.search(r"finding_class \(([a-z_|]+)\)", p.read_text())
        if m:
            assert tuple(m.group(1).split("|")) == sp.FINDING_CLASSES, p.name
        m = re.search(r"confidence \(([a-z_|]+)\)", p.read_text())
        if m:
            assert tuple(m.group(1).split("|")) == sp.CONFIDENCES, p.name


def test_shared_prompts_identical():
    for f in ("prompt.txt", "judge.txt"):
        assert (ROOT / "prompts/production" / f).read_bytes() == (ROOT / "prompts/isolated" / f).read_bytes()


def test_review_reader_is_read_only_with_hook():
    text = (ROOT / ".claude/agents/review-reader.md").read_text()
    assert re.search(r"^tools: Read, Grep, Glob$", text, re.M)
    assert "restrict_reads.py" in text and "PreToolUse" in text


def test_smoke_regression():
    subprocess.run(["bash", str(ROOT / "tools/smoke_publish_gates.sh")], check=True, capture_output=True)


def test_build_live_pr_imports_under_isolated_mode():
    """Tools are run with `python3 -I` (no script dir on sys.path); imports must still resolve."""
    r = subprocess.run([sys.executable, "-I", str(ROOT / "tools/build_live_pr.py")], capture_output=True, text=True)
    assert "ModuleNotFoundError" not in r.stderr and "ImportError" not in r.stderr, r.stderr
