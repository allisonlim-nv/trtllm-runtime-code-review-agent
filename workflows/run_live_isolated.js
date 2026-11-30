export const meta = { name: 'live-pr-review-isolated', description: 'Config v2 with enforced isolation: reviewers and judge are tool-restricted (Read/Grep/Glob) when the review-reader agent type resolves, reviewers return results as structured output (no output files), the judge receives candidates inline', phases: [{ title: 'Review' }, { title: 'Judge' }] }
// args = { D: <lane dir from build_live_pr.py --isolated>, labels: [{L, sl:[[K,R]]}] }
const TYPE = args.agentType === undefined ? 'review-reader' : args.agentType   // pass agentType: null to run without the tool-restricted type (layer 1 only)
const opt = o => (TYPE ? { ...o, agentType: TYPE } : o)
const spec = ['lifecycle', 'memory', 'distributed']
const FINDING = { type: 'object', properties: { path: { type: 'string' }, line: { type: 'integer' }, priority: { type: 'string', enum: ['P0', 'P1', 'P2'] }, title: { type: 'string' }, body: { type: 'string' }, scenario: { type: 'string' }, evidence: { type: 'string' }, consequence: { type: 'string' }, uncertainty: { type: 'string' } }, required: ['path', 'line', 'priority', 'title', 'body', 'scenario', 'evidence', 'consequence', 'uncertainty'] }
const CANDS = { type: 'object', properties: { summary: { type: 'string' }, findings: { type: 'array', items: FINDING } }, required: ['summary', 'findings'] }
const DECISION = { type: 'object', properties: { candidate_id: { type: 'string' }, verdict: { type: 'string', enum: ['keep', 'reject', 'duplicate', 'uncertain'] }, reason: { type: 'string' }, evidence: { type: 'string' }, duplicate_of: { type: 'string' }, priority: { type: 'string' }, rank: { type: 'integer' } }, required: ['candidate_id', 'verdict', 'reason', 'evidence', 'duplicate_of'] }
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
const STRIP = args.stripJudgeInput !== false
const forJudge = cands.map(c => { if (!STRIP) return c; const { priority, uncertainty, ...rest } = c; return rest })
log(`${cands.length} candidates passed to the judge inline (reviewer priority and uncertainty ${STRIP ? 'withheld' : 'included'})`)
const j = await agent(prompt('judge-instructions.md', L, `Candidates (JSON, one decision per candidate_id).${STRIP ? ' The reviewers\' own priority and uncertainty fields were withheld on purpose; set your own priority.' : ''}\n${JSON.stringify(forJudge)}`), opt({ label: `BJ:${L}`, phase: 'Judge', model: 'opus', schema: JUDGE }))
const decided = new Set(((j && j.decisions) || []).map(d => d.candidate_id))
const missing = cands.filter(c => !decided.has(c.candidate_id)).map(c => c.candidate_id)
const unknown = [...decided].filter(id => !cands.some(c => c.candidate_id === id))
return { reviewersFailed: failed, candidates: cands, judge: j, missingDecisions: missing, unknownDecisionIds: unknown }
