"""Trusted training dispatcher. The only real reset goes through TrainingSession."""
import sys,os,json,hashlib,time,signal,fcntl,sqlite3,math,re,contextlib
from pathlib import Path
from public_io import project,require
BASE=Path('/run-local/study')
RUN=Path('/receipts')
TASKS=json.loads(Path(__file__).with_name('tasks.json').read_text())
def store(path,data):
    with path.open('xb') as f:
        f.write(json.dumps(data,allow_nan=False,sort_keys=True).encode());f.flush();os.fsync(f.fileno())
def used(task):
    with contextlib.closing(sqlite3.connect((BASE/'attempts.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        return db.execute('select count(*) from attempts where task=?',(task,)).fetchone()[0]
def limit(t):
    if t<=0:raise TimeoutError()
    signal.setitimer(signal.ITIMER_REAL,t)
def alarm(*args):raise TimeoutError()
def check(q):
    require(type(q)==dict and q.get('task') in TASKS)
    require(re.fullmatch('[0-9a-f]{64}',q.get('revision','')) and re.fullmatch('[0-9a-f]{32}',q.get('ticket','')))
    op=q['op']
    require(set(q)=={'op','task','revision','ticket'}|{'reset':{'seed'},'status':set(),'step':{'action'},'observe':set(),'close':set()}[op])
    if op=='reset': require(type(q['seed'])==int)
    if op=='step':
        a=q['action']
        require(type(a)==list and len(a)==7 and all(type(i) in (int,float) and math.isfinite(i) for i in a))
    return op
def send(s,x):
    s.write(json.dumps(x,allow_nan=False,separators=(',',':')).encode()+b'\n')
def serve(factory,source,sink,grant):
    study=json.loads((BASE/'study.json').read_text())
    require(study['method']=='Denseharness-L' and study['setting'] in ('demo&interaction','hybrid','Hybrid') and study['budget']==10 and set(study['records'])==set(TASKS))
    require(grant['study_sha256']==hashlib.sha256((BASE/'study.json').read_bytes()).hexdigest() and grant['scope']=='training-only')
    signal.signal(signal.SIGALRM,alarm)
    env=None;bound=None;ticket=None;started=False;finished=False;seq=0
    try:
        while line:=source.readline(8192):
            require(line.endswith(b'\n'))
            q=json.loads(line);op=check(q);t=q['task']
            if bound is None:
                require(op in ('status','reset'))
                bound=(t,q['revision'],q['ticket'])
                env=factory(str(BASE),t,action_space='ee_pose')
                seeds=[int(k) for k in env.status()['training_seeds']]
                require(len(seeds) in (3,5))
            require(bound==(t,q['revision'],q['ticket']))
            if op=='status':
                require(not started)
                n=used(t);send(sink,dict(ok=True,result=dict(task=t,used=n,remaining=10-n,training_seeds=seeds,enabled=n<10)))
                sink.flush();return
            if op=='reset':
                require(not started and ticket is None and q['seed'] in seeds)
                candidate=RUN/q['ticket'];candidate.mkdir();ticket=candidate
                with (RUN/(t+'.lock')).open('a') as task_lock:
                    fcntl.flock(task_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    n=used(t)
                    require(0<=n<10)
                    # A failed initializer that did not reach the official counter requires reconciliation.
                    for mark in RUN.glob('*/before.json'):
                        prev=json.loads(mark.read_bytes())
                        if prev['task']==t:
                            require((mark.parent/'accounted.json').is_file() and prev['ordinal']<=n)
                            require(json.loads((mark.parent/'accounted.json').read_bytes())['count']==prev['ordinal'])
                    store(ticket/'before.json',dict(task=t,seed=q['seed'],revision=q['revision'],ordinal=n+1,time_ns=time.time_ns()))
                    limit(600)
                    try:
                        raw=env.reset(policy_revision=q['revision'],seed=q['seed'])
                        started=True
                    finally:
                        signal.setitimer(signal.ITIMER_REAL,0)
                        after=used(t)
                        store(ticket/'accounted.json',dict(count=after,time_ns=time.time_ns()))
                        require(after==n+1)
                start=last=time.monotonic();advanced=False
            else:
                require(started)
                if op=='close':
                    send(sink,dict(ok=True,result=True));sink.flush();return
                require(not finished)
                now=time.monotonic()
                limit(min(180,720-now+start,(180 if advanced else 600)-now+last))
                if op=='step':
                    raw=env.step(q['action']);last=time.monotonic();advanced=True
                else:raw=env.observe()
            header,frames=project(raw)
            finished=header['terminated'] or header['truncated']
            now=time.monotonic()
            limit(min(720-now+start,(180 if advanced else 600)-now+last))
            send(sink,dict(ok=True,result=header,frames=header['video_count']+1))
            for item in frames:send(sink,item)
            sink.flush();seq+=1
            if finished:store(ticket/'terminal.json',dict(header=header,ns=time.time_ns()))
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        if env is not None:env.close()
        if ticket and ticket.exists():store(ticket/'closed.json',dict(started=started,terminal=finished,packets=seq,ns=time.time_ns()))
if __name__=='__main__':
    from benchmark_io.training import TrainingSession
    with contextlib.redirect_stdout(sys.stderr):
        serve(TrainingSession,sys.stdin.buffer,sys.__stdout__.buffer,json.loads(Path('/grant.json').read_text()))
