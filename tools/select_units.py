"""v17 stage-1 selector (rule fixed in outputs/team-runtime-v17bundle/PROBE_SPEC.md). No comment or hunk oracle used."""
import sys,re,json,collections; sys.path.insert(0,'.')
from decompose import *
KW=re.compile(r'free|close|clear|release|cleanup|destroy|finish|reset|shutdown|except|raise|barrier|gather|allreduce|allgather|lock|stream|event|cancel|timeout|abort')
def added_lines(files,rel,u):
    return u.get('_add',[])
def score_units(label,ctx,bundles):
    idx=Idx(ctx+label+'/tree'); files=parse_diff(bundles+label+'/snapshot.diff')
    # collect added text per file with new-line numbers
    addmap={};cur=None;new=0
    for ln in open(bundles+label+'/snapshot.diff',errors='replace'):
        if ln.startswith('=== FILE: '):
            m=re.match(r'=== FILE: (.+?) \(',ln.strip()); cur=m.group(1) if m else None; addmap[cur]={}
        elif ln.startswith('@@') and cur:
            m=re.match(r'@@ -\d+(?:,\d+)? \+(\d+)',ln); new=int(m.group(1))
        elif cur and not ln.startswith(('---','+++','\\')):
            if ln.startswith('+'): addmap[cur][new]=ln[1:]; new+=1
            elif ln.startswith('-'): pass
            else: new+=1
    allunits=[]
    for rel,info in files.items():
        if rel is None: continue
        for u in units(idx,rel,info): u['_info']=info; allunits.append(u)
    names={u['name'].split('.')[-1] for u in allunits if not u['name'].startswith('<')}
    out=[]
    for u in allunits:
        add=[t for l,t in addmap.get(u['file'],{}).items() if u['start']<=l<=u['end']]
        if u['_info']['status']=='added': add=[l for l in idx.text(os.path.join(idx.tree,u['file'])).split('\n')[u['start']-1:u['end']]]
        n=len(add); s=min(5,n//20); why=[]
        if s: why.append(f'size{s}')
        txt='\n'.join(add)
        if KW.search(txt): s+=2; why.append('kw')
        if any(re.match(r'\s*(return|continue|break|pass)\b',t) for t in add) or re.search(r'except[^\n]*:\s*\n\s*(pass|logger)',txt): s+=2; why.append('early/swallow')
        rd,wr=attrs(u['node']); k=0
        for a in sorted((rd|wr)):
            if a.startswith('__'): continue
            w=[h for h in idx.grep(rf'\bself\.{re.escape(a)}\s*(=|\+=|-=|\|=|\.append|\.pop|\.clear|\.update)(?!=)',cap=4) if not (h[0]==u['file'] and u['start']<=h[1]<=u['end'])]
            if w: k+=1
        k=min(3,k); s+=k; 
        if k: why.append(f'state{k}')
        short=u['name'].split('.')[-1]
        if u['_info']['status']=='added' and not short.startswith('<'):
            if any(short!=o['name'].split('.')[-1] and re.search(rf'\b{re.escape(short)}\b',idx.text(os.path.join(idx.tree,o['file'])).split('\n')[o['start']-1:o['end']].__str__()) for o in allunits): s+=2; why.append('called-by-changed')
        if not short.startswith('<'):
            t=[h for h in idx.grep(rf'\b{re.escape(short)}\(',cap=4) if re.search(r'(^|/)(tests?|unittest)/|test_',h[0])]
            if not t: s+=1; why.append('untested')
        out.append((s,n,u,why))
    out.sort(key=lambda x:(-x[0],-x[1]))
    return out,idx
if __name__=='__main__':
    pass
