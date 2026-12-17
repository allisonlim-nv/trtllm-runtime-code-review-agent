#!/usr/bin/env python3
# Score enrolled PRs → rates.json + ROLLUP.md
"""Compute live-acceptance rates over enrolled posted findings.

Usage:
  python3 -I score.py
  python3 -I score.py --root /path/to/live-acceptance
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

FROZEN_LABELS = (
    "fix_landed",
    "author_agreed_wontfix",
    "author_disputed",
    "ignored_stale",
    "superseded",
    "pending",
)


def die(msg: str, code: int = 2) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def score_pr(pr_dir: Path) -> dict[str, Any]:
    findings = load_json(pr_dir / "findings.json").get("findings", [])
    labels_doc = load_json(pr_dir / "labels.json")
    labels = labels_doc.get("labels", {})
    meta = load_json(pr_dir / "meta.json") if (pr_dir / "meta.json").exists() else {}

    fb_path = pr_dir / "author_feedback.json"
    feedback = {}
    if fb_path.exists():
        feedback = load_json(fb_path).get("feedback", {})

    counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()
    missing = []
    unknown = []
    rows = []
    has_reply = 0
    for f in findings:
        fid = f["finding_id"]
        row = labels.get(fid)
        if not row:
            missing.append(fid)
            lab = "pending"
        else:
            lab = row.get("label", "pending")
        if lab not in FROZEN_LABELS:
            unknown.append((fid, lab))
        counts[lab] += 1

        fb = feedback.get(fid) or {}
        tags = fb.get("tags") if isinstance(fb.get("tags"), list) else []
        for t in tags:
            if t:
                tag_counts[str(t)] += 1
        if fb.get("status") == "has_reply" or fb.get("author_reply_quote"):
            has_reply += 1

        rows.append(
            {
                "finding_id": fid,
                "label": lab,
                "path": f.get("path"),
                "title": f.get("title"),
                "github_comment_id": f.get("github_comment_id"),
                "evidence": (row or {}).get("evidence", ""),
                "author_feedback_status": fb.get("status") or "pending",
                "tags": list(tags),
                "reply_summary": fb.get("reply_summary") or "",
                "author_reply_url": fb.get("author_reply_url") or "",
            }
        )

    posted = len(findings)
    fix = counts["fix_landed"]
    agreed = counts["author_agreed_wontfix"]
    return {
        "owner": meta.get("owner"),
        "repo": meta.get("repo"),
        "number": meta.get("number"),
        "slug": meta.get("slug") or pr_dir.name,
        "html_url": meta.get("html_url"),
        "posted": posted,
        "counts": {k: counts.get(k, 0) for k in FROZEN_LABELS},
        "rates": {
            "fix_landed_per_posted": (fix / posted) if posted else None,
            "accepted_per_posted": ((fix + agreed) / posted) if posted else None,
            "pending_per_posted": (counts["pending"] / posted) if posted else None,
        },
        "author_feedback": {
            "with_reply": has_reply,
            "pending_reply": posted - has_reply,
            "tag_counts": dict(sorted(tag_counts.items())),
        },
        "missing_label_entries": missing,
        "unknown_labels": [{"finding_id": a, "label": b} for a, b in unknown],
        "findings": rows,
    }


def fmt_rate(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x:.1%} ({x:.4f})"


def write_rollup(root: Path, payload: dict[str, Any]) -> str:
    lines = [
        "# Live acceptance rollup",
        "",
        f"**Schema version:** `{payload['schema_version']}`  ",
        f"**Scored at:** {payload['scored_at']}  ",
        f"**Enrolled PRs:** {payload['pr_count']}  ",
        f"**Posted findings:** {payload['totals']['posted']}  ",
        "",
        "## Primary rates",
        "",
        f"- `fix_landed / posted` = **{fmt_rate(payload['totals']['rates']['fix_landed_per_posted'])}**",
        f"- `(fix_landed + author_agreed_wontfix) / posted` = **{fmt_rate(payload['totals']['rates']['accepted_per_posted'])}**",
        f"- `pending` count = **{payload['totals']['counts']['pending']}** "
        f"({fmt_rate(payload['totals']['rates']['pending_per_posted'])})",
        "",
        "## Label counts (all enrolled)",
        "",
        "| Label | Count |",
        "|-------|------:|",
    ]
    for lab in FROZEN_LABELS:
        lines.append(f"| `{lab}` | {payload['totals']['counts'].get(lab, 0)} |")

    # Secondary: author feedback / tags
    af = payload["totals"].get("author_feedback") or {}
    tag_counts = af.get("tag_counts") or {}
    lines += [
        "",
        "## Secondary — author feedback stash",
        "",
        f"- Findings with author reply quote: **{af.get('with_reply', 0)}**",
        f"- Findings still pending a reply stash: **{af.get('pending_reply', 0)}**",
        "",
    ]
    if tag_counts:
        lines += [
            "### Tag frequencies (optional; not primary rates)",
            "",
            "| Tag | Count |",
            "|-----|------:|",
        ]
        for tag, n in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"| `{tag}` | {n} |")
        lines.append("")
    else:
        lines += [
            "### Tag frequencies",
            "",
            "_No tags set yet_ (edit `author_feedback.json` → `tags` after reading quotes).",
            "",
        ]

    lines += ["", "## Per PR", ""]
    if not payload["prs"]:
        lines.append("_No enrolled PRs._")
        lines.append("")
    for pr in payload["prs"]:
        lines.append(
            f"### [{pr['owner']}/{pr['repo']}#{pr['number']}]({pr.get('html_url')})"
        )
        lines.append("")
        lines.append(f"- Posted: {pr['posted']}")
        lines.append(
            f"- fix_landed/posted: {fmt_rate(pr['rates']['fix_landed_per_posted'])}"
        )
        lines.append(
            f"- accepted/posted: {fmt_rate(pr['rates']['accepted_per_posted'])}"
        )
        lines.append(f"- pending: {pr['counts']['pending']}")
        afp = pr.get("author_feedback") or {}
        lines.append(
            f"- author replies stashed: {afp.get('with_reply', 0)}/{pr['posted']}"
        )
        lines.append("")
        lines.append("| Finding | Label | Tags | Reply summary |")
        lines.append("|---------|-------|------|---------------|")
        for row in pr["findings"]:
            title = (row.get("title") or row["finding_id"])[:60]
            tags = ", ".join(f"`{t}`" for t in (row.get("tags") or [])) or "—"
            summary = (row.get("reply_summary") or "—").replace("|", "/")
            lines.append(
                f"| `{row['finding_id']}` — {title} | `{row['label']}` | {tags} | {summary} |"
            )
        lines.append("")

    lines += [
        "## Notes",
        "",
        "- Labels are human/agent judgments in each PR’s `labels.json`.",
        "- Author quotes live in `author_feedback.json` (filled by `refresh.py`).",
        "- Do not invent `fix_landed` without thread or commit evidence.",
        "- Primary labels are frozen at v1; tags are secondary — see `SCHEMA.md`.",
        "",
    ]
    text = "\n".join(lines)
    (root / "ROLLUP.md").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args()
    root = args.root.resolve()
    reg_path = root / "registry.json"
    if not reg_path.exists():
        die(f"missing registry: {reg_path}")
    reg = load_json(reg_path)
    schema = reg.get("schema_version", 1)

    per_pr = []
    for entry in reg.get("prs", []):
        pr_dir = root / entry.get("dir", f"prs/{entry['slug']}")
        if not pr_dir.exists():
            die(f"missing PR dir: {pr_dir}")
        scored = score_pr(pr_dir)
        if scored["unknown_labels"]:
            die(
                f"unknown labels in {pr_dir}: {scored['unknown_labels']} "
                f"(frozen set: {FROZEN_LABELS})"
            )
        per_pr.append(scored)

    totals_counts: Counter[str] = Counter()
    tag_totals: Counter[str] = Counter()
    posted = 0
    with_reply = 0
    for pr in per_pr:
        posted += pr["posted"]
        for k, v in pr["counts"].items():
            totals_counts[k] += v
        af = pr.get("author_feedback") or {}
        with_reply += af.get("with_reply", 0)
        for tag, n in (af.get("tag_counts") or {}).items():
            tag_totals[tag] += n

    fix = totals_counts["fix_landed"]
    agreed = totals_counts["author_agreed_wontfix"]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "schema_version": schema,
        "scored_at": now,
        "pr_count": len(per_pr),
        "totals": {
            "posted": posted,
            "counts": {k: totals_counts.get(k, 0) for k in FROZEN_LABELS},
            "rates": {
                "fix_landed_per_posted": (fix / posted) if posted else None,
                "accepted_per_posted": ((fix + agreed) / posted) if posted else None,
                "pending_per_posted": (totals_counts["pending"] / posted) if posted else None,
            },
            "author_feedback": {
                "with_reply": with_reply,
                "pending_reply": posted - with_reply,
                "tag_counts": dict(sorted(tag_totals.items())),
            },
        },
        "prs": per_pr,
    }

    rates_path = root / "rates.json"
    rates_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    write_rollup(root, payload)

    print(f"posted: {posted}")
    print(f"fix_landed/posted:     {fmt_rate(payload['totals']['rates']['fix_landed_per_posted'])}")
    print(f"accepted/posted:       {fmt_rate(payload['totals']['rates']['accepted_per_posted'])}")
    print(f"pending:               {totals_counts['pending']}")
    print(f"author replies:        {with_reply}/{posted}")
    if tag_totals:
        print(f"tag frequencies:       {dict(tag_totals)}")
    print(f"wrote {rates_path}")
    print(f"wrote {root / 'ROLLUP.md'}")


if __name__ == "__main__":
    main()
