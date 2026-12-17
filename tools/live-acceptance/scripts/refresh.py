#!/usr/bin/env python3
# Read-only GitHub refresh for enrolled PRs (gh api). Never posts.
"""Pull review-comment threads for enrolled live-acceptance PRs.

Requires authenticated `gh` (device-flow or token). Read-only: no posts.

Usage:
  python3 -I refresh.py              # all enrolled PRs
  python3 -I refresh.py --slug OWNER__REPO__NNNNN
  python3 -I refresh.py --pr OWNER/REPO#NNNNN
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PR_RE = re.compile(
    r"(?:https?://github\.com/)?(?P<owner>[^/\s#]+)/(?P<repo>[^/\s#]+)"
    r"(?:/pull/|#)(?P<n>\d+)",
    re.I,
)


def die(msg: str, code: int = 2) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def gh_json(args: list[str]) -> Any:
    cmd = ["gh", "api"] + args
    try:
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        die("`gh` not found on PATH; install GitHub CLI or skip refresh")
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        die(f"gh api failed ({proc.returncode}): {err}")
    if not proc.stdout.strip():
        return None
    return json.loads(proc.stdout)


def paginate(path: str, paginate: bool = True) -> list[Any]:
    args = [path, "--paginate"] if paginate else [path]
    data = gh_json(args)
    if data is None:
        return []
    if isinstance(data, list):
        return data
    return [data]


def load_registry(root: Path) -> dict[str, Any]:
    path = root / "registry.json"
    if not path.exists():
        die(f"missing registry: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def select_entries(
    reg: dict[str, Any], slug: str | None, pr: str | None
) -> list[dict[str, Any]]:
    prs = reg.get("prs", [])
    if slug:
        out = [p for p in prs if p.get("slug") == slug]
        if not out:
            die(f"slug not in registry: {slug}")
        return out
    if pr:
        m = PR_RE.search(pr.strip())
        if not m:
            die(f"unrecognized --pr: {pr!r}")
        owner, repo, n = m.group("owner"), m.group("repo"), int(m.group("n"))
        out = [
            p
            for p in prs
            if p.get("owner") == owner and p.get("repo") == repo and p.get("number") == n
        ]
        if not out:
            die(f"PR not enrolled: {owner}/{repo}#{n}")
        return out
    if not prs:
        die("registry has no enrolled PRs")
    return prs


def index_by_id(comments: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(c.get("id")): c for c in comments if c.get("id") is not None}


def build_threads(
    findings: list[dict[str, Any]],
    comments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id = index_by_id(comments)
    # Map root id -> replies (in-reply-to)
    children: dict[str, list[dict[str, Any]]] = {}
    for c in comments:
        parent = c.get("in_reply_to_id")
        if parent is None:
            continue
        children.setdefault(str(parent), []).append(c)

    threads = []
    for f in findings:
        cid = str(f.get("github_comment_id") or "")
        root = by_id.get(cid)
        replies = sorted(
            children.get(cid, []),
            key=lambda x: x.get("created_at") or "",
        )
        threads.append(
            {
                "finding_id": f.get("finding_id"),
                "github_comment_id": cid,
                "found_in_api": root is not None,
                "root": summarize_comment(root) if root else None,
                "replies": [summarize_comment(r) for r in replies],
                "reply_count": len(replies),
                "authors": sorted(
                    {
                        u
                        for u in (
                            [(root or {}).get("user", {}).get("login")]
                            if root
                            else []
                        )
                        + [r.get("user", {}).get("login") for r in replies]
                        if u
                    }
                ),
            }
        )
    return threads


def summarize_comment(c: dict[str, Any] | None) -> dict[str, Any] | None:
    if not c:
        return None
    body = c.get("body") or ""
    return {
        "id": str(c.get("id")),
        "user": (c.get("user") or {}).get("login"),
        "created_at": c.get("created_at"),
        "updated_at": c.get("updated_at"),
        "path": c.get("path"),
        "line": c.get("line") or c.get("original_line"),
        "in_reply_to_id": (
            str(c["in_reply_to_id"]) if c.get("in_reply_to_id") is not None else None
        ),
        "body_preview": body[:500],
        "body_len": len(body),
        "html_url": c.get("html_url"),
    }


def empty_feedback_row() -> dict[str, Any]:
    return {
        "author_reply_quote": "",
        "author_reply_url": "",
        "author_reply_comment_id": "",
        "author_login": "",
        "reply_summary": "",
        "tags": [],
        "status": "pending",
        "fetched_at": "",
    }


def first_author_reply(
    comments: list[dict[str, Any]],
    root_comment_id: str,
    poster: str | None,
) -> dict[str, Any] | None:
    """First chronological reply not from the harness poster."""
    replies = [
        c
        for c in comments
        if str(c.get("in_reply_to_id") or "") == str(root_comment_id)
    ]
    replies.sort(key=lambda x: x.get("created_at") or "")
    for c in replies:
        login = (c.get("user") or {}).get("login")
        if not login:
            continue
        if poster and login == poster:
            continue
        body = (c.get("body") or "").strip()
        if not body:
            continue
        return c
    return None


def build_author_feedback(
    findings: list[dict[str, Any]],
    comments: list[dict[str, Any]],
    poster: str | None,
    prev: dict[str, Any] | None,
    fetched_at: str,
) -> dict[str, Any]:
    """Stash author quotes; preserve human reply_summary / tags on re-refresh."""
    prev_map = (prev or {}).get("feedback", {}) if prev else {}
    feedback: dict[str, Any] = {}
    for f in findings:
        fid = f["finding_id"]
        cid = str(f.get("github_comment_id") or "")
        row = empty_feedback_row()
        old = prev_map.get(fid) or {}
        # Preserve human fields
        if old.get("reply_summary"):
            row["reply_summary"] = old["reply_summary"]
        if isinstance(old.get("tags"), list) and old["tags"]:
            row["tags"] = list(old["tags"])

        reply = first_author_reply(comments, cid, poster) if cid else None
        if reply:
            body = reply.get("body") or ""
            row["author_reply_quote"] = body
            row["author_reply_url"] = reply.get("html_url") or ""
            row["author_reply_comment_id"] = str(reply.get("id") or "")
            row["author_login"] = (reply.get("user") or {}).get("login") or ""
            row["status"] = "has_reply"
            row["fetched_at"] = fetched_at
        else:
            row["status"] = "pending"
            row["fetched_at"] = fetched_at
        feedback[fid] = row
    return {
        "schema_version": 1,
        "updated_at": fetched_at,
        "feedback": feedback,
    }


def suggest_from_thread(thread: dict[str, Any], poster: str | None) -> str | None:
    """Heuristic only — never auto-writes labels. Printed as hint."""
    replies = thread.get("replies") or []
    if not replies:
        return None
    author_replies = [
        r
        for r in replies
        if r.get("user") and r.get("user") != poster
    ]
    if not author_replies:
        return None
    text = " ".join((r.get("body_preview") or "").lower() for r in author_replies)
    if any(
        k in text
        for k in (
            "fixed",
            "addressed",
            "done in",
            "pushed a fix",
            "good catch",
            "you're right",
            "you are right",
        )
    ) and any(k in text for k in ("commit", "fix", "pushed", "updated", "landed")):
        return "possible fix_landed (verify manually)"
    if any(
        k in text
        for k in (
            "won't fix",
            "wont fix",
            "out of scope",
            "follow-up",
            "follow up",
            "agree",
            "fair point",
        )
    ):
        return "possible author_agreed_wontfix (verify manually)"
    if any(
        k in text
        for k in (
            "disagree",
            "incorrect",
            "not a bug",
            "intentional",
            "by design",
            "false positive",
        )
    ):
        return "possible author_disputed (verify manually)"
    return "author replied (label manually)"


def refresh_one(root: Path, entry: dict[str, Any]) -> None:
    owner = entry["owner"]
    repo = entry["repo"]
    n = entry["number"]
    slug = entry["slug"]
    pr_dir = root / "prs" / slug
    findings_path = pr_dir / "findings.json"
    meta_path = pr_dir / "meta.json"
    if not findings_path.exists():
        die(f"missing findings: {findings_path}")

    findings_doc = json.loads(findings_path.read_text(encoding="utf-8"))
    findings = findings_doc.get("findings", [])
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    print(f"refreshing {owner}/{repo}#{n} …")
    comments = paginate(f"repos/{owner}/{repo}/pulls/{n}/comments")

    # Timeline is optional (needs Accept header for some events)
    timeline: list[Any] = []
    proc = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{owner}/{repo}/issues/{n}/timeline",
            "--paginate",
            "-H",
            "Accept: application/vnd.github+json",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        data = json.loads(proc.stdout)
        timeline = data if isinstance(data, list) else [data]
    else:
        print(f"  note: timeline fetch skipped/failed ({proc.returncode})")

    threads = build_threads(findings, comments)
    poster = None
    for t in threads:
        root_c = t.get("root") or {}
        if root_c.get("user"):
            poster = root_c["user"]
            break

    hints = []
    for t in threads:
        hint = suggest_from_thread(t, poster)
        if hint:
            hints.append({"finding_id": t["finding_id"], "hint": hint})

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cache = {
        "schema_version": meta.get("schema_version", 1),
        "fetched_at": now,
        "owner": owner,
        "repo": repo,
        "number": n,
        "api": {
            "pull_comments_path": f"repos/{owner}/{repo}/pulls/{n}/comments",
            "issue_timeline_path": f"repos/{owner}/{repo}/issues/{n}/timeline",
            "comment_count": len(comments),
            "timeline_event_count": len(timeline),
        },
        "poster_guess": poster,
        "threads": threads,
        "label_hints": hints,
        "timeline_summary": summarize_timeline(timeline),
    }
    out = pr_dir / "thread_cache.json"
    out.write_text(json.dumps(cache, indent=2) + "\n", encoding="utf-8")
    print(f"  comments: {len(comments)}  threads matched: "
          f"{sum(1 for t in threads if t['found_in_api'])}/{len(threads)}")
    print(f"  wrote {out}")

    fb_path = pr_dir / "author_feedback.json"
    prev_fb = None
    if fb_path.exists():
        prev_fb = json.loads(fb_path.read_text(encoding="utf-8"))
    fb_doc = build_author_feedback(findings, comments, poster, prev_fb, now)
    fb_path.write_text(json.dumps(fb_doc, indent=2) + "\n", encoding="utf-8")
    n_reply = sum(
        1 for row in fb_doc["feedback"].values() if row.get("status") == "has_reply"
    )
    print(f"  wrote {fb_path} ({n_reply}/{len(findings)} with author replies)")

    if hints:
        print("  hints (not applied — edit labels.json manually):")
        for h in hints:
            print(f"    - {h['finding_id']}: {h['hint']}")
    else:
        print("  no author-reply hints; leave labels pending unless you have evidence")


def summarize_timeline(events: list[Any]) -> list[dict[str, Any]]:
    out = []
    for e in events:
        if not isinstance(e, dict):
            continue
        et = e.get("event")
        if et not in {
            "committed",
            "commented",
            "reviewed",
            "closed",
            "reopened",
            "merged",
            "head_ref_force_pushed",
        }:
            continue
        out.append(
            {
                "event": et,
                "created_at": e.get("created_at") or e.get("submitted_at"),
                "actor": (e.get("actor") or e.get("user") or {}).get("login"),
                "sha": (e.get("sha") or (e.get("commit_id"))),
            }
        )
    return out[-50:]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--slug", help="prs/<slug> only")
    ap.add_argument("--pr", help="owner/repo#N or URL")
    args = ap.parse_args()
    root = args.root.resolve()
    reg = load_registry(root)
    entries = select_entries(reg, args.slug, args.pr)
    for entry in entries:
        refresh_one(root, entry)


if __name__ == "__main__":
    main()
