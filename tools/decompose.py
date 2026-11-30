"""Static decomposition of a PR snapshot into changed-function bundles. No PR code is executed (ast.parse only)."""
import ast,os,re,sys,json,collections
R='<ROOT>/'
def parse_diff(path):
    files={};cur=None;new=0
    for ln in open(path,errors='replace'):
        if ln.startswith('=== FILE: '):
            m=re.match(r'=== FILE: (.+?) \((\w+)',ln.strip()); cur=m.group(1) if m else None
            files[cur]={'lines':set(),'status':'added' if m and m.group(2)=='added' else ('deleted' if m and m.group(2)=='deleted' else 'mod')}
        elif ln.startswith('@@') and cur:
            m=re.match(r'@@ -\d+(?:,\d+)? \+(\d+)',ln); new=int(m.group(1))
        elif cur and files.get(cur) is not None and not ln.startswith(('---','+++','\\')):
            if ln.startswith('+'): files[cur]['lines'].add(new); new+=1
            elif ln.startswith('-'): files[cur]['lines'].add(new)   # deletion marker at next new line
            else: new+=1
    return files
class Idx:
    def __init__(s,tree):
        s.tree=tree; s.py=[]
        for d,_,fs in os.walk(tree):
            if '/.git' in d or '3rdparty' in d: continue
            for f in fs:
                if f.endswith('.py'): s.py.append(os.path.join(d,f))
        s.txt={}
    def text(s,p):
        if p not in s.txt:
            try: s.txt[p]=open(p,errors='replace').read()
            except: s.txt[p]=''
        return s.txt[p]
    def grep(s,pat,files=None,cap=15):
        rx=re.compile(pat);out=[]
        for p in (files or s.py):
            t=s.text(p)
            if not rx.search(t): continue
            for i,l in enumerate(t.split('\n'),1):
                if rx.search(l): out.append((os.path.relpath(p,s.tree),i,l.strip()[:160]))
                if len(out)>=cap*4: break
        return out
def units(idx,rel,info):
    p=os.path.join(idx.tree,rel)
    if not rel.endswith('.py') or not os.path.exists(p): return [{'file':rel,'name':'<non-python-file>','start':min(info['lines'] or [1]),'end':max(info['lines'] or [1]),'node':None,'cls':None}]
    src=idx.text(p)
    try: t=ast.parse(src)
    except Exception: return [{'file':rel,'name':'<unparsed>','start':1,'end':src.count('\n')+1,'node':None,'cls':None}]
    out=[];lines=info['lines']
    def walk(body,cls=None,prefix=''):
        for n in body:
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                a,b=n.lineno,n.end_lineno
                if any(a<=l<=b for l in lines) or info['status']=='added':
                    out.append({'file':rel,'name':prefix+n.name,'start':a,'end':b,'node':n,'cls':cls})
                # nested functions are part of their parent unit
            elif isinstance(n,ast.ClassDef):
                walk(n.body,n.name,prefix+n.name+'.')
    walk(t.body)
    # changed lines not inside any function (module/class level)
    covered=[(u['start'],u['end']) for u in out]
    rest=[l for l in lines if not any(a<=l<=b for a,b in covered)]
    if rest and info['status']!='added': out.append({'file':rel,'name':'<module/class-level>','start':min(rest),'end':max(rest),'node':None,'cls':None})
    return out
def callees(node):
    names=collections.Counter()
    if node is None: return names
    for n in ast.walk(node):
        if isinstance(n,ast.Call):
            f=n.func
            if isinstance(f,ast.Name): names[f.id]+=1
            elif isinstance(f,ast.Attribute): names[f.attr]+=1
    return names
def attrs(node):
    rd=set();wr=set()
    if node is None: return rd,wr
    for n in ast.walk(node):
        if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id=='self':
            (wr if isinstance(n.ctx,(ast.Store,ast.Del)) else rd).add(n.attr)
    return rd,wr
SKIP={'len','range','isinstance','print','str','int','float','list','dict','set','tuple','get','append','items','keys','values','format','join','super','getattr','setattr','hasattr','min','max','sum','any','all','sorted','enumerate','zip','type','bool','open','repr','extend','pop','add','update','copy','split','strip','lower','upper','startswith','endswith','to','cuda','item','view','reshape','size','shape','int64','float32','append','logger','debug','info','warning','error','Exception','ValueError','RuntimeError','TypeError'}
def snippet(idx,rel,line,before=2,after=25):
    t=idx.text(os.path.join(idx.tree,rel)).split('\n')
    a=max(0,line-1-before);return '\n'.join(f'{a+i+1}: {l}' for i,l in enumerate(t[a:line-1+after]))
def defs_of(idx,name,home_rel):
    hits=idx.grep(rf'^\s*(?:async\s+)?def {re.escape(name)}\(|^\s*class {re.escape(name)}\b',cap=6)
    hits.sort(key=lambda h:(0 if h[0]==home_rel else 1 if os.path.dirname(h[0])==os.path.dirname(home_rel) else 2))
    return hits[:3]
def bundle(idx,u,budget=260):
    rel=u['file'];node=u['node']
    body=snippet(idx,rel,u['start'],0,min(u['end']-u['start']+1,400))
    b={'unit':f"{rel}::{u['name']}",'start':u['start'],'end':u['end'],'body':body,'callees':[],'callers':[],'state':[],'tests':[]}
    cc=callees(node)
    for nm,_ in cc.most_common():
        if nm in SKIP or nm.startswith('__'): continue
        d=defs_of(idx,nm,rel)
        for (f,l,_) in d[:1]: b['callees'].append({'name':nm,'def':f'{f}:{l}','code':snippet(idx,f,l,0,40)})
        if len(b['callees'])>=12: break
    short=u['name'].split('.')[-1]
    if not short.startswith('<'):
        for (f,l,t) in idx.grep(rf'\b{re.escape(short)}\(',cap=20):
            if f==rel and u['start']<=l<=u['end']: continue
            if re.match(r'\s*(async\s+)?def ',t): continue
            (b['tests'] if re.search(r'(^|/)(tests?|unittest)/|test_',f) else b['callers']).append({'at':f'{f}:{l}','code':snippet(idx,f,l,3,8)})
        b['callers']=b['callers'][:8]; b['tests']=b['tests'][:6]
    rd,wr=attrs(node)
    for a in sorted(rd|wr):
        if a.startswith('__'): continue
        w=[h for h in idx.grep(rf'\bself\.{re.escape(a)}\s*(=|\+=|-=|\|=|\.append|\.pop|\.clear|\.update|\[[^\]]*\]\s*=)(?!=)',cap=10) if not (h[0]==rel and u['start']<=h[1]<=u['end'])]
        if w: b['state'].append({'attr':a,'mode':'W' if a in wr else 'R','other_writers':[f'{f}:{l}: {t}' for f,l,t in w[:5]]})
    b['state']=b['state'][:12]
    return b
def render(b):
    o=[f"## UNIT {b['unit']} (lines {b['start']}-{b['end']})\n```\n{b['body']}\n```"]
    if b['callees']: o.append('### callees (definitions)\n'+'\n'.join(f"- {c['name']} -> {c['def']}\n```\n{c['code']}\n```" for c in b['callees']))
    if b['callers']: o.append('### callers\n'+'\n'.join(f"- {c['at']}\n```\n{c['code']}\n```" for c in b['callers']))
    if b['state']: o.append('### shared state\n'+'\n'.join(f"- self.{s['attr']} ({s['mode']} here); other writers: "+'; '.join(s['other_writers']) for s in b['state']))
    if b['tests']: o.append('### tests that mention this unit\n'+'\n'.join(f"- {c['at']}\n```\n{c['code']}\n```" for c in b['tests']))
    return '\n\n'.join(o)
def decompose(label,ctxroot=R+'work/ctx7/',bundleroot=R+'outputs/team-runtime-v7/bundles/'):
    idx=Idx(ctxroot+label+'/tree'); files=parse_diff(bundleroot+label+'/snapshot.diff'); res=[]
    for rel,info in files.items():
        if rel is None: continue
        for u in units(idx,rel,info): res.append(bundle(idx,u))
    return res
if __name__=='__main__':
    label=sys.argv[1]; out=decompose(label)
    print(label,len(out),'units')

def with_context(idx,rel,line):
    t=idx.text(os.path.join(idx.tree,rel)).split('\n'); ind=len(t[line-1])-len(t[line-1].lstrip()); out=[]
    for i in range(line-2,max(0,line-80),-1):
        s=t[i]; si=len(s)-len(s.lstrip())
        if s.strip() and si<ind:
            if re.match(r'\s*(async\s+)?(with|try|for|while|if|def|class)\b',s): out.append(f'{rel}:{i+1}: {s.strip()[:140]}')
            ind=si
        if ind==0: break
    return out[::-1]
def bundle2(idx,u):
    b=bundle(idx,u); b['callees']=[dict(c,code='\n'.join(c['code'].split('\n')[:30])) for c in b['callees'][:6]]
    b['callers']=b['callers'][:4]; b['tests']=b['tests'][:3]
    cls=u.get('cls'); b['constructed_at']=[]
    names=[u['name'].split('.')[0]] if cls else []
    short=u['name'].split('.')[-1]
    if short=='__init__' and cls: names=[cls]
    for nm in names:
        for (f,l,t) in idx.grep(rf'\b{re.escape(nm)}\(',cap=6):
            if re.match(r'\s*(class|def)\s',t) or f==u['file'] and u['start']<=l<=u['end']: continue
            en=with_context(idx,f,l); b['constructed_at'].append({'at':f'{f}:{l}','line':t,'enclosing':en})
            if any('def __init__' in e for e in en):   # second hop: where the wrapping class is built
                tl=idx.text(os.path.join(idx.tree,f)).split('\n')
                cl=next((re.match(r'class (\w+)',tl[i]).group(1) for i in range(l-1,-1,-1) if tl[i].startswith('class ')),None)
                if cl:
                    for (f2,l2,t2) in idx.grep(rf'\b{cl}\b',cap=6)[:6]:
                        if re.match(r'\s*class ',t2) or f2==f and abs(l2-l)<3: continue
                        b['constructed_at'].append({'at':f'{f2}:{l2}','line':t2,'enclosing':with_context(idx,f2,l2)})
            if len(b['constructed_at'])>=8: break
    return b
def render2(b,cap=45000):
    s=render(b)
    if b.get('constructed_at'):
        s+='\n\n### constructed/called from (with enclosing blocks)\n'+'\n'.join(f"- {c['at']}: {c['line']}\n    enclosing: "+' > '.join(c['enclosing']) for c in b['constructed_at'])
    return s[:cap]
