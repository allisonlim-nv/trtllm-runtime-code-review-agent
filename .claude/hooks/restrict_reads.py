#!/usr/bin/env python3
"""PreToolUse hook for the review-reader agent: allow Read/Grep/Glob only on paths under the roots listed in
$CLAUDE_PROJECT_DIR/.claude/allowed_roots.txt (one directory per line). Fails closed: no roots file, an unparsable
input, a missing path, or a path outside every root all block the call (exit 2)."""
import json, os, sys
def deny(msg):
    print(f'restrict_reads: {msg}', file=sys.stderr); sys.exit(2)
try:
    d = json.load(sys.stdin)
except Exception:
    deny('could not parse hook input')
proj = os.environ.get('CLAUDE_PROJECT_DIR') or d.get('cwd') or os.getcwd()
if os.environ.get('HARNESS_HOOK_LOG'):  # optional diagnostic log: one JSON line per call
    try: open(os.environ['HARNESS_HOOK_LOG'], 'a').write(json.dumps({'tool': d.get('tool_name'), 'input': d.get('tool_input'), 'agent': d.get('agent_type')}) + '\n')
    except Exception: pass
rf = os.path.join(proj, '.claude', 'allowed_roots.txt')
try:
    roots = [os.path.realpath(os.path.expanduser(l.strip())) for l in open(rf) if l.strip() and not l.startswith('#')]
except Exception:
    roots = []
if not roots: deny('no allowed roots configured')
tool, ti, cwd = d.get('tool_name'), d.get('tool_input') or {}, d.get('cwd') or os.getcwd()
def inside(p):
    p = os.path.realpath(os.path.join(cwd, os.path.expanduser(p)))
    return any(p == r or p.startswith(r + os.sep) for r in roots)
if tool == 'Read': paths = [ti.get('file_path')]
elif tool in ('Grep', 'Glob'):
    paths = [ti.get('path')]
    pat = ti.get('pattern') if tool == 'Glob' else None
    if pat and os.path.isabs(pat): paths.append(pat.split('*')[0].rstrip('/') or '/')
else: deny(f'tool {tool} not permitted')
if not all(paths): deny(f'{tool} needs an explicit path')
for p in paths:
    if not inside(p): deny(f'{p} is outside the allowed roots')
sys.exit(0)
