"""v19 gate scoring (frozen before any fresh PR is pulled). Rule: outputs/team-runtime-v19rules/PREREGISTRATION.md.
Usage: python3 score_gate_v19.py <gt_dir> <lane_dir> <findings.json>
Inputs: <gt_dir>/labels_A.json, labels_B.json = [{gt_id, cls in A|B|N}] from two blind labelers; <lane_dir>/need.json (label, items);
<lane_dir>/arms/grading/output_<chunk><rep>.json = {issues:[{issue_id, match_type, candidate_ids}]} (as v18); findings.json from gate_rules_v19.py.
Prints M1-M4 and the verdict (ADOPT / NOT ADOPTED / NO DECISION)."""
import json, glob, os, sys, collections
gt, lane, fj = sys.argv[1].rstrip('/') + '/', sys.argv[2].rstrip('/') + '/', sys.argv[3]
need = json.load(open(lane + 'need.json')); F = json.load(open(fj))
lab = {k: {x['gt_id']: x['cls'] for x in json.load(open(gt + f'labels_{k}.json'))} for k in 'AB'}
items = [g for n in need for g in n['items']]
lint = {g for g in items if lab['A'].get(g, 'N') in 'AB' and lab['B'].get(g, 'N') in 'AB' and lab['A'].get(g, 'N') != 'N' and lab['B'].get(g, 'N') != 'N'}
disagree = [g for g in items if (lab['A'].get(g, 'N') == 'N') != (lab['B'].get(g, 'N') == 'N')]
byid = {f['id']: f for v in F.values() for f in v['findings']}
m = collections.defaultdict(set)
for fl in glob.glob(lane + 'arms/grading/output_*.json'):
    for i in json.load(open(fl))['issues']:
        if i['match_type'] != 'none': m[i['issue_id']] |= {c for c in i['candidate_ids'] if c in byid}
hit = {g for g in items if m.get(g)}
hitc = {g for g in items if any(byid[c]['counted'] for c in m.get(g, ()))}
matched = {c for s in m.values() for c in s}
counted = [f for f in byid.values() if f['counted']]
unm = [f for f in counted if f['id'] not in matched]
M1 = len(lint & hitc) / len(lint) if lint else float('nan')
M2 = len(unm) / len(need)
crash = sum(len(v['errors']) for v in F.values())
print('items', len(items), 'lintable (both A/B)', len(lint), 'labeler disagreements', len(disagree))
print(f'M1 recall {len(lint & hitc)}/{len(lint)} = {M1:.2f}   M2 noise {len(unm)}/{len(need)} = {M2:.2f}   errors {crash}')
print('M3 all items hit by any rule finding', len(hit), 'by counted rules', len(hitc), 'by rule', dict(collections.Counter(byid[c]['rule'] for s in m.values() for c in s)))
print('M4 findings by rule', dict(collections.Counter(f['rule'] for f in byid.values())))
print('unmatched R1 to read by hand:', [(f['id'], f['path'], f['line']) for f in unm if f['rule'] == 'R1'])
if len(lint) < 6: v = 'NO DECISION (underpowered)'
elif M1 >= 0.5 and M2 <= 1.5 and crash == 0: v = 'ADOPT as pre-filter (no recall claim over Base)'
else: v = 'NOT ADOPTED'
print('VERDICT:', v)
