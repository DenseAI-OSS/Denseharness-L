from host import *
from verify import check_all,session
from replay import publish,verify_replay
import re

def gate(full):
    if not __debug__ or not Path('/run/controlled').is_dir() or HOME!=Path('/home/lab'):raise PermissionError()
    check_all()
    assert not (ROOT/'FROZEN').exists()
    assert set(os.listdir(INPUT/'verified'))==set(h5list()) and len(h5list())==16
    if full:
        for name,h in h5list().items():
            p=INPUT/'verified'/name
            assert p.is_file() and not p.is_symlink() and p.stat().st_nlink==1 and filehash(p)==h
    base=json.loads((EV/'setup/template.json').read_bytes())
    assert len(base)==51
    for d in [ROOT/'DenseHarness-template',INPUT/'template']:
        assert {n:x[0] for n,x in tree(d).items()}==base
    prev=sorted((EV/'development').glob('*'))
    if not prev:assert {n:x[0] for n,x in tree(WORK).items()}==base
    else:
        tails=[e for e in map(json.loads,(prev[-1]/'events.jsonl').open()) if e['event']=='handoff']
        if not tails or tails[-1]['revision']!=snapshot()[0]:raise ValueError('reconcile previous development handoff')
    root=ROOT/'feedback'
    anchors={}
    for old in prev:
        for row in (old/'events.jsonl').open('rb'):
            if b'"event":"replay_artifacts"' in row:
                e=json.loads(row);anchors[e['ticket']]=e
    if set(anchors)!=set(os.listdir(root)):raise ValueError('unreconciled training replay')
    for d in root.iterdir():
        verify_replay(d,full)
        anchor=anchors[d.name]
        if anchor['summary']!=filehash(d/'summary.json') or anchor['visible']!=filehash(d/'visible.jsonl'):raise ValueError('training replay anchor mismatch')
    print('Integrity OK. Template files',len(base),'development sessions',len(prev),'training records',len(list(root.iterdir())),flush=True)
def boundary():
    assert {n for _,n in socket.if_nameindex()}=={'lo'}
    assert set(ROOT.parent.iterdir())=={ROOT}
    assert not any(os.path.lexists(x) for x in ['/home/operator/.ssh','/home/operator/.codex','/mnt/operator','/var/run/docker.sock','/run/train-uplink','/run/approved-tls',str(ROOT/'private')])
    log=Log('preflight/boundary')
    try:
        for training in [False,True]:
            script="""set -eu
python - <<'INNER'
import importlib.util,os,sys,socket,shutil,subprocess
from pathlib import Path
import numpy,h5py,cv2,scipy,trainlab
assert Path.cwd()==Path('/work') and set(os.listdir('/'))<=set('sys dev proc tmp usr lib lib64 bin home run h5 docs work bridge venv feedback .oldroot'.split())
assert not any(k in os.environ for k in ['OPENAI_API_KEY','CODEX_HOME','SSH_AUTH_SOCK','HTTPS_PROXY'])
assert all(importlib.util.find_spec(n) is None for n in ('robomme_plus','benchmark_io'))
assert subprocess.run([sys.executable,'-c','import robomme_plus'],capture_output=True).returncode
assert not any(shutil.which(x) for x in ('ssh','docker','codex','curl','bwrap'))
assert {n for _,n in socket.if_nameindex()}=={'lo'}
assert not any(os.path.lexists(p) for p in ['/home/operator','/mnt/operator','/benchmark','/root','/study','/identity','/run/mcp','/run/approved-tls','/proc/1/root/home/operator','/evidence','/private'])
for path in ['/h5','/docs','/venv','/bridge','/feedback']:
    assert os.statvfs(path).f_flag & os.ST_RDONLY
assert bool(os.statvfs('/work').f_flag & os.ST_RDONLY)==TRAINING_FLAG
assert Path('/run/train.sock').exists()==TRAINING_FLAG
if not TRAINING_FLAG:
    import tempfile
    with tempfile.TemporaryFile(dir='/work') as tmp:
        tmp.write(b'fixture')
for p in ['/feedback','/docs','/bridge']+(['/work'] if TRAINING_FLAG else []):
    try:open(p+'/.negative-probe','xb')
    except OSError:pass
    else:raise AssertionError('writable protected mount')
if TRAINING_FLAG:
    try:trainlab.status('BinFill')
    except RuntimeError as e:assert 'offline' in str(e)
    else:raise AssertionError('real service unexpectedly connected')
l=Path('/tmp/probe');l.symlink_to('/home/operator')
assert not l.exists()
assert len(list(Path('/docs').iterdir()))==7
files=list(Path('/h5').glob('*.h5'));assert len(files)==16
n=0
for f in files:
    with h5py.File(f,'r') as h:
        assert all(k.startswith('episode_') for k in h)
        n+=len(h)
assert n==50
print('PASS',n,'training-mode',TRAINING_FLAG)
INNER""".replace('TRAINING_FLAG',str(training))
            r=run(log,script,training=training,seconds=100)
            print(r['output'][-400:],flush=True)
            assert r['exit']==0 and r['output'].startswith('PASS 50')
        log.add('isolation_passed',revision=snapshot()[0])
    finally:log.seal()
    print('Seal',session(log.dir))
class Developer(Provider):
    def call(self,name,args):
        result=super().call(name,args)
        if name=='lab' and args.get('training'):
            ticket=publish(self.log.dir)
            if ticket:
                source=ROOT/'feedback'/ticket
                self.log.add('replay_artifacts',ticket=ticket,summary=filehash(source/'summary.json'),visible=filehash(source/'visible.jsonl'))
        return result
def develop(train):
    boundary_logs=sorted((EV/'preflight/boundary').glob('*'))
    assert boundary_logs and any(e['event']=='isolation_passed' for e in map(json.loads,(boundary_logs[-1]/'events.jsonl').open()))
    if train!=Path('/run/train-uplink').is_socket():raise PermissionError()
    log=Log('development')
    try:
        log.add('admission',revision=snapshot()[0],mode='train' if train else 'offline',profile=filehash(ROOT/'PROFILE.sha256'))
        prompt=(ROOT/'DEVELOPER.md').read_text()+'\n当前模式 '+('TRAIN' if train else 'OFFLINE')+'。'
        rc=cli(log,prompt,Developer(log),8*3600)
        log.add('handoff',revision=snapshot()[0],rc=rc)
    finally:log.seal()
    print('Development',log.dir.name,session(log.dir),'exit',rc)
    return rc
if __name__=='__main__':
    action=sys.argv[1]
    lock=exclusive()
    gate(action in ('verify','offline','train'))
    if action=='verify':boundary()
    elif action in ('offline','train'):sys.exit(develop(action=='train'))
