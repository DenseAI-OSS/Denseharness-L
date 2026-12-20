"""Offline integrity checks. Never calls the model, loads a policy or starts physics."""
import argparse,hashlib,io,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
P=ROOT/'provenance'
FREEZE='c9c09c96099c7bba90ebe8302f26751faf1a9bb2ee9557f5cbe6772eb945546a'
EXTRAS_SHA256 = 'e9e0e11eb53f29e7ebb2cf5a436354ea91823c18d3fd4b25091562ca59765702'

def read(p):return json.loads(p.read_bytes())
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def check(ok, msg):
 if not ok:raise ValueError(msg)


def policy_snapshot():
    """Read the original sealed inventory from the visible tree and its supplement."""
    freeze = (P / 'freeze.json').read_bytes()
    check(hashlib.sha256(freeze).hexdigest() == FREEZE, 'freeze')
    seal = json.loads(freeze)
    raw = (P / 'policy.json').read_bytes()
    check(hashlib.sha256(raw).hexdigest() == seal['revision'], 'policy.json')
    manifest = json.loads(raw)

    root = ROOT / 'policy'
    check(root.is_dir() and not root.is_symlink(), 'invalid policy root')
    visible = set()
    for path in root.rglob('*'):
        check(not path.is_symlink(), f'unexpected symlink: {path}')
        if not path.is_dir():
            check(path.is_file(), f'unexpected file type: {path}')
            visible.add(path.relative_to(root).as_posix())

    supplement = P / 'frozen-extras.zip'
    check(supplement.is_file() and not supplement.is_symlink(), 'missing frozen-extras.zip')
    blob = supplement.read_bytes()
    check(hashlib.sha256(blob).hexdigest() == EXTRAS_SHA256, 'frozen-extras.zip checksum')
    files = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        names = archive.namelist()
        archived = set(names)
        check(len(names) == len(archived) and visible.isdisjoint(archived),
              'duplicate policy entry')
        check(visible | archived == manifest.keys(), 'unexpected policy inventory')
        # Only the authenticated manifest supplies paths, never an archive extraction.
        for name, (digest, _, size) in manifest.items():
            data = archive.read(name) if name in archived else (root / name).read_bytes()
            check(len(data) == size and hashlib.sha256(data).hexdigest() == digest, name)
            files[name] = data
    return seal, manifest, files


def validate():
 f, _, _ = policy_snapshot()
 for key,filename in [('runtime','runtime.json'),('ledger','ledger.json')]:
  check(f[key]==sha(P/filename),filename)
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
