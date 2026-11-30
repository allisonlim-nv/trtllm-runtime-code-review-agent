"""v18 gate scoring (rule: outputs/team-runtime-v18lanes/PREREGISTRATION.md). Written before any v18 output exists.
Usage: python3 score_v18.py [dir] [test_judge_glob] [bundle_judge_glob]
Defaults: dir=outputs/team-runtime-v18lanes/, test judge arms/test/judge/*.json, bundle judge arms/bundle/judge/*.json.
Dry run on v14 data (test lane only, reproduces the v14 result): python3 score_v18.py ../outputs/team-runtime-v14testgate/ test/judge/*.json none
"""
import json, glob, os, re, sys, collections
R = '<ROOT>/'
V = sys.argv[1] if len(sys.argv) > 1 else R + 'outputs/team-runtime-v18lanes/'
TJ = sys.argv[2] if len(sys.argv) > 2 else 'arms/test/judge/*.json'
BJ = sys.argv[3] if len(sys.argv) > 3 else 'arms/bundle/judge/*.json'
BASE_J = 'arms/base/judge/*.json'
items = {g['gt_id']: g for g in json.load(open('<GT_PRIVATE>/v18lanes/items.json'))}
need = json.load(open(V + 'need.json'))
size = {n['label']: open(V + f"bundles/{n['label']}/snapshot.diff").read().count('\n') for n in need}
allitems = [g for n in need for g in n['items']]
ch = {}
for f in glob.glob(V + 'arms/grading/output_*.json'):
    n = os.path.basename(f)[7:-5]; ch.setdefault(n[:-1], {})[n[-1]] = {i['issue_id']: i for i in json.load(open(f))['issues']}
m = {}
for c, reps in ch.items():
    for gid in set().union(*[set(r) for r in reps.values()]):
        m[gid] = set().union(*[set(x[gid]['candidate_ids']) for x in reps.values() if gid in x and x[gid]['match_type'] != 'none'])
missing = [g for g in allitems if g not in m]
print('items', len(allitems), 'graded', len(allitems) - len(missing), 'chunks', len(ch), 'both reps', sum(1 for r in ch.values() if len(r) == 2))


def decs(pat):
    d = {}
    for f in glob.glob(V + pat):
        for x in json.load(open(f))['decisions']: d[x['candidate_id']] = x
    return d
DB = decs(BASE_J)
LANES = {'test': (decs(TJ) if TJ != 'none' else {}, lambda c: re.search(r'-t\d+$', c) is not None),
         'bundle': (decs(BJ) if BJ != 'none' else {}, lambda c: re.search(r'-bu\d+-\d+$', c) is not None)}
islane = lambda c: any(f(c) for _, f in LANES.values())


def root(dec, c):
    s = 0
    while c in dec and dec[c]['verdict'] == 'duplicate' and dec[c].get('duplicate_of') in dec and s < 6: c = dec[c]['duplicate_of']; s += 1
    return c


def ranked(dec, L):
    ks = []
    for c, d in dec.items():
        if c.startswith(L + '-') and d['verdict'] == 'keep':
            try: r = int(d['rank'])
            except Exception: r = 999
            ks.append((r, c))
    return [c for _, c in sorted(ks)]
cur = lambda L: 8 + size[L] // 250


def shown(dec, sel_fn, filt):
    out = set(); cnt = 0
    for n in need:
        L = n['label']; sel = set(sel_fn(L)); cnt += len(sel)
        for g in n['items']:
            if any(filt(x) and ((x in sel) or (root(dec, x) in sel)) for x in m.get(g, ())): out.add(g)
    return out, cnt
base, bc = shown(DB, lambda L: ranked(DB, L)[:cur(L)], lambda c: not islane(c))


def base_stage(g):
    ms = {c for c in m.get(g, ()) if not islane(c)}
    if not ms: return 'never raised'
    if not any(DB.get(c, {}).get('verdict') == 'keep' or DB.get(root(DB, c), {}).get('verdict') == 'keep' for c in ms): return 'judge dropped'
    return 'shown' if g in base else 'kept, cut off'
TEST_RX = re.compile(r'\btests?\b|test_|fixture|coverage|pytest|assert', re.I)
T = [g for g in allitems if TEST_RX.search(items[g]['claim'])]
print('Base shown', len(base), 'of', len(allitems), '| Base comments/snapshot', round(bc / len(need), 1))
print('Base stage counts', dict(collections.Counter(base_stage(g) for g in allitems)))
gained_by = {}
for lane, (dec, f) in LANES.items():
    if not dec: continue
    s, _ = shown(dec, lambda L: ranked(dec, L)[:3], f)
    added = sum(min(3, len(ranked(dec, n['label']))) for n in need) / len(need)
    u = base | s; gain = len(u) - len(base); lost = sorted(base - u); gained = sorted(s - base); gained_by[lane] = (s, gained)
    stages = {g: base_stage(g) for g in gained}
    new_findings = sum(1 for v in stages.values() if v in ('never raised', 'judge dropped'))
    per_pr = collections.Counter(g.split('-')[0] for g in gained); worst = per_pr.most_common(1)[0][1] if per_pr else 0
    crit = {'1 gain>=4': gain >= 4, '2 >=3 new findings (never raised or judge dropped)': new_findings >= 3, '3 added comments/snap<=3': added <= 3,
            '4 lost none': not lost, '5 gain>=3 without the top contributing PR': gain - worst >= 3}
    print(f'\n=== lane {lane}: gain {gain:+d} (Base {len(base)} -> {len(u)}), lost {lost}, +{added:.2f} comments/snap')
    print(' gained items:', [(g, stages[g], items[g]['priority'], items[g]['source']) for g in gained])
    print(' test-related items shown Base', len([g for g in T if g in base]), '-> with lane', len([g for g in T if g in u]), 'of', len(T))
    print(' lane kept candidates', sum(1 for d in dec.values() if d['verdict'] == 'keep'), 'priority', dict(collections.Counter(d['priority'] for d in dec.values() if d['verdict'] == 'keep')))
    for k, v in crit.items(): print(f'  criterion {k}: {"PASS" if v else "fail"}')
    print(' DECISION:', 'ADOPT' if all(crit.values()) else ('NO EVIDENCE (gain<=3)' if gain <= 3 else 'NOT ADOPTED'))
if len(gained_by) == 2:
    u = base | gained_by['test'][0] | gained_by['bundle'][0]
    print('\n=== Base+T+B (reported only):', len(u), 'shown, gain', len(u) - len(base))
big = collections.Counter(g.split('-')[0] for g in allitems).most_common(3)
print('\nlargest PRs by item count:', big)
