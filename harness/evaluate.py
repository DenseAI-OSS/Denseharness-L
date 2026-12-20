"""Portable local launcher. Only --run can invoke a simulator or model."""
from pathlib import Path
import argparse,os,json,sys,subprocess,concurrent.futures,time,collections,fcntl,shutil,contextlib,tempfile
D=Path(__file__).resolve().parent
sys.path[:0]=[str(D),str(D/'campaign')]
from verify import validate,read,sha,check,FREEZE,policy_snapshot
os.umask(0o077)
def prepare():
 _, manifest, files = policy_snapshot()
 # Git tracks executable bits but not owner-only modes. Use a separate execution copy.
 target=D/'runtime-copy'
 if not target.exists():
  with tempfile.TemporaryDirectory(dir=D) as tmp:
   p=Path(tmp)/'new';p.mkdir()
   for k,(_,mode,_) in manifest.items():
    dest=p/'policy'/k;dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_bytes(files[k]);dest.chmod(mode)
   shutil.copyfile(D/'manifests/freeze.json',p/'freeze.json')
   p.rename(target)
 from transport import worker
 from common import tree
 check(tree(target/'policy')==manifest and sha(target/'freeze.json')==FREEZE,'runtime copy changed')
 (D/'tmp').mkdir(exist_ok=True)
 return target
def plan(f):
 return [(t,i) for i in range(50) for t in f['tasks']]
def launch(pairs,params,f):
 import transport
 transport.RELEASE=prepare()
 bench=params.benchmark.resolve()
 check(subprocess.check_output(['git','--no-optional-locks','-C',str(bench),'rev-parse','HEAD'],text=True).strip()==f['benchmark'],'benchmark revision')
 check(subprocess.run(['git','--no-optional-locks','-C',str(bench),'diff','--quiet','HEAD']).returncode==0,'modified benchmark')
 check(subprocess.check_output(['docker','image','inspect',params.image,'--format','{{.Id}}'],text=True).strip()==f['image'],'image digest')
 auth=Path(os.environ['DHL_AUTH']).absolute()
 check(not auth.is_symlink() and auth.is_file() and not auth.resolve().is_relative_to(D.parent),'use an external auth file')
 os.environ['DHL_AUTH']=str(auth)
 check((D/'inputs/runtime/venv/bin/python').is_file(),'Python runtime')
 for line in (D/'manifests/cli.sha256').read_text().splitlines():
  h,n=line.split();check(sha(D/n)==h,n)
 gpu=params.gpu
 check(gpu.isdigit(),'GPU must be a single device number')
 out=params.output.resolve()
 check(not out.is_relative_to(D.parent),'external output directory required')
 out.mkdir(mode=0o700,parents=True,exist_ok=True)
 lock=(out/'lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 results=[]
 for task,i in pairs:
  k=f'{task}-{i:02}';where=out/k
  if where.exists():
   check((where/'receipt.json').is_file(),f'Unresolved dispatch {k}. Reconcile without repeating it.')
   item=read(where/'receipt.json')
   check((item['task'],item['idx'],item['freeze'])==(task,i,FREEZE),k)
   results.append(item);continue
  check(sha(D/'campaign/simulator.py')==f['control']['campaign/simulator.py'] and sha(D/'service/public_io.py')==f['control']['service/public_io.py'],'adapter changed')
  mem=int(subprocess.check_output(['nvidia-smi','-i',gpu,'--query-gpu=memory.used','--format=csv,noheader,nounits']))
  check(mem<=50 and not subprocess.check_output(['nvidia-smi','-i',gpu,'--query-compute-apps=pid','--format=csv,noheader,nounits']).strip(),'GPU busy')
  where.mkdir(mode=0o700);native=where/'result';native.mkdir()
  item=dict(freeze=FREEZE,task=task,idx=i,start_ns=time.time_ns())
  (where/'claim.json').write_text(json.dumps(item))
  cmd=['timeout','-k','10','1950','docker','run','--rm','-i','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','384','--memory','20g','--shm-size=1g','--tmpfs','/tmp:rw,size=4g','--gpus','device='+gpu,'-e','CUDA_VISIBLE_DEVICES=0','-e','NVIDIA_DRIVER_CAPABILITIES=all','-e','HOME=/tmp','-e','OMP_NUM_THREADS=1','-e','PYTHONPATH=/benchmark/src']
  for host,dest,mode in [('/etc/vulkan/icd.d/nvidia_icd.json','/etc/vulkan/icd.d/nvidia_icd.json','ro'),('/usr/share/glvnd/egl_vendor.d/10_nvidia.json','/usr/share/glvnd/egl_vendor.d/10_nvidia.json','ro'),(bench,'/benchmark','ro'),(D/'campaign/simulator.py','/entry/simulator.py','ro'),(D/'service/public_io.py','/entry/public_io.py','ro'),(native,'/result','rw')]:
   cmd+=['-v',f'{host}:{dest}:{mode}']
  cmd+=['-w','/benchmark','--entrypoint','/app/.venv/bin/python',params.image,'-Bu','/entry/simulator.py',task,str(i)]
  with (where/'stderr').open('xb') as err,subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,bufsize=0) as proc:
   try:rc=transport.worker(proc,task,FREEZE,where)
   finally:
    if not proc.stdin.closed:proc.stdin.close()
    proc.wait(timeout=30)
  result=native/'native.json'
  a=read(result) if result.is_file() else dict(task=task,idx=i,status='error')
  check((a['task'],a['idx'])==(task,i),k)
  item.update(status=a['status'],end_ns=time.time_ns(),worker=rc)
  (where/'receipt.json').write_text(json.dumps(item));results.append(item)
  if rc or not result.exists():raise RuntimeError(f'Worker interrupted at {k}. No automatic retry.')
 print('Closed',len(results),'Success',sum(r['status']=='success' for r in results))
if __name__=='__main__':
 p=argparse.ArgumentParser()
 p.add_argument('--run',action='store_true')
 p.add_argument('--benchmark',type=Path)
 p.add_argument('--output',type=Path)
 p.add_argument('--gpu',default='0')
 p.add_argument('--image',default='robomme:cuda12.4')
 args=p.parse_args();freeze=validate();pairs=plan(freeze)
 check(len(pairs)==len(set(pairs))==800,'invalid plan')
 if args.run:
  if not args.output or not args.benchmark:p.error('provide --benchmark and --output')
  launch(pairs,args,freeze)
 else:print('Plan only. 800 unique cases. No simulator, GPU, credentials or API used.')
