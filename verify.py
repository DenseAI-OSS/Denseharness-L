"""Offline integrity checks. Never calls the model, loads a policy or starts physics."""
import argparse,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
P=ROOT/'provenance'
FREEZE='c9c09c96099c7bba90ebe8302f26751faf1a9bb2ee9557f5cbe6772eb945546a'
def read(p):return json.loads(p.read_bytes())
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def check(ok, msg):
 if not ok:raise ValueError(msg)
def validate():
 f=read(P/'freeze.json')
 check(sha(P/'freeze.json')==FREEZE,'freeze')
 for key,filename in [('revision','policy.json'),('runtime','runtime.json'),('ledger','ledger.json')]:
  check(f[key]==sha(P/filename),filename)
 manifest=read(P/'policy.json')
 files={p.relative_to(ROOT/'policy').as_posix() for p in (ROOT/'policy').rglob('*') if p.is_file()}
 check(files==manifest.keys(),'unexpected policy inventory')
 for k,(h,mode,size) in manifest.items():
  p=ROOT/'policy'/k
  check(not p.is_symlink() and sha(p)==h and p.stat().st_size==size,k)
 for k in ['campaign/simulator.py','campaign/client.py','integration/robot.py','service/public_io.py','trusted/host.py','trusted/gateway.py','trusted/bridge/trainlab.py','PROFILE.sha256']:
  check(sha(ROOT/k)==f['control'][k],k)
 for k,h in f['control'].items():
  if (ROOT/k).is_file():check(sha(ROOT/k)==h,k)
 old=read(P/'restart/freeze.json')
 check(all(old[k]==f[k] for k in f.keys()-{'control','sealed_ns','remote_manifest'}),'restart scope')
 check([k for k in f['control'] if old['control'][k]!=f['control'][k]]==['campaign/simulator.py'],'adapter delta')
 ledger=read(P/'ledger.json')
 rows=ledger['rows']
 check(len(rows)==86 and not ledger['unfinished'] and len(ledger['counts'])==16,'ledger')
 check(set(f['tasks'])==set(ledger['counts']),'task set')
 for task,n in ledger['counts'].items():
  check(n<=10 and sorted(v['ordinal'] for v in rows.values() if v['task']==task)==list(range(1,n+1)),task)
 check(all(v['closed'] and v['ordinal']==v['accounted'] for v in rows.values()),'receipt status')
 print('Verified policy, included frozen controls and 86 training starts')
 return f
def verify_artifacts(directory):
 for row in (ROOT/'records/SHA256SUMS').read_text().splitlines():
  h,k=row.split('  ',1)
  path=directory/k
  check(path.is_file(), f'Missing {path}. See records/README.md for the release assets.')
  check(sha(path)==h,k)
 print('Verified development archives')
if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--archives',nargs='?',type=Path,const=ROOT/'records',metavar='DIR',
                     help='Also check release assets in DIR (default: records/).')
 args=parser.parse_args()
 validate()
 if args.archives is not None:verify_artifacts(args.archives)
