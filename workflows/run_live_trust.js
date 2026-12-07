export const meta = { name: 'live-pr-review-trust', description: 'Trust pipeline: cached or fresh reviewers, a 3-judge panel (fold duplicates and vote confident/doubtful; judges cannot reject), then independent claim verification, a critic/advocate exchange and a question rewrite for EVERY kept finding (no tiers, no ranking). Final decisions are made offline by tools/trust_gate.py on verified quotes.', phases: [{ title: 'Review' }, { title: 'Judge' }, { title: 'Verify' }, { title: 'Exchange' }, { title: 'Rewrite' }] }
// args = { D: <lane dir from build_live_pr.py --trust>, labels: [{L, sl:[[K,R]], hunks:[{id,path,add,del,new_start,new_end}]}], cachedCandidates?: [candidate...] (skips the Review phase),
//           rounds?: 3, agentType?: null, mode?: 'plan' (default: an orchestrator plans review units, code checks every hunk is covered) | 'slices' (fixed 500-line slices, the old production split), maxUnitLines?: 600, unitModel?: 'sonnet' }
// After this returns: python3 -I tools/trust_gate.py --run <result.json> --tree-root <CTX>/<label>/tree --out gated.json
const TYPE = args.agentType === undefined ? 'review-reader' : args.agentType
const opt = o => (TYPE ? { ...o, agentType: TYPE } : o)
const ROUNDS = args.rounds || 3
const spec = ['lifecycle', 'memory', 'distributed']
const CLS = ['bug', 'latent_bug', 'hardening', 'test_gap', 'docs'], CONF = ['proven', 'latent', 'plausible_hardening', 'speculative']
const FINDING = { type: 'object', properties: { path: { type: 'string' }, line: { type: 'integer' }, priority: { type: 'string', enum: ['P0', 'P1', 'P2'] }, title: { type: 'string' }, body: { type: 'string' }, scenario: { type: 'string' }, evidence: { type: 'string' }, consequence: { type: 'string' }, uncertainty: { type: 'string' }, finding_class: { type: 'string', enum: CLS }, confidence: { type: 'string', enum: CONF }, impact_today: { type: 'boolean' }, cross_file: { type: 'boolean' }, neighbor_edge_ids: { type: 'array', items: { type: 'string' } }, essential_for_new_api: { type: 'boolean' } }, required: ['path', 'line', 'priority', 'title', 'body', 'scenario', 'evidence', 'consequence', 'uncertainty', 'finding_class', 'confidence', 'impact_today'] }
const CANDS = { type: 'object', properties: { summary: { type: 'string' }, findings: { type: 'array', items: FINDING } }, required: ['summary', 'findings'] }
const DECISION = { type: 'object', properties: { candidate_id: { type: 'string' }, verdict: { type: 'string', enum: ['confident', 'doubtful', 'duplicate'] }, reason: { type: 'string' }, evidence: { type: 'string' }, duplicate_of: { type: 'string' }, finding_class: { type: 'string', enum: CLS }, confidence: { type: 'string', enum: CONF }, impact_today: { type: 'boolean' } }, required: ['candidate_id', 'verdict', 'reason', 'evidence', 'duplicate_of', 'finding_class', 'confidence', 'impact_today'] }
const JUDGE = { type: 'object', properties: { summary: { type: 'string' }, decisions: { type: 'array', items: DECISION } }, required: ['summary', 'decisions'] }
const CLAIMS = { type: 'object', properties: { claims: { type: 'array', items: { type: 'object', properties: { claim: { type: 'string' }, status: { type: 'string', enum: ['supported', 'refuted', 'unverifiable'] }, evidence_path: { type: 'string' }, evidence_quote: { type: 'string' }, note: { type: 'string' }, load_bearing: { type: 'boolean' } }, required: ['claim', 'status', 'evidence_path', 'evidence_quote', 'note', 'load_bearing'] } } }, required: ['claims'] }
const CRITIC = { type: 'object', properties: { verdict: { type: 'string', enum: ['AGREE', 'DISAGREE_EVIDENCE', 'DISAGREE_CONCERN'] }, quote_path: { type: 'string' }, quote_text: { type: 'string' }, target_claim: { type: 'string' }, concern: { type: 'string' }, what_would_settle_it: { type: 'string' }, note: { type: 'string' } }, required: ['verdict', 'quote_path', 'quote_text', 'target_claim', 'concern', 'what_would_settle_it', 'note'] }
const ADVOCATE = { type: 'object', properties: { response: { type: 'string', enum: ['MAINTAIN', 'WITHDRAW'] }, quote_path: { type: 'string' }, quote_text: { type: 'string' }, argument: { type: 'string' }, withdraw_kind: { type: 'string', enum: ['none', 'false_premise', 'intent', 'scenario_only'] } }, required: ['response', 'quote_path', 'quote_text', 'argument', 'withdraw_kind'] }
const PLAN = { type: 'object', properties: { summary: { type: 'string' }, units: { type: 'array', items: { type: 'object', properties: { unit_id: { type: 'string' }, title: { type: 'string' }, hunk_ids: { type: 'array', items: { type: 'string' } }, follow_paths: { type: 'array', items: { type: 'string' } }, questions: { type: 'array', items: { type: 'string' } }, brief: { type: 'string' } }, required: ['unit_id', 'title', 'hunk_ids', 'follow_paths', 'questions', 'brief'] } }, notes: { type: 'string' } }, required: ['summary', 'units', 'notes'] }
const REWRITE = { type: 'object', properties: { question_text: { type: 'string' } }, required: ['question_text'] }
// BEGIN coverage (pure function; tests/test_plan_coverage.py extracts and runs this block)
// Every changed hunk must be reviewed. Units the plan names are kept (unknown ids dropped, oversize units split at hunk boundaries);
// hunks the plan left out, or all hunks if the planner failed, get plain per-file fallback units. Returns { units, report }.
function checkCoverage(hunks, plan, maxLines) {
  const size = {}, seen = {}, used = {}, unknown = [], oversizeSingle = [], splitUnits = []
  hunks.forEach(h => { size[h.id] = (h.add || 0) + (h.del || 0) })
  const clean = t => String(t || 'u').replace(/[^A-Za-z0-9_]/g, '_')
  const uniq = t => { let u = clean(t); while (used[u]) u += 'x'; used[u] = 1; return u }
  const total = ids => ids.reduce((a, id) => a + size[id], 0)
  const pieces = (u, origin) => {
    if (total(u.hunk_ids) <= maxLines || u.hunk_ids.length < 2) {
      if (total(u.hunk_ids) > maxLines) oversizeSingle.push(u.hunk_ids[0])
      return [{ ...u, unit_id: uniq(u.unit_id), origin }]
    }
    const out = []; let cur = [], sz = 0
    for (const id of u.hunk_ids) { if (cur.length && sz + size[id] > maxLines) { out.push(cur); cur = []; sz = 0 } cur.push(id); sz += size[id] }
    if (cur.length) out.push(cur)
    splitUnits.push(u.unit_id)
    return out.map((ids, i) => ({ ...u, unit_id: uniq(u.unit_id + '_p' + (i + 1)), hunk_ids: ids, origin }))
  }
  const units = []
  for (const u of (plan && plan.units) || []) {
    const ids = []
    for (const id of u.hunk_ids || []) {
      if (!(id in size)) { unknown.push({ unit: u.unit_id, id }); continue }
      if (!ids.includes(id)) ids.push(id)
    }
    if (!ids.length) continue
    ids.forEach(id => { seen[id] = (seen[id] || 0) + 1 })
    units.push(...pieces({ ...u, hunk_ids: ids }, 'plan'))
  }
  const orphans = hunks.filter(h => !seen[h.id]), byFile = {}
  orphans.forEach(h => { (byFile[h.path] = byFile[h.path] || []).push(h.id) })
  const fallback = []
  for (const p of Object.keys(byFile)) {
    fallback.push(...pieces({ unit_id: 'orphan_' + p, title: 'Hunks the plan did not assign in ' + p, hunk_ids: byFile[p], follow_paths: [p], questions: [],
      brief: 'The plan did not assign these hunks to a unit. Review them as a plain per-file slice.' }, 'fallback'))
  }
  const all = units.concat(fallback)
  return { units: all, report: { hunks_total: hunks.length, hunks_covered_by_plan: hunks.length - orphans.length, orphan_hunks: orphans.map(h => h.id),
    hunks_in_several_units: Object.keys(seen).filter(k => seen[k] > 1).length, unknown_hunk_ids: unknown, split_units: splitUnits, oversize_single_hunks: oversizeSingle,
    plan_units: units.length, fallback_units: fallback.length, final_units: all.length } }
}
// END coverage

const T = f => `${args.D}/arms/trust/${f}`
const x = args.labels[0], L = x.L
const base = (f, extra) => `Read ${f} and follow it exactly. PR snapshot label: ${L}. ${extra}`
const show = c => JSON.stringify({ candidate_id: c.candidate_id, path: c.path, line: c.line, title: c.title, body: c.body, scenario: c.scenario, evidence: c.evidence, consequence: c.consequence, finding_class: c.finding_class })

// Review (skipped when cached candidates are supplied)
let cands, plan = null, coverage = null
phase('Review')
if (args.cachedCandidates) { cands = args.cachedCandidates; log(`using ${cands.length} cached candidates`) }
else {
  const prompt = (f, extra) => base(`${args.D}/arms/base/${f}`, extra)
  const specialists = () => spec.map(s => async () => ({ tag: s, r: await agent(prompt('whole-instructions.md', `Specialty: ${s}.`), opt({ label: `BW:${L}:${s}`, phase: 'Review', model: 'sonnet', schema: CANDS })) }))
  const toCands = got => { const out = []; for (const g of got.filter(g => g && g.r)) g.r.findings.forEach((f, i) => out.push({ candidate_id: `${L}-${g.tag}-${i + 1}`, ...f })); return out }
  if ((args.mode || 'plan') === 'plan') {
    // The whole-diff specialists run as before. Instead of fixed slices, an orchestrator plans review units over the hunks; code then guarantees coverage.
    const planBranch = async () => {
      plan = await agent(base(T('orchestrator-instructions.md'), 'Plan the review of this PR.'), opt({ label: `PLAN:${L}`, phase: 'Review', model: 'opus', schema: PLAN }))
      if (!plan) log('orchestrator returned nothing: every hunk falls back to a per-file unit')
      const cv = checkCoverage(x.hunks || [], plan, args.maxUnitLines || 600)
      coverage = cv.report
      log(`plan: ${cv.report.plan_units} planned units, ${cv.report.fallback_units} fallback units, ${cv.report.orphan_hunks.length} of ${cv.report.hunks_total} hunks were not assigned by the plan`)
      const uj = unit => async () => ({ tag: unit.unit_id, r: await agent(base(T('unit-reviewer-instructions.md'), `Your unit (JSON): ${JSON.stringify({ unit_id: unit.unit_id, title: unit.title, brief: unit.brief, questions: unit.questions, follow_paths: unit.follow_paths, hunk_ids: unit.hunk_ids })}`), opt({ label: `U:${L}:${unit.unit_id}`, phase: 'Review', model: args.unitModel || 'sonnet', schema: CANDS })) })
      return { units: cv.units, got: await parallel(cv.units.map(uj)) }
    }
    const [sg, pb] = await Promise.all([parallel(specialists()), planBranch()])
    cands = toCands(sg.concat(pb.got))
    coverage = Object.assign({}, coverage, { units: pb.units.map(u => ({ unit_id: u.unit_id, origin: u.origin, title: u.title, hunk_ids: u.hunk_ids })) })
  } else {
    const jobs = specialists()
    for (const [k, r] of x.sl) jobs.push(async () => ({ tag: `s${k}r${r}`, r: await agent(prompt('sliced-instructions.md', `Your slice: K=${k}, replicate R=${r}.`), opt({ label: `S:${L}:${k}r${r}`, phase: 'Review', model: 'sonnet', schema: CANDS })) }))
    cands = toCands(await parallel(jobs))
  }
}

// Judge panel: three independent judges (they never see each other's decisions). Agreement is a vote count, never proof.
phase('Judge')
const forJudge = JSON.stringify(cands.map(({ priority, uncertainty, ...r }) => r))
const jp = f => base(f, `Candidates (JSON, one decision per candidate_id). The reviewers' own priority and uncertainty were withheld. You cannot reject: fold duplicates, otherwise say confident or doubtful. Set finding_class, confidence and impact_today on every decision. If cross_file is true, neighbor_edge_ids must be non-empty.\n${forJudge}`)
const panel = { loose: T('judge-loose-instructions.md'), strict: T('judge-strict-instructions.md'), maintainer: T('judge-maintainer-instructions.md') }
const jr = await parallel(Object.entries(panel).map(([k, f]) => () => agent(jp(f), opt({ label: `J:${L}:${k}`, phase: 'Judge', model: 'opus', schema: JUDGE }))))
const judges = {}; Object.keys(panel).forEach((k, i) => { if (jr[i]) judges[k] = jr[i] })

// Judges only fold duplicates and vote confident/doubtful; none can reject. A candidate is folded only when at least two judges name the same
// target and that target is not itself folded (mirrors fold_duplicates() in tools/trust_gate.py). Everything else goes through claim
// verification, the exchange and the rewrite, with the judges' doubts handed to the critic and advocate as context.
const ids = new Set(cands.map(c => c.candidate_id)), votes = {}, doubts = {}
for (const [jn, j] of Object.entries(judges)) for (const d of j.decisions) {
  if (d.verdict === 'duplicate' && d.duplicate_of && d.duplicate_of !== d.candidate_id && ids.has(d.duplicate_of)) { const k = d.candidate_id; (votes[k] = votes[k] || {})[d.duplicate_of] = (votes[k][d.duplicate_of] || 0) + 1 }
  if (d.verdict === 'doubtful') (doubts[d.candidate_id] = doubts[d.candidate_id] || []).push({ judge: jn, reason: d.reason, evidence: d.evidence })
}
const folded = {}
for (const [k, t] of Object.entries(votes)) { const best = Object.entries(t).filter(([, n]) => n >= 2).map(([y]) => y)[0]; if (best) folded[k] = best }
{ const F = { ...folded }; for (const k of Object.keys(F)) if (F[F[k]]) delete folded[k] }  // never fold into a candidate that is itself folded (also breaks cycles; decided on the original set)
const major = cands.filter(c => !(c.candidate_id in folded))
log(`${cands.length} candidates, ${Object.keys(folded).length} folded as duplicates, ${major.length} sent to adversarial review`)

phase('Verify')
const claims = {}
await parallel(major.map(c => async () => { const r = await agent(base(T('claim-verifier-instructions.md'), `Finding:\n${show(c)}`), opt({ label: `CV:${c.candidate_id}`, phase: 'Verify', model: 'opus', schema: CLAIMS })); if (r) claims[c.candidate_id] = r }))

// Exchange: critic -> advocate for up to ROUNDS rounds. Stops early when the critic agrees. Nobody edits code.
phase('Exchange')
const exchanges = {}
await parallel(major.map(c => async () => {
  const turns = []
  for (let r = 1; r <= ROUNDS; r++) {
    const ct = await agent(base(T('critic-instructions.md'), `Finding:\n${show(c)}\nJudge doubts (context only, not evidence): ${JSON.stringify(doubts[c.candidate_id] || [])}\nExchange so far (JSON):\n${JSON.stringify(turns)}`), opt({ label: `C${r}:${c.candidate_id}`, phase: 'Exchange', model: 'opus', schema: CRITIC }))
    if (!ct) break
    turns.push({ role: 'critic', round: r, ...ct })
    if (ct.verdict === 'AGREE') break
    const at = await agent(base(T('advocate-instructions.md'), `Finding:\n${show(c)}\nJudge doubts (context only, not evidence): ${JSON.stringify(doubts[c.candidate_id] || [])}\nExchange so far (JSON):\n${JSON.stringify(turns)}`), opt({ label: `A${r}:${c.candidate_id}`, phase: 'Exchange', model: 'opus', schema: ADVOCATE }))
    if (!at) break
    turns.push({ role: 'advocate', round: r, ...at })
    if (at.response === 'WITHDRAW') break  // the advocate gave up; trust_gate.py checks its quote, so further rounds would only repeat the objection
  }
  exchanges[c.candidate_id] = turns
}))

// Rewrites: every kept candidate gets a question form so the gate can publish it as a question when it is contested or unverifiable.
phase('Rewrite')
const rewrites = {}
await parallel(major.map(c => async () => { const r = await agent(`Read ${T('question-rewrite-instructions.md')} and follow it exactly. Finding:\n${show(c)}`, opt({ label: `Q:${c.candidate_id}`, phase: 'Rewrite', model: 'sonnet', schema: REWRITE })); if (r) rewrites[c.candidate_id] = r }))

return { label: L, candidates: cands, judges, claims, exchanges, rewrites, plan, coverage }
