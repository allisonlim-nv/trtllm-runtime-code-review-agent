"""Deterministic lint rules R1-R6 over added lines of a snapshot (stdlib ast only; no PR code executed). Spec: outputs/team-runtime-v19rules/RULES_SPEC.md
Usage: python3 -I lint_rules_v19.py <lane_dir> <ctx_dir> [label ...]  -> prints JSON {label: [findings]} to stdout and writes lint_findings.json in the lane's v19 folder."""
import ast, builtins, json, re, sys, os
lane, ctx = sys.argv[1].rstrip('/') + '/', sys.argv[2].rstrip('/') + '/'
OUT = '<ROOT>/outputs/team-runtime-v19rules/lint_findings.json'
BUILTIN = set(dir(builtins)) | {'__file__', '__name__', '__doc__', '__spec__', '__path__', '__builtins__', '__class__', '__annotations__'}

def added(diff):
    files = {}; cur = None; ln = 0
    for line in diff.split('\n'):
        m = re.match(r'=== FILE: (.+?) \((\w+)\) ===', line)
        if m: cur = m.group(1) if m.group(2) != 'deleted' else None; files.setdefault(cur, set()) if cur else None; continue
        m = re.match(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@', line)
        if m and cur: ln = int(m.group(1)); continue
        if cur and line.startswith('+') and not line.startswith('+++'): files[cur].add(ln); ln += 1
        elif cur and line.startswith(' '): ln += 1
    return files

def bound_names(tree):
    b = set(); star = False
    for n in ast.walk(tree):
        if isinstance(n, ast.Import): b |= {(a.asname or a.name.split('.')[0]) for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                if a.name == '*': star = True
                b.add(a.asname or a.name)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            b.add(n.name)
            if not isinstance(n, ast.ClassDef):
                a = n.args
                for x in a.args + a.kwonlyargs + a.posonlyargs + ([a.vararg] if a.vararg else []) + ([a.kwarg] if a.kwarg else []): b.add(x.arg)
        elif isinstance(n, ast.Lambda):
            a = n.args
            for x in a.args + a.kwonlyargs + a.posonlyargs + ([a.vararg] if a.vararg else []) + ([a.kwarg] if a.kwarg else []): b.add(x.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)): b.add(n.id)
        elif isinstance(n, ast.ExceptHandler) and n.name: b.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)): b |= set(n.names)
        elif isinstance(n, ast.MatchAs) and n.name: b.add(n.name)
        elif isinstance(n, ast.MatchStar) and n.name: b.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest: b.add(n.rest)
    return b, star

def in_try(parents, node):
    p = parents.get(node)
    while p is not None:
        if isinstance(p, ast.Try):
            for h in p.handlers:
                t = h.type
                names = [] if t is None else [x.id for x in (t.elts if isinstance(t, ast.Tuple) else [t]) if isinstance(x, ast.Name)]
                if t is None or 'Exception' in names or 'UnicodeDecodeError' in names or 'ValueError' in names: return True
        p = parents.get(p)
    return False

def check(path, tree, add, is_test):
    F = []; parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    bound, star = bound_names(tree)
    fixtures = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any('fixture' in ast.dump(d) for d in n.decorator_list)}
    for n in ast.walk(tree):
        ln = getattr(n, 'lineno', None)
        if ln is None: continue
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and not star and n.id not in bound and n.id not in BUILTIN:
            F.append(('R1', ln, f'undefined name {n.id}'))
        if ln not in add: continue
        if isinstance(n, ast.JoinedStr) and n.values and isinstance(n.values[0], ast.Constant) and isinstance(n.values[0].value, str) and re.match(r'https?://', n.values[0].value) and any(isinstance(v, ast.FormattedValue) for v in n.values):
            F.append(('R2', ln, 'f-string builds URL with hard-coded scheme'))
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str) and re.match(r'https?://', n.left.value):
            F.append(('R2', ln, 'concatenation builds URL with hard-coded scheme'))
        if is_test and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = n.args; pos = a.posonlyargs + a.args
            dflt = [x.arg for x, d in zip(pos[len(pos) - len(a.defaults):], a.defaults)] + [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]
            hit = [x for x in dflt if x in fixtures]
            if hit: F.append(('R3', ln, f'parameter default shadows pytest fixture {hit}'))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'decode' and not any(k.arg == 'errors' for k in n.keywords) and len(n.args) <= 1 and (not n.args or (isinstance(n.args[0], ast.Constant) and str(n.args[0].value).lower().replace('-', '') == 'utf8')) and not (isinstance(n.func.value, ast.Call) and 'b64' in ast.dump(n.func.value.func).lower()) and not in_try(parents, n):
            F.append(('R4', ln, '.decode() without errors= outside a catching try'))
        if isinstance(n, ast.ExceptHandler):
            t = n.type; broad = t is None or (isinstance(t, ast.Name) and t.id in ('Exception', 'BaseException'))
            if broad and not any(isinstance(x, ast.Raise) for b in n.body for x in ast.walk(b)): F.append(('R5', ln, 'broad except without raise'))
        if isinstance(n, (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = n.body
            if body and body[0].lineno == n.lineno and not (isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and body[0].value.value is Ellipsis): F.append(('R6', ln, 'one-line compound statement'))
    return [dict(rule=r, path=path, line=l, msg=m) for r, l, m in F]

res = {}
labels = sys.argv[3:] or [n['label'] for n in json.load(open(lane + 'need.json'))]
for L in labels:
    diff = open(f'{lane}bundles/{L}/snapshot.diff').read(); adds = added(diff); F = []
    for path, add in adds.items():
        if not path or not path.endswith('.py'): continue
        fp = f'{ctx}/{L}/tree/{path}'
        if not os.path.exists(fp): continue
        try: tree = ast.parse(open(fp).read())
        except SyntaxError: continue
        F += check(path, tree, add, bool(re.search(r'(^|/)(tests?|unittest)/|test_[^/]*\.py$|_test\.py$', path)))
    res[L] = F
json.dump(res, open(OUT, 'w'), indent=1)
print(len(res), 'snapshots', sum(len(v) for v in res.values()), 'findings')
