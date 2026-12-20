"""One read-only revision, isolated Python process, and fresh subscription CLI per episode."""
import base64, contextlib, json, os, selectors, signal, subprocess, tempfile, time
from pathlib import Path
from common import ROOT, INPUT, dump, filehash, digest, newfile, Log, tree
from lab import base, ro, seccomp
from gateway import RPC, validate, TASKS
from host import cli
from replay import append_tools, verify_replay

NAMES={'observe','execute_actions','measure','run_python','notes'}

class Bound(RPC):
    def __init__(self, *args, task, seed, **kwargs):
        super().__init__(*args,**kwargs)
        self.task_name=task
        self.seed=seed
    def handle(self,q,c):
        op=validate(q)
        if op=='status':raise PermissionError()
        if op=='reset':
            if q['seed']!=0 or q['task']!=self.task_name:raise PermissionError()
            q=dict(q,seed=self.seed)
        if op=='step' and self.replay and self.replay.data['terminal']:raise PermissionError()
        super().handle(q,c)

def isolate(folder, sock, task, fd):
    args=base()+ro('/usr/bin/python3.12','/usr/bin/python3.12')+ro('/usr/bin/prlimit','/usr/bin/prlimit')
    args+=['--symlink','python3.12','/usr/bin/python3']
    args+=ro(INPUT/'runtime/venv','/venv')+ro(ROOT/'trusted/bridge','/bridge')+ro(folder,'/work')+ro(sock,'/run/train.sock')
    for k,v in dict(PATH='/venv/bin:/usr/bin',HOME='/home/lab',LANG='C.UTF-8',PYTHONPATH='/bridge',PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1').items():
        args+=['--setenv',k,v]
    return args+['--chdir','/work','--seccomp',str(fd),'--','/usr/bin/prlimit','--as=10737418240','--nproc=128','--nofile=1024','--fsize=536870912','--core=0','--','/venv/bin/python','-Bu','episode.py',task]

class Robot:
    def __init__(self,log,link,task,folder,sock):
        self.log=log
        self.link=link
        self.buffer=b''
        self.end=time.monotonic()+900
        self.failed=False
        self.stderr=(log.dir/'worker.stderr').open('xb')
        fd=seccomp()
        try:
            args=isolate(folder,sock,task,fd)
            log.add('worker',argv=args)
            trace=['/usr/bin/strace','--kill-on-exit','-f','-ttt','-yy','-s','4096','-e','trace=%file,%process,connect,socket','-o',str(log.dir/'worker.strace')]
            self.p=subprocess.Popen(trace+args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.stderr,pass_fds=(fd,),cwd='/',env={'PATH':'/usr/bin'},start_new_session=True,bufsize=0)
        finally:os.close(fd)
    def __enter__(self):return self
    def __exit__(self,*err):
        self.p.stdin.close()
        try:self.p.wait(3)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):os.killpg(self.p.pid,signal.SIGKILL)
            self.p.wait()
        self.p.stdout.close()
        self.stderr.close()
        self.log.add('worker_exit',rc=self.p.returncode)
    def exchange(self,msg=None):
        if self.failed:raise RuntimeError('worker stopped')
        try:
            with selectors.DefaultSelector() as sel:
                remaining=dump(msg)+b'\n' if msg is not None else b''
                if remaining:sel.register(self.p.stdin,selectors.EVENT_WRITE)
                sel.register(self.p.stdout,selectors.EVENT_READ)
                while b'\n' not in self.buffer:
                    left=self.end-time.monotonic()
                    if left<=0:raise TimeoutError()
                    for key,_ in sel.select(min(1,left)):
                        if key.fileobj is self.p.stdin:
                            remaining=remaining[os.write(self.p.stdin.fileno(),remaining[:4096]):]
                            if not remaining:sel.unregister(self.p.stdin)
                        else:
                            chunk=os.read(self.p.stdout.fileno(),65536)
                            if not chunk:raise EOFError()
                            self.buffer+=chunk
                            if len(self.buffer)>16000000:raise ValueError('response too large')
            raw,self.buffer=self.buffer.split(b'\n',1)
            self.log.add('worker_reply',size=len(raw),sha256=digest(raw))
            return json.loads(raw)
        except Exception:
            self.failed=True
            raise
    def start(self):
        x=self.exchange()
        if not self.link.replay or not self.link.replay.data.get('goal'):raise ValueError('reset required')
        self.end=time.monotonic()+720
        self.schemas=x['tools']
        assert len(self.schemas)==5 and {s['name'] for s in self.schemas}==NAMES
        for s in self.schemas:
            assert set(s)=={'name','description','inputSchema'} and s['inputSchema']['type']=='object'
            assert isinstance(s['description'],str)
        assert type(x['prompt'])==str and 0<len(x['prompt'])<=200000
        self.log.add('tools',schemas=self.schemas)
        return x['prompt']
    def tools(self):return self.schemas
    def call(self,name,args):
        if name not in NAMES or self.link.broken:raise ValueError()
        if self.link.replay.data['terminal']:return 'Episode terminal. No further commands.'
        x=self.exchange(dict(name=name,arguments=args))
        out=x['content']
        assert type(out)==list and 1<=len(out)<=100
        for r in out:
            if r.get('type')=='text':
                assert set(r)=={'type','text'} and type(r['text'])==str
            else:
                assert set(r)=={'type','data','mimeType'} and r['type']=='image'
                assert r['mimeType'] in ('image/png','image/jpeg')
                assert base64.b64decode(r['data'],validate=True).startswith((b'\x89PNG\r\n\x1a\n',b'\xff\xd8\xff'))
        return out

def project_tools(log,d):
    """Project only the current child session's five MCP tools and visible model utterances."""
    row=verify_replay(d)
    assert row['id']==d.name and row['split']=='train'
    calls={}
    seen=set()
    records=[]
    def compact(obj):
        if isinstance(obj,list):return [compact(i) for i in obj]
        if isinstance(obj,dict):
            if obj.get('type')=='image' and 'data' in obj:
                b=base64.b64decode(obj['data'],validate=True)
                path=Path('media')/digest(b)
                if not (d/path).exists():newfile(d/path,b)
                assert filehash(d/path)==path.name
                return dict(type='image',mimeType=obj['mimeType'],path=str(path),sha256=path.name,bytes=len(b))
            return {k:compact(v) for k,v in obj.items()}
        return obj
    for line in log.path.open('rb'):
        e=json.loads(line)
        if e['event']=='mcp_request':
            req=json.loads(e['line'])
            if req.get('method')=='tools/call':
                params=req['params']
                if params['name'] in NAMES:calls[req['id']]=(params,e['ns'])
        elif e['event']=='mcp_response':
            resp=e['response']
            if resp['id'] in calls:
                p,ns=calls.pop(resp['id'])
                item=dict(type='mcp_tool_call',id=resp['id'],tool=p['name'],arguments=p.get('arguments',{}),result=compact(resp.get('result')),status='error' if resp.get('result',{}).get('isError') else 'completed')
                records.append(json.dumps(dict(type='item.completed',item=item)))
                seen.add((ns,e['ns'],resp['id']))
    path=log.dir/'cli.jsonl'
    if path.exists():
        for l in path.open('rb'):
            x=json.loads(l)
            if x.get('type')=='item.completed' and x['item'].get('type')=='agent_message':records.append(l)
    for k,(p,ns) in calls.items():
        records.append(json.dumps(dict(type='item.completed',item=dict(type='mcp_tool_call',id=k,tool=p['name'],arguments=p.get('arguments',{}),result=None,status='interrupted'))))
    append_tools(d,records)
    newfile(d/'tool-times.json',dump(sorted(seen)))
    return dict(id=d.name,revision=row['revision'],tools=filehash(d/'robot-tools.jsonl'),times=filehash(d/'tool-times.json'),child=log.dir.name,tip=(log.dir/'tip.sha256').read_text().strip())

def run_episode(log,folder,task,rev,seed,cmd,remote,output,*,model=True,link_class=Bound):
    assert task in TASKS and digest(dump(tree(folder)))==rev
    log.add('binding',revision=rev,task=task,command=cmd,profile=filehash(ROOT/'PROFILE.sha256'),integration=filehash(ROOT/'integration/manifest.sha256'))
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
        sock=Path(tmp)/'sim'
        with link_class(log,rev,sock,cmd,remote=remote,folder=output,task=task,seed=seed) as link:
            with Robot(log,link,task,folder,sock) as robot:
                prompt=robot.start()
                if model:
                    rc=cli(log,prompt,robot,max(1,robot.end-time.monotonic()))
                    log.add('model_end',rc=rc)
                else:
                    result=robot.call('observe',{})
                    log.add('fixture_result',result=result)
            if link.link and not link.broken:
                class Drain:
                    def sendall(self,data):pass
                link.handle({'op':'close'},Drain())
        return link.replay.data
