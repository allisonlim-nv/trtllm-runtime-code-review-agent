export const meta = { name: 'live-pr-review-isolated', description: 'Config v2 with enforced isolation: reviewers and judge are tool-restricted (Read/Grep/Glob) when the review-reader agent type resolves, reviewers return results as structured output (no output files), the judge receives candidates inline; structured finding_class/confidence fields required (severity ceiling + publish qualifier enforced by tools/apply_publish_gates.py)', phases: [{ title: 'Review' }, { title: 'Judge' }] }
// args = { D: <lane dir from build_live_pr.py --isolated>, labels: [{L, sl:[[K,R]]}], stripJudgeInput?, rejectCrossFileWithoutEdge? }
// After this workflow returns, run: python3 -I tools/apply_publish_gates.py --run <result.json> --out gated.json [--reject-cross-file-without-edge]
const TYPE = args.agentType === undefined ? 'review-reader' : args.agentType   // pass agentType: null to run without the tool-restricted type (layer 1 only)
const opt = o => (TYPE ? { ...o, agentType: TYPE } : o)
const spec = ['lifecycle', 'memory', 'distributed']
const FINDING = {
  type: 'object',
  properties: {
    path: { type: 'string' },
    line: { type: 'integer' },
    priority: { type: 'string', enum: ['P0', 'P1', 'P2'] },
    title: { type: 'string' },
    body: { type: 'string' },
    scenario: { type: 'string' },
    evidence: { type: 'string' },
    consequence: { type: 'string' },
    uncertainty: { type: 'string' },
    finding_class: { type: 'string', enum: ['bug', 'latent_bug', 'hardening', 'test_gap', 'docs'] },
    confidence: { type: 'string', enum: ['proven', 'latent', 'plausible_hardening', 'speculative'] },
    impact_today: { type: 'boolean' },
    cross_file: { type: 'boolean' },
    neighbor_edge_ids: { type: 'array', items: { type: 'string' } },
    essential_for_new_api: { type: 'boolean' },
  },
  required: ['path', 'line', 'priority', 'title', 'body', 'scenario', 'evidence', 'consequence', 'uncertainty', 'finding_class', 'confidence', 'impact_today'],
}
const CANDS = { type: 'object', properties: { summary: { type: 'string' }, findings: { type: 'array', items: FINDING } }, required: ['summary', 'findings'] }
const DECISION = {
  type: 'object',
  properties: {
    candidate_id: { type: 'string' },
    verdict: { type: 'string', enum: ['keep', 'reject', 'duplicate', 'uncertain'] },
    reason: { type: 'string' },
    evidence: { type: 'string' },
    duplicate_of: { type: 'string' },
    priority: { type: 'string', enum: ['P0', 'P1', 'P2'] },
    rank: { type: 'integer' },
    finding_class: { type: 'string', enum: ['bug', 'latent_bug', 'hardening', 'test_gap', 'docs'] },
    confidence: { type: 'string', enum: ['proven', 'latent', 'plausible_hardening', 'speculative'] },
    impact_today: { type: 'boolean' },
  },
  required: ['candidate_id', 'verdict', 'reason', 'evidence', 'duplicate_of', 'finding_class', 'confidence', 'impact_today'],
}
const JUDGE = { type: 'object', properties: { summary: { type: 'string' }, decisions: { type: 'array', items: DECISION } }, required: ['summary', 'decisions'] }
const prompt = (f, L, extra) => `Read ${args.D}/arms/base/${f} and follow it exactly. PR snapshot label: ${L}. ${extra}`
const x = args.labels[0], L = x.L
const jobs = []
for (const s of spec) jobs.push(async () => ({ tag: s, r: await agent(prompt('whole-instructions.md', L, `Specialty: ${s}.`), opt({ label: `BW:${L}:${s}`, phase: 'Review', model: 'sonnet', schema: CANDS })) }))
for (const [k, r] of x.sl) jobs.push(async () => ({ tag: `s${k}r${r}`, r: await agent(prompt('sliced-instructions.md', L, `Your slice: K=${k}, replicate R=${r}.`), opt({ label: `S:${L}:${k}r${r}`, phase: 'Review', model: 'sonnet', schema: CANDS })) }))
const got = await parallel(jobs)
const failed = got.filter(g => g === null || g.r === null).length
log(`${failed} reviewer(s) failed`)
// the script, not the agents, assigns candidate ids and builds the judge input
const cands = []
for (const g of got.filter(g => g && g.r)) g.r.findings.forEach((f, i) => cands.push({ candidate_id: `${L}-${g.tag}-${i + 1}`, ...f }))
// the judge does not see the reviewers' own priority or uncertainty text (pass stripJudgeInput: false to include them); it assigns its own priority
// finding_class / confidence / impact_today / cross_file / neighbor_edge_ids stay visible (structured, not prose)
const STRIP = args.stripJudgeInput !== false
const forJudge = cands.map(c => { if (!STRIP) return c; const { priority, uncertainty, ...rest } = c; return rest })
log(`${cands.length} candidates passed to the judge inline (reviewer priority and uncertainty ${STRIP ? 'withheld' : 'included'})`)
const j = await agent(prompt('judge-instructions.md', L, `Candidates (JSON, one decision per candidate_id).${STRIP ? ' The reviewers\' own priority and uncertainty fields were withheld on purpose; set your own priority.' : ''} Set finding_class, confidence, and impact_today on every decision (structured fields; do not rely on prose alone). If cross_file is true, neighbor_edge_ids must be non-empty or the publish gate will reject.\n${JSON.stringify(forJudge)}`), opt({ label: `BJ:${L}`, phase: 'Judge', model: 'opus', schema: JUDGE }))
const decided = new Set(((j && j.decisions) || []).map(d => d.candidate_id))
const missing = cands.filter(c => !decided.has(c.candidate_id)).map(c => c.candidate_id)
const unknown = [...decided].filter(id => !cands.some(c => c.candidate_id === id))
// Code gates (severity ceiling + optional reject-without-edge) run offline via tools/apply_publish_gates.py
return {
  reviewersFailed: failed,
  candidates: cands,
  judge: j,
  missingDecisions: missing,
  unknownDecisionIds: unknown,
  publishGates: {
    tool: 'tools/apply_publish_gates.py',
    rejectCrossFileWithoutEdge: args.rejectCrossFileWithoutEdge === true,
    note: 'Run apply_publish_gates.py on this result before publishing; severity ceiling always applies; pass --reject-cross-file-without-edge when rejectCrossFileWithoutEdge is true',
  },
}
