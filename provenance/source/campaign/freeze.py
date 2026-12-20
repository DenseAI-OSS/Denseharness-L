"""One-way transition. Refuse to freeze without sealed selection and complete training coverage."""
from pathlib import Path
import os,sys,subprocess,json,io,tarfile,shutil,hashlib,time,fcntl,re
D=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(D/n) for n in ('trusted','integration','operator')]
from common import tree,filehash,dump,digest,newfile,exclusive,EV
from ledger import fetch,reconcile
from activate import remote,ROOT as R,VERSION,IMAGE
from verify import check_all

def commit(folder,dest):
    """No checkout, filters, config or hooks from candidate files."""
    env=dict(PATH='/usr/bin',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',HOME='/nonexistent',
             GIT_AUTHOR_NAME='Denseharness-L',GIT_AUTHOR_EMAIL='operator@localhost',
             GIT_COMMITTER_NAME='Denseharness-L',GIT_COMMITTER_EMAIL='operator@localhost')
    def git(*args,data=b''):
        return subprocess.check_output(['/usr/bin/git','--git-dir='+str(dest),*args],input=data,cwd=D,env=env).decode().strip()
    git('init','--bare','--template=','--initial-branch=main')
    def build(p):
        buf=bytearray()
        for f in sorted(p.iterdir()):
            assert not f.is_symlink()
            if f.is_dir():
                meta='040000 tree '+build(f)
            else:
                assert f.is_file()
                meta=('100755' if f.stat().st_mode & 0o111 else '100644')+' blob '+git('hash-object','-w','--stdin',data=f.read_bytes())
            buf.extend(meta.encode()+b'\t'+os.fsencode(f.name)+b'\0')
        return git('mktree','-z',data=bytes(buf))
    rev=git('commit-tree',build(folder),'-m','Sole sealed Denseharness-L Hybrid R10 release')
    git('update-ref','refs/heads/main',rev,'0'*40)
    return rev

def qualification():
    check_all()
    x=fetch()
    assert reconcile(x)>0 and min(x['counts'].values())>0
    last=sorted((EV/'development').iterdir())[-1]
    tail,=[json.loads(b) for b in (last/'events.jsonl').open('rb') if b'"event":"handoff"' in b]
    assert tail['rc']==0
    rev=tail['revision']
    folder=EV/'revisions'/rev
    assert digest(dump(tree(folder)))==digest(dump(tree(D/'work')))==rev
    assert (folder/'episode.py').is_file()
    declaration=json.loads((folder/'FINAL.json').read_bytes())
    assert declaration['complete'] is True and declaration['selected']=='current'
    pointer=declaration['evidence']
    assert pointer in tree(folder) and (folder/pointer).stat().st_size>0
    for key in x['rows']:
        from replay import verify_replay
        verify_replay(D/'feedback'/key)
    return x,folder

def build(root):
    x,folder=qualification()
    root.mkdir(parents=True)
    shutil.copytree(folder,root/'policy')
    rev=digest(dump(tree(root/'policy')))
    assert rev==folder.name
    deps={
        l.split('  ',1)[1]:l.split('  ',1)[0] for l in (D/'PROFILE.sha256').read_text().splitlines() if '  inputs/runtime/' in l}
    newfile(root/'runtime.json',dump(deps))
    newfile(root/'policy.json',dump(tree(folder)))
    newfile(root/'ledger.json',dump(x))
    payload={'release/'+n:(D/'campaign'/n).read_bytes() for n in ('lease.py','simulator.py')}
    payload['release/public_io.py']=(D/'service/public_io.py').read_bytes()
    payload['release/remote.sha256']=''.join(digest(b)+'  '+n+'\n' for n,b in sorted(payload.items())).encode()
    plan=json.loads((D/'plan.json').read_bytes())
    control={k:filehash(D/k) for k in ['PROFILE.sha256','plan.json','launch.py','operator/dispatch.py','operator/activate.py','operator/check_inputs.py']}
    for base in ('trusted','integration','campaign','service'):
        for n,v in tree(D/base).items():control[base+'/'+n]=v[0]
    f=dict(revision=rev,git=commit(root/'policy',root/'frozen.git'),control=control,model=plan['model'],reasoning=plan['reasoning_effort'],
           test=plan['test'],tasks=plan['tasks'],cli=deps['inputs/runtime/bin/codex'],benchmark=VERSION,image=IMAGE,
           remote_manifest=digest(payload['release/remote.sha256']),ledger=filehash(root/'ledger.json'),runtime=filehash(root/'runtime.json'),sealed_ns=time.time_ns())
    newfile(root/'freeze.json',dump(f))
    payload['release/freeze.json']=dump(f)
    for name,b in payload.items():newfile(root/name,b)
    return digest(dump(f))

def deploy(root,h):
    data=io.BytesIO()
    with tarfile.open(fileobj=data,mode='w') as t:
        for f in (root/'release').iterdir():
            info=tarfile.TarInfo('release/'+f.name)
            info.size=f.stat().st_size
            info.mode=0o400
            t.addfile(info,io.BytesIO(f.read_bytes()))
    remote(f"""cd {R}
exec 9>receipts/phase.lock
flock -x 9
sha256sum -c --quiet deployment.sha256
if test ! -e FROZEN;then
  test ! -e evaluation
  printf '%s\\n' {h} > FROZEN
fi
test "$(cat FROZEN)" = {h}
if test ! -d release;then tar -xf -;else cat >/dev/null;fi
test "$(sha256sum release/freeze.json|cut -d' ' -f1)" = {h}
test "$(sha256sum release/remote.sha256|cut -d' ' -f1)" = {filehash(root/'release/remote.sha256')}
sha256sum -c --quiet release/remote.sha256
mkdir -p evaluation""",data.getvalue())

def main():
    os.chdir(D)
    root=D/'deployments/final'
    lock=exclusive()
    if not (D/'FROZEN').exists():
        subprocess.run(['sha256sum','--quiet','--strict','-c','PROFILE.sha256'],check=True)
        subprocess.run(['sha256sum','--quiet','--strict','-c','integration/manifest.sha256'],check=True)
        h=build(root)
        newfile(D/'FROZEN',(h+'\n').encode())
    else:h=(D/'FROZEN').read_text().strip()
    assert re.fullmatch('[a-f0-9]{64}',h) and h==filehash(root/'freeze.json')
    deploy(root,h)
    print('Frozen both ends',h)
if __name__=='__main__':main()
