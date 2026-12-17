"""Unit tests for live-acceptance enroll comment selection (no live gh)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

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


def test_harness_marker_detection():
    assert E.has_harness_marker("**[question]** Does this leak?")
    assert E.has_harness_marker("  **[question]** spaced")
    assert not E.has_harness_marker("plain review comment")
    assert not E.has_harness_marker("question: no marker")


def test_select_prefers_harness_marker_when_present():
    comments = [
        _c(1, "ordinary nit", user="alice"),
        _c(2, "**[question]** Real finding?", user="alice"),
        _c(3, "**[question]** Another?", user="bob"),
        _c(4, "reply", user="carol", reply_to=2),
    ]
    selected, mode = E.select_enroll_comments(comments, author=None)
    assert mode == "all_authors+harness_marker"
    assert [c["id"] for c in selected] == [2, 3]


def test_select_falls_back_to_all_top_level_without_marker():
    comments = [
        _c(1, "nit from bot", user="bot"),
        _c(2, "human note", user="alice"),
        _c(3, "reply only", user="alice", reply_to=1),
    ]
    selected, mode = E.select_enroll_comments(comments, author=None)
    assert mode == "all_authors+all_top_level"
    assert [c["id"] for c in selected] == [1, 2]


def test_select_author_filter_then_marker():
    comments = [
        _c(1, "**[question]** from alice", user="alice"),
        _c(2, "**[question]** from bob", user="bob"),
        _c(3, "unmarked alice", user="alice"),
    ]
    selected, mode = E.select_enroll_comments(comments, author="alice")
    assert mode == "author:alice+harness_marker"
    assert [c["id"] for c in selected] == [1]


def test_select_author_without_marker_keeps_that_authors_tops():
    comments = [
        _c(1, "alice a", user="alice"),
        _c(2, "bob b", user="bob"),
        _c(3, "alice reply", user="alice", reply_to=2),
    ]
    selected, mode = E.select_enroll_comments(comments, author="Alice")
    assert mode == "author:Alice+all_top_level"
    assert [c["id"] for c in selected] == [1]


def test_comment_to_finding_strips_marker_for_title():
    row = E.comment_to_finding(
        _c(42, "**[question]**\nCan this race?\n\nMore detail."),
        marked=True,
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
