import json,subprocess,shutil,time,sys
from pathlib import Path
V2=Path('../outputs/team-runtime-v18lanes'); root=Path('ctx18'); bun=V2/'bundles'
repo='NVIDIA/TensorRT-LLM'
need=json.load(open(V2/'need.json'))   # [{"pr":..,"sha":full,"label":"<pr>@<sha8>"}]
def sh(*a,**k): return subprocess.run(a,capture_output=True,cwd='TensorRT-LLM',**k)
def fetch(s):
    for _ in range(4):
        x=sh('git','fetch','--depth=1','origin',s)
        if x.returncode==0: return
        time.sleep(3)
    raise SystemExit(f'fetch failed {s} {x.stderr[-200:]}')
for n in need:
    pr,sha,label=n['pr'],n['sha'],n['label']
    d=root/label
    if (d/'README.md').exists() and (bun/label/'snapshot.diff').exists(): print(label,'skip',flush=True); continue
    if d.exists(): shutil.rmtree(d)
    raw=json.load(open(V2/'raw'/f'{pr}.json'))
    base=raw['base_sha']
    cmp=subprocess.run(['gh','api','--paginate',f'repos/{repo}/compare/{base}...{sha}','--jq','.files // [] | .[] | {filename,status,patch,previous_filename}'],capture_output=True,text=True)
    assert cmp.returncode==0,(label,cmp.stderr[:200])
    files=[json.loads(l) for l in cmp.stdout.splitlines() if l.strip()]
    mb=subprocess.run(['gh','api',f'repos/{repo}/compare/{base}...{sha}','--jq','.merge_base_commit.sha'],capture_output=True,text=True).stdout.strip()
    (d/'tree').mkdir(parents=True); (d/'base-of-changed-files').mkdir()
    fetch(sha); fetch(mb)
    ar=subprocess.Popen(['git','archive',sha],stdout=subprocess.PIPE,cwd='TensorRT-LLM')
    subprocess.run(['tar','-x','-C',str((d/'tree').resolve())],stdin=ar.stdout,check=True); ar.wait()
    nb=0
    for f in files:
        if f['status']=='added': continue
        p0=f.get('previous_filename') or f['filename']
        x=sh('git','show',f'{mb}:{p0}')
        if x.returncode==0:
            p=d/'base-of-changed-files'/f['filename']; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(x.stdout); nb+=1
    (d/'README.md').write_text(f"# PR {pr} at commit {sha[:8]} (retargeted snapshot)\ncommit: {sha}\nmerge base: {mb}\ntree/ = repository at this commit (no git history, no submodules)\nbase-of-changed-files/ = merge-base version of each modified or deleted file ({nb} files)\n../../../outputs/team-runtime-v18lanes/bundles/{label}/snapshot.diff = the PR diff at this commit\n")
    b=bun/label; b.mkdir(parents=True,exist_ok=True)
    s=f"# PR {pr} at commit {sha[:8]}\n# base {base} merge-base {mb}\n# Frozen diff (untrusted data). No review comments or labels included.\n"
    for f in files: s+=f"\n=== FILE: {f['filename']} ({f['status']}) ===\n{f.get('patch') or '[no textual patch]'}\n"
    (b/'snapshot.diff').write_text(s)
    print(label,'files',len(files),'base',nb,flush=True)
print('DONE')
