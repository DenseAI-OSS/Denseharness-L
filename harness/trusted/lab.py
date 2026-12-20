from common import *
from gateway import RPC
from filter import seccomp
import tempfile,subprocess,signal,contextlib,socket,base64
BINS='python3.12 bash env cat less ls find head tail sort uniq sed grep cut tr date xargs tee stat wc touch mkdir chmod mv cp rm rmdir cmp paste dirname basename realpath readlink du df id whoami true false printf sleep git diff patch gzip tar sha256sum timeout dd od xxd jq uname seq expr which file nl prlimit'.split()
def ro(src,dest):
    return ['--ro-bind',str(src),str(dest)]
def base():
    a=['/usr/bin/bwrap','--unshare-all','--unshare-user','--disable-userns','--assert-userns-disabled','--die-with-parent','--new-session','--cap-drop','ALL','--clearenv','--hostname','clean-lab','--proc','/proc','--dev','/dev','--tmpfs','/tmp','--dir','/run','--dir','/home/lab','--dir','/usr/bin','--symlink','usr/bin','/bin','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64']
    for d in ('/usr/lib/x86_64-linux-gnu','/usr/lib64','/usr/lib/python3.12'):
        a+=ro(d,d)
    return a
def lab_args(work,rev,training,sock,fd):
    a=base()
    a+=['--tmpfs','/usr/bin']
    for b in BINS+['awk']:
        p=Path('/usr/bin')/b
        if p.is_file() and not p.stat().st_mode&0o6000:a+=ro(p.resolve(),p)
    a+=['--symlink','bash','/usr/bin/sh','--symlink','python3.12','/usr/bin/python3','--symlink','python3.12','/usr/bin/python']
    a+=ro(INPUT/'runtime/venv','/venv')+ro(INPUT/'docs','/docs')+ro(ROOT/'trusted/bridge','/bridge')
    a+=['--remount-ro','/usr/bin','--tmpfs','/h5']
    for name in sorted(h5list()):
        p=INPUT/'verified'/name
        if p.is_file() and not p.is_symlink():a+=ro(p,'/h5/'+name)
    a+=['--remount-ro','/h5']
    a+=ro(ROOT/'feedback','/feedback')
    a+=[('--ro-bind' if training else '--bind'),str(work),'/work']
    if training:a+=ro(sock,'/run/train.sock')
    for k,v in dict(PATH='/venv/bin:/usr/bin',HOME='/home/lab',LANG='C.UTF-8',PYTHONPATH='/bridge',PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',GIT_TERMINAL_PROMPT='0',GIT_AUTHOR_EMAIL='developer@localhost',GIT_COMMITTER_EMAIL='developer@localhost',GIT_AUTHOR_NAME='Developer',GIT_COMMITTER_NAME='Developer',DHL_REVISION=rev).items():
        a+=['--setenv',k,v]
    return a+['--chdir','/work','--seccomp',str(fd),'--','/usr/bin/prlimit','--as=10737418240','--nproc=128','--nofile=1024','--fsize=536870912','--core=0','--','/usr/bin/bash','--noprofile','--norc','-c']
def run(log,script,training=False,seconds=90,picture=False):
    if type(script)!=str or len(script.encode())>96000 or type(training)!=bool or type(seconds)!=int or not 1<=seconds<= (1900 if training else 600):raise ValueError('command limits')
    rev,src=snapshot()
    ix=log.add('command',script=script,training=training,timeout=seconds,revision=rev)
    out=log.dir/f'command-{ix}';out.mkdir()
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='dhl-') as td:
        sock=Path(td)/'sim'
        with RPC(log,rev,sock,ix) if training else contextlib.nullcontext():
            fd=seccomp()
            args=lab_args(src if training else WORK,rev,training,sock,fd)
            trace=['/usr/bin/strace','--kill-on-exit','-f','-ttt','-yy','-s','4096','-e','trace=%file,%process,connect,socket,io_uring_setup,ptrace','-o',str(out/'access.strace')]
            full=trace+args+[script]
            newfile(out/'invocation.json',dump(full))
            try:
                p=subprocess.Popen(full,cwd='/',stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True,pass_fds=(fd,),env={'PATH':'/usr/bin','LC_ALL':'C'})
            finally:os.close(fd)
            reason='exit'
            import selectors
            start=time.monotonic()
            with (out/'raw.bin').open('xb') as raw,selectors.DefaultSelector() as sel:
                sel.register(p.stdout,selectors.EVENT_READ)
                while True:
                    left=start+seconds-time.monotonic()
                    if left<=0:reason='timeout';break
                    if raw.tell()>=16*1024*1024:reason='output limit';break
                    if not sel.select(min(left,1)):continue
                    b=os.read(p.stdout.fileno(),65536)
                    if not b:break
                    raw.write(b)
                if reason!='exit':
                    with contextlib.suppress(ProcessLookupError):os.killpg(p.pid,signal.SIGKILL)
                p.wait()
            b=(out/'raw.bin').read_bytes()
            if not (out/'access.strace').exists() or not (out/'access.strace').stat().st_size:raise RuntimeError('missing trace')
            limit=3000000 if picture else 48000
            result={'exit':p.returncode,'reason':reason,'output':b[:limit].decode('utf8','replace'),'raw_bytes':len(b),'truncated':len(b)>limit,'revision':snapshot()[0]}
            log.add('return',id=ix,shown=result,raw=digest(b),access=filehash(out/'access.strace'))
            return result
