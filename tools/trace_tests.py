"""Static test tracer (v16 probe). Reads a frozen PR diff and the repo tree at the snapshot commit.
No PR code is executed: regex/ast/grep only. Output: a markdown report of
  A. test functions changed by the diff
  B. changed non-test things (defs, new attributes, removed/new messages, field/signature changes) and the tests that touch them
  C. calls in tests whose arguments no longer satisfy a changed class/function definition (missing required args)
  D. added test files not referenced in any test list
Usage: python3 trace_tests.py <diff> <tree> [out.md]
"""
import ast, os, re, sys, collections

TEST_PATH = re.compile(r'(^|/)(tests?|unittests?|cpp/tests)/|(^|/)test_[^/]*\.py$|_test\.(py|cpp|cu|cc)$|Test\.(cpp|cu|cc)$|(^|/)conftest\.py$')
CODE_EXT = ('.py', '.cpp', '.cu', '.cc', '.h', '.hpp', '.cuh')
GENERIC = set('self cls None True False args kwargs data name value result config model request requests input inputs output outputs size shape dtype device tensor torch int float str bool list dict set tuple type len range print return import from class def lambda assert raise with while else elif try except finally pass break continue yield async await and not'.split())


def parse_diff(path):
    files, cur = {}, None
    for ln in open(path, errors='replace'):
        if ln.startswith('=== FILE: '):
            m = re.match(r'=== FILE: (.+?) \((\w+)', ln.strip())
            cur = m.group(1) if m else None
            if cur: files[cur] = {'status': m.group(2), 'add': [], 'rem': [], 'ctx': set()}
        elif cur and ln.startswith('@@'):
            m = re.match(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@\s*(.*)', ln.strip())
            if m:
                files[cur]['hunk_new'] = int(m.group(1))
                if m.group(2): files[cur]['ctx'].add(m.group(2).strip())
        elif cur and not ln.startswith(('---', '+++', '\\')):
            if ln.startswith('+'): files[cur]['add'].append(ln[1:].rstrip('\n'))
            elif ln.startswith('-'): files[cur]['rem'].append(ln[1:].rstrip('\n'))
    return files


class Tree:
    def __init__(s, root):
        s.root = root; s.files = {}; s.tests = {}; s.lists = {}
        for d, ds, fs in os.walk(root):
            ds[:] = [x for x in ds if x not in ('.git', '3rdparty', 'node_modules')]
            for f in fs:
                rel = os.path.relpath(os.path.join(d, f), root)
                if f.endswith(CODE_EXT):
                    s.files[rel] = None
                    if TEST_PATH.search(rel): s.tests[rel] = None
                elif f.endswith(('.yml', '.yaml')) and 'test_lists' in rel: s.lists[rel] = None
    def text(s, rel):
        store = s.tests if rel in s.tests else s.lists if rel in s.lists else s.files
        if store.get(rel) is None:
            try: store[rel] = open(os.path.join(s.root, rel), errors='replace').read()
            except Exception: store[rel] = ''
        return store[rel]


def enclosing(lines, i):
    """Nearest enclosing def/class (python) or TEST macro (c++) above line index i (0-based)."""
    ind = len(lines[i]) - len(lines[i].lstrip()); out = []
    for j in range(i, -1, -1):
        l = lines[j]
        m = re.match(r'\s*(?:async\s+)?(?:def|class)\s+(\w+)', l)
        if m:
            li = len(l) - len(l.lstrip())
            if li <= ind or not out: out.append(m.group(1)); ind = li - 1 if li else -1
            if li == 0: break
        m = re.match(r'\s*(TEST(?:_F|_P)?)\(([^)]*)\)', l)
        if m: out.append(m.group(0).strip()[:80]); break
    return '.'.join(reversed(out)) or '<module>'


def things_from_diff(files):
    """Changed non-test things worth searching for in tests."""
    T = []  # (kind, term, detail)
    for f, d in files.items():
        if TEST_PATH.search(f) or not f.endswith(CODE_EXT): continue
        add, rem = d['add'], d['rem']
        for l in add + rem:
            m = re.match(r'\s*(?:async\s+)?def\s+(\w+)\(', l) or re.match(r'\s*class\s+(\w+)', l)
            if m and m.group(1) not in GENERIC and not m.group(1).startswith('__'):
                T.append(('def/class', m.group(1), f))
        for c in d['ctx']:
            m = re.match(r'(?:async\s+)?(?:def|class)\s+(\w+)', c)
            if m and not m.group(1).startswith('__'): T.append(('hunk-context def', m.group(1), f))
        for l in add:
            for a in re.findall(r'self\.(\w+)\s*(?::[^=]+)?=(?!=)', l):
                if a not in GENERIC: T.append(('new/changed attribute', a, f))
            m = re.match(r'\s+(\w+)\s*:\s*[^=#]+?(\s*=.*)?$', l)
            if m and m.group(1) not in GENERIC and not l.strip().startswith(('#', 'return', 'raise')) and 'def ' not in l and '(' not in l.split('#')[0].split('=')[0]:
                T.append(('field', m.group(1), f + (' (no default)' if not m.group(2) else ' (has default)')))
        remtxt = '\n'.join(rem)
        for lit in re.findall(r'["\']([^"\'\n]{14,100})["\']', remtxt):
            T.append(('removed message/string', lit, f))
        for lit in re.findall(r'(?:raise|Exception|Error|warn|log\w*)\b[^\n"\']*["\']([^"\'\n]{14,100})["\']', '\n'.join(add)):
            T.append(('new message', lit, f))
        for l in add:
            for nm in re.findall(r'\b([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)\b', l):
                T.append(('class name', nm, f))
            for nm in re.findall(r'\b([a-z]+(?:_[a-z0-9]+){2,})\b', l):
                if nm not in GENERIC and len(nm) >= 14: T.append(('identifier', nm, f))
    seen, out = set(), []
    for k, t, d in T:
        if (k, t) in seen: continue
        seen.add((k, t)); out.append((k, t, d))
    return out


def search_tests(tree, term, cap=4, exclude=()):
    hits, nfiles = [], 0
    rx = re.compile(re.escape(term), re.I if re.match(r'^[a-z_]+$', term) is None else 0)
    for rel in tree.tests:
        if rel in exclude: continue
        t = tree.text(rel)
        if term not in t and not rx.search(t): continue
        nfiles += 1
        lines = t.split('\n')
        for i, l in enumerate(lines):
            if term in l:
                hits.append((rel, i + 1, enclosing(lines, i), l.strip()[:140]))
    return hits, nfiles


def sig_checks(tree, files):
    """Calls in tests that miss a required argument of a class/function whose definition the diff changed."""
    defs = {}
    for f, d in files.items():
        if TEST_PATH.search(f) or not f.endswith('.py'): continue
        names = {m.group(1) for l in d['add'] + d['rem'] for m in [re.match(r'\s*(?:async\s+)?(?:def|class)\s+(\w+)', l)] if m}
        names |= {m.group(1) for c in d['ctx'] for m in [re.match(r'(?:async\s+)?(?:def|class)\s+(\w+)', c)] if m}
        fields_changed = [l for l in d['add'] if re.match(r'\s+\w+\s*:\s*[^=]+$', l)]
        try: t = ast.parse(tree.text(f))
        except Exception: continue
        for n in ast.walk(t):
            if isinstance(n, ast.ClassDef):
                req = None
                flds = [b for b in n.body if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name)]
                init = next((b for b in n.body if isinstance(b, ast.FunctionDef) and b.name == '__init__'), None)
                if init:
                    a = init.args; pos = [x.arg for x in a.args][1:]; nd = len(a.defaults)
                    req = pos[:len(pos) - nd] + [x.arg for x, dd in zip(a.kwonlyargs, a.kw_defaults) if dd is None]
                elif flds and (n.name in names or fields_changed):
                    req = [b.target.id for b in flds if b.value is None and not (isinstance(b.annotation, ast.Subscript) and getattr(b.annotation.value, 'id', '') == 'ClassVar')]
                if req and (n.name in names or (fields_changed and flds)): defs[n.name] = (req, f)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names and not n.name.startswith('__'):
                a = n.args; pos = [x.arg for x in a.args]
                if pos and pos[0] in ('self', 'cls'): pos = pos[1:]
                nd = len(a.defaults); req = pos[:len(pos) - nd] + [x.arg for x, dd in zip(a.kwonlyargs, a.kw_defaults) if dd is None]
                if req: defs.setdefault(n.name, (req, f))
    out = []
    for rel in tree.tests:
        if not rel.endswith('.py'): continue
        t = tree.text(rel)
        if not any(nm in t for nm in defs): continue
        try: mod = ast.parse(t)
        except Exception: continue
        lines = t.split('\n')
        for n in ast.walk(mod):
            if not isinstance(n, ast.Call): continue
            fn = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else None
            if fn not in defs: continue
            if any(isinstance(a, ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords): continue
            req, src = defs[fn]
            kw = {k.arg for k in n.keywords}
            missing = [r for i, r in enumerate(req) if i >= len(n.args) and r not in kw]
            if missing: out.append((rel, n.lineno, enclosing(lines, n.lineno - 1), fn, missing, src))
    return out


def bypass_constructions(tree, classes):
    """Tests that build an instance without running __init__ (object.__new__, __new__, spec-less mocks)."""
    out = []
    for rel in tree.tests:
        t = tree.text(rel)
        for c in classes:
            if c not in t: continue
            lines = t.split('\n')
            for i, l in enumerate(lines):
                if c in l and re.search(r'__new__|MagicMock\(spec|create_autospec|SimpleNamespace', l):
                    out.append((rel, i + 1, enclosing(lines, i), c, l.strip()[:140]))
    return out


def classes_with_changed_init_attrs(tree, files):
    out = {}
    for f, d in files.items():
        if TEST_PATH.search(f) or not f.endswith('.py'): continue
        attrs = {m for l in d['add'] for m in re.findall(r'self\.(\w+)\s*(?::[^=]+)?=(?!=)', l)}
        if not attrs: continue
        try: t = ast.parse(tree.text(f))
        except Exception: continue
        for n in ast.walk(t):
            if isinstance(n, ast.ClassDef):
                init = next((b for b in n.body if isinstance(b, ast.FunctionDef) and b.name == '__init__'), None)
                if init:
                    mine = {a for a in attrs if any(isinstance(x, ast.Attribute) and x.attr == a and isinstance(x.ctx, ast.Store) for x in ast.walk(init))}
                    if mine: out[n.name] = (sorted(mine), f)
    return out


def changed_test_funcs(files, cap_fn=12, cap_lines=30):
    out = []
    for f, d in files.items():
        if not TEST_PATH.search(f): continue
        names = []
        for l in d['add'] + d['rem']:
            m = re.match(r'\s*(?:async\s+)?def\s+(\w+)', l) or re.match(r'\s*(TEST(?:_F|_P)?\([^)]*\))', l)
            if m: names.append(m.group(1))
        names += [m.group(1) for c in d['ctx'] for m in [re.match(r'(?:async\s+)?def\s+(\w+)', c)] if m]
        out.append((f, d['status'], list(dict.fromkeys(names)), d))
    return out


def required_params(n):
    """Required parameter names of a class (its __init__ or dataclass-style fields) or function node; None if unknown."""
    if isinstance(n, ast.ClassDef):
        init = next((b for b in n.body if isinstance(b, ast.FunctionDef) and b.name == '__init__'), None)
        if init:
            a = init.args; pos = [x.arg for x in a.args][1:]; nd = len(a.defaults)
            return pos[:len(pos) - nd] + [x.arg for x, dd in zip(a.kwonlyargs, a.kw_defaults) if dd is None]
        flds = [b for b in n.body if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name)]
        if flds:
            return [b.target.id for b in flds if b.value is None and not (isinstance(b.annotation, ast.Subscript) and getattr(b.annotation.value, 'id', '') == 'ClassVar')]
        return None
    a = n.args; pos = [x.arg for x in a.args]
    if pos and pos[0] in ('self', 'cls'): pos = pos[1:]
    nd = len(a.defaults)
    return pos[:len(pos) - nd] + [x.arg for x, dd in zip(a.kwonlyargs, a.kw_defaults) if dd is None]


def sig_checks_changed_tests(tree, files):
    """v18 addition: calls inside CHANGED test files checked against ANY uniquely defined class/function in the tree
    (the probe only checked definitions that the diff changed)."""
    ctests = [f for f in files if TEST_PATH.search(f) and f.endswith('.py') and os.path.exists(os.path.join(tree.root, f))]
    calls = []  # (file, lineno, enclosing, name, n_args, kwargs)
    imported_by_file = {}
    names = set()
    for f in ctests:
        t = tree.text(f)
        try: mod = ast.parse(t)
        except Exception: continue
        lines = t.split('\n')
        imported = {}   # local name -> module path (dotted) it was imported from
        for n in ast.walk(mod):
            if isinstance(n, ast.ImportFrom) and n.module:
                for a in n.names: imported[a.asname or a.name] = (n.module, a.name)
        imported_by_file[f] = imported
        for n in ast.walk(mod):
            if not isinstance(n, ast.Call): continue
            fn = n.func.id if isinstance(n.func, ast.Name) else None   # only names imported into the test file (precision)
            if not fn or fn in GENERIC or fn.startswith('__') or fn not in imported: continue
            if any(isinstance(a, ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords): continue
            names.add(fn); calls.append((f, n.lineno, enclosing(lines, n.lineno - 1), fn, len(n.args), {k.arg for k in n.keywords}))
    if not names: return []
    defs = collections.defaultdict(list)
    rx = re.compile(r'^\s*(?:async\s+)?(?:class|def)\s+(\w+)', re.M)
    for rel in tree.files:
        if rel in tree.tests or not rel.endswith('.py'): continue
        t = tree.text(rel)
        hit = [m for m in set(rx.findall(t)) if m in names]
        if not hit: continue
        try: mod = ast.parse(t)
        except Exception: continue
        for n in ast.walk(mod):
            if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names:
                defs[n.name].append((rel, required_params(n)))
    out = []
    for f, ln, enc, fn, na, kw in calls:
        d = defs.get(fn)
        if not d or len(d) != 1 or d[0][1] is None: continue
        mod_path = imported_by_file.get(f, {}).get(fn)
        if not mod_path or not (d[0][0][:-3].replace('/', '.').endswith(mod_path[0]) or d[0][0].endswith('/__init__.py') and d[0][0][:-12].replace('/', '.').endswith(mod_path[0])): continue
        req = d[0][1]; missing = [r for i, r in enumerate(req) if i >= na and r not in kw]
        if missing: out.append((f, ln, enc, fn, missing, d[0][0]))
    return out


def cap(text, n):
    return text if len(text) <= n else text[:n] + f'\n[truncated: {len(text) - n} characters omitted]'


CAPS = {'A': 9000, 'B': 12000, 'C': 6000, 'D': 3000}   # total at most about 30,000 characters


def main(diff, treeroot, outp=None):
    files = parse_diff(diff); tree = Tree(treeroot)
    changed_tests = changed_test_funcs(files)
    ctest_files = {f for f, *_ in changed_tests}
    A = ['# Test trace\n', '## A. test files and test functions changed by the diff']
    for f, st, names, d in changed_tests:
        A.append(f'- {f} ({st}); +{len(d["add"])}/-{len(d["rem"])} lines; functions touched: ' + (', '.join(names[:20]) or '(none by name)'))
        A.append('```\n' + '\n'.join(d['add'][:40])[:1800] + '\n```')
    B = ['\n## B. changed non-test things and tests that mention them']
    things = things_from_diff(files); rank = []
    for k, t, d in things:
        hits, nf = search_tests(tree, t, exclude=ctest_files)
        if not hits or nf > 12: continue
        rank.append((nf, k, t, d, hits))
    rank.sort(key=lambda x: (x[0], x[1]))
    for nf, k, t, d, hits in rank[:25]:
        B.append(f'- [{k}] `{t}` (from {d}) appears in {nf} existing test file(s):')
        for rel, ln, enc, txt in hits[:4]: B.append(f'    - {rel}:{ln} in {enc}: `{txt}`')
    inchg = [(t, f) for k, t, d in things for f in ctest_files if t in tree.text(f)]
    if inchg: B.append('- terms from the diff that also appear in changed test files: ' + '; '.join(f'`{t}` in {f}' for t, f in inchg[:20]))
    C = ['\n## C. calls in tests that miss required arguments']
    sc = sig_checks(tree, files)
    for rel, ln, enc, fn, missing, src in sc[:25]:
        C.append(f'- {rel}:{ln} in {enc}: `{fn}(...)` omits required {missing} (definition changed in {src})')
    sc2 = sig_checks_changed_tests(tree, files)
    for rel, ln, enc, fn, missing, src in sc2[:25]:
        C.append(f'- {rel}:{ln} in {enc} (changed test): `{fn}(...)` omits required {missing} (defined in {src})')
    if not sc and not sc2: C.append('- none found')
    C.append('\n## C2. tests that build an instance of a class with new __init__ attributes without running __init__')
    ci = classes_with_changed_init_attrs(tree, files)
    for c, (attrs, f) in ci.items(): C.append(f'- class `{c}` ({f}) gained init attributes: ' + ', '.join(f'`{a}`' for a in attrs))
    bc = bypass_constructions(tree, ci)
    for rel, ln, enc, c, txt in bc[:20]: C.append(f'- {rel}:{ln} in {enc}: builds `{c}` without __init__: `{txt}`')
    if not bc: C.append('- none found')
    D = ['\n## D. added test files not referenced in any test list']
    lists = sorted(tree.lists)
    for f, st, names, d in changed_tests:
        if st != 'added' or not f.endswith('.py'): continue
        base = os.path.basename(f); ref = [l for l in lists if base in tree.text(l) or f in tree.text(l)]
        D.append(f'- {f}: ' + (f'listed in {ref}' if ref else 'NOT referenced in any test list (checked: ' + ', '.join(os.path.basename(l) for l in lists if 'l0_' in l)[:400] + ')'))
    rep = '\n'.join([cap('\n'.join(A), CAPS['A']), cap('\n'.join(B), CAPS['B']), cap('\n'.join(C), CAPS['C']), cap('\n'.join(D), CAPS['D'])])
    if outp: open(outp, 'w').write(rep)
    return rep


if __name__ == '__main__':
    r = main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    print(len(r), 'chars')
