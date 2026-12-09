#!/usr/bin/env python3
"""Phase B: label breakage|style_nit for 50pr pack. Writes only under phase-b/.

Prereg rubric locked in docs/fix-eval/PHASE-B-PREREG-RUBRIC.md (+ path rules).
Reuses seed labels from fix-eval-corpus-2026-12-09/phase-b for overlapping issue_ids.
Hub-classifies the rest. Does NOT mutate Phase A freeze files.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
STORE = Path("/cursor/stores/bc-989c8c53-819a-4e5b-9cb8-a22e13af1b61")
V1_CLASS = STORE / "outputs/fix-eval-corpus-2026-12-09/phase-b/CLASSIFICATION.json"
PHASE_B = PACK / "phase-b"
MODEL = "azure/anthropic/eccn-claude-sonnet-5-5"
BASE_URL = "https://inference-api.nvidia.com/v1/"
BATCH = 20
WORKERS = 4
RETRIES = 5

SYSTEM = """You classify fix-eval ground-truth issues with a BINARY label.

Labels:
- breakage: Unfixed code can misbehave (wrong results, crash, hang, race, leak, capacity/accounting error, wrong device/context, silent wrong control path, security/safety). Product tests added/fixed to catch such failures count as breakage. ALSO breakage: (1) new/changed runtime behavior with no meaningful test; (2) duplicate of an existing path/mechanism.
- style_nit: Docs/docstrings/release notes, naming, formatting, redundant cleanup, confusing-but-correct structure, test hygiene that does not establish product breakage, assert-strengthening without a product defect.

Path rules:
1. Runtime without meaningful test → breakage (path_rules_hit includes "runtime_no_meaningful_test").
2. Error-propagation covered only by happy-path test → flag path_rules_hit "error_prop_happy_path_only"; may still be style_nit if the product claim is weak.
3. Duplicate existing mechanism → breakage (path_rules_hit includes "duplicate_mechanism").

Tie-break: if unsure → breakage + uncertain=true.

Return JSON only: {"labels":[{"issue_id":"...","class":"breakage"|"style_nit","uncertain":bool,"path_rules_hit":[...],"rationale":"short"}]}
Classify every issue_id given. Do not invent ids.
"""


def resolve_key() -> str:
    if os.environ.get("NVIDIA_API_KEY"):
        return os.environ["NVIDIA_API_KEY"]
    if os.environ.get("oai_key"):
        return os.environ["oai_key"]
    raise SystemExit("STOP: NVIDIA_API_KEY missing")


def chat(api_key: str, messages: list[dict], max_tokens: int = 4096) -> dict:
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


def salvage_labels(text: str) -> list[dict]:
    text = (text or "").strip()
    try:
        obj = json.loads(text)
        labs = obj.get("labels") if isinstance(obj, dict) else obj
        if isinstance(labs, list):
            return labs
    except Exception:
        pass
    m = re.search(r"\{.*", text, re.S)
    if not m:
        return []
    s = m.group(0)
    # extract label objects
    out = []
    i = 0
    while i < len(s):
        if s[i] != "{":
            i += 1
            continue
        depth = 0
        j = i
        in_str = False
        esc = False
        while j < len(s):
            ch = s[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        frag = s[i : j + 1]
                        try:
                            o = json.loads(frag)
                            if "issue_id" in o and "class" in o:
                                out.append(o)
                        except Exception:
                            pass
                        i = j + 1
                        break
            j += 1
        else:
            break
    return out


def classify_batch(api_key: str, batch: list[dict]) -> list[dict]:
    payload = {
        "rubric": "breakage|style_nit with path rules",
        "issues": [
            {
                "issue_id": x["issue_id"],
                "source": x.get("source"),
                "priority": x.get("priority"),
                "path": x.get("path"),
                "claim": x.get("claim"),
                "implementation_evidence": (x.get("implementation_evidence") or "")[:400],
            }
            for x in batch
        ],
    }
    resp = chat(
        api_key,
        [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "Classify these issues:\n" + json.dumps(payload)},
        ],
        max_tokens=6000,
    )
    content = resp["choices"][0]["message"]["content"]
    labs = salvage_labels(content)
    by = {l.get("issue_id"): l for l in labs if l.get("issue_id")}
    out = []
    for x in batch:
        iid = x["issue_id"]
        lab = by.get(iid)
        if not lab or lab.get("class") not in ("breakage", "style_nit"):
            # fail-safe per rubric tie-break
            out.append(
                {
                    "issue_id": iid,
                    "class": "breakage",
                    "uncertain": True,
                    "path_rules_hit": [],
                    "rationale": "classifier miss/invalid → tie-break breakage",
                }
            )
        else:
            out.append(
                {
                    "issue_id": iid,
                    "class": lab["class"],
                    "uncertain": bool(lab.get("uncertain")),
                    "path_rules_hit": list(lab.get("path_rules_hit") or []),
                    "rationale": (lab.get("rationale") or "")[:300],
                }
            )
    return out


def verify_a_freeze() -> None:
    bad = 0
    for line in (PACK / "frozen_sha256.txt").read_text().splitlines():
        if not line.strip():
            continue
        h, rel = line.split("  ", 1)
        got = hashlib.sha256((PACK / rel).read_bytes()).hexdigest()
        if got != h:
            bad += 1
            print("A_FREEZE_BAD", rel)
    if bad:
        raise SystemExit(f"STOP: A freeze mutated ({bad})")
    print("A_freeze_ok")


def main():
    PHASE_B.mkdir(parents=True, exist_ok=True)
    go = PHASE_B / "GO_LINE.txt"
    if not go.exists():
        raise SystemExit("STOP: write GO_LINE.txt before labeling")
    verify_a_freeze()

    idx = json.load(open(PACK / "gt" / "IMPLEMENTED_INDEX.json"))
    items = json.load(open(PACK / "gt" / "items.json"))
    claim_by = {}
    meta_by = {}
    for pr in items["prs"]:
        for it in pr["fix_items"]:
            iid = it["source_issue_id"]
            claim_by[iid] = it
    for row in idx["issues"]:
        meta_by[row["issue_id"]] = row

    v1 = json.load(open(V1_CLASS))
    v1map = {r["issue_id"]: r for r in v1["rows"]}

    seed_rows = []
    need = []
    for row in idx["issues"]:
        iid = row["issue_id"]
        if iid in v1map:
            seed_rows.append(iid)
        else:
            need.append(iid)
    print(f"seed_reuse={len(seed_rows)} hub_classify={len(need)}")

    # cache partial
    cache_path = PHASE_B / "_hub_labels_cache.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}

    remaining = [i for i in need if i not in cache]
    print(f"cache_hit={len(need)-len(remaining)} remaining={len(remaining)}")

    api_key = resolve_key() if remaining else ""
    batches = []
    for i in range(0, len(remaining), BATCH):
        chunk = remaining[i : i + BATCH]
        batch = []
        for iid in chunk:
            it = claim_by.get(iid, {})
            meta = meta_by[iid]
            batch.append(
                {
                    "issue_id": iid,
                    "source": meta.get("source") or it.get("source"),
                    "priority": meta.get("priority") or it.get("priority"),
                    "path": meta.get("path") or it.get("path_hint"),
                    "claim": it.get("claim"),
                    "implementation_evidence": it.get("implementation_evidence"),
                }
            )
        batches.append(batch)

    def work(batch):
        return classify_batch(api_key, batch)

    if batches:
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {ex.submit(work, b): bi for bi, b in enumerate(batches)}
            for fut in as_completed(futs):
                bi = futs[fut]
                try:
                    labs = fut.result()
                    for lab in labs:
                        cache[lab["issue_id"]] = lab
                    cache_path.write_text(json.dumps(cache, indent=2) + "\n")
                    print(f"batch {bi+1}/{len(batches)} ok n={len(labs)} cache={len(cache)}")
                except Exception as e:
                    print(f"batch {bi+1} FAIL {e}", file=sys.stderr)
                    raise

    # assemble rows
    rows = []
    for meta in sorted(idx["issues"], key=lambda x: (x["pr"], x["issue_id"])):
        iid = meta["issue_id"]
        it = claim_by.get(iid, {})
        if iid in v1map:
            src = v1map[iid]
            klass = src["class"]
            uncertain = bool(src.get("uncertain"))
            rationale = src.get("rationale") or "reused from v1 Phase B (Allison spot-check applied)"
            path_rules = list(src.get("path_rules_hit") or [])
            label_source = "seed_v1"
        else:
            lab = cache[iid]
            klass = lab["class"]
            uncertain = bool(lab.get("uncertain"))
            rationale = lab.get("rationale") or ""
            path_rules = list(lab.get("path_rules_hit") or [])
            label_source = "hub_sonnet"
        rows.append(
            {
                "issue_id": iid,
                "item_id": meta["item_id"],
                "pr": meta["pr"],
                "snap_id": meta["snap_id"],
                "source": meta["source"],
                "priority": meta.get("priority") or it.get("priority"),
                "split": meta["split"],  # 50pr salt split
                "label": meta["label"],
                "has_patch": meta["has_patch"],
                "class": klass,
                "uncertain": uncertain,
                "path_rules_hit": path_rules,
                "rationale": rationale,
                "primary_recall": klass == "breakage",
                "label_source": label_source,
            }
        )

    by_class = {
        "breakage": sum(1 for r in rows if r["class"] == "breakage"),
        "style_nit": sum(1 for r in rows if r["class"] == "style_nit"),
    }
    breakage_heldout = [r["issue_id"] for r in rows if r["class"] == "breakage" and r["split"] == "heldout"]
    breakage_tuning = [r["issue_id"] for r in rows if r["class"] == "breakage" and r["split"] == "tuning"]
    style_ids = [r["issue_id"] for r in rows if r["class"] == "style_nit"]
    uncertain_ids = [r["issue_id"] for r in rows if r["uncertain"]]

    classification = {
        "phase": "B",
        "B_LABELED": True,
        "pack": "fix-eval-corpus-50pr-2026-12-09",
        "rubric": "breakage|style_nit",
        "rubric_doc": "docs/fix-eval/PHASE-B-PREREG-RUBRIC.md",
        "go_line": go.read_text().strip(),
        "labeled_at_america_los_angeles": "2026-12-09",
        "n_items": len(rows),
        "by_class": by_class,
        "n_uncertain": len(uncertain_ids),
        "uncertain_issue_ids": uncertain_ids,
        "primary_recall_policy": "class=breakage; heldout release uses split=heldout ∩ breakage",
        "primary_recall_counts": {
            "breakage_all": by_class["breakage"],
            "breakage_tuning": len(breakage_tuning),
            "breakage_heldout": len(breakage_heldout),
            "style_nit_all": by_class["style_nit"],
        },
        "breakage_heldout_issue_ids": breakage_heldout,
        "breakage_tuning_issue_ids": breakage_tuning,
        "style_nit_issue_ids": style_ids,
        "n_seed_reused": len(seed_rows),
        "n_hub_labeled": len(need),
        "rows": rows,
    }
    (PHASE_B / "CLASSIFICATION.json").write_text(json.dumps(classification, indent=2) + "\n")

    primary = {
        "policy": "primary recall = class=breakage; release = breakage ∩ heldout",
        "n_breakage": by_class["breakage"],
        "n_breakage_heldout": len(breakage_heldout),
        "n_breakage_tuning": len(breakage_tuning),
        "heldout_issue_ids": breakage_heldout,
        "tuning_issue_ids": breakage_tuning,
    }
    (PHASE_B / "PRIMARY_RECALL_BREAKAGE.json").write_text(json.dumps(primary, indent=2) + "\n")

    # label links
    lines = [
        "# Phase B label links (50pr)",
        "",
        "| issue_id | class | split | path_rules | uncertain | source |",
        "|----------|-------|-------|------------|-----------|--------|",
    ]
    for r in rows:
        prules = ",".join(r.get("path_rules_hit") or []) or "—"
        lines.append(
            f"| `{r['issue_id']}` | {r['class']} | {r['split']} | {prules} | "
            f"{'yes' if r['uncertain'] else '—'} | {r['label_source']} |"
        )
    (PHASE_B / "PHASE-B-LABEL-LINKS.md").write_text("\n".join(lines) + "\n")

    results = f"""# Phase B — B_LABELED (50-PR pack)

**When:** 2026-12-09 America/Los_Angeles  
**Pack:** `outputs/fix-eval-corpus-50pr-2026-12-09/`  
**A freeze:** verified intact (not mutated)  
**Rubric:** docs/fix-eval/PHASE-B-PREREG-RUBRIC.md (path rules applied)

## Counts

| Set | N |
|-----|--:|
| All labeled | {len(rows)} |
| **breakage** (primary recall) | {by_class['breakage']} |
| style_nit (not primary) | {by_class['style_nit']} |
| breakage ∩ tuning | {len(breakage_tuning)} |
| **breakage ∩ heldout** (release recall) | {len(breakage_heldout)} |
| uncertain (Allison spot-check) | {len(uncertain_ids)} |
| seed labels reused | {len(seed_rows)} |
| Hub-labeled new | {len(need)} |

```
B_LABELED=yes  date=2026-12-09 America/Los_Angeles  pack=fix-eval-corpus-50pr-2026-12-09  breakage={by_class['breakage']}  style_nit={by_class['style_nit']}  breakage_heldout={len(breakage_heldout)}  uncertain={len(uncertain_ids)}
```

## Notes

- Split uses Phase A salt `fix-eval-corpus-50pr-v1` (not v1 salt).
- Seed overlap issue_ids reuse v1 post-spot-check classes.
- Labels live only under `phase-b/`; A `frozen_sha256.txt` untouched.
"""
    (PHASE_B / "RESULTS.md").write_text(results)

    # B hash freeze (phase-b artifacts only)
    freeze_rels = [
        "phase-b/GO_LINE.txt",
        "phase-b/CLASSIFICATION.json",
        "phase-b/PRIMARY_RECALL_BREAKAGE.json",
        "phase-b/PHASE-B-LABEL-LINKS.md",
        "phase-b/RESULTS.md",
    ]
    flines = []
    for rel in freeze_rels:
        h = hashlib.sha256((PACK / rel).read_bytes()).hexdigest()
        flines.append(f"{h}  {rel}")
    (PHASE_B / "frozen_sha256.txt").write_text("\n".join(flines) + "\n")

    verify_a_freeze()
    print(
        f"B_LABELED breakage={by_class['breakage']} style_nit={by_class['style_nit']} "
        f"heldout_breakage={len(breakage_heldout)} uncertain={len(uncertain_ids)}"
    )


if __name__ == "__main__":
    main()
