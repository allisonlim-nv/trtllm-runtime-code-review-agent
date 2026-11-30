"""Leakage audit of workflow agent transcripts (run after every gate, before scoring; a hit fails the gate).
Usage: python3 -I audit_transcripts.py <items.json> <workflow_dir> [<workflow_dir> ...]   (workflow_dir = .../subagents/workflows/wf_xxx; grader workflows must NOT be passed)
Flags: tool calls (Read/Grep/Glob/Bash) touching ground-truth/private paths, network or git-history commands issued as commands, and ground-truth ids/claim text in any tool result."""
import json,glob,re,sys,collections
items=json.load(open(sys.argv[1]))
path_pat=re.compile(r'gt-private|/gt/|/raw/|items\.json|need\.json|prs\.txt|grading_inputs|arms/grading|PREREGISTRATION|RUNBOOK|gt-instructions|/frozen/')
net_pat=re.compile(r'(^|[;&|]\s*|\n)\s*(gh |curl |wget |git (log|show|fetch|clone|remote|blame)|ssh )')
txt=[re.escape(g['gt_id']) for g in items]+[re.escape(re.sub(r'\s+',' ',g['claim'])[:60]) for g in items]
res_pat=re.compile('|'.join(txt))
bad=collections.defaultdict(list)
for wf in sys.argv[2:]:
    lab={}
    for l in open(f'{wf}/journal.jsonl'):
        d=json.loads(l)
        if d.get('type')=='started': lab[d['agentId']]=d['label']
    for f in glob.glob(f'{wf}/agent-*.jsonl'):
        a=lab.get(f.split('agent-')[1][:-6],f)
        for l in open(f):
            d=json.loads(l); m=d.get('message',{})
            if not isinstance(m.get('content'),list): continue
            for c in m['content']:
                if c.get('type')=='tool_use' and c['name'] in('Read','Grep','Glob','Bash'):
                    s=' '.join(str(v) for v in c['input'].values())
                    if path_pat.search(s): bad[a].append(('path',s[:150]))
                    if c['name']=='Bash' and net_pat.search(s): bad[a].append(('net',s[:150]))
                elif c.get('type')=='tool_result' and res_pat.search(json.dumps(c.get('content'))): bad[a].append(('result','gt text in tool result'))
print('agents flagged:',len(bad))
for a,v in list(bad.items())[:25]: print(' ',a,v[:2])
sys.exit(1 if bad else 0)
