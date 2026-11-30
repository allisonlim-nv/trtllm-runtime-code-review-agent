"""Read-only classification of Bash tool calls in workflow agent transcripts. Usage: python3 -I classify_bash_v19.py <wf_dir> [...]"""
import json,glob,re,sys,collections
W='<CLAUDE_SESSION_DIR>/subagents/workflows/'
def cls(c):
    s=c.strip()
    if re.search(r'(^|[;&|]\s*)(gh|curl|wget|ssh|git (log|show|fetch|clone|blame))\b',s): return 'network/git-history'
    if re.search(r'(^|[;&|\s])(rm|mv|cp|mkdir|touch|tee|chmod)\s|sed\s+-i|>\s*[^&\s|]|>>',s) and not re.search(r'2>\s*/dev/null|>\s*/dev/null|2>&1',s.replace('2>/dev/null','').replace('>/dev/null','').replace('2>&1','')) is None and re.search(r'(^|[;&|\s])(rm|mv|cp|mkdir|touch|tee|chmod)\s|sed\s+-i|[^2&]>\s*[^&\s/]|>>',s): return 'write'
    if re.search(r'(^|[;&|]\s*)(python3?|node|pytest|make|cmake|pip3?|bash|sh|ruby|perl)\b',s): 
        return 'interpreter: inline analysis' if re.search(r'python3?\s+(-\S+\s+)*(-c|<<)|python3?\s*<<|\|\s*python',s) else 'interpreter: other'
    if re.search(r'^(cd\s+\S+\s*(&&|;)\s*)?(grep|rg|egrep|find|ls|cat|head|tail|sed\s+-n|wc|awk|sort|nl|stat|file|tree|diff|cut|tr|xargs|echo|pwd|test|\[|printf|basename|dirname|realpath|du)\b',s) or re.match(r'cd\s',s): return 'read-only lookup'
    return 'other'
tot=collections.Counter(); by=collections.defaultdict(collections.Counter); ex=collections.defaultdict(list); nag=collections.defaultdict(set); nb=collections.Counter(); reads=collections.Counter()
for wf in sys.argv[1:]:
    wf=W+wf if not wf.startswith('/') else wf
    lab={}
    for l in open(f'{wf}/journal.jsonl'):
        d=json.loads(l)
        if d.get('type')=='started': lab[d['agentId']]=d['label']
    for f in glob.glob(f'{wf}/agent-*.jsonl'):
        a=lab.get(f.split('agent-')[1][:-6],'?'); kind=re.sub(r'[\d@\-_:a-f]{6,}.*','',a).strip('-: ') or a[:12]
        kind=a.split(':')[0].split('-')[0][:14]
        for l in open(f):
            d=json.loads(l); m=d.get('message',{})
            if not isinstance(m.get('content'),list): continue
            for c in m['content']:
                if c.get('type')!='tool_use': continue
                if c['name']=='Bash':
                    k=cls(c['input'].get('command','')); tot[k]+=1; by[kind][k]+=1; nag[kind].add(a); nb[kind]+=1
                    if len(ex[k])<4 and k not in('read-only lookup',): ex[k].append(c['input'].get('command','')[:160].replace('\n',' '))
                elif c['name'] in('Read','Grep','Glob'): reads[kind]+=1
print('TOTAL Bash',sum(tot.values())); 
for k,v in tot.most_common(): print(f'  {k:28s}{v:6d} {100*v/sum(tot.values()):5.1f}%')
print('BY AGENT KIND (bash calls | static calls | interpreter calls | write calls | network calls)')
for kd in by: print(f'  {kd:16s} agents {len(nag[kd]):4d} bash {nb[kd]:5d} static {reads[kd]:5d} interp {sum(v for k,v in by[kd].items() if k.startswith("interp")):4d} write {by[kd]["write"]:4d} net {by[kd]["network/git-history"]:3d}')
for k,v in ex.items(): print('EX',k); [print('    ',x) for x in v]
