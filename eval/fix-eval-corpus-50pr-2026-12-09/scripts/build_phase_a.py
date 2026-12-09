#!/usr/bin/env python3
"""Phase A: build fix-eval items.json + patches for 50pr corpus.

Reads gt-export (human_runtime + CodeRabbit, implemented + evidence).
Fetches fix commit patches via `gh api` (read-only). Does NOT write class labels.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO = "NVIDIA/TensorRT-LLM"
SHA_RX = re.compile(r"\b([0-9a-f]{7,40})\b", re.I)
PACK = Path(__file__).resolve().parents[1]
EXPORT = PACK / "gt-export"
SPLIT_SALT = "fix-eval-corpus-50pr-v1"
HELDOUT_PCT = 25
ALLOWED_SOURCES = {"human_runtime", "coderabbit"}


def gh_api(path: str):
    r = subprocess.run(
        ["gh", "api", "-H", "Accept: application/vnd.github+json", path],
        capture_output=True,
        text=True,
    )
    if r.returncode:
        raise RuntimeError(f"gh api {path}: {r.stderr.strip()[:300]}")
    return json.loads(r.stdout)


def split_of(pr: int) -> str:
    h = int(hashlib.sha1(f"{SPLIT_SALT}:{pr}".encode()).hexdigest(), 16) % 100
    return "heldout" if h < HELDOUT_PCT else "tuning"


def as_diff(files: list[tuple[str, str]]) -> str:
    return "".join(f"--- a/{p}\n+++ b/{p}\n{t}\n" for p, t in files if t)


def nlines(text: str) -> int:
    return sum(1 for l in text.split("\n") if l[:1] in "+-" and not l.startswith(("+++", "---")))


def comment_only(diff: str) -> bool:
    ch = [l[1:].strip() for l in diff.split("\n") if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    return bool(ch) and all(not l or l.startswith(("#", "//", "/*", "*", "*/")) for l in ch)


def resolve_sha(prefix: str, commits: list[dict]) -> str | None:
    pref = prefix.lower()
    for c in commits:
        oid = (c.get("oid") or c.get("sha") or "").lower()
        if oid.startswith(pref):
            return oid
    try:
        d = gh_api(f"repos/{REPO}/commits/{prefix}")
        return d["sha"]
    except Exception:
        return None


def commit_diff(sha: str, prefer_path: str | None) -> tuple[str | None, str | None]:
    try:
        d = gh_api(f"repos/{REPO}/commits/{sha}")
    except Exception as e:
        return None, str(e)
    files = d.get("files") or []

    def pick_path(path: str):
        return [(f["filename"], f["patch"]) for f in files if f.get("filename") == path and f.get("patch")]

    picked = pick_path(prefer_path) if prefer_path else []
    if not picked:
        code = [
            (f["filename"], f["patch"])
            for f in files
            if f.get("patch")
            and (f.get("filename") or "").endswith((".py", ".cpp", ".cu", ".cc", ".h", ".hpp", ".cuh"))
        ]
        if prefer_path and code:
            base = prefer_path.rsplit("/", 1)[-1]
            near = [(p, t) for p, t in code if base in p or p.endswith(base)]
            picked = near or code[:3]
        else:
            picked = code[:5]
    if not picked:
        any_p = [(f["filename"], f["patch"]) for f in files if f.get("patch")]
        picked = any_p[:3]
    if not picked:
        return None, f"no usable patches (files_in_api={len(files)})"
    diff = as_diff(picked)
    if not (diff or "").strip():
        return None, "empty diff text"
    if comment_only(diff):
        return None, "comment/whitespace-only"
    if nlines(diff) > 300:
        diff = as_diff(picked[:1])
        if nlines(diff) > 300:
            return None, f"patch too large ({nlines(diff)} lines)"
    return diff, None


def reviewer_comment_from_raw(raw: dict, comment_ids: list[int] | None) -> dict | None:
    if not comment_ids:
        return None
    want = set(int(x) for x in comment_ids if x is not None)
    for c in raw.get("review_comments_rest") or []:
        if c.get("id") in want:
            return {
                "id": c["id"],
                "path": c.get("path"),
                "line": c.get("original_line") or c.get("line"),
                "body": c.get("body"),
                "diff_hunk": c.get("diff_hunk"),
                "user": (c.get("user") or {}),
            }
    for t in raw.get("review_threads") or []:
        comments = t.get("comments")
        nodes = comments.get("nodes") if isinstance(comments, dict) else comments
        for c in nodes or []:
            cid = c.get("databaseId") or c.get("id")
            if cid in want:
                return {
                    "id": cid,
                    "path": t.get("path") or c.get("path"),
                    "line": c.get("original_line") or c.get("line"),
                    "body": c.get("body"),
                    "diff_hunk": c.get("diff_hunk"),
                    "user": (c.get("author") or c.get("user") or {}),
                }
    return None


def main():
    export = json.load(open(EXPORT / "items.json"))
    raw_by_snap = {}
    for p in (EXPORT / "raw").glob("nv-pr*.json"):
        d = json.load(open(p))
        raw_by_snap[d["snap_id"]] = d

    snaps = sorted(raw_by_snap.keys())
    impl = [
        i
        for i in export["all_issues"]
        if i.get("implemented") == "yes"
        and (i.get("implementation_evidence") or "").strip()
        and i.get("source") in ALLOWED_SOURCES
        and i.get("snap_id") in raw_by_snap
    ]

    snap_lines = [
        "# fix-eval-corpus-50pr SNAP_LIST — Phase A",
        "# evidence_label=RECONSTRUCTED_PUBLIC_PR  gt_definition=implemented_fix_landed",
        f"# sources=human_runtime,coderabbit  n_implemented={len(impl)}  n_snaps={len(snaps)}",
        "# NO class labels in Phase A freeze",
        "# seed10 + 40 new independent PRs; split_salt=fix-eval-corpus-50pr-v1",
    ]
    by_pr_count = defaultdict(int)
    for i in impl:
        by_pr_count[i["snap_id"]] += 1
    for s in snaps:
        snap_lines.append(f"{s}\timplemented_gt={by_pr_count.get(s, 0)}\thead={raw_by_snap[s]['head_sha']}")
    (PACK / "SNAP_LIST.txt").write_text("\n".join(snap_lines) + "\n")

    patches_dir = PACK / "gt" / "patches"
    patches_dir.mkdir(parents=True, exist_ok=True)

    groups: dict[tuple[int, str], dict] = {}
    index = []
    skipped = []
    sha_cache = {}
    diff_cache = {}

    for i_num, iss in enumerate(sorted(impl, key=lambda x: (x["pr"], x["issue_id"]))):
        snap = iss["snap_id"]
        raw = raw_by_snap[snap]
        pr = iss["pr"]
        commits = raw.get("commits") or []
        ev = iss["implementation_evidence"]
        prefixes = SHA_RX.findall(ev)
        fix_sha = None
        for pref in prefixes:
            key = pref.lower()
            if key not in sha_cache:
                sha_cache[key] = resolve_sha(pref, commits)
            if sha_cache[key]:
                fix_sha = sha_cache[key]
                break

        rc = reviewer_comment_from_raw(raw, iss.get("evidence_comment_ids"))
        if rc and rc.get("id"):
            snap_sha = raw["head_sha"]
            for c in raw.get("review_comments_rest") or []:
                if c.get("id") == rc["id"]:
                    snap_sha = c.get("original_commit_id") or c.get("commit_id") or raw["head_sha"]
                    break
        else:
            snap_sha = raw["head_sha"]

        item_id = iss["issue_id"].replace("::", "__")
        # sanitize filesystem
        item_id = re.sub(r"[^A-Za-z0-9._-]+", "-", item_id)[:180]
        tier = f"{iss['source']}_implemented"
        fix_item = {
            "item_id": item_id,
            "tier": tier,
            "source_issue_id": iss["issue_id"],
            "source": iss["source"],
            "priority": iss.get("priority"),
            "claim": iss.get("claim"),
            "implementation_evidence": ev,
            "fix_sha": fix_sha,
            "path_hint": iss.get("path"),
        }
        if rc:
            fix_item["reviewer_comment"] = {
                "id": rc["id"],
                "path": rc.get("path"),
                "line": rc.get("line"),
                "body": rc.get("body") or iss.get("claim"),
                "diff_hunk": rc.get("diff_hunk"),
            }
        else:
            fix_item["reviewer_comment"] = {
                "path": iss.get("path"),
                "line": None,
                "body": iss.get("claim"),
                "diff_hunk": None,
                "synthetic_from_claim": True,
            }

        patch_status = None
        if fix_sha:
            cache_key = (fix_sha, iss.get("path") or "")
            if cache_key in diff_cache:
                diff, err = diff_cache[cache_key]
            else:
                diff, err = commit_diff(fix_sha, iss.get("path"))
                diff_cache[cache_key] = (diff, err)
            if diff:
                rel = f"patches/{item_id}.diff"
                (PACK / "gt" / rel).write_text(diff)
                fix_item["fix_patch_file"] = rel
                patch_status = "ok"
            else:
                patch_status = f"no_patch:{err}"
                skipped.append({"issue_id": iss["issue_id"], "reason": patch_status, "fix_sha": fix_sha})
        else:
            patch_status = "no_sha"
            skipped.append({"issue_id": iss["issue_id"], "reason": "no_sha_in_evidence_or_unresolved"})

        gkey = (pr, snap_sha)
        if gkey not in groups:
            groups[gkey] = {
                "label": f"nv-pr{pr}@{snap_sha[:7]}",
                "pr": pr,
                "snap_id": snap,
                "snapshot_sha": snap_sha,
                "kind": "fix",
                "split": split_of(pr),
                "fix_items": [],
            }
        groups[gkey]["fix_items"].append(fix_item)
        index.append(
            {
                "issue_id": iss["issue_id"],
                "item_id": item_id,
                "pr": pr,
                "snap_id": snap,
                "source": iss["source"],
                "priority": iss.get("priority"),
                "path": iss.get("path"),
                "fix_sha": fix_sha,
                "has_patch": bool(fix_item.get("fix_patch_file")),
                "has_reviewer_comment": True,
                "patch_status": patch_status,
                "split": split_of(pr),
                "label": groups[gkey]["label"],
            }
        )
        if (i_num + 1) % 25 == 0:
            print(f"... {i_num+1}/{len(impl)} items", flush=True)

    prs = sorted(groups.values(), key=lambda p: (p["pr"], p["snapshot_sha"]))
    items = {
        "generated": {
            "repo": REPO,
            "phase": "A",
            "evidence_label": "RECONSTRUCTED_PUBLIC_PR",
            "gt_definition": "implemented_fix_landed",
            "sources": sorted(ALLOWED_SOURCES),
            "split_salt": SPLIT_SALT,
            "heldout_pct": HELDOUT_PCT,
            "source_export": "gt-export",
            "n_snaps": len(snaps),
            "note": "Phase A freeze 50pr: no breakage/style_nit class labels yet",
        },
        "prs": prs,
        "skipped": skipped,
    }
    (PACK / "gt" / "items.json").write_text(json.dumps(items, indent=2) + "\n")
    (PACK / "gt" / "IMPLEMENTED_INDEX.json").write_text(
        json.dumps(
            {
                "phase": "A",
                "n_issues": len(index),
                "n_with_patch": sum(1 for x in index if x["has_patch"]),
                "n_no_sha": sum(1 for x in index if x["patch_status"] == "no_sha"),
                "by_source": {
                    s: sum(1 for x in index if x["source"] == s) for s in sorted(ALLOWED_SOURCES)
                },
                "by_split": {
                    "tuning": sum(1 for x in index if x["split"] == "tuning"),
                    "heldout": sum(1 for x in index if x["split"] == "heldout"),
                },
                "issues": index,
            },
            indent=2,
        )
        + "\n"
    )

    n_items = sum(len(p["fix_items"]) for p in prs)
    n_patch = sum(1 for p in prs for it in p["fix_items"] if it.get("fix_patch_file"))
    print(
        f"Phase A: {len(snaps)} snaps, {len(prs)} fix snapshot-group(s), {n_items} item(s), "
        f"{n_patch} with patch, {sum(1 for p in prs if p['split']=='heldout')} heldout groups, "
        f"{len(skipped)} patch skips -> {PACK}/gt/items.json"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("FAIL", e, file=sys.stderr)
        raise
