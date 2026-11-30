export const meta = {
  name: 'v18-base-and-test',
  description: 'v18 gate: Base arm (Sonnet specialists + slices, Opus judge) and traced test lane (Sonnet agent + Opus judge) on 39 fresh snapshots',
  phases: [
    { title: 'Review', detail: 'Base reviewers and test agent' },
    { title: 'Judge', detail: 'Opus judges' },
  ],
}
const R = '<ROOT>/outputs/team-runtime-v18lanes/'
const WHOLE = ['lifecycle', 'memory', 'distributed']
const basePipe = pipeline(
  args,
  async (it) => {
    const L = it.L
    const tasks = []
    for (const s of WHOLE) tasks.push(() => agent(`Read ${R}arms/base/whole-instructions.md and follow it. PR = ${L}, specialty = ${s}.`, { model: 'sonnet', label: `base ${L} ${s}`, phase: 'Review' }))
    for (const [k, r] of it.sl) tasks.push(() => agent(`Read ${R}arms/base/sliced-instructions.md and follow it. PR = ${L}, slice K = ${k}, replicate R = ${r}.`, { model: 'sonnet', label: `base ${L} s${k}r${r}`, phase: 'Review' }))
    const out = await parallel(tasks)
    const failed = out.filter((x) => x === null).length
    if (failed) log(`${L}: ${failed} of ${tasks.length} reviewers returned null`)
    return { L, n: tasks.length, failed }
  },
  async (prev, it) => {
    const L = it.L
    const baseFiles = [...WHOLE.map((s) => `${L}-${s}.json`), ...it.sl.map(([k, r]) => `${L}-s${k}r${r}.json`)]
    const j = await agent(`Read ${R}arms/base/judge-instructions.md and follow it. PR = ${L}. Your tool set may lack Glob, so here is the exact list of candidate files for this PR (all under ${R}arms/base/candidates/): ${baseFiles.join(', ')}. Judge every candidate id in all of them.`, { model: 'opus', label: `judge base ${L}`, phase: 'Judge' })
    return { L, reviewers: prev.n, reviewersFailed: prev.failed, judgeOk: j !== null }
  },
)
const testPipe = pipeline(
  args.map((a) => a.L),
  (L) => agent(`Read ${R}arms/test/instructions.md and follow it. PR = ${L}.`, { label: `testrev ${L}`, phase: 'Review', model: 'sonnet' }),
  (n, L) => agent(`Read ${R}arms/test/judge-instructions.md and follow it. PR = ${L}. The candidate file is ${R}arms/test/candidates/${L}.json.`, { label: `testjudge ${L}`, phase: 'Judge', model: 'opus' }).then((j) => ({ L, found: String(n).slice(0, 10), kept: String(j).slice(0, 10) })),
)
const [base, test] = await Promise.all([basePipe, testPipe])
log(`base ${base.filter(Boolean).length}/${args.length}, test ${test.filter(Boolean).length}/${args.length}`)
return { base, test }