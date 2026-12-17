#!/usr/bin/env python3
# Isolated intake: enroll a PR into the live-acceptance registry.
"""Enroll a PR for live-acceptance scoring.

Default (Allison path): only a PR URL or number — fetches review comments
via read-only `gh` and builds findings.json.

Usage:
  python3 -I enroll.py --pr https://github.com/OWNER/REPO/pull/NNNNN

  python3 -I enroll.py --pr OWNER/REPO#NNNNN [--author LOGIN]

  python3 -I enroll.py --pr NNNNN --owner OWNER --repo REPO

Optional overrides (skip GitHub fetch when provided):
  --posting /path/to/POSTING.md [--comments /path/to/COMMENTS.md]
  --findings /path/to/findings.json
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
SCHEMA_VERSION = 1

PR_RE = re.compile(
    r"(?:https?://github\.com/)?(?P<owner>[^/\s#]+)/(?P<repo>[^/\s#]+)"
    r"(?:/pull/|#)(?P<n>\d+)",
    re.I,
)
SHORT_RE = re.compile(r"^(?P<n>\d+)$")

# One posted item: path:line then title / candidate / comment fields (no DOTALL).
ITEM_RE = re.compile(
    r"^(\d+)\.\s+`(?P<path>[^`]+):(?P<line>\d+)`[^\n]*\n"
    r"\s*-\s*\*\*title:\*\*\s*(?P<title>[^\n]+)\n"
    r"\s*-\s*\*\*candidate:\*\*\s*`(?P<candidate>[^`]+)`\n"
    r"\s*-\s*\*\*comment:\*\*[^\n]*`(?P<comment_id>\d+)`",
    re.M,
)
REVIEW_RE = re.compile(
    r"\*\*Review id:\*\*\s*`(?P<rid>\d+)`|"
    r"\*\*Review:\*\*\s*https://github\.com/[^/]+/[^/]+/pull/\d+#pullrequestreview-(?P<rid2>\d+)",
)

# Harness posts (POSTING history) prefix bodies with this markdown marker.
HARNESS_BODY_MARKER = "**[question]**"
HARNESS_MARKER_RE = re.compile(
    r"^\s*" + re.escape(HARNESS_BODY_MARKER),
    re.I,
)


def die(msg: str, code: int = 2) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def parse_pr(args: argparse.Namespace) -> tuple[str, str, int]:
    raw = args.pr.strip()
    m = PR_RE.search(raw)
    if m:
        return m.group("owner"), m.group("repo"), int(m.group("n"))
    if SHORT_RE.match(raw):
        if not args.owner or not args.repo:
            die("bare PR number requires --owner and --repo")
        return args.owner, args.repo, int(raw)
    die(f"unrecognized --pr value: {raw!r}")


def pr_dir_name(owner: str, repo: str, n: int) -> str:
    return f"{owner}__{repo}__{n}"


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
        die("`gh` not found on PATH; install GitHub CLI or pass --posting / --findings")
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        die(f"gh api failed ({proc.returncode}): {err}")
    if not proc.stdout.strip():
        return None
    return json.loads(proc.stdout)


def paginate(path: str) -> list[Any]:
    data = gh_json([path, "--paginate"])
    if data is None:
        return []
    if isinstance(data, list):
        return data
    return [data]


def has_harness_marker(body: str | None) -> bool:
    return bool(HARNESS_MARKER_RE.match(body or ""))


def title_from_body(body: str) -> str:
    text = HARNESS_MARKER_RE.sub("", body or "", count=1).strip()
    if not text:
        return "(no title)"
    first = text.splitlines()[0].strip()
    # Drop leading markdown bold/italic wrappers used as a short title line.
    first = re.sub(r"^\*+|\*+$", "", first).strip()
    if len(first) > 120:
        return first[:117] + "..."
    return first or "(no title)"


def comment_to_finding(c: dict[str, Any], *, marked: bool) -> dict[str, Any]:
    cid = str(c.get("id"))
    body = c.get("body") or ""
    line = c.get("line")
    if line is None:
        line = c.get("original_line")
    review_id = c.get("pull_request_review_id")
    return {
        "finding_id": f"gh-{cid}",
        "path": (c.get("path") or "").strip() or "(unknown)",
        "line": int(line) if line is not None else 0,
        "title": title_from_body(body),
        "github_comment_id": cid,
        "github_review_id": str(review_id) if review_id is not None else "",
        "author_login": ((c.get("user") or {}).get("login") or ""),
        "kind": "question" if marked else "review_comment",
        "source": "github",
        "html_url": c.get("html_url") or "",
    }


def select_enroll_comments(
    comments: list[dict[str, Any]],
    author: str | None,
) -> tuple[list[dict[str, Any]], str]:
    """Pick top-level review comments for enrollment.

    Filter (documented in README / SCHEMA):
      1. Top-level only (skip in_reply_to threads).
      2. Optional --author login narrows to that poster.
      3. If any remaining body starts with the harness marker
         ``**[question]**`` (POSTING history), keep only those.
      4. Otherwise keep all remaining top-level comments; labels narrow later.
    """
    tops = [c for c in comments if c.get("in_reply_to_id") is None]
    if author:
        want = author.lower()
        tops = [
            c
            for c in tops
            if ((c.get("user") or {}).get("login") or "").lower() == want
        ]
        scope = f"author:{author}"
    else:
        scope = "all_authors"

    marked = [c for c in tops if has_harness_marker(c.get("body"))]
    if marked:
        return marked, f"{scope}+harness_marker"
    return tops, f"{scope}+all_top_level"


def fetch_findings_from_github(
    owner: str,
    repo: str,
    n: int,
    author: str | None,
) -> tuple[list[dict[str, Any]], list[str], str]:
    """Read-only: pull review comments and reviews; never posts."""
    comments = paginate(f"repos/{owner}/{repo}/pulls/{n}/comments")
    # Also pull reviews (read-only). Review ids on findings come from each
    # comment's pull_request_review_id; this call confirms review access.
    paginate(f"repos/{owner}/{repo}/pulls/{n}/reviews")

    selected, filter_mode = select_enroll_comments(comments, author)
    findings: list[dict[str, Any]] = []
    review_ids: list[str] = []
    seen_fid: set[str] = set()
    for c in selected:
        marked = has_harness_marker(c.get("body"))
        row = comment_to_finding(c, marked=marked)
        if row["finding_id"] in seen_fid:
            continue
        seen_fid.add(row["finding_id"])
        findings.append(row)
        rid = row.get("github_review_id") or ""
        if rid and rid not in review_ids:
            review_ids.append(rid)

    findings.sort(key=lambda f: int(f.get("github_comment_id") or 0))
    return findings, review_ids, filter_mode


def parse_posting(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    text = path.read_text(encoding="utf-8")
    review_ids: list[str] = []
    for m in REVIEW_RE.finditer(text):
        rid = m.group("rid") or m.group("rid2")
        if rid and rid not in review_ids:
            review_ids.append(rid)

    findings: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in ITEM_RE.finditer(text):
        fid = m.group("candidate").strip()
        if fid in seen:
            continue
        seen.add(fid)
        findings.append(
            {
                "finding_id": fid,
                "path": m.group("path").strip(),
                "line": int(m.group("line")),
                "title": m.group("title").strip(),
                "github_comment_id": m.group("comment_id"),
                "kind": "question",
                "source": "posting",
            }
        )
    return findings, review_ids


def load_findings_json(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "findings" in data:
        data = data["findings"]
    if not isinstance(data, list):
        die(f"--findings must be a list or {{findings: [...]}}: {path}")
    out = []
    for i, row in enumerate(data):
        if "finding_id" not in row:
            die(f"findings[{i}] missing finding_id")
        out.append(row)
    return out


def default_labels(findings: list[dict[str, Any]]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    labels = {}
    for f in findings:
        labels[f["finding_id"]] = {
            "label": "pending",
            "evidence": "",
            "labeled_by": "enroll",
            "labeled_at": now,
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": now,
        "labels": labels,
    }


def default_author_feedback(findings: list[dict[str, Any]]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    feedback = {}
    for f in findings:
        feedback[f["finding_id"]] = {
            "author_reply_quote": "",
            "author_reply_url": "",
            "author_reply_comment_id": "",
            "author_login": "",
            "reply_summary": "",
            "tags": [],
            "status": "pending",
            "fetched_at": "",
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": now,
        "feedback": feedback,
    }


def load_registry(root: Path) -> dict[str, Any]:
    path = root / "registry.json"
    if not path.exists():
        return {
            "schema_version": SCHEMA_VERSION,
            "updated_at": None,
            "prs": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pr", required=True, help="URL, owner/repo#N, or bare number")
    ap.add_argument("--owner", help="required with bare PR number")
    ap.add_argument("--repo", help="required with bare PR number")
    ap.add_argument(
        "--author",
        help="optional GitHub login; when fetching from gh, only that author's "
        "top-level review comments (still prefers harness marker when present)",
    )
    ap.add_argument(
        "--posting",
        type=Path,
        help="optional POSTING.md override (skips gh fetch)",
    )
    ap.add_argument("--comments", type=Path, help="optional COMMENTS.md (recorded only)")
    ap.add_argument(
        "--findings",
        type=Path,
        help="optional pre-built findings.json override (skips gh fetch)",
    )
    ap.add_argument(
        "--review-id",
        action="append",
        default=[],
        dest="review_ids",
        help="GitHub pullrequestreview id (repeatable)",
    )
    ap.add_argument("--force", action="store_true", help="overwrite existing enrollment")
    ap.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="live-acceptance root (default: script parent)",
    )
    args = ap.parse_args()

    root = args.root.resolve()
    owner, repo, n = parse_pr(args)
    slug = pr_dir_name(owner, repo, n)
    pr_path = root / "prs" / slug

    if pr_path.exists() and not args.force:
        die(f"already enrolled: {pr_path} (use --force to overwrite findings/labels)")

    findings: list[dict[str, Any]] = []
    review_ids = list(args.review_ids)
    findings_source = "github"
    filter_mode = None
    if args.findings:
        findings = load_findings_json(args.findings)
        findings_source = "findings_file"
    elif args.posting:
        findings, parsed_reviews = parse_posting(args.posting)
        findings_source = "posting"
        for rid in parsed_reviews:
            if rid not in review_ids:
                review_ids.append(rid)
    else:
        findings, fetched_reviews, filter_mode = fetch_findings_from_github(
            owner, repo, n, args.author
        )
        findings_source = "github"
        for rid in fetched_reviews:
            if rid not in review_ids:
                review_ids.append(rid)

    if not findings:
        if findings_source == "github":
            hint = (
                f" (filter={filter_mode}; try --author LOGIN, or pass "
                "--posting / --findings)"
            )
            die(f"no review comments to enroll from {owner}/{repo}#{n}{hint}")
        die("no findings parsed; check --posting / --findings")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {
        "schema_version": SCHEMA_VERSION,
        "owner": owner,
        "repo": repo,
        "number": n,
        "html_url": f"https://github.com/{owner}/{repo}/pull/{n}",
        "slug": slug,
        "enrolled_at": now,
        "review_ids": review_ids,
        "findings_source": findings_source,
        "filter_mode": filter_mode,
        "artifacts": {
            "posting": str(args.posting.resolve()) if args.posting else None,
            "comments": str(args.comments.resolve()) if args.comments else None,
            "findings_source": str(args.findings.resolve()) if args.findings else None,
            "author_filter": args.author,
        },
        "posted_count": len(findings),
    }

    findings_doc = {
        "schema_version": SCHEMA_VERSION,
        "pr": f"{owner}/{repo}#{n}",
        "updated_at": now,
        "findings": findings,
    }
    labels_doc = default_labels(findings)

    save_json(pr_path / "meta.json", meta)
    save_json(pr_path / "findings.json", findings_doc)
    # Preserve existing non-pending labels on --force unless finding is new
    labels_path = pr_path / "labels.json"
    if args.force and labels_path.exists():
        old = json.loads(labels_path.read_text(encoding="utf-8"))
        old_map = old.get("labels", {})
        for fid, row in labels_doc["labels"].items():
            prev = old_map.get(fid)
            if prev and prev.get("label") and prev["label"] != "pending":
                labels_doc["labels"][fid] = prev
        labels_doc["updated_at"] = now
    save_json(labels_path, labels_doc)

    fb_doc = default_author_feedback(findings)
    fb_path = pr_path / "author_feedback.json"
    if args.force and fb_path.exists():
        old_fb = json.loads(fb_path.read_text(encoding="utf-8")).get("feedback", {})
        for fid, row in fb_doc["feedback"].items():
            prev = old_fb.get(fid)
            if not prev:
                continue
            # Keep any previously stashed quote/tags/summary
            if prev.get("author_reply_quote") or prev.get("status") == "has_reply":
                fb_doc["feedback"][fid] = prev
            elif prev.get("reply_summary") or prev.get("tags"):
                row["reply_summary"] = prev.get("reply_summary") or ""
                row["tags"] = list(prev.get("tags") or [])
        fb_doc["updated_at"] = now
    save_json(fb_path, fb_doc)

    reg = load_registry(root)
    reg["schema_version"] = SCHEMA_VERSION
    reg["updated_at"] = now
    entry = {
        "owner": owner,
        "repo": repo,
        "number": n,
        "slug": slug,
        "html_url": meta["html_url"],
        "posted_count": len(findings),
        "dir": f"prs/{slug}",
        "enrolled_at": now,
    }
    others = [
        p
        for p in reg.get("prs", [])
        if not (p.get("owner") == owner and p.get("repo") == repo and p.get("number") == n)
    ]
    others.append(entry)
    others.sort(key=lambda p: (p.get("owner", ""), p.get("repo", ""), p.get("number", 0)))
    reg["prs"] = others
    save_json(root / "registry.json", reg)

    print(f"enrolled {owner}/{repo}#{n}")
    print(f"  dir:      {pr_path}")
    print(f"  source:   {findings_source}" + (f" ({filter_mode})" if filter_mode else ""))
    print(f"  findings: {len(findings)}")
    print(f"  reviews:  {', '.join(review_ids) if review_ids else '(none)'}")
    print("  labels:   all pending (edit labels.json or wait for refresh evidence)")
    print("  feedback: author_feedback.json stubs (refresh fills quotes)")


if __name__ == "__main__":
    main()
