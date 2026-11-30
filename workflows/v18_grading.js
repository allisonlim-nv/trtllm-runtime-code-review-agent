export const meta = { name: 'v18-grading-all', description: 'Two independent Opus graders per chunk, 13 chunks, all three pools', phases: [{ title: 'Grade' }] }
const R = '<ROOT>/'
const jobs = []
for (let n = 1; n <= 13; n++) for (const r of ['a', 'b']) jobs.push(n + r)
phase('Grade')
const res = await parallel(jobs.map(N => () => agent(`Follow the instructions in ${R}outputs/team-runtime-v18lanes/arms/grading/instructions.md exactly. Your N is "${N}" (input file input_${N}.json, output file output_${N}.json). Do not read anything else on disk.`, { label: 'grade:' + N, phase: 'Grade', model: 'opus' })))
return jobs.map((j, i) => ({ j, ok: res[i] !== null, r: typeof res[i] === 'string' ? res[i].slice(0, 80) : null }))