#!/usr/bin/env python3
"""Fetch public PR threads+commits for fix-eval 50pr corpus (read-only gh api).

No posts to NVIDIA/TensorRT-LLM. Writes gt-export/raw/nv-prN.json matching i11 schema.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

REPO = "NVIDIA/TensorRT-LLM"
PACK = Path(__file__).resolve().parents[1]
RAW = PACK / "gt-export" / "raw"
HUMAN = {
    "heyuhhh",
    "lori-ren",
    "longcheng-nv",
    "brnguyen2",
    "zongfeijing",
    "farazkh80",
    "Wanli-Jiang",
}


def gh_api(path: str, paginate: bool = False):
    cmd = ["gh", "api", "-H", "Accept: application/vnd.github+json"]
    if paginate:
        cmd += ["--paginate", "--slurp"]
    cmd.append(path)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"gh api {path}: {r.stderr.strip()[:300]}")
    data = json.loads(r.stdout)
    if paginate:
        out = []
        for page in data:
            if isinstance(page, list):
                out.extend(page)
            else:
                out.append(page)
        return out
    return data


def gh_graphql(query: str, variables: dict):
    payload = json.dumps({"query": query, "variables": variables})
    r = subprocess.run(
        ["gh", "api", "graphql", "--input", "-"],
        input=payload,
        capture_output=True,
        text=True,
    )
    if r.returncode:
        raise RuntimeError(f"graphql: {r.stderr.strip()[:300]}")
    data = json.loads(r.stdout)
    if data.get("errors"):
        raise RuntimeError(f"graphql errors: {data['errors'][:2]}")
    return data["data"]


THREADS_Q = """
query($owner:String!, $name:String!, $number:Int!, $cursor:String) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$number) {
      reviewThreads(first:50, after:$cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isResolved
          path
          comments(first:40) {
            nodes {
              databaseId
              createdAt
              body
              author { login }
            }
          }
        }
      }
    }
  }
}
"""

COMMITS_Q = """
query($owner:String!, $name:String!, $number:Int!, $cursor:String) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$number) {
      commits(first:100, after:$cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          commit {
            oid
            committedDate
            messageHeadline
            author { user { login } name }
          }
        }
      }
    }
  }
}
"""


def fetch_threads(n: int) -> list:
    nodes = []
    cursor = None
    while True:
        data = gh_graphql(
            THREADS_Q,
            {"owner": "NVIDIA", "name": "TensorRT-LLM", "number": n, "cursor": cursor},
        )
        conn = data["repository"]["pullRequest"]["reviewThreads"]
        nodes.extend(conn["nodes"] or [])
        if not conn["pageInfo"]["hasNextPage"]:
            break
        cursor = conn["pageInfo"]["endCursor"]
        time.sleep(0.05)
    return nodes


def fetch_commits_gql(n: int) -> list:
    nodes = []
    cursor = None
    while True:
        data = gh_graphql(
            COMMITS_Q,
            {"owner": "NVIDIA", "name": "TensorRT-LLM", "number": n, "cursor": cursor},
        )
        conn = data["repository"]["pullRequest"]["commits"]
        for x in conn["nodes"] or []:
            c = x["commit"]
            author = ((c.get("author") or {}).get("user") or {}).get("login") or (
                (c.get("author") or {}).get("name") or ""
            )
            nodes.append(
                {
                    "oid": c["oid"],
                    "date": c.get("committedDate"),
                    "message": c.get("messageHeadline") or "",
                    "author": author,
                }
            )
        if not conn["pageInfo"]["hasNextPage"]:
            break
        cursor = conn["pageInfo"]["endCursor"]
        time.sleep(0.05)
    return nodes


def fetch_review_comments_rest(n: int) -> list:
    comments = gh_api(f"repos/{REPO}/pulls/{n}/comments?per_page=100", paginate=True)
    out = []
    for c in comments:
        out.append(
            {
                "id": c.get("id"),
                "user": (c.get("user") or {}).get("login"),
                "path": c.get("path"),
                "body": c.get("body"),
                "created_at": c.get("created_at"),
                "original_line": c.get("original_line"),
                "line": c.get("line"),
                "in_reply_to_id": c.get("in_reply_to_id"),
                "commit_id": c.get("commit_id"),
                "original_commit_id": c.get("original_commit_id"),
                "diff_hunk": c.get("diff_hunk"),
            }
        )
    return out


def fetch_one(n: int) -> dict:
    pr = gh_api(f"repos/{REPO}/pulls/{n}")
    threads = fetch_threads(n)
    commits = fetch_commits_gql(n)
    rest = fetch_review_comments_rest(n)
    return {
        "snap_id": f"nv-pr{n}",
        "pr": n,
        "head_sha": pr["head"]["sha"],
        "base_sha": pr["base"]["sha"],
        "title": pr.get("title"),
        "author": (pr.get("user") or {}).get("login"),
        "merged_at": pr.get("merged_at"),
        "commits": commits,
        "review_threads": threads,
        "review_comments_rest": rest,
    }


def main(argv: list[str]):
    RAW.mkdir(parents=True, exist_ok=True)
    if len(argv) > 1:
        prs = [int(x) for x in argv[1:]]
    else:
        pool = json.loads((Path("/tmp/fixeval50/label_pool.json")).read_text())
        prs = pool["prs"]
    ok = fail = 0
    for i, n in enumerate(prs):
        out = RAW / f"nv-pr{n}.json"
        if out.exists() and out.stat().st_size > 100:
            print(f"skip existing {n}")
            ok += 1
            continue
        try:
            d = fetch_one(n)
            out.write_text(json.dumps(d, indent=2) + "\n")
            n_elig = sum(
                1
                for c in d["review_comments_rest"]
                if (c.get("user") or "") in HUMAN
                or (c.get("user") or "").startswith("coderabbit")
            )
            print(
                f"OK {n} threads={len(d['review_threads'])} commits={len(d['commits'])} "
                f"rest={len(d['review_comments_rest'])} elig~{n_elig}"
            )
            ok += 1
        except Exception as e:
            print(f"FAIL {n}: {e}", file=sys.stderr)
            fail += 1
        if (i + 1) % 5 == 0:
            time.sleep(0.2)
        else:
            time.sleep(0.05)
    print(f"done ok={ok} fail={fail} -> {RAW}")


if __name__ == "__main__":
    main(sys.argv)
