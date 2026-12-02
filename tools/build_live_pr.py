"""Live review of one public PR with the production harness (config v2: 3 Sonnet whole-diff specialists, sliced Sonnet reviewers, one Opus judge, cut 8+floor(lines/250)).
Usage: python3 -I tools/build_live_pr.py <pr> <head-sha> [--isolated] [--function-slices]
--isolated: use prompts/isolated (structured output, no output files, judge gets candidates inline) for workflows/run_live_isolated.js.
--function-slices: Arm B / I3 — split files >500 diff lines at hunk/function boundaries into <=~400-line units (also HARNESS_FUNCTION_SLICES=1). Default off = Arm A path-order packs. STRUCTURAL-ARM gate still required before ADOPT.
Env: TRTLLM_CLONE = path to a local NVIDIA/TensorRT-LLM clone (default ./TensorRT-LLM); HARNESS_RUNS = output root (default ./runs); HARNESS_FUNCTION_SLICES=1 enables function-aware splits.
Needs `gh` logged in. Public GitHub data only; no ground truth exists for a live PR.
Writes $HARNESS_RUNS/ctx/<label>/{tree,base-of-changed-files,README.md} and $HARNESS_RUNS/live<pr>/{bundles,arms/base,prompt.txt,judge.txt,workflow_args.json}.
Instruction files come from prompts/production/ with {LANE} and {CTX} substituted."""
import os, sys, json, re, shutil, subprocess, time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / 'tools'))
import function_slicer as fs  # noqa: E402

ISO = '--isolated' in sys.argv
FUNC = '--function-slices' in sys.argv or os.environ.get('HARNESS_FUNCTION_SLICES', '').strip() in ('1', 'true', 'True', 'yes', 'YES')
sys.argv = [a for a in sys.argv if a not in ('--isolated', '--function-slices')]
pr, sha = sys.argv[1], sys.argv[2]; label = f'{pr}@{sha[:8]}'; repo = 'NVIDIA/TensorRT-LLM'
RUNS = Path(os.environ.get('HARNESS_RUNS', 'runs')).resolve(); G = Path(os.environ.get('TRTLLM_CLONE', 'TensorRT-LLM')).resolve()
# the read-restriction hook (.claude/hooks/restrict_reads.py) only allows paths under the roots listed here
_ar = HERE / '.claude' / 'allowed_roots.txt'; _ar.parent.mkdir(exist_ok=True)
_cur = _ar.read_text().split() if _ar.exists() else []
if str(RUNS) not in _cur: _ar.write_text('\n'.join(_cur + [str(RUNS)]) + '\n')
P = HERE / ('prompts/isolated' if ISO else 'prompts/production'); D = RUNS / f'live{pr}'; CTX = RUNS / 'ctx'
def git(*a): return subprocess.run(['git', *a], capture_output=True, cwd=G)
def fetch(s):
    for _ in range(4):
        if git('fetch', '--depth=1', 'origin', s).returncode == 0: return
        time.sleep(3)
    raise RuntimeError('fetch failed ' + s)
base = subprocess.run(['gh', 'api', f'repos/{repo}/pulls/{pr}', '--jq', '.base.sha'], capture_output=True, text=True).stdout.strip()
cmp = subprocess.run(['gh', 'api', '--paginate', f'repos/{repo}/compare/{base}...{sha}', '--jq', '.files // [] | .[] | {filename,status,patch,previous_filename}'], capture_output=True, text=True)
assert cmp.returncode == 0, cmp.stderr[:200]
files = [json.loads(l) for l in cmp.stdout.splitlines() if l.strip()]
d = CTX / label
if d.exists(): shutil.rmtree(d)
(d / 'tree').mkdir(parents=True); fetch(sha)
ar = subprocess.Popen(['git', 'archive', sha], stdout=subprocess.PIPE, cwd=G)
subprocess.run(['tar', '-x', '-C', str((d / 'tree').resolve())], stdin=ar.stdout, check=True); ar.wait()
(d / 'README.md').write_text(f'PR {pr} at {sha}\n')
fetch(base); out = d / 'base-of-changed-files'; out.mkdir()
for f in files:
    if f['status'] == 'added': continue
    r = git('show', f'{base}:{f["filename"]}')
    if r.returncode == 0: p = out / f['filename']; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(r.stdout)
(out / '.done').write_text('ok\n')
b = D / 'bundles' / label; b.mkdir(parents=True, exist_ok=True)
s = f'# PR {pr} at commit {sha[:8]}\n# base {base}\n'
for f in files: s += f"\n=== FILE: {f['filename']} ({f['status']}) ===\n{f.get('patch') or '[no textual patch]'}\n"
(b / 'snapshot.diff').write_text(s)
(D / 'arms/base').mkdir(parents=True, exist_ok=True)
for x in (() if ISO else ('candidates', 'judge')): (D / 'arms/base' / x).mkdir(parents=True, exist_ok=True)
for n in ('whole', 'sliced', 'judge'):
    (D / f'arms/base/{n}-instructions.md').write_text((P / f'{n}-instructions.md').read_text().replace('{LANE}', str(D)).replace('{CTX}', str(CTX)))
for f in ('prompt.txt', 'judge.txt'): shutil.copy(P / f, D / f)

sd = D / 'arms/base/slices' / label; sd.mkdir(parents=True, exist_ok=True)
parts = [p for p in re.split(r'(?m)^(?==== FILE: )', s) if p.startswith('=== FILE:')]
(sd / 'manifest.txt').write_text('\n'.join(re.match(r'=== FILE: (\S+)', f).group(1) for f in parts) + '\n')

if FUNC:
    # Arm B / I3: function/hunk split for large files; small-file interaction pack.
    filediffs = fs.filediffs_from_github_files(files)
    pack = fs.pack_live_slices(filediffs, function_slices=True)
    for i, unit in enumerate(pack.slices, 1):
        (sd / f's{i}.diff').write_text(fs.render_slice_text(unit))
    sl_n = pack.n_slices
    pack_meta = {
        'mode': pack.mode,
        'function_slices': True,
        'n_slices': pack.n_slices,
        'file_count': pack.file_count,
        'total_diff_lines': pack.total_diff_lines,
        'large_files': pack.large_files,
        'large_file_units': pack.large_file_units,
        'code_test_copacks': pack.code_test_copacks,
        'slice_max': fs.DEFAULT_SLICE_MAX,
        'unit_max': fs.DEFAULT_UNIT_MAX,
        'pack_max': fs.DEFAULT_PACK_MAX,
    }
else:
    # Arm A (production default): whole-file path-order packs <=500; oversized alone.
    sl = []; cur = []; sz = 0
    for f in parts:
        k = f.count('\n')
        if cur and sz + k > 500: sl.append(cur); cur = []; sz = 0
        cur.append(f); sz += k
    if cur: sl.append(cur)
    for i, x in enumerate(sl, 1): (sd / f's{i}.diff').write_text(''.join(x))
    sl_n = len(sl)
    pack_meta = {
        'mode': 'baseline',
        'function_slices': False,
        'n_slices': sl_n,
        'file_count': len(parts),
        'slice_max': 500,
    }

(sd / 'pack_meta.json').write_text(json.dumps(pack_meta, indent=2) + '\n')
reps = 3 if sl_n == 1 else 1
args = {'L': label, 'sl': [[i, r] for i in range(1, sl_n + 1) for r in range(1, reps + 1)], 'size': s.count('\n')}
json.dump({'D': str(D), 'labels': [args]}, open(D / 'workflow_args.json', 'w'))
extra = ''
if FUNC:
    extra = f" large {pack_meta['large_files']}->{pack_meta['large_file_units']}u"
print(label, 'files', len(files), 'diff lines', args['size'], 'slices', sl_n,
      'slice reviewers', len(args['sl']), 'cut N', 8 + args['size'] // 250,
      'pack', pack_meta['mode'], 'function_slices', int(FUNC), extra)
