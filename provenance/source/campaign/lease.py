"""One SSH transport for an exclusive GPU lease and one irreversible dispatch."""
import fcntl, hashlib, json, os, re, subprocess, sys, time, signal
from pathlib import Path
BASE=Path('<SERVER_ROOT>/denseharness/denseharness-l')
BENCH='<SERVER_ROOT>/robomme_benchmark'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(h):
    assert re.fullmatch('[0-9a-f]{64}',h)
    assert Path('FROZEN').read_text().strip()==h==digest(Path('release/freeze.json'))
    for n in ['deployment.sha256','release/remote.sha256']:
        subprocess.run(['sha256sum','--strict','--quiet','-c',n],check=True,stdout=sys.stderr)
    f=json.loads(Path('release/freeze.json').read_bytes())
    assert digest(Path('release/remote.sha256'))==f['remote_manifest']
    assert subprocess.check_output(['git','--no-optional-locks','-C',BENCH,'rev-parse','HEAD'],text=True).strip()==Path('version').read_text().strip()
    return f
def gpu_idle(g):
    def smi(field):
        return subprocess.check_output(['nvidia-smi','-i',str(g),'--query-'+field,'--format=csv,noheader,nounits'],text=True,timeout=8).strip()
    return int(smi('gpu=memory.used'))<=50 and not smi('compute-apps=pid')
def save(p,x):
    with p.open('x') as f:
        json.dump(x,f,sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    with_dir=os.open(p.parent,os.O_DIRECTORY)
    try:os.fsync(with_dir)
    finally:os.close(with_dir)
def entry(h,g):
    assert Path.cwd()==BASE and g in range(8)
    f=check(h)
    phase=Path('receipts/phase.lock').open('a')
    fcntl.flock(phase,fcntl.LOCK_SH|fcntl.LOCK_NB)
    lock=Path(f'receipts/gpu-{g}.lock').open('a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return
    if not gpu_idle(g):return
    signal.alarm(120)
    print('LEASED',flush=True)
    if sys.stdin.buffer.readline(256)!=b'RECHECK\n' or not gpu_idle(g):return
    print('READY',flush=True)
    line=sys.stdin.buffer.readline(512)
    if not line:return
    task,idx=json.loads(line)
    assert task in f['tasks'] and type(idx)==int and idx in range(50)
    signal.alarm(0)
    d=BASE/'evaluation'/f'{task}-{idx:02}'
    d.mkdir(mode=0o700)
    record=dict(task=task,idx=idx,gpu=g,freeze=h,leased_ns=time.time_ns())
    save(d/'dispatch.json',record)
    status='error'
    try:
        assert gpu_idle(g)
        image=Path('image').read_text().strip()
        assert re.fullmatch('sha256:[0-9a-f]{64}',image)
        cmd=['timeout','-k','10','1950','docker','run','--rm','-i','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','384','--memory','20g','--shm-size=1g','--tmpfs','/tmp:rw,size=4g','--gpus',f'device={g}',
             '-e','CUDA_VISIBLE_DEVICES=0','-e','NVIDIA_DRIVER_CAPABILITIES=all','-e','HOME=/tmp','-e','OMP_NUM_THREADS=1','-e','PYTHONPATH=/benchmark/src',
             '-v','/etc/vulkan/icd.d/nvidia_icd.json:/etc/vulkan/icd.d/nvidia_icd.json:ro','-v','/usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro',
             '-v',BENCH+':/benchmark:ro','-v',str(BASE/'release')+':/entry:ro','-v',str(d)+':/result:rw','-w','/benchmark','--entrypoint','/app/.venv/bin/python',image,'-Bu','/entry/simulator.py',task,str(idx)]
        print('CLAIMED',flush=True)
        with (d/'stderr').open('xb') as stderr:rc=subprocess.run(cmd,stderr=stderr).returncode
        if rc==124:status='timeout'
        native=d/'native.json'
        if native.is_file():
            x=json.loads(native.read_bytes())
            assert (x['task'],x['idx'])==(task,idx)
            status=x['status']
            record.update(native=digest(native),steps=x['steps'])
    finally:
        check(h)
        save(d/'receipt.json',dict(record,status=status,end_ns=time.time_ns()))
if __name__=='__main__':
    os.umask(0o077)
    entry(sys.argv[1],int(sys.argv[2]))
