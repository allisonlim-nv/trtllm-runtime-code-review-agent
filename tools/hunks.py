"""Split a snapshot.diff (as written by build_live_pr.py: '=== FILE: path (status) ===' blocks of GitHub patches) into hunks with stable ids.
No code is executed; text parsing only."""
import re

HDR = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")


def parse_hunks(diff_text):
    """-> [{id, path, status, old_start, new_start, new_end, add, del, context, text}] in diff order; ids are H1, H2, ...
    A file with no textual patch (binary, mode change, huge diff) becomes one hunk with add=del=0 and note='no textual patch'."""
    out = []
    for block in re.split(r"(?m)^(?==== FILE: )", diff_text):
        m = re.match(r"=== FILE: (.+?) \((\w+)\) ===", block)
        if not m:
            continue
        path, status = m.group(1), m.group(2)
        body = block.split("\n", 1)[1] if "\n" in block else ""
        parts = [h for h in re.split(r"(?m)^(?=@@ )", body) if h.startswith("@@")]
        if not parts:
            out.append({"id": f"H{len(out) + 1}", "path": path, "status": status, "old_start": 0, "new_start": 0, "new_end": 0, "add": 0, "del": 0,
                        "context": "", "note": "no textual patch", "text": block.rstrip("\n") + "\n"})
            continue
        for h in parts:
            lines = h.rstrip("\n").split("\n"); hm = HDR.match(lines[0])
            if not hm:
                continue
            new_start = int(hm.group(3)); new_len = int(hm.group(4)) if hm.group(4) is not None else 1
            out.append({"id": f"H{len(out) + 1}", "path": path, "status": status, "old_start": int(hm.group(1)), "new_start": new_start,
                        "new_end": new_start + max(new_len, 1) - 1,
                        "add": sum(1 for l in lines[1:] if l.startswith("+")), "del": sum(1 for l in lines[1:] if l.startswith("-")),
                        "context": hm.group(5).strip(), "text": f"=== FILE: {path} ({status}) ===\n" + "\n".join(lines) + "\n"})
    return out


def render_index(hunks):
    """Compact text index for the planner: one line per hunk, plus the changed-file list."""
    files = {}
    for h in hunks:
        files.setdefault(h["path"], [h["status"], 0, 0]); files[h["path"]][1] += h["add"]; files[h["path"]][2] += h["del"]
    o = ["# Changed files", *(f"- {p} ({s}) +{a} -{d}" for p, (s, a, d) in files.items()), "", "# Hunks (id, file, new-side lines, +added -deleted, enclosing context from the diff header)"]
    for h in hunks:
        rng = f"{h['new_start']}-{h['new_end']}" if h["new_end"] else "-"
        o.append(f"{h['id']}  {h['path']}  new {rng}  +{h['add']} -{h['del']}" + (f"  | {h['context']}" if h["context"] else "") + (f"  [{h['note']}]" if h.get("note") else ""))
    return "\n".join(o) + "\n"
