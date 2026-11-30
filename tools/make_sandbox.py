"""Assemble an agent-visible sandbox for one gate (APFS clone copies: instant, copy-on-write, edits never touch originals).
Usage: python3 -I make_sandbox.py <lane_dir> <ctx_dir> <items.json> <sandbox_root> <label> [<label> ...]
  lane_dir  = outputs/team-runtime-<gate>/   ctx_dir = work/ctx<gate>/   items.json = PRIVATE ground-truth file (read only for the leak scan; never copied)
Layout: <sandbox_root>/lane/{bundles,traces,arms/...}  <sandbox_root>/ctx/<label>/   and prints the two path prefixes to substitute in agent prompts.
Copies only what agents may read: snapshot diffs, traces, bundle views, slices, instruction files (absolute paths rewritten to the sandbox), repo trees. Never copies gt/raw/items/need/grading/frozen/PREREGISTRATION/RUNBOOK.
Then scans the sandbox for ground truth (ids, claim text) and for symlinks that leave it; exit 1 on any hit."""
import sys, os, re, json, shutil, subprocess, pathlib
lane, ctx, items_f, sb = [pathlib.Path(x).resolve() for x in sys.argv[1:5]]
labels = sys.argv[5:]
SB = sb.resolve(); (SB / 'lane').mkdir(parents=True, exist_ok=True); (SB / 'ctx').mkdir(exist_ok=True)
def clone(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists(): shutil.rmtree(dst) if dst.is_dir() else dst.unlink()
    subprocess.run(['cp', '-cR', str(src), str(dst)], check=True)
rw = lambda t: t.replace(str(lane) + '/', str(SB / 'lane') + '/').replace(str(ctx) + '/', str(SB / 'ctx') + '/')
for L in labels:
    clone(ctx / L, SB / 'ctx' / L)
    for rel in (f'bundles/{L}', f'traces/{L}.md', f'arms/bundle/views/{L}', f'arms/base/slices/{L}'):
        if (lane / rel).exists(): clone(lane / rel, SB / 'lane' / rel)
    readme = SB / 'ctx' / L / 'README.md'
    if readme.exists():
        readme.write_text(re.sub(r'\.\./\.\./\.\./outputs/[^/\s]+/', str(SB / 'lane') + '/', readme.read_text()))
for sub in ('base', 'test', 'bundle'):
    d = lane / 'arms' / sub
    if d.exists():
        for f in d.glob('*.md'):
            (SB / 'lane' / 'arms' / sub).mkdir(parents=True, exist_ok=True)
            (SB / 'lane' / 'arms' / sub / f.name).write_text(rw(f.read_text()))
    for o in ('candidates', 'judge'): (SB / 'lane' / 'arms' / sub / o).mkdir(parents=True, exist_ok=True)
# leak scan
items = json.load(open(items_f))
pats = [re.escape(g['gt_id']) for g in items] + [re.escape(re.sub(r'\s+', ' ', g['claim'])[:60]) for g in items]
rx = re.compile('|'.join(pats)); bad = []
for p in (SB / 'lane').rglob('*'):
    if p.is_file() and p.stat().st_size < 5_000_000:
        try: t = p.read_text(errors='ignore')
        except Exception: continue
        if rx.search(re.sub(r'\s+', ' ', t)): bad.append(str(p))
links = []
for p in SB.rglob('*'):
    if p.is_symlink():
        tgt = os.path.realpath(p)
        if not tgt.startswith(str(SB)): links.append(f'{p} -> {tgt}')
names = [str(p) for p in SB.rglob('*') if re.search(r'(^|/)(gt|raw|gt-private|items\.json|need\.json|grading|frozen)(/|$)', str(p.relative_to(SB)))]
print('sandbox', SB, '| labels', len(labels), '| ground-truth text hits', len(bad), '| escaping symlinks', len(links), '| forbidden names', len(names))
for x in bad[:10] + links[:10] + names[:10]: print('  FLAG', x)
print('prompt prefixes: LANE =', SB / 'lane', ' CTX =', SB / 'ctx')
sys.exit(1 if (bad or names) else 0)
