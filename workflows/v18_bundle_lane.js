export const meta = { name: 'v18-bundle-lane', description: 'v18 bundle lane: one Opus reviewer per bundle (305) then one Opus judge per snapshot (39)', phases: [{ title: 'Review' }, { title: 'Judge' }] }
const R = '<ROOT>/outputs/team-runtime-v18lanes/'
const res = await pipeline(
  args,
  async (it) => {
    const L = it.L
    const out = await parallel(it.ks.map((k) => () => agent(`Read ${R}arms/bundle/instructions.md and follow it. PR = ${L}. JOB = ${L}-bu${k}. VIEW = views/${L}/u${k}.md (relative to ${R}arms/bundle/).`, { model: 'opus', label: `bu ${L} u${k}`, phase: 'Review' })))
    const failed = out.filter((x) => x === null).length
    if (failed) log(`${L}: ${failed} of ${it.ks.length} bundle reviewers null`)
    return { n: it.ks.length, failed }
  },
  async (prev, it) => {
    const L = it.L
    const files = it.ks.map((k) => `${L}-bu${k}.json`)
    const j = await agent(`Read ${R}arms/bundle/judge-instructions.md and follow it. PR = ${L}. Your tool set may lack Glob, so here is the exact list of candidate files for this PR (all under ${R}arms/bundle/candidates/): ${files.join(', ')}. Judge every candidate id in all of them.`, { model: 'opus', label: `judge bu ${L}`, phase: 'Judge' })
    return { L, n: prev.n, failed: prev.failed, judgeOk: j !== null }
  },
)
return res