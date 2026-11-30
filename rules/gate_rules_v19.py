"""v19 gate runner (frozen). Decision rules: outputs/team-runtime-v19rules/PREREGISTRATION.md.
Decision rules R1,R6 = pinned ruff 0.17.6 (F821 whole file; E701/E702 added lines); R3,R4 = stdlib rules from lint_rules_v19.py; R2,R5 reported only. Renames-only files are not linted.
Usage: python3 -I gate_rules_v19.py <lane_dir> <ctx_dir> <out_json>   -> {label: [{id, rule, path, line, msg, counted}]}"""
import json, re, subprocess, sys, os
lane, ctx, OUT = sys.argv[1].rstrip('/') + '/', sys.argv[2].rstrip('/') + '/', sys.argv[3]
RUFF = '<WORKSPACE>/ruff-tools/venv/bin/ruff'
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lint_rules_v19.py')).read().split('\nres = {}')[0]
sys.argv = ['x', lane, ctx]; g = {}; exec(compile(src, 'lint_rules_v19.py', 'exec'), g)   # defines added(), check(), BUILTIN
COUNTED = {'R1', 'R3', 'R4', 'R6'}
res = {}
for n in json.load(open(lane + 'need.json')):
    L = n['label']; adds = g['added'](open(f'{lane}bundles/{L}/snapshot.diff').read()); F = []; err = []
    for path, add in adds.items():
        if not path or not path.endswith('.py'): continue
        fp = f'{ctx}/{L}/tree/{path}'
        if not os.path.exists(fp): continue
        r = subprocess.run([RUFF, 'check', '--isolated', '--select', 'F821,E701,E702', '--output-format', 'json', fp], capture_output=True, text=True)
        try:
            for o in json.loads(r.stdout):
                ln = o['location']['row']
                if o['code'] == 'F821': F.append(('R1', path, ln, o['message']))
                elif ln in add: F.append(('R6', path, ln, o['message']))
        except Exception: err.append(('ruff', path))
        try: tree = __import__('ast').parse(open(fp).read())
        except SyntaxError: err.append(('parse', path)); continue
        for rule, ln, msg in [(x['rule'], x['line'], x['msg']) for x in g['check'](path, tree, add, bool(re.search(r'(^|/)(tests?|unittest)/|test_[^/]*\.py$|_test\.py$', path)))]:
            if rule in ('R3', 'R4', 'R2', 'R5'): F.append((rule, path, ln, msg))
    res[L] = dict(errors=err, findings=[dict(id=f'{L}-lint-{i}', rule=r, path=p, line=l, msg=m, counted=r in COUNTED) for i, (r, p, l, m) in enumerate(F, 1)])
json.dump(res, open(OUT, 'w'), indent=1)
print(len(res), 'snapshots', sum(len(v['findings']) for v in res.values()), 'findings', sum(len(v['errors']) for v in res.values()), 'errors')
