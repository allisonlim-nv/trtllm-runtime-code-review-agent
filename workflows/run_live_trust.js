export const meta = { name: 'live-pr-review-trust', description: 'Trust pipeline: cached or fresh reviewers, code-clustered Sonnet deduplication (no confidence votes or rejection), then independent claim verification, a critic/advocate exchange and a question rewrite for EVERY kept finding (no tiers, no ranking). Final decisions are made offline by tools/trust_gate.py on verified quotes.', phases: [{ title: 'Review' }, { title: 'Dedup' }, { title: 'Verify' }, { title: 'Exchange' }, { title: 'Rewrite' }] }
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
const DEDUP = { type: 'object', properties: { decisions: { type: 'array', items: { type: 'object', properties: { candidate_id: { type: 'string' }, duplicate_of: { type: 'string' }, reason: { type: 'string' } }, required: ['candidate_id', 'duplicate_of', 'reason'] } } }, required: ['decisions'] }
const DUPCHECK = { type: 'array', items: { type: 'object', properties: { candidate_id: { type: 'string' }, status: { type: 'string', enum: ['same_defect', 'distinct', 'uncertain'] }, reason: { type: 'string' } }, required: ['candidate_id', 'status', 'reason'] } }
const CLAIMS = { type: 'object', properties: { duplicate_checks: DUPCHECK, claims: { type: 'array', items: { type: 'object', properties: { claim: { type: 'string' }, status: { type: 'string', enum: ['supported', 'refuted', 'unverifiable'] }, evidence_path: { type: 'string' }, evidence_quote: { type: 'string' }, note: { type: 'string' }, load_bearing: { type: 'boolean' } }, required: ['claim', 'status', 'evidence_path', 'evidence_quote', 'note', 'load_bearing'] } } }, required: ['claims', 'duplicate_checks'] }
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

// BEGIN dedup (pure functions; tested against the offline gate)
// Bound both prompt size and location span; do not let chains of nearby lines join a whole file.
function clusterCandidates(cands) {
  const sorted = [...cands].sort((a, b) => String(a.path).localeCompare(String(b.path)) || a.line - b.line || a.candidate_id.localeCompare(b.candidate_id))
  const groups = []
  for (const c of sorted) {
    const g = groups[groups.length - 1], first = g && g[0]
    if (first && c.path && c.path === first.path && Number.isInteger(c.line) && c.line > 0 && Number.isInteger(first.line) && first.line > 0 && c.line - first.line <= 80 && g.length < 12) g.push(c)
    else groups.push([c])
  }
  return groups
}
function foldCluster(ids, result) {
  // Missing, extra, repeated or malformed decisions fail open for the entire cluster.
  if (!result || !Array.isArray(result.decisions) || result.decisions.length !== ids.length) return {}
  const rows = new Map()
  for (const d of result.decisions) {
    if (!d || !ids.includes(d.candidate_id) || rows.has(d.candidate_id) || typeof d.duplicate_of !== 'string' || typeof d.reason !== 'string') return {}
    rows.set(d.candidate_id, d)
  }
  const folded = {}
  for (const [id, d] of rows) {
    const target = rows.get(d.duplicate_of)
    // Only an explicit keeper can be a target: self links, cycles, chains and unknown IDs stay separate.
    if (d.duplicate_of !== id && target && target.duplicate_of === '' && d.reason.trim()) folded[id] = d.duplicate_of
  }
  return folded
}
// A proposed fold is provisional until the existing claim verifier explicitly confirms it.
function confirmedFolds(proposed, claims) {
  const confirmed = {}
  for (const [id, target] of Object.entries(proposed)) {
    const checks = (claims[target] || {}).duplicate_checks
    if (!Array.isArray(checks)) continue
    const rows = checks.filter(d => d && d.candidate_id === id)
    if (rows.length === 1 && rows[0].status === 'same_defect' && typeof rows[0].reason === 'string' && rows[0].reason.trim()) confirmed[id] = target
  }
  return confirmed
}
// END dedup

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

// Code limits comparisons to small, nearby groups. Singletons cost no model call.
phase('Dedup')
const clusters = clusterCandidates(cands)
const dedup = { version: 2, clusters: await parallel(clusters.map(group => async () => {
  let result = null
  if (group.length > 1) {
    try {
      result = await agent(base(T('dedup-instructions.md'), `Candidates in this code cluster (JSON):\n${JSON.stringify(group.map(c => JSON.parse(show(c))))}`), opt({ label: `D:${L}:${group[0].candidate_id}`, phase: 'Dedup', model: 'sonnet', schema: DEDUP })) || null
    } catch (err) {
      log(`dedup failed for ${group[0].candidate_id}; keeping all ${group.length} findings`)
    }
  }
  return { candidate_ids: group.map(c => c.candidate_id), result }
})) }
const proposed = Object.assign({}, ...dedup.clusters.map(g => foldCluster(g.candidate_ids, g.result)))
const initial = cands.filter(c => !(c.candidate_id in proposed))
// Pass original records, including alternate scenarios, evidence, uncertainty and traced edges.
const related = (c, folds) => cands.filter(other => folds[other.candidate_id] === c.candidate_id)
const context = (c, folds) => JSON.stringify({ representative: c, proposed_duplicates: related(c, folds) })

phase('Verify')
const claims = {}
const verify = async (c, folds) => {
  const r = await agent(base(T('claim-verifier-instructions.md'), `Finding group (JSON):\n${context(c, folds)}`), opt({ label: `CV:${c.candidate_id}`, phase: 'Verify', model: 'opus', schema: CLAIMS }))
  if (r) claims[c.candidate_id] = r
}
await parallel(initial.map(c => () => verify(c, proposed)))
const folded = confirmedFolds(proposed, claims)
// Missing, uncertain or distinct assessments rescue the original finding for its own verification and exchange.
const rescued = cands.filter(c => c.candidate_id in proposed && !(c.candidate_id in folded))
await parallel(rescued.map(c => () => verify(c, {})))
const major = cands.filter(c => !(c.candidate_id in folded))
const showGroup = c => context(c, folded)
log(`${cands.length} candidates, ${Object.keys(folded).length} confirmed duplicates, ${rescued.length} rescued, ${major.length} sent to adversarial review`)

// Exchange: critic -> advocate for up to ROUNDS rounds. Stops early when the critic agrees. Nobody edits code.
phase('Exchange')
const exchanges = {}
await parallel(major.map(c => async () => {
  const turns = []
  for (let r = 1; r <= ROUNDS; r++) {
    const ct = await agent(base(T('critic-instructions.md'), `Finding group (JSON):\n${showGroup(c)}\nExchange so far (JSON):\n${JSON.stringify(turns)}`), opt({ label: `C${r}:${c.candidate_id}`, phase: 'Exchange', model: 'opus', schema: CRITIC }))
    if (!ct) break
    turns.push({ role: 'critic', round: r, ...ct })
    if (ct.verdict === 'AGREE') break
    const at = await agent(base(T('advocate-instructions.md'), `Finding group (JSON):\n${showGroup(c)}\nExchange so far (JSON):\n${JSON.stringify(turns)}`), opt({ label: `A${r}:${c.candidate_id}`, phase: 'Exchange', model: 'opus', schema: ADVOCATE }))
    if (!at) break
    turns.push({ role: 'advocate', round: r, ...at })
    if (at.response === 'WITHDRAW') break  // the advocate gave up; trust_gate.py checks its quote, so further rounds would only repeat the objection
  }
  exchanges[c.candidate_id] = turns
}))

// Rewrites: every kept candidate gets a question form so the gate can publish it as a question when it is contested or unverifiable.
phase('Rewrite')
const rewrites = {}
await parallel(major.map(c => async () => { const r = await agent(`Read ${T('question-rewrite-instructions.md')} and follow it exactly. Finding group (JSON):\n${showGroup(c)}`, opt({ label: `Q:${c.candidate_id}`, phase: 'Rewrite', model: 'sonnet', schema: REWRITE })); if (r) rewrites[c.candidate_id] = r }))

return { label: L, candidates: cands, dedup, claims, exchanges, rewrites, plan, coverage }
