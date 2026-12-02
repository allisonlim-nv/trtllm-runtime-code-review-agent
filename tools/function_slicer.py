#!/usr/bin/env python3
"""Function/hunk-aware large-file splitting for the live harness (I3 arm B).

Vendored (thin) from the Project store package/function-slicer/packer.py.
Arm A (default): whole files, path order, pack <= slice_max (500); oversized alone.
Arm B (--function-slices / HARNESS_FUNCTION_SLICES=1): files > split_threshold split at
hunk/function boundaries into units <= unit_max (~400); small files pack <= pack_max
(~450) with optional module + code↔test co-pack.

STRUCTURAL-ARM reviewer gate is still required before ADOPT; this module is pack/wire only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

DEFAULT_SLICE_MAX = 500
DEFAULT_UNIT_MAX = 400
DEFAULT_PACK_MAX = 450

HUNK_RE = re.compile(
    r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@(.*)$"
)
DIFF_GIT_RE = re.compile(r"^diff --git a/(.+) b/(.+)$")
DIFF_GIT_LOOSE_RE = re.compile(r"^diff --git\s+(\S+)\s+(\S+)\s*$")
BINARY_RE = re.compile(r"^Binary files .+ differ\s*$")


@dataclass
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    header_ctx: str
    lines: List[str]
    enclosing: str

    @property
    def line_count(self) -> int:
        return len(self.lines)


@dataclass
class FileDiff:
    path: str
    header_lines: List[str]
    hunks: List[Hunk]
    soft_flags: List[str] = field(default_factory=list)
    status: str = "modified"  # live harness: added/modified/removed/...

    @property
    def line_count(self) -> int:
        return sum(h.line_count for h in self.hunks)

    def hunk_list_summary(self) -> List[str]:
        out = []
        for h in self.hunks:
            enc = h.enclosing or "(no-enclosing)"
            out.append(
                f"@@ -{h.old_start},{h.old_count} +{h.new_start},{h.new_count} @@ "
                f"{h.header_ctx.strip()}  [{enc}] ({h.line_count} lines)"
            )
        return out


@dataclass
class SliceUnit:
    files: List[str]
    line_count: int
    kind: str  # baseline | large_split | small_pack
    note: str = ""
    context_hunk_lists: dict = field(default_factory=dict)
    enclosing_groups: List[str] = field(default_factory=list)
    # path -> unified hunk body lines (incl. @@) for live slice rendering
    payloads: Dict[str, List[str]] = field(default_factory=dict)
    statuses: Dict[str, str] = field(default_factory=dict)


@dataclass
class PackResult:
    mode: str
    slices: List[SliceUnit]
    file_count: int
    total_diff_lines: int
    large_files: int
    large_file_units: int
    code_test_copacks: int
    module_groups_used: int

    @property
    def n_slices(self) -> int:
        return len(self.slices)


def extract_enclosing(header_ctx: str) -> str:
    s = header_ctx.strip()
    if not s:
        return ""
    s = re.sub(r"^template\s*<[^>]*>\s*", "", s)
    m = re.match(r"((?:TEST|TEST_F|TYPED_TEST|TYPED_TEST_P)\s*\([^)]*\))", s)
    if m:
        return re.sub(r"\s+", "", m.group(1))
    m = re.search(r"\b(?:class|struct|interface|enum)\s+([A-Za-z_]\w*)", s)
    if m:
        return m.group(1)
    m = re.search(r"\b(?:async\s+def|def|function|fn|func)\s+([A-Za-z_]\w*)", s)
    if m:
        return m.group(1)
    if re.search(r"\[[^\]]*\]\s*\(", s) or s.lstrip().startswith("["):
        return ""
    before = re.split(r"[\(\{]", s, maxsplit=1)[0].strip()
    if before:
        parts = before.split()
        cand = parts[-1] if parts else before
        cand = cand.strip(":*&<>")
        if cand in ("T", "U", "V", "typename", "class", "auto"):
            return ""
        if re.search(r"[A-Za-z_~]", cand):
            return cand[:120]
    return re.sub(r"\s+", " ", s)[:120]


def _strip_git_path(p: str) -> str:
    if p.startswith("a/") or p.startswith("b/"):
        return p[2:]
    return p


def parse_unified_diff(text: str) -> List[FileDiff]:
    if not text or not text.strip():
        return []
    lines = text.splitlines()
    files: List[FileDiff] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        path = None
        header: List[str] = []
        soft: List[str] = []

        if line.startswith("diff --git "):
            m = DIFF_GIT_RE.match(line)
            if m:
                path = m.group(2)
            else:
                m2 = DIFF_GIT_LOOSE_RE.match(line)
                if m2:
                    path = _strip_git_path(m2.group(2))
                    soft.append("loose_diff_git")
                else:
                    parts = line.split()
                    path = _strip_git_path(parts[-1]) if len(parts) >= 3 else "unknown"
                    soft.append("malformed_diff_git")
            header.append(line)
            i += 1
            while i < n and not lines[i].startswith("@@") and not lines[i].startswith(
                "diff --git "
            ):
                header.append(lines[i])
                if BINARY_RE.match(lines[i]) or lines[i].startswith("Binary files "):
                    soft.append("binary")
                if lines[i].startswith("+++ "):
                    p = _strip_git_path(lines[i][4:].strip())
                    if p != "/dev/null":
                        path = p
                if lines[i].startswith("rename to "):
                    path = lines[i][len("rename to ") :].strip() or path
                if lines[i].startswith("new file mode"):
                    soft.append("added")
                if lines[i].startswith("deleted file mode"):
                    soft.append("removed")
                i += 1
        elif line.startswith("--- "):
            header.append(line)
            i += 1
            if i < n and lines[i].startswith("+++ "):
                header.append(lines[i])
                p = _strip_git_path(lines[i][4:].strip())
                path = p if p != "/dev/null" else "unknown"
                i += 1
            else:
                path = "unknown"
                soft.append("missing_plus_header")
        else:
            i += 1
            continue

        hunks: List[Hunk] = []
        while i < n and lines[i].startswith("@@"):
            hm = HUNK_RE.match(lines[i])
            if not hm:
                soft.append("truncated_hunk")
                i += 1
                while i < n:
                    L = lines[i]
                    if (
                        L.startswith("@@")
                        or L.startswith("diff --git ")
                        or (
                            L.startswith("--- ")
                            and i + 1 < n
                            and lines[i + 1].startswith("+++ ")
                        )
                    ):
                        break
                    if L.startswith("index ") or L.startswith("new file") or L.startswith(
                        "deleted file"
                    ) or BINARY_RE.match(L):
                        break
                    i += 1
                continue
            old_start = int(hm.group(1))
            old_count = int(hm.group(2) or "1")
            new_start = int(hm.group(3))
            new_count = int(hm.group(4) or "1")
            ctx = hm.group(5) or ""
            h_lines = [lines[i]]
            i += 1
            while i < n:
                L = lines[i]
                if (
                    L.startswith("@@")
                    or L.startswith("diff --git ")
                    or (L.startswith("--- ") and i + 1 < n and lines[i + 1].startswith("+++ "))
                ):
                    break
                if L.startswith("index ") or L.startswith("new file") or L.startswith(
                    "deleted file"
                ):
                    break
                if BINARY_RE.match(L) or L.startswith("Binary files "):
                    soft.append("binary")
                    i += 1
                    break
                h_lines.append(L)
                i += 1
            hunks.append(
                Hunk(
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                    header_ctx=ctx,
                    lines=h_lines,
                    enclosing=extract_enclosing(ctx),
                )
            )

        if path is None:
            path = "unknown"
        if "binary" not in soft and not hunks:
            soft.append("empty_touch")
        seen = set()
        soft_unique = []
        for f in soft:
            if f not in seen:
                seen.add(f)
                soft_unique.append(f)
        status = "modified"
        if "added" in soft_unique:
            status = "added"
        elif "removed" in soft_unique:
            status = "removed"
        files.append(
            FileDiff(
                path=path,
                header_lines=header,
                hunks=hunks,
                soft_flags=soft_unique,
                status=status,
            )
        )
    return files


def filediffs_from_github_files(files: Sequence[dict]) -> List[FileDiff]:
    """Build FileDiffs from GitHub compare API file objects (filename/status/patch)."""
    out: List[FileDiff] = []
    for f in files:
        path = f.get("filename") or "unknown"
        status = f.get("status") or "modified"
        patch = f.get("patch")
        if not patch:
            out.append(
                FileDiff(
                    path=path,
                    header_lines=[
                        f"diff --git a/{path} b/{path}",
                        f"--- a/{path}",
                        f"+++ b/{path}",
                    ],
                    hunks=[],
                    soft_flags=["empty_touch"],
                    status=status,
                )
            )
            continue
        wrapped = (
            f"diff --git a/{path} b/{path}\n"
            f"--- a/{path}\n"
            f"+++ b/{path}\n"
            f"{patch if patch.endswith(chr(10)) else patch + chr(10)}"
        )
        parsed = parse_unified_diff(wrapped)
        if not parsed:
            continue
        fd = parsed[0]
        fd.status = status
        fd.path = path
        out.append(fd)
    return out


def is_test_path(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    base = os.path.basename(p)
    if "/test/" in f"/{p}/" or "/tests/" in f"/{p}/" or "/__tests__/" in f"/{p}/":
        return True
    if base.startswith("test_") or base.endswith("_test.py") or base.endswith("_test.cc"):
        return True
    if base.endswith("_test.cpp") or base.endswith("_test.cu") or base.endswith(".test.ts"):
        return True
    if base.endswith("Test.java") or base.endswith("_spec.rb"):
        return True
    return False


def code_test_stem(path: str) -> str:
    p = path.replace("\\", "/")
    base = os.path.basename(p)
    stem, _dot, _ext = base.partition(".")
    for prefix in ("test_", "Test"):
        if stem.startswith(prefix):
            stem = stem[len(prefix) :]
            break
    for suffix in ("_test", "Test", "_spec", "_Test"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return stem.lower()


def module_key(path: str) -> str:
    p = path.replace("\\", "/")
    d = os.path.dirname(p)
    return d or "."


def _group_hunks_by_enclosing(hunks: Sequence[Hunk]) -> List[List[Hunk]]:
    if not hunks:
        return []
    groups: List[List[Hunk]] = []
    cur: List[Hunk] = [hunks[0]]
    for h in hunks[1:]:
        prev = cur[-1]
        if h.enclosing and prev.enclosing and h.enclosing == prev.enclosing:
            cur.append(h)
        else:
            groups.append(cur)
            cur = [h]
    groups.append(cur)

    buckets: dict = defaultdict(list)
    anon_lists: List[List[Hunk]] = []
    seen_order: List[Tuple[str, object]] = []
    for g in groups:
        enc = g[0].enclosing
        if enc:
            if enc not in buckets:
                seen_order.append(("name", enc))
            buckets[enc].extend(g)
        else:
            seen_order.append(("anon", len(anon_lists)))
            anon_lists.append(g)

    result: List[List[Hunk]] = []
    emitted_names = set()
    anon_i = 0
    for kind, key in seen_order:
        if kind == "name":
            if key in emitted_names:
                continue
            result.append(buckets[key])
            emitted_names.add(key)
        else:
            result.append(anon_lists[anon_i])
            anon_i += 1
    return result


def _forced_hunk_chunk_units(
    h: Hunk,
    *,
    path: str,
    status: str,
    g_name: str,
    hunk_ctx: dict,
    unit_max: int,
) -> List[SliceUnit]:
    n = h.line_count
    if n <= 0:
        return [
            SliceUnit(
                files=[path],
                line_count=0,
                kind="large_split",
                note=f"forced_hunk_chunk:{g_name or 'anon'}:part1/1",
                context_hunk_lists=dict(hunk_ctx),
                enclosing_groups=[g_name] if g_name else [],
                payloads={path: []},
                statuses={path: status},
            )
        ]
    n_parts = (n + unit_max - 1) // unit_max
    out: List[SliceUnit] = []
    # Keep the @@ header on every chunk so reviewers still see the hunk range.
    header = h.lines[0] if h.lines else f"@@ {g_name}"
    body = h.lines[1:] if len(h.lines) > 1 else []
    # First chunk budget includes the header line.
    offset = 0
    part = 1
    remaining = n
    while remaining > 0:
        take = min(unit_max, remaining)
        if part == 1:
            chunk_lines = h.lines[:take]
            offset = take
        else:
            # Subsequent windows: re-emit @@ header + next body lines.
            body_take = take - 1
            chunk_lines = [header] + body[offset - 1 : offset - 1 + body_take]
            offset += body_take
        out.append(
            SliceUnit(
                files=[path],
                line_count=len(chunk_lines),
                kind="large_split",
                note=f"forced_hunk_chunk:{g_name or 'anon'}:part{part}/{n_parts}",
                context_hunk_lists=dict(hunk_ctx),
                enclosing_groups=[g_name] if g_name else [],
                payloads={path: list(chunk_lines)},
                statuses={path: status},
            )
        )
        remaining -= take
        part += 1
    return out


def _emit_oversized_hunk(
    h: Hunk,
    *,
    path: str,
    status: str,
    g_name: str,
    hunk_ctx: dict,
    unit_max: int,
    allow_oversized_units: bool,
) -> List[SliceUnit]:
    if h.line_count <= unit_max or allow_oversized_units:
        return [
            SliceUnit(
                files=[path],
                line_count=h.line_count,
                kind="large_split",
                note=f"oversized_fn_split:{g_name or 'anon'}",
                context_hunk_lists=dict(hunk_ctx),
                enclosing_groups=[g_name] if g_name else [],
                payloads={path: list(h.lines)},
                statuses={path: status},
            )
        ]
    return _forced_hunk_chunk_units(
        h,
        path=path,
        status=status,
        g_name=g_name,
        hunk_ctx=hunk_ctx,
        unit_max=unit_max,
    )


def split_large_file(
    f: FileDiff,
    unit_max: int = DEFAULT_UNIT_MAX,
    allow_oversized_units: bool = False,
) -> List[SliceUnit]:
    groups = _group_hunks_by_enclosing(f.hunks)
    hunk_ctx = {f.path: f.hunk_list_summary()}
    units: List[SliceUnit] = []
    pending: List[Hunk] = []
    pending_names: List[str] = []

    def pending_lines() -> int:
        return sum(h.line_count for h in pending)

    def flush_pending():
        nonlocal pending, pending_names
        if not pending:
            return
        names = [n for n in pending_names if n]
        lines: List[str] = []
        for h in pending:
            lines.extend(h.lines)
        units.append(
            SliceUnit(
                files=[f.path],
                line_count=pending_lines(),
                kind="large_split",
                note=f"unit_of_{f.path}",
                context_hunk_lists=dict(hunk_ctx),
                enclosing_groups=names,
                payloads={f.path: lines},
                statuses={f.path: f.status},
            )
        )
        pending, pending_names = [], []

    def flush_hunk_chunk(chunk: List[Hunk], g_name: str) -> None:
        if not chunk:
            return
        lines: List[str] = []
        for x in chunk:
            lines.extend(x.lines)
        units.append(
            SliceUnit(
                files=[f.path],
                line_count=sum(x.line_count for x in chunk),
                kind="large_split",
                note=f"oversized_fn_split:{g_name or 'anon'}",
                context_hunk_lists=dict(hunk_ctx),
                enclosing_groups=[g_name] if g_name else [],
                payloads={f.path: lines},
                statuses={f.path: f.status},
            )
        )

    for group in groups:
        g_lines = sum(h.line_count for h in group)
        g_name = group[0].enclosing or ""

        if g_lines > unit_max:
            flush_pending()
            chunk: List[Hunk] = []
            for h in group:
                if h.line_count > unit_max:
                    flush_hunk_chunk(chunk, g_name)
                    chunk = []
                    units.extend(
                        _emit_oversized_hunk(
                            h,
                            path=f.path,
                            status=f.status,
                            g_name=g_name,
                            hunk_ctx=hunk_ctx,
                            unit_max=unit_max,
                            allow_oversized_units=allow_oversized_units,
                        )
                    )
                    continue
                if chunk and sum(x.line_count for x in chunk) + h.line_count > unit_max:
                    flush_hunk_chunk(chunk, g_name)
                    chunk = []
                chunk.append(h)
            flush_hunk_chunk(chunk, g_name)
            continue

        if pending and pending_lines() + g_lines > unit_max:
            flush_pending()
        pending.extend(group)
        pending_names.append(g_name)

    flush_pending()
    if not units:
        units.append(
            SliceUnit(
                files=[f.path],
                line_count=0,
                kind="large_split",
                context_hunk_lists=dict(hunk_ctx),
                payloads={f.path: []},
                statuses={f.path: f.status},
            )
        )
    return units


def pack_baseline(
    files: Sequence[FileDiff],
    slice_max: int = DEFAULT_SLICE_MAX,
) -> PackResult:
    ordered = sorted(files, key=lambda f: f.path)
    slices: List[SliceUnit] = []
    cur_files: List[FileDiff] = []
    cur_lines = 0
    large = 0

    def flush():
        nonlocal cur_files, cur_lines
        if not cur_files:
            return
        payloads = {}
        statuses = {}
        for x in cur_files:
            lines: List[str] = []
            for h in x.hunks:
                lines.extend(h.lines)
            payloads[x.path] = lines
            statuses[x.path] = x.status
        slices.append(
            SliceUnit(
                files=[x.path for x in cur_files],
                line_count=cur_lines,
                kind="baseline",
                payloads=payloads,
                statuses=statuses,
            )
        )
        cur_files, cur_lines = [], 0

    for f in ordered:
        n = f.line_count
        if n > slice_max:
            large += 1
            flush()
            lines: List[str] = []
            for h in f.hunks:
                lines.extend(h.lines)
            slices.append(
                SliceUnit(
                    files=[f.path],
                    line_count=n,
                    kind="baseline",
                    note=f"oversized_unsplit:{n}",
                    payloads={f.path: lines},
                    statuses={f.path: f.status},
                )
            )
            continue
        if cur_files and cur_lines + n > slice_max:
            flush()
        cur_files.append(f)
        cur_lines += n
    flush()

    total = sum(f.line_count for f in files)
    return PackResult(
        mode="baseline",
        slices=slices,
        file_count=len(files),
        total_diff_lines=total,
        large_files=large,
        large_file_units=0,
        code_test_copacks=0,
        module_groups_used=0,
    )


def _interaction_sort_key(f: FileDiff) -> Tuple:
    return (module_key(f.path), code_test_stem(f.path), 1 if is_test_path(f.path) else 0, f.path)


def pack_small_files(
    files: Sequence[FileDiff],
    pack_max: int = DEFAULT_PACK_MAX,
    group_modules: bool = True,
    group_tests: bool = True,
) -> Tuple[List[SliceUnit], int, int]:
    if not files:
        return [], 0, 0

    if group_modules or group_tests:
        ordered = sorted(files, key=_interaction_sort_key)
    else:
        ordered = sorted(files, key=lambda f: f.path)

    slices: List[SliceUnit] = []
    cur: List[FileDiff] = []
    cur_lines = 0
    copacks = 0
    modules_used = set()

    def flush():
        nonlocal cur, cur_lines, copacks
        if not cur:
            return
        paths = [x.path for x in cur]
        stems_code = set()
        stems_test = set()
        for x in cur:
            s = code_test_stem(x.path)
            if is_test_path(x.path):
                stems_test.add(s)
            else:
                stems_code.add(s)
        if stems_code & stems_test:
            copacks += 1
        for x in cur:
            modules_used.add(module_key(x.path))
        note_parts = []
        if group_modules:
            note_parts.append("module_group")
        if group_tests:
            note_parts.append("test_copack")
        payloads = {}
        statuses = {}
        for x in cur:
            lines: List[str] = []
            for h in x.hunks:
                lines.extend(h.lines)
            payloads[x.path] = lines
            statuses[x.path] = x.status
        slices.append(
            SliceUnit(
                files=paths,
                line_count=cur_lines,
                kind="small_pack",
                note="+".join(note_parts) or "path_order",
                payloads=payloads,
                statuses=statuses,
            )
        )
        cur, cur_lines = [], 0

    for f in ordered:
        n = f.line_count
        if cur and cur_lines + n > pack_max:
            flush()
        cur.append(f)
        cur_lines += n
    flush()
    return slices, copacks, len(modules_used)


def pack_arm_b(
    files: Sequence[FileDiff],
    split_threshold: int = DEFAULT_SLICE_MAX,
    unit_max: int = DEFAULT_UNIT_MAX,
    pack_max: int = DEFAULT_PACK_MAX,
    group_modules: bool = True,
    group_tests: bool = True,
    allow_oversized_units: bool = False,
) -> PackResult:
    large = [f for f in files if f.line_count > split_threshold]
    small = [f for f in files if f.line_count <= split_threshold]

    large_units: List[SliceUnit] = []
    for f in sorted(large, key=lambda x: x.path):
        large_units.extend(
            split_large_file(
                f,
                unit_max=unit_max,
                allow_oversized_units=allow_oversized_units,
            )
        )

    small_slices, copacks, n_mods = pack_small_files(
        small,
        pack_max=pack_max,
        group_modules=group_modules,
        group_tests=group_tests,
    )

    all_slices = large_units + small_slices
    total = sum(f.line_count for f in files)
    return PackResult(
        mode="arm_b",
        slices=all_slices,
        file_count=len(files),
        total_diff_lines=total,
        large_files=len(large),
        large_file_units=len(large_units),
        code_test_copacks=copacks,
        module_groups_used=n_mods if group_modules else 0,
    )


def render_slice_text(unit: SliceUnit) -> str:
    """Render a SliceUnit as live-harness === FILE: blocks (same shape as build_live_pr)."""
    parts: List[str] = []
    for path in unit.files:
        status = unit.statuses.get(path, "modified")
        payload = unit.payloads.get(path, [])
        block = [f"=== FILE: {path} ({status}) ==="]
        if unit.kind == "large_split" and path in unit.context_hunk_lists:
            block.append("# function-slicer: full-file hunk list (context)")
            for row in unit.context_hunk_lists[path]:
                block.append(f"# {row}")
            if unit.enclosing_groups:
                block.append(
                    "# enclosing_groups: " + ", ".join(unit.enclosing_groups)
                )
            if unit.note:
                block.append(f"# note: {unit.note}")
        if payload:
            block.extend(payload)
        else:
            block.append("[no textual patch]")
        parts.append("\n".join(block) + "\n")
    return "".join(parts)


def pack_live_slices(
    files: Sequence[FileDiff],
    *,
    function_slices: bool,
    slice_max: int = DEFAULT_SLICE_MAX,
    unit_max: int = DEFAULT_UNIT_MAX,
    pack_max: int = DEFAULT_PACK_MAX,
) -> PackResult:
    """Arm A (False) = baseline path-order; Arm B (True) = I3 function/hunk split."""
    if function_slices:
        return pack_arm_b(
            files,
            split_threshold=slice_max,
            unit_max=unit_max,
            pack_max=pack_max,
            group_modules=True,
            group_tests=True,
        )
    return pack_baseline(files, slice_max=slice_max)


# ---------------------------------------------------------------------------
# Synthetic fixture + unit smoke (no gt-private)
# ---------------------------------------------------------------------------


def _synth_hunk(old_start: int, new_start: int, n_body: int, enclosing: str) -> List[str]:
    lines = [f"@@ -{old_start},{n_body} +{new_start},{n_body} @@ {enclosing}"]
    for i in range(n_body):
        if i % 5 == 0:
            lines.append(f"+    // touch {enclosing} L{i}")
        elif i % 5 == 1:
            lines.append(f"-    // old {enclosing} L{i}")
        else:
            lines.append(f"     // ctx {enclosing} L{i}")
    return lines


def build_file_diff(path: str, hunk_specs: Sequence[Tuple[str, int]]) -> str:
    out = [
        f"diff --git a/{path} b/{path}",
        "index 1111111..2222222 100644",
        f"--- a/{path}",
        f"+++ b/{path}",
    ]
    old = 1
    new = 1
    for enc, body in hunk_specs:
        out.extend(_synth_hunk(old, new, body, enc))
        old += body
        new += body
    return "\n".join(out) + "\n"


def synthetic_multifn_large_diff() -> str:
    """One >500-line multi-function file used by the unit smoke."""
    hunks = [
        ("void Runtime::init()", 160),
        ("void Runtime::init()", 140),
        ("void Runtime::execute()", 220),
        ("void Runtime::shutdown()", 180),
        ("TensorRTEngine::build()", 200),
        ("TensorRTEngine::build()", 160),
        ("TensorRTEngine::serialize()", 150),
        ("KernelLauncher::launch()", 140),
    ]
    return build_file_diff("cpp/runtime/runtime.cpp", hunks)


def run_unit_smoke() -> dict:
    """Assert arm_b splits a synthetic >500-line multi-fn file into multiple units."""
    text = synthetic_multifn_large_diff()
    files = parse_unified_diff(text)
    assert len(files) == 1, files
    f = files[0]
    assert f.line_count > DEFAULT_SLICE_MAX, f.line_count
    base = pack_baseline(files)
    arm = pack_arm_b(files)
    base_units = [s for s in base.slices if f.path in s.files]
    arm_units = [s for s in arm.slices if s.kind == "large_split" and f.path in s.files]
    ok = (
        len(base_units) == 1
        and len(arm_units) >= 2
        and all(u.line_count <= DEFAULT_UNIT_MAX for u in arm_units)
        and arm.large_file_units >= 2
    )
    # Live render must produce === FILE blocks with payloads.
    rendered = [render_slice_text(u) for u in arm_units]
    render_ok = all("=== FILE:" in r and "@@" in r for r in rendered)
    return {
        "ok": bool(ok and render_ok),
        "file": f.path,
        "diff_lines": f.line_count,
        "baseline_slices": base.n_slices,
        "arm_b_slices": arm.n_slices,
        "large_file_units": arm.large_file_units,
        "max_unit_lines": max((u.line_count for u in arm_units), default=0),
        "unit_max": DEFAULT_UNIT_MAX,
        "render_ok": render_ok,
        "enclosing_groups_sample": arm_units[0].enclosing_groups if arm_units else [],
    }


def iter_diff_files(diffs_dir: Path) -> Iterator[Path]:
    if not diffs_dir.is_dir():
        raise FileNotFoundError(f"diffs dir not found: {diffs_dir}")
    found = []
    for root, _dirs, names in os.walk(diffs_dir):
        for name in names:
            if name.endswith(".diff") or name.endswith(".patch") or name == "snapshot.diff":
                found.append(Path(root) / name)
    for p in sorted(found):
        yield p


def pack_diff_path(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    files = parse_unified_diff(text)
    base = pack_baseline(files)
    arm = pack_arm_b(files)
    return {
        "label": path.name if path.name != "snapshot.diff" else path.parent.name,
        "path": str(path),
        "files": base.file_count,
        "diff_lines": base.total_diff_lines,
        "baseline_slices": base.n_slices,
        "arm_b_slices": arm.n_slices,
        "delta_slices": arm.n_slices - base.n_slices,
        "large_files": arm.large_files,
        "large_file_units": arm.large_file_units,
        "code_test_copacks": arm.code_test_copacks,
        "max_large_unit_lines": max(
            (s.line_count for s in arm.slices if s.kind == "large_split"),
            default=0,
        ),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Function-slicer pack smoke / unit test")
    ap.add_argument("--unit-smoke", action="store_true", help="Synthetic multi-fn split assert")
    ap.add_argument("--diffs-dir", type=Path, help="Directory of unified diffs to pack")
    ap.add_argument(
        "--diff",
        type=Path,
        action="append",
        default=[],
        help="Unified diff / snapshot.diff (repeatable)",
    )
    ap.add_argument("--json-out", type=Path, help="Write JSON summary")
    args = ap.parse_args(argv)

    report: dict = {"tool": "tools/function_slicer.py"}

    if args.unit_smoke or (not args.diffs_dir and not args.diff):
        unit = run_unit_smoke()
        report["unit_smoke"] = unit
        print(
            f"unit_smoke: ok={unit['ok']} lines={unit['diff_lines']} "
            f"base={unit['baseline_slices']} arm_b={unit['arm_b_slices']} "
            f"large_units={unit['large_file_units']} max_unit={unit['max_unit_lines']}"
        )
        if not unit["ok"]:
            if args.json_out:
                args.json_out.parent.mkdir(parents=True, exist_ok=True)
                args.json_out.write_text(json.dumps(report, indent=2) + "\n")
            return 1

    snaps = []
    for dpath in args.diff:
        snaps.append(pack_diff_path(dpath))
    if args.diffs_dir:
        for p in iter_diff_files(args.diffs_dir):
            snaps.append(pack_diff_path(p))
    if snaps:
        report["snapshots"] = snaps
        for row in snaps:
            print(
                f"{row['label']}: files={row['files']} lines={row['diff_lines']} "
                f"base={row['baseline_slices']} arm_b={row['arm_b_slices']} "
                f"delta={row['delta_slices']:+d} large={row['large_files']}->"
                f"{row['large_file_units']}u max_unit={row['max_large_unit_lines']}"
            )

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.json_out}")

    if report.get("unit_smoke") and not report["unit_smoke"]["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
