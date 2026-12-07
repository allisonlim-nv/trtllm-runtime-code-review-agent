export const meta = { name: 'fix-patch-grading', description: 'Two independent Opus graders per chunk judge whether harness comments point at the defect a real fix patch repaired', phases: [{ title: 'Grade' }] }
// args = { D: <dir with input_<n>.json from tools/build_fix_grading_inputs.py>, chunks: ['1','2',...], instructions: <abs path to prompts/grading/fix-patch-grader-instructions.md> }
// Returns { outputs: { '<chunk><a|b>': { grades: [...] } } }. Save it as grades.json for tools/score_fix_eval.py.
const GRADE = {
  type: 'object',
  properties: {
    label: { type: 'string' }, item_id: { type: 'string' },
    match_type: { type: 'string', enum: ['exact', 'partial', 'none', 'excluded'] },
    candidate_ids: { type: 'array', items: { type: 'string' } },
    evidence: { type: 'string' }, reason: { type: 'string' },
  },
  required: ['label', 'item_id', 'match_type', 'candidate_ids', 'evidence', 'reason'],
}
const OUT = { type: 'object', properties: { grades: { type: 'array', items: GRADE } }, required: ['grades'] }
const jobs = []
for (const c of args.chunks) for (const r of ['a', 'b']) jobs.push([c, r])
phase('Grade')
const res = await parallel(jobs.map(([c, r]) => () => agent(`Read ${args.instructions} and follow it exactly. Your input file is ${args.D}/input_${c}.json. Read nothing else.`, { label: `grade:${c}${r}`, phase: 'Grade', model: 'opus', schema: OUT })))
const outputs = {}
jobs.forEach(([c, r], i) => { if (res[i]) outputs[c + r] = res[i] })
log(`${Object.keys(outputs).length} of ${jobs.length} grader runs returned`)
return { outputs }
