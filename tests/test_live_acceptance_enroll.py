"""Unit tests for live-acceptance enroll comment selection (no live gh)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENROLL_PATH = ROOT / "tools" / "live-acceptance" / "scripts" / "enroll.py"


def _load_enroll():
    spec = importlib.util.spec_from_file_location("live_acceptance_enroll", ENROLL_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


E = _load_enroll()


def _c(
    cid: int,
    body: str,
    *,
    user: str = "alice",
    path: str = "a.py",
    line: int = 10,
    reply_to=None,
    review_id: int = 99,
):
    return {
        "id": cid,
        "body": body,
        "user": {"login": user},
        "path": path,
        "line": line,
        "in_reply_to_id": reply_to,
        "pull_request_review_id": review_id,
        "html_url": f"https://example.test/c/{cid}",
    }


def test_default_author_constant():
    assert E.DEFAULT_AUTHOR == "allisonlim-nv"


def test_select_keeps_only_author_top_level_ignores_marker():
    comments = [
        _c(1, "ordinary nit", user="allisonlim-nv"),
        _c(2, "**[question]** Real finding?", user="allisonlim-nv"),
        _c(3, "**[question]** Another?", user="bob"),
        _c(4, "reply", user="allisonlim-nv", reply_to=2),
        _c(5, "other unmarked", user="carol"),
    ]
    selected, mode = E.select_enroll_comments(comments, author="allisonlim-nv")
    assert mode == "author:allisonlim-nv+top_level"
    # Marker is not a filter: both of Allison's top-level comments enroll.
    assert [c["id"] for c in selected] == [1, 2]


def test_select_author_is_case_insensitive():
    comments = [
        _c(1, "a", user="AllisonLim-NV"),
        _c(2, "b", user="bob"),
    ]
    selected, mode = E.select_enroll_comments(comments, author="allisonlim-nv")
    assert mode == "author:allisonlim-nv+top_level"
    assert [c["id"] for c in selected] == [1]


def test_select_rejects_empty_author():
    with pytest.raises(SystemExit):
        E.select_enroll_comments([_c(1, "x")], author="")


def test_comment_to_finding_strips_question_prefix_for_title():
    row = E.comment_to_finding(
        _c(42, "**[question]**\nCan this race?\n\nMore detail."),
    )
    assert row["finding_id"] == "gh-42"
    assert row["github_comment_id"] == "42"
    assert row["kind"] == "question"
    assert row["source"] == "github"
    assert row["title"] == "Can this race?"
    assert row["github_review_id"] == "99"


def test_parse_pr_url_and_short():
    class NS:
        pass

    a = NS()
    a.pr = "https://github.com/OWNER/REPO/pull/123"
    a.owner = None
    a.repo = None
    assert E.parse_pr(a) == ("OWNER", "REPO", 123)

    a.pr = "OWNER/REPO#456"
    assert E.parse_pr(a) == ("OWNER", "REPO", 456)

    a.pr = "789"
    a.owner = "o"
    a.repo = "r"
    assert E.parse_pr(a) == ("o", "r", 789)
