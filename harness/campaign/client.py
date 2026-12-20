"""Frozen-only controller. The environment receives no prompts or model session files."""
import json,sys,socket,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'trusted'),str(ROOT/'integration')]
from common import Log, dump, filehash, digest, tree, newfile
from robot import run_episode, Bound
from gateway import validate

class Stream:
    def __init__(self,log):
        self.log=log
        self.data={'terminal':False,'steps':0}
    def finish(self):self.log.add('end_stream',steps=self.data['steps'])
    def event(self,*a,**kw):self.log.add('stream_fault',**kw)
class Test(Bound):
    def handle(self,q,c):
        op=validate(q)
        if self.broken or op=='status':raise PermissionError()
        if op=='reset':
            assert not self.replay and not self.link and q['task']==self.task_name and q['seed']==0
            self.replay=Stream(self.log)
            self.link=socket.socket(socket.AF_UNIX)
            self.link.settimeout(650)
            self.link.connect(str(self.remote))
            self.wire=self.link.makefile('rb')
            q={'op':'reset'}
        else:assert self.replay and self.link
        if self.replay.data['terminal']:
            if op!='close':raise PermissionError()
            c.sendall(b'{"ok":true,"result":true}\n')
            self.disconnect()
            return
        self.log.add('test_request',op=op,request_hash=digest(dump(q)))
        self.link.sendall(dump(q)+b'\n')
        raw=self.line(131072)
        h=json.loads(raw)
        assert h['ok'] is True
        c.sendall(raw)
        if op=='close':
            self.disconnect()
            return
        assert 1<=h['frames']<=513
        x=h['result']
        self.replay.data.update(goal=x['goal'],terminal=bool(x['terminated'] or x['truncated']))
        self.replay.data['steps']+=int(op=='step')
        hashes=[]
        for _ in range(h['frames']):
            line=self.line(4000000)
            hashes.append(digest(line))
            c.sendall(line)
        self.log.add('frames',header=digest(raw),frames=hashes)
        if op=='reset':newfile(ROOT/'evidence/transport.ready',b'connected\n')

def main():
    assert Path('/run/controlled').is_dir() and Path('/run/test').is_socket() and not Path('/run/train-uplink').exists()
    assert not any((ROOT/n).exists() for n in ['work','feedback','private','inputs/verified'])
    task,h=sys.argv[1:]
    manifest=ROOT/'freeze.json'
    assert filehash(manifest)==h
    f=json.loads(manifest.read_bytes())
    assert task in f['tasks']
    log=Log('test')
    try:
        log.add('start_test',freeze=h,task=task)
        run_episode(log,ROOT/'policy',task,f['revision'],0,0,'/run/test',None,link_class=Test)
    except (TimeoutError,subprocess.TimeoutExpired):
        log.add('controller_timeout')
    finally:log.seal()
if __name__=='__main__':main()
