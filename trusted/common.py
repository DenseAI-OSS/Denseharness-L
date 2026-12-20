from pathlib import Path
import os,sys,hashlib,datetime,json,time,stat,threading,fcntl,shutil,uuid
os.umask(0o077)
ROOT=Path(__file__).resolve().parent.parent
INPUT=ROOT/'inputs'
CONFIG=ROOT/'config'
EV=ROOT/'evidence'
WORK=ROOT/'work'
def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='microseconds')
def digest(x):
    return hashlib.sha256(x).hexdigest()
def filehash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def dump(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
def newfile(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    p.chmod(0o400)
def tree(path):
    if path.is_symlink():raise PermissionError('links forbidden')
    result={}
    for dirpath,dirs,files in os.walk(path,followlinks=False,onerror=lambda e: (_ for _ in ()).throw(e)):
        for name in sorted(dirs+files):
            p=Path(dirpath)/name
            s=p.lstat()
            if stat.S_ISDIR(s.st_mode):continue
            if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:raise PermissionError('regular files only')
            result[str(p.relative_to(path))]=[filehash(p),s.st_mode & 0o777,s.st_size]
    return result
def snapshot():
    m=tree(WORK);h=digest(dump(m));dst=EV/'revisions'/h
    if not dst.exists():
        tmp=EV/'revisions'/('.'+uuid.uuid4().hex)
        shutil.copytree(WORK,tmp,symlinks=True)
        if tree(tmp)!=m:raise RuntimeError('unstable revision')
        tmp.rename(dst)
        newfile(dst.with_suffix('.json'),dump(m))
    if tree(dst)!=m or dst.with_suffix('.json').read_bytes()!=dump(m):raise RuntimeError('revision changed')
    return h,dst
class Log:
    def __init__(self,kind):
        self.dir=EV/kind/(str(time.time_ns())+'-'+uuid.uuid4().hex[:12])
        self.dir.mkdir(parents=True,exist_ok=False)
        self.path=self.dir/'events.jsonl';self.lock=threading.Lock()
        self.prev='0'*64;self.n=0
        self.add('open',kind=kind)
    def add(self,event,**values):
        with self.lock:
            row=dict(n=self.n,prev=self.prev,utc=stamp(),ns=time.time_ns(),mono=time.monotonic_ns(),event=event,**values)
            line=dump(row)+b'\n'
            with self.path.open('ab',buffering=0) as f:
                if f.write(line)!=len(line):raise IOError('incomplete write')
                os.fsync(f.fileno())
            self.n+=1;self.prev=digest(line)
            return self.n-1
    def seal(self):
        files=tree(self.dir);files.pop('events.jsonl')
        self.add('seal',files=files)
        self.path.chmod(0o400)
        newfile(self.dir/'tip.sha256',(self.prev+'\n').encode())
        with (EV/'sessions.jsonl').open('ab',buffering=0) as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            f.write(dump(dict(utc=stamp(),session=str(self.dir.relative_to(EV)),tip=self.prev))+b'\n')
            os.fsync(f.fileno())
def verify(folder):
    p='0'*64
    with (folder/'events.jsonl').open('rb') as f:
        for i,row in enumerate(f):
            x=json.loads(row)
            if x['n']!=i or x['prev']!=p:raise ValueError('chain break')
            p=digest(row)
    if x['event']!='seal' or (folder/'tip.sha256').read_text().strip()!=p:raise ValueError('not sealed')
    m=tree(folder)
    for name in ['tip.sha256','events.jsonl']:m.pop(name)
    if m!=x['files']:raise ValueError('artifact mismatch')
    return p
def exclusive():
    f=(ROOT/'tmp/active.lock').open('a+')
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    return f
def h5list():
    return {name:sha for sha,name in (line.split() for line in (EV/'setup/h5.sha256').read_text().splitlines())}
