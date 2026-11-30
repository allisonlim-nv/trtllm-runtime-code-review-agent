export const meta = { name: 'live-pr-review', description: 'Production harness (config v2) on one live PR: 3 Sonnet specialists, sliced Sonnet reviewers, one Opus judge', phases: [{ title: 'Review' }, { title: 'Judge' }] }
// args = { D: <lane dir>, labels: [{L, sl:[[K,R]]}] }
const spec = ['lifecycle', 'memory', 'distributed']
const prompt = (f, L, extra) => `Read ${args.D}/arms/base/${f} and follow it exactly. PR snapshot label: ${L}. ${extra}`
const x = args.labels[0], L = x.L
const jobs = []
for (const s of spec) jobs.push(() => agent(prompt('whole-instructions.md', L, `Specialty: ${s}. Output file: ${args.D}/arms/base/candidates/${L}-${s}.json.`), { label: `BW:${L}:${s}`, phase: 'Review', model: 'sonnet' }))
for (const [k, r] of x.sl) jobs.push(() => agent(prompt('sliced-instructions.md', L, `Your slice: K=${k}, replicate R=${r}. Output file: ${args.D}/arms/base/candidates/${L}-s${k}r${r}.json.`), { label: `S:${L}:${k}r${r}`, phase: 'Review', model: 'sonnet' }))
const got = await parallel(jobs)
log(`${got.filter(g => g === null).length} reviewer(s) failed`)
const j = await agent(prompt('judge-instructions.md', L, `Output file: ${args.D}/arms/base/judge/${L}.json.`), { label: `BJ:${L}`, phase: 'Judge', model: 'opus' })
return { reviewersFailed: got.filter(g => g === null).length, judge: j }
