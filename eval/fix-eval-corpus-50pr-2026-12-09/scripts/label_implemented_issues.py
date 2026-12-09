#!/usr/bin/env python3
"""Hub Claude issue extraction for human_runtime + CodeRabbit threads.

Marks implemented=yes only with non-empty implementation_evidence (commit SHA / author fixed-in).
Writes gt-export/labeled/nv-prN.json. No class labels. No TRT-LLM posts.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
RAW = PACK / "gt-export" / "raw"
LABELED = PACK / "gt-export" / "labeled"
MODEL = "azure/anthropic/eccn-claude-sonnet-5-5"
BASE_URL = "https://inference-api.nvidia.com/v1/"
HUMAN = {
    "heyuhhh",
    "lori-ren",
    "longcheng-nv",
    "brnguyen2",
    "zongfeijing",
    "farazkh80",
    "Wanli-Jiang",
}
MAX_CHARS = 140_000
RETRIES = 5
WORKERS = 4


SYSTEM = """You label review issues for a TensorRT-LLM fix-eval ground-truth pack.

Rules:
- Sources allowed: human_runtime (logins in the HUMAN set) and coderabbit only. Ignore harness bots (trtllm-agent-review) and other bots/humans.
- Issue grain: group related comments into one issue (not 1 comment = 1 issue).
- implemented must be "yes" only if a fix actually landed with evidence: prefer a commit SHA from commits list or author reply ("fixed in <sha>", "addressed in …"). Otherwise "no" or "unclear".
- implementation_evidence must be non-empty when implemented=yes (cite SHA and/or author reply paraphrase). Prefer short SHA prefixes that appear in the commits list.
- Do NOT invent issues that are not grounded in eligible comments.
- priority: P0|P1|P2. kind: for human_runtime use substantive|nit; for coderabbit use runtime_related|other (and set runtime_related bool).
- Return JSON only: {"issues":[...]} with fields:
  issue_id (slug nv-pr{N}::kebab), source, author_login, path, claim, evidence_comment_ids (ints),
  kind, runtime_related (bool|null), implemented ("yes"|"no"|"unclear"), implementation_evidence (string),
  priority.
- If no eligible comments, return {"issues":[]}.
"""


def resolve_key() -> str:
    if os.environ.get("NVIDIA_API_KEY"):
        return os.environ["NVIDIA_API_KEY"]
    if os.environ.get("oai_key"):
        return os.environ["oai_key"]
    raise SystemExit("STOP: NVIDIA_API_KEY missing")


def chat(api_key: str, messages: list[dict], max_tokens: int = 8192) -> dict:
    url = BASE_URL.rstrip("/") + "/chat/completions"
    body = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    data = json.dumps(body).encode()
    last = None
    for attempt in range(RETRIES):
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            last = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"hub failed: {last}")


def is_elig_user(login: str | None) -> str | None:
    if not login:
        return None
    if login in HUMAN:
        return "human_runtime"
    if login.startswith("coderabbit"):
        return "coderabbit"
    return None


def normalize_threads(raw: dict) -> list[dict]:
    """Flatten review_threads to a compact eligible-only view."""
    out = []
    for t in raw.get("review_threads") or []:
        comments = t.get("comments")
        nodes = comments.get("nodes") if isinstance(comments, dict) else comments
        if not nodes:
            continue
        elig = []
        for c in nodes:
            login = ((c.get("author") or {}) or {}).get("login") or c.get("user")
            src = is_elig_user(login)
            if not src:
                # keep author replies for evidence
                elig.append(
                    {
                        "id": c.get("databaseId") or c.get("id"),
                        "login": login,
                        "source": "other",
                        "created_at": c.get("createdAt") or c.get("created_at"),
                        "body": (c.get("body") or "")[:4000],
                    }
                )
                continue
            elig.append(
                {
                    "id": c.get("databaseId") or c.get("id"),
                    "login": login,
                    "source": src,
                    "created_at": c.get("createdAt") or c.get("created_at"),
                    "body": (c.get("body") or "")[:6000],
                }
            )
        if not any(x["source"] in ("human_runtime", "coderabbit") for x in elig):
            continue
        out.append(
            {
                "isResolved": t.get("isResolved"),
                "path": t.get("path"),
                "comments": elig,
            }
        )
    return out


def compact_rest(raw: dict) -> list[dict]:
    out = []
    for c in raw.get("review_comments_rest") or []:
        login = c.get("user")
        src = is_elig_user(login)
        if src:
            out.append(
                {
                    "id": c.get("id"),
                    "login": login,
                    "source": src,
                    "path": c.get("path"),
                    "created_at": c.get("created_at"),
                    "body": (c.get("body") or "")[:6000],
                    "in_reply_to_id": c.get("in_reply_to_id"),
                    "original_commit_id": c.get("original_commit_id"),
                    "commit_id": c.get("commit_id"),
                }
            )
        elif c.get("in_reply_to_id"):
            out.append(
                {
                    "id": c.get("id"),
                    "login": login,
                    "source": "other",
                    "path": c.get("path"),
                    "created_at": c.get("created_at"),
                    "body": (c.get("body") or "")[:3000],
                    "in_reply_to_id": c.get("in_reply_to_id"),
                }
            )
    return out


def parse_issues(text: str) -> list[dict]:
    text = text.strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        obj = json.loads(m.group(0))
    issues = obj.get("issues") if isinstance(obj, dict) else obj
    if not isinstance(issues, list):
        raise ValueError("issues not a list")
    return issues


def label_one(api_key: str, raw: dict) -> dict:
    pr = raw["pr"]
    threads = normalize_threads(raw)
    rest = compact_rest(raw)
    commits = [
        {"oid": c.get("oid"), "date": c.get("date"), "message": (c.get("message") or "")[:160], "author": c.get("author")}
        for c in (raw.get("commits") or [])
    ]
    n_elig = sum(
        1
        for t in threads
        for c in t["comments"]
        if c["source"] in ("human_runtime", "coderabbit")
    )
    payload = {
        "pr": pr,
        "title": raw.get("title"),
        "author": raw.get("author"),
        "HUMAN_logins": sorted(HUMAN),
        "commits": commits,
        "review_threads_eligible": threads,
        "review_comments_rest_eligible_and_replies": rest,
    }
    blob = json.dumps(payload, indent=2)
    if len(blob) > MAX_CHARS:
        # truncate thread bodies further
        for t in threads:
            for c in t["comments"]:
                c["body"] = (c.get("body") or "")[:1500]
        for c in rest:
            c["body"] = (c.get("body") or "")[:1500]
        payload["review_threads_eligible"] = threads
        payload["review_comments_rest_eligible_and_replies"] = rest
        blob = json.dumps(payload, indent=2)
        if len(blob) > MAX_CHARS:
            blob = blob[:MAX_CHARS] + "\n...TRUNCATED..."

    user = (
        f"Extract issues for PR #{pr}. HUMAN set = {sorted(HUMAN)}.\n"
        f"Eligible comment count ~{n_elig}.\n\nINPUT_JSON:\n{blob}"
    )
    resp = chat(
        api_key,
        [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
        ],
        max_tokens=10000,
    )
    content = resp["choices"][0]["message"]["content"]
    issues = parse_issues(content)
    # normalize + stamp
    fixed = []
    for iss in issues:
        src = iss.get("source")
        if src not in ("human_runtime", "coderabbit"):
            continue
        impl = iss.get("implemented")
        ev = (iss.get("implementation_evidence") or "").strip()
        if impl == "yes" and not ev:
            iss["implemented"] = "unclear"
            iss["implementation_evidence"] = ""
        iid = iss.get("issue_id") or f"nv-pr{pr}::unnamed"
        if not str(iid).startswith(f"nv-pr{pr}::"):
            iid = f"nv-pr{pr}::{iid}"
        iss["issue_id"] = iid
        iss["snap_id"] = f"nv-pr{pr}"
        iss["pr"] = pr
        fixed.append(iss)
    usage = resp.get("usage") or {}
    return {
        "pr": pr,
        "n_eligible_comments": n_elig,
        "n_issues": len(fixed),
        "n_implemented": sum(
            1 for i in fixed if i.get("implemented") == "yes" and (i.get("implementation_evidence") or "").strip()
        ),
        "issues": fixed,
        "model": MODEL,
        "usage": usage,
    }


def main(argv: list[str]):
    LABELED.mkdir(parents=True, exist_ok=True)
    api_key = resolve_key()
    if len(argv) > 1:
        paths = [RAW / f"nv-pr{int(x)}.json" for x in argv[1:]]
    else:
        paths = sorted(RAW.glob("nv-pr*.json"))
    paths = [p for p in paths if p.exists()]
    print(f"labeling {len(paths)} raw files with {MODEL}")

    def work(p: Path):
        out = LABELED / p.name
        if out.exists():
            d = json.loads(out.read_text())
            if d.get("issues") is not None and d.get("model") == MODEL:
                return ("skip", p.name, d.get("n_implemented", 0))
        raw = json.loads(p.read_text())
        labeled = label_one(api_key, raw)
        out.write_text(json.dumps(labeled, indent=2) + "\n")
        return ("ok", p.name, labeled["n_implemented"])

    results = []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(work, p): p for p in paths}
        for fut in as_completed(futs):
            p = futs[fut]
            try:
                status, name, n_impl = fut.result()
                print(f"{status} {name} implemented={n_impl}")
                results.append((name, n_impl))
            except Exception as e:
                print(f"FAIL {p.name}: {e}\n{traceback.format_exc()}", file=sys.stderr)
    with_impl = sum(1 for _, n in results if n and n > 0)
    print(f"done labeled={len(results)} prs_with_implemented={with_impl}")


if __name__ == "__main__":
    main(sys.argv)
