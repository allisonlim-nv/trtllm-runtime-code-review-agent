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
def test_cached_workflow_calls_sonnet_only_for_multi_candidate_clusters(failed):
    cs = [c('a'), c('b'), c('single', 200)]
    source = SRC.replace('export const meta', 'const meta', 1)
    code = '''
const calls = [];
const agent = async (prompt, options) => {
  calls.push(options);
  if (options.phase === 'Dedup') { if (THROWS) throw Error('model failed'); return DEDUP_RESULT; }
  if (options.phase === 'Verify') return {claims: []};
  if (options.phase === 'Exchange') return {verdict: 'AGREE'};
  return {question_text: 'Intended?'};
};
const AF = Object.getPrototypeOf(async function(){}).constructor;
const run = AF('args', 'agent', 'parallel', 'phase', 'log', SOURCE);
run(ARGS, agent, jobs => Promise.all(jobs.map(j => j())), () => {}, () => {}).then(run => console.log(JSON.stringify({run, calls})));
'''
    code = ('const SOURCE = ' + json.dumps(source) + ';\nconst ARGS = ' + json.dumps({'D': '/lane', 'labels': [{'L': 'L'}], 'cachedCandidates': cs})
            + ';\nconst THROWS = ' + json.dumps(failed == 'throws') + ';\nconst DEDUP_RESULT = ' + json.dumps(None if failed else result(('a', ''), ('b', 'a'))) + ';\n' + code)
    out = js(code)
    calls = out['calls']
    assert len([o for o in calls if o['phase'] == 'Dedup']) == 1
    assert next(o for o in calls if o['phase'] == 'Dedup')['model'] == 'sonnet'
    assert not any(o['phase'] == 'Judge' for o in calls)
    expected = {'a', 'b', 'single'} if failed else {'a', 'single'}
    for stage in ('claims', 'exchanges', 'rewrites'):
        assert set(out['run'][stage]) == expected
    assert G.cluster_duplicates(out['run']['dedup'], cs) == ({} if failed else {'b': 'a'})
