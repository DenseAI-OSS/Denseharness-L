"""Exclusive K<=8 dispatcher. Terminal outcomes are never printed or given to the model."""
from pathlib import Path
import contextlib, fcntl, hashlib, json, os, re, select, socketserver, subprocess, sys, tempfile, threading, time, concurrent.futures
D=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(D/'trusted'),str(D/'operator')]
from dispatch import Journal
from activate import remote,ROOT as REMOTE,HOST
from host import base,ro,serve,Tunnel
from lab import BINS
from common import dump,filehash,digest,newfile,tree,verify
from check_inputs import check as check_inputs
SSH=['/usr/bin/ssh','-T','-o','StrictHostKeyChecking=yes','-o','BatchMode=yes','-o','ForwardAgent=no','-o','ClearAllForwardings=yes','-o','ConnectTimeout=15',HOST]
STATE=D/'private/evaluation'
RELEASE=D/'deployments/final'
def verify_freeze():
    h=(D/'FROZEN').read_text().strip()
    path=RELEASE/'freeze.json'
    assert filehash(path)==h
    f=json.loads(path.read_bytes())
    assert digest(dump(tree(RELEASE/'policy')))==f['revision']
    assert all(filehash(D/k)==v for k,v in f['control'].items())
    assert not any(p.is_symlink() for p in (RELEASE/'policy').rglob('*'))
    return h
class Trace:
    def __init__(self,where):self.where=where
    def add(self,event,**kw):
        with (self.where/'transport.jsonl').open('ab') as fp:fp.write(dump(dict(event=event,ns=time.time_ns(),**kw))+b'\n')
class Relay(socketserver.BaseRequestHandler):
    def handle(self):
        p=self.server.backend
        with self.server.command_lock:
            try:
                while True:
                    ready=select.select([p.stdout,self.request],[],[],660)[0]
                    if not ready:break
                    if self.request in ready:
                        chunk=self.request.recv(8192)
                        if not chunk:break
                        p.stdin.write(chunk)
                    if p.stdout in ready:
                        chunk=os.read(p.stdout.fileno(),262144)
                        if not chunk:break
                        self.request.sendall(chunk)
            finally:
                p.stdin.close()

def worker(p,task,h,where):
    audit=where/'evidence'
    audit.mkdir()
    trace=Trace(where)
    with tempfile.TemporaryDirectory(dir=D/'tmp') as td:
        t=Path(td)
        with serve(t/'tls',Tunnel,trace,None),serve(t/'sim',Relay,trace,p):
            b=[v for v in base() if v not in ('--disable-userns','--assert-userns-disabled')]
            for name in sorted(set(BINS+['awk','python3','strace','bwrap','sh'])):
                src=Path('/usr/bin')/name
                if src.is_file() and not src.stat().st_mode&0o6000:b+=ro(src.resolve(),src)
            cert='/etc/ssl/certs/ca-certificates.crt'
            b+=ro(cert,cert)+['--dir',str(D),'--dir','/home/lab/.codex','--dir','/run/controlled','--chdir',str(D)]
            for n in ['trusted','service','integration','campaign','inputs/runtime','PROFILE.sha256']:
                b+=ro(D/n,D/n)
            for n in ['policy','freeze.json']:b+=ro(RELEASE/n,D/n)
            auth=Path.home()/'.codex/auth.json'
            assert auth.is_file() and not auth.is_symlink()
            b+=ro(auth,'/home/lab/.codex/auth.json')+ro(t/'tls','/run/approved-tls')+ro(t/'sim','/run/test')
            b+=['--bind',str(audit),str(D/'evidence')]
            for k,v in dict(PATH='/usr/bin',HOME='/home/lab',LANG='C.UTF-8',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1').items():
                b+=['--setenv',k,v]
            b+=['--','/usr/bin/python3','-IB','campaign/client.py',task,h]
            trace.add('invocation',argv=b)
            with (where/'worker.log').open('xb') as out:
                r=subprocess.run(b,cwd='/',env={'PATH':'/usr/bin'},stdin=subprocess.DEVNULL,stdout=out,stderr=out,timeout=2060)
            trace.add('stopped',rc=r.returncode)
            return r.returncode
def receipt(pair,gpu,h):
    t,i=pair
    assert t in json.loads((D/'plan.json').read_bytes())['tasks'] and i in range(50)
    name=f'evaluation/{t}-{i:02}/receipt.json'
    data=remote(f'cd {REMOTE}; test "$(cat FROZEN)" = {h}; sha256sum --quiet -c release/remote.sha256; sha256sum {name}; cat {name}')
    head,b=data.split(b'\n',1)
    assert digest(b)==head.split()[0].decode()
    row=json.loads(b)
    assert (row['task'],row['idx'],row['gpu'],row['freeze'])==(t,i,gpu,h)
    return b,row
def finish(j,pair,gpu,h):
    b,r=receipt(pair,gpu,h)
    path=STATE/f'{pair[0]}-{pair[1]:02}'/'receipt.json'
    if not path.exists():newfile(path,b)
    assert path.read_bytes()==b
    j.finish(pair,r['status'],digest(b),verify_freeze())
def read(p):
    if not select.select([p.stdout],[],[],50)[0]:raise TimeoutError()
    return p.stdout.readline(256).strip()
def limited(where):
    for f in where.glob('evidence/test/*/cli.jsonl'):
        for l in f.open('rb'):
            if not l.endswith(b'\n'):continue
            if not (b'error' in l[:150] or b'turn.failed' in l[:150]):continue
            r=json.loads(l)
            if r['type'] in ('turn.failed','error') or r.get('item',{}).get('type')=='error':
                if re.search(rb'(usage.limit|rate.limit|quota|429|too many requests)',l,re.I):return True
    return False
def drain(p):
    if not p.stdin.closed:p.stdin.close()
    try:p.wait(35)
    except subprocess.TimeoutExpired:p.terminate();p.wait(10)
def window():
    result=subprocess.run(['/usr/bin/python3','-IB',str(D/'campaign/limits.py')],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=45,check=True)
    limits=json.loads(result.stdout)
    assert limits
    blocked=[v for v in limits.values() if v['usedPercent']>=100]
    return blocked
def wait_window():
    while True:
        blocked=window()
        if not blocked:return
        when=max(v['resetsAt'] for v in blocked)
        Trace(STATE).add('subscription_pause',reset=when)
        if any(v['windowDurationMins']>=10080 for v in blocked):raise SystemExit('Weekly subscription exhausted. Dispatch checkpoint retained.')
        time.sleep(max(60,when-time.time()+10))

def ready(where):
    # Transport handshake only. This never examines any status, sensor, or model output.
    return (where/'evidence/transport.ready').is_file()

def schedule():
    os.umask(0o077)
    STATE.mkdir(exist_ok=True)
    lock=(STATE/'active.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    check_inputs()
    subprocess.run(['sha256sum','--quiet','--strict','-c','PROFILE.sha256'],cwd=D,check=True)
    wait_window()
    h=verify_freeze()
    f=json.loads((RELEASE/'freeze.json').read_bytes())
    j=Journal(STATE/'dispatch.db',h,f['tasks'])
    for t,i,g in j.pending():finish(j,(t,i),g,h)
    connected=any(STATE.glob('*/evidence/transport.ready'))
    active={}
    paused=False
    fault=False
    nxt=0
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        while True:
            for g,(future,p,pair,where) in list(active.items()):
                if not connected and ready(where):connected=True
                if limited(where) and not paused:
                    paused=True
                    Trace(STATE).add('rate_limited')
                if future.done():
                    drain(p)
                    finish(j,pair,g,h)
                    del active[g]
                    done=j.db.execute('select count(*) from episodes where ended_ns is not null').fetchone()[0]
                    print('Completed',done,'/800; active',len(active),flush=True)
                    if future.result()!=0 and not limited(where):
                        Trace(STATE).add('worker_fault',gpu=g)
                        fault=True
                        paused=True
            remaining=j.db.execute('select count(*) from episodes where dispatch=0').fetchone()[0]
            if not active and (fault or not remaining):break
            if not active and paused:
                time.sleep(60)
                wait_window()
                Trace(STATE).add('subscription_resume')
                paused=False
            if paused or not remaining or len(active)==8 or (active and not connected) or time.monotonic()<nxt:
                time.sleep(1)
                continue
            for g in range(8):
                if g in active:continue
                p=subprocess.Popen(SSH+[f'cd {REMOTE} && python3 -IB release/lease.py {h} {g}'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
                try:
                    if read(p)!=b'LEASED':continue
                    assert verify_freeze()==h
                    p.stdin.write(b'RECHECK\n')
                    if read(p)!=b'READY':continue
                    pair=j.claim(g,h)
                    assert pair
                    where=STATE/f'{pair[0]}-{pair[1]:02}'
                    where.mkdir()
                    newfile(where/'claim.json',dump(dict(task=pair[0],idx=pair[1],gpu=g,freeze=h,ns=time.time_ns())))
                    p.stdin.write(dump(pair)+b'\n')
                    assert read(p)==b'CLAIMED'
                    active[g]=(pool.submit(worker,p,pair[0],h,where),p,pair,where)
                    nxt=time.monotonic()+5
                    break
                finally:
                    if g not in active:drain(p)
            else:time.sleep(10)
    assert not j.pending()
    j.close()
    if paused:raise SystemExit('Paused at a durable checkpoint. Check service health or subscription window before resuming.')
if __name__=='__main__':schedule()
