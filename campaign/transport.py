"""Worker and relay copied from the sealed operator. The launcher supplies the local auth path."""
from pathlib import Path
import os,subprocess,time,tempfile,socketserver,select,json,sys
D=Path(__file__).resolve().parents[1]
RELEASE=D
sys.path.insert(0,str(D/"trusted"))
from host import base,ro,serve,Tunnel
from common import dump
from lab import BINS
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
            auth=Path(os.environ['DHL_AUTH'])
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
