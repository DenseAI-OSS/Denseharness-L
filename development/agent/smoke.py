"""Run a synthetic camera handshake with the same isolated episode worker."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'trusted'))
from common import Log
from fixture import fixture
from verify import session
log=Log('preflight/mock')
try:
    row=fixture(log,model=False)
    assert row['steps']==1 and row['terminal']
finally:
    log.seal()
print('Synthetic episode and replay sealed',session(log.dir))
