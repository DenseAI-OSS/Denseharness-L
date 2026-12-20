"""A single training reset per lab invocation. No arbitrary transport or developer-supplied revision."""
from common import *
import socket,threading,math,contextlib,re
TASKS=set(json.loads((ROOT/'service/tasks.json').read_bytes()))
def validate(q):
    if type(q)!=dict:raise ValueError()
    op=q['op']
    if set(q)!={'op'}|dict(status={'task'},reset={'task','seed'},observe=set(),close=set(),step={'action'})[op]:raise ValueError()
    if 'task' in q and q['task'] not in TASKS:raise ValueError()
    if op=='reset' and type(q['seed'])!=int:raise ValueError()
    if op=='step' and (type(q['action'])!=list or len(q['action'])!=7 or not all(type(v) in (int,float) and math.isfinite(v) for v in q['action'])):raise ValueError()
    return op
class Replay:
    def __init__(self,root,task,seed,rev,ticket):
        self.out=root/ticket; self.out.mkdir(mode=0o700)
        self.seq=0;self.prev='0'*64
        self.data=dict(split='train',id=ticket,revision=rev,task=task,seed=seed,start_ns=time.time_ns(),steps=0,success=None,terminal=False,disposition='incomplete')
        self.event('open',**self.data)
    def event(self,event,**kw):
        rec=dump(dict(event=event,n=self.seq,ns=time.time_ns(),prev=self.prev,**kw))+b'\n'
        with (self.out/'events.jsonl').open('ab',buffering=0) as f:
            if f.write(rec)!=len(rec):raise IOError()
            os.fsync(f.fileno())
        self.prev=digest(rec);self.seq+=1
    def packet(self,q,head,lines):
        name=f'{self.seq:06}.packet'
        dest=self.out/name
        with dest.open('xb') as f:
            f.write(dump(head)+b'\n')
            for b in lines:f.write(b)
            f.flush();os.fsync(f.fileno())
        dest.chmod(0o400)
        meta={k:v for k,v in head['result'].items() if k not in ('video_indices',)}
        self.event('response',op=q['op'],packet=name,sha256=filehash(dest),feedback=meta)
        self.data.update({k:meta[k] for k in ('goal','error_message','failure_reason','success','terminated','truncated','control_step')})
        self.data['steps']+=int(q['op']=='step')
        if meta['terminated'] or meta['truncated']:
            self.data.update(terminal=True,disposition='terminal')
        return dest
    def finish(self):
        self.event('end',disposition=self.data['disposition'])
        self.data.update(end_ns=time.time_ns(),tip=self.prev)
        (self.out/'events.jsonl').chmod(0o400)
        newfile(self.out/'summary.json',dump(self.data))
class RPC:
    def __init__(self,log,revision,path,command,remote='/run/train-uplink',folder=None):
        self.log=log;self.rev=revision;self.path=path;self.command=command;self.folder=folder or ROOT/'feedback'
        self.remote=Path(remote);self.stop=threading.Event();self.link=None;self.replay=None;self.broken=False;self.wire=None
    def __enter__(self):
        self.server=socket.socket(socket.AF_UNIX);self.server.bind(str(self.path));self.server.listen(1);self.server.settimeout(.2)
        self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start()
        return self
    def disconnect(self):
        if self.link:
            with contextlib.suppress(OSError):self.link.shutdown(socket.SHUT_RDWR)
            if self.wire:self.wire.close()
            self.link.close()
        self.link=None;self.wire=None
    def __exit__(self,*args):
        self.stop.set()
        link=self.link
        if link:
            with contextlib.suppress(OSError):link.shutdown(socket.SHUT_RDWR)
        self.thread.join(8);self.server.close()
        if self.thread.is_alive():raise RuntimeError('controller did not exit')
        self.disconnect()
        if self.replay:
            self.replay.finish()
            self.log.add('training_feedback',command=self.command,summary=self.replay.data)
    def line(self,n):
        b=self.wire.readline(n)
        if not b.endswith(b'\n'):raise IOError()
        return b
    def handle(self,q,c):
        op=validate(q)
        if self.broken:raise ValueError()
        if not self.remote.is_socket():
            c.sendall(dump(dict(ok=False,error='Training service is offline. No reset submitted.'))+b'\n');return
        if op in ('status','reset'):
            if self.replay or self.link:raise ValueError()
            self.task=q['task'];self.ticket=uuid.uuid4().hex
            self.link=socket.socket(socket.AF_UNIX);self.link.settimeout(650);self.link.connect(str(self.remote))
            self.wire=self.link.makefile('rb')
            if op=='reset':
                self.replay=Replay(self.folder,self.task,q['seed'],self.rev,self.ticket)
        elif not self.replay or not self.link or (self.replay.data['terminal'] and op!='close'):raise ValueError()
        req=dict(q,task=self.task,revision=self.rev,ticket=self.ticket)
        self.log.add('request',command=self.command,request=req)
        if self.replay:self.replay.event('request',request=q)
        self.link.sendall(dump(req)+b'\n')
        h=json.loads(self.line(131072))
        if h.get('ok') is not True:raise ValueError()
        if op in ('status','close'):
            c.sendall(dump(h)+b'\n');self.disconnect()
            if self.replay and not self.replay.data['terminal']:self.replay.data['disposition']='closed_early'
            return
        if not 1<=h['frames']<=513:raise ValueError()
        dest=self.replay.packet(q,h,(self.line(4000000) for _ in range(h['frames'])))
        with dest.open('rb') as f:
            while chunk:=f.read(1024*1024):c.sendall(chunk)
    def loop(self):
        while not self.stop.is_set():
            try:c,_=self.server.accept()
            except socket.timeout:continue
            with c:
                c.settimeout(5)
                try:
                    with c.makefile('rb') as src:q=json.loads(src.readline(4096))
                    c.settimeout(650);self.handle(q,c)
                except Exception as e:
                    self.broken=True;self.disconnect()
                    self.log.add('train_error',command=self.command,kind=type(e).__name__)
                    if self.replay:self.replay.event('fault',kind=type(e).__name__)
                    with contextlib.suppress(OSError):c.sendall(b'{"ok":false,"error":"request failed or state uncertain; stop, do not retry"}\n')
