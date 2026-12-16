"""Cluster dedup fails open and routes every representative through verification."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import trust_gate as G

NODE = shutil.which('node')
SRC = (ROOT / 'workflows/run_live_trust.js').read_text()
BLOCK = '// BEGIN dedup' + SRC.split('// BEGIN dedup', 1)[1].split('// END dedup', 1)[0]


def js(code):
    if not NODE:
        pytest.skip('needs Node for workflow integration')
    r = subprocess.run([NODE, '-e', code], text=True, capture_output=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def c(cid, line=1, path='a.py'):
    return dict(candidate_id=cid, line=line, path=path, title=cid, body='body', scenario='s', evidence='e')


def result(*pairs):
    return {'decisions': [dict(candidate_id=cid, duplicate_of=target, reason='same faulty operation' if target else 'keep') for cid, target in pairs]}


def dedup(cs, res):
    return {'version': 1, 'clusters': [{'candidate_ids': [x['candidate_id'] for x in cs], 'result': res}]}


def test_clusters_bound_file_span_and_size_without_transitive_chaining():
    cs = [c('a', 1), c('b', 81), c('c', 82), c('d', 160), c('other', 1, 'b.py')]
    groups = js(BLOCK + f'\nconsole.log(JSON.stringify(clusterCandidates({json.dumps(cs)})))')
    assert [[x['candidate_id'] for x in g] for g in groups] == [['a', 'b'], ['c', 'd'], ['other']]
    cs = [c(f'c{i:02}') for i in range(25)]
    groups = js(BLOCK + f'\nconsole.log(JSON.stringify(clusterCandidates({json.dumps(cs)})))')
    assert [len(g) for g in groups] == [12, 12, 1]
    assert sum(len(g) for g in groups) == len(cs)


@pytest.mark.parametrize('res,expected', [
    (None, {}),
    (result(('a', ''), ('b', 'a'), ('c', '')), {'b': 'a'}),
    (result(('a', ''), ('b', 'a')), {}),  # missing decision: whole cluster stays
    (result(('a', ''), ('b', 'a'), ('b', 'a')), {}),
    (result(('a', ''), ('b', 'a'), ('unknown', '')), {}),
    (result(('a', 'b'), ('b', 'a'), ('c', '')), {}),  # cycle
    (result(('a', 'b'), ('b', 'c'), ('c', '')), {'b': 'c'}),  # never fold into a folded target
    (result(('a', 'a'), ('b', 'unknown'), ('c', '')), {}),
    ({'decisions': [None, None, None]}, {}),
])
def test_workflow_and_offline_gate_resolve_identically(res, expected):
    cs = [c(x) for x in 'abc']
    actual = js(BLOCK + f'\nconsole.log(JSON.stringify(foldCluster(["a","b","c"], {json.dumps(res)})))')
    assert actual == G.cluster_duplicates(dedup(cs, res), cs) == expected


@pytest.mark.parametrize('cs', [[c('a'), c('b', path='b.py')], [c('a'), c('b', 82)], [c('a'), c('b', 0)]])
def test_gate_rechecks_cluster_boundaries(cs):
    assert G.cluster_duplicates(dedup(cs, result(('a', ''), ('b', 'a'))), cs) == {}


def test_overlapping_groups_cannot_drop_candidates():
    cs = [c(x) for x in 'abc']
    d = dedup(cs[:2], result(('a', ''), ('b', 'a')))
    d['clusters'] += dedup(cs[1:], result(('b', ''), ('c', 'b')))['clusters']
    assert G.cluster_duplicates(d, cs) == {}


def test_new_gate_uses_evidence_without_votes_and_keeps_legacy_separate(tmp_path):
    (tmp_path / 'a.py').write_text('guard()\n')
    cs = [c(x) for x in 'abc']
    r = {'candidates': cs, 'dedup': dedup(cs, result(('a', ''), ('b', 'a'), ('c', ''))),
         'claims': {'a': {'claims': []}},
         'exchanges': {x: [{'role': 'critic', 'round': 1, 'verdict': 'AGREE'}] for x in 'ac'},
         'rewrites': {'c': {'question_text': 'Is this intended?'}}}
    out = G.decide(r, str(tmp_path), {'assert_votes': 2, 'max_comments': 50})
    assert out['dropped'] == [{'candidate_id': 'b', 'reason': 'duplicate of a'}]
    assert [(p['candidate_id'], p['mode']) for p in out['publish']] == [('a', 'assert'), ('c', 'question')]
    assert 'judge' not in out['publish'][0]['why']
    r['dedup']['version'] = 999
    with pytest.raises(ValueError, match='unsupported dedup'):
        G.decide(r, str(tmp_path), {'assert_votes': 2, 'max_comments': 50})


@pytest.mark.parametrize('failed', [False, True, 'throws'])
@pytest.mark.parametrize('assessment', ['same_defect', 'distinct', 'uncertain', None])
def test_cached_workflow_calls_sonnet_only_for_multi_candidate_clusters(failed, assessment, tmp_path):
    cs = [c('a'), {**c('b'), 'scenario': 'alternate caller', 'evidence': 'unique evidence', 'neighbor_edge_ids': ['edge-b']}, c('single', 200)]
    source = SRC.replace('export const meta', 'const meta', 1)
    code = '''
const calls = [];
const agent = async (prompt, options) => {
  calls.push({...options, prompt});
  if (options.phase === 'Dedup') { if (THROWS) throw Error('model failed'); return DEDUP_RESULT; }
  if (options.phase === 'Verify') return {claims: [], duplicate_checks: CHECKS};
  if (options.phase === 'Exchange') {
    if (options.label.startsWith('C1:')) return {verdict: 'DISAGREE_CONCERN'};
    if (options.label.startsWith('A1:')) return {response: 'MAINTAIN'};
    return {verdict: 'AGREE'};
  }
  return {question_text: 'Intended?'};
};
const AF = Object.getPrototypeOf(async function(){}).constructor;
const run = AF('args', 'agent', 'parallel', 'phase', 'log', SOURCE);
run(ARGS, agent, jobs => Promise.all(jobs.map(j => j())), () => {}, () => {}).then(run => console.log(JSON.stringify({run, calls})));
'''
    code = ('const SOURCE = ' + json.dumps(source) + ';\nconst ARGS = ' + json.dumps({'D': '/lane', 'labels': [{'L': 'L'}], 'cachedCandidates': cs})
            + ';\nconst CHECKS = ' + json.dumps([] if assessment is None else [{'candidate_id': 'b', 'status': assessment, 'reason': 'independent check'}]) + ';\nconst THROWS = ' + json.dumps(failed == 'throws') + ';\nconst DEDUP_RESULT = ' + json.dumps(None if failed else result(('a', ''), ('b', 'a'))) + ';\n' + code)
    out = js(code)
    calls = out['calls']
    assert len([o for o in calls if o['phase'] == 'Dedup']) == 1
    assert next(o for o in calls if o['phase'] == 'Dedup')['model'] == 'sonnet'
    assert not any(o['phase'] == 'Judge' for o in calls)
    confirmed = not failed and assessment == 'same_defect'
    expected = {'a', 'single'} if confirmed else {'a', 'b', 'single'}
    for stage in ('claims', 'exchanges', 'rewrites'):
        assert set(out['run'][stage]) == expected
    proposed = G.cluster_duplicates(out['run']['dedup'], cs)
    assert G.confirmed_folds(proposed, out['run']['claims']) == ({'b': 'a'} if confirmed else {})
    for call in calls:
        if call['label'].endswith(':a') and call['phase'] in ('Verify', 'Exchange', 'Rewrite'):
            raw = call['prompt'].split('Finding group (JSON):\n', 1)[1].split('\nExchange so far', 1)[0]
            group = json.loads(raw)
            if (call['phase'] == 'Verify' and not failed) or (call['phase'] != 'Verify' and confirmed):
                assert group['proposed_duplicates'] == [cs[1]]
            else:
                assert group['proposed_duplicates'] == []
    assert out['run']['candidates'] == cs
    gated = G.decide(out['run'], str(tmp_path), {'assert_votes': 2, 'max_comments': 50})
    assert {p['candidate_id'] for p in gated['publish']} == expected
    assert gated['funnel']['folded_duplicates'] == int(confirmed)


@pytest.mark.parametrize('checks,expected', [
    (None, {}), ([], {}),
    ([{'candidate_id': 'b', 'status': 'same_defect', 'reason': 'checked'}], {'b': 'a'}),
    ([{'candidate_id': 'b', 'status': 'distinct', 'reason': 'different trigger'}], {}),
    ([{'candidate_id': 'b', 'status': 'uncertain', 'reason': 'not enough code'}], {}),
    ([{'candidate_id': 'b', 'status': 'same_defect', 'reason': ''}], {}),
    ([{'candidate_id': 'b', 'status': 'same_defect', 'reason': 'yes'}] * 2, {}),
])
def test_verifier_confirmation_matches_offline_gate(checks, expected):
    claims = {'a': {'duplicate_checks': checks}}
    actual = js(BLOCK + f'\nconsole.log(JSON.stringify(confirmedFolds({{"b":"a"}}, {json.dumps(claims)})))')
    assert actual == G.confirmed_folds({'b': 'a'}, claims) == expected


def test_v2_gate_restores_unconfirmed_finding_when_representative_is_refuted(tmp_path):
    (tmp_path / 'a.py').write_text('guard()\n')
    cs = [c('a'), c('b')]
    r = {'candidates': cs, 'dedup': {**dedup(cs, result(('a', ''), ('b', 'a'))), 'version': 2},
         'claims': {'a': {'claims': [{'claim': 'no guard', 'status': 'refuted', 'load_bearing': True,
                                    'evidence_path': 'a.py', 'evidence_quote': 'guard()'}], 'duplicate_checks': []},
                    'b': {'claims': []}},
         'exchanges': {'b': [{'role': 'critic', 'round': 1, 'verdict': 'AGREE'}]}}
    out = G.decide(r, str(tmp_path), {'assert_votes': 2, 'max_comments': 50})
    assert [x['candidate_id'] for x in out['publish']] == ['b']
    assert out['publish'][0]['mode'] == 'assert'
    assert out['funnel']['folded_duplicates'] == 0
    # No confirmation means a missing individual review becomes a question, never a duplicate drop.
    r['claims'].pop('b'); r['exchanges'] = {}; r['rewrites'] = {'b': {'question_text': 'Alternate caller?'}}
    out = G.decide(r, str(tmp_path), {'assert_votes': 2, 'max_comments': 50})
    assert out['publish'][0]['candidate_id'] == 'b' and out['publish'][0]['mode'] == 'question'
