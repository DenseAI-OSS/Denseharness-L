import sys, pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'trusted'))
from common import *
from control import Developer,gate
from host import cli,TOOLS
from gateway import TASKS
from robot import run_episode,project_tools
from fixture import fixture
from replay import verify_replay
from verify import session
import re, subprocess
CONTRACT="""
Training model transport, v1. Use clean.lab with training=true, seconds=1900 and exactly one script line:
episode-check TASK
episode-run TASK TRAINING_SEED
episode-check runs only a synthetic handshake and observe({}) without a model or budget. episode-run runs the full candidate with a fresh gpt-6.3-astra high and one counted start. Use a training seed returned by trainlab.status. All physical training must use episode-run. Each run automatically publishes trainlab.runs/trace/frames/robot_tools and the current worker's stderr as /feedback/ID/worker.txt. Use the existing handoff and these replays. Final delivery marker: create /work/FINAL.json only when selected, with {"selected":"current","complete":true,"evidence":"relative path to selection report"}.
Candidate adapter contract (implement in /work/episode.py): executed as python -Bu episode.py TASK in a new read-only /work with writable /tmp, no training data, feedback or identity. Call trainlab.reset(sys.argv[1],0) exactly once at startup (0 is a sentinel, the actual episode is bound by the trusted service), then trainlab.step/observe/close as usual. No status in episode. Print one flushed JSON line {"prompt":"your full episode prompt","tools":[five MCP definitions with name,description,inputSchema]}. Required names observe, execute_actions, measure, run_python, notes. Process stdin JSON lines {"name":str,"arguments":object}, return one flushed JSON line {"content":[{"type":"text","text":"..."}, ...]} per request. Images use type=image,mimeType=image/png or image/jpeg,data=base64. Up to 16 MB/response. Only protocol on stdout. Stderr for diagnostics. No subprocess shell provided. This ABI is identical in training and evaluation.
"""
import lab
class StatusOnly(lab.RPC):
    def handle(self,q,c):
        if q.get('op')!='status':
            c.sendall(dump(dict(ok=False,error='Use episode-run through the model bridge. No reset. '+CONTRACT))+b'\n')
            return
        super().handle(q,c)

class Connected(Developer):
    def tools(self):
        return [dict(t,description=t['description']+CONTRACT) if t['name']=='lab' else t for t in TOOLS]
    def call(self,name,args):
        if name!='lab' or not args.get('training'):return super().call(name,args)
        script=args['script'].strip()
        m=re.fullmatch(r'episode-(check|run) (\w+)(?: (\d+))?',script)
        if not m:
            reply=super().call(name,args)
            return reply+'\n'+CONTRACT if 'status' in script else reply
        mode,task,seed=m.groups()
        assert task in TASKS and task in json.loads((ROOT/'plan.json').read_bytes())['tasks'] and (seed is None)==(mode=='check')
        rev,folder=snapshot()
        assert (folder/'episode.py').is_file()
        child=Log('episodes' if seed else 'preflight/adapters')
        idx=self.log.add('model_call',child=child.dir.name,revision=rev,request=script)
        result={}
        try:
            try:
                if seed is None:
                    fixture(child,folder,task,False)
                    result={'synthetic_handshake':'OK'}
                else:
                    run_episode(child,folder,task,rev,int(seed),idx,'/run/train-uplink',ROOT/'feedback')
            except Exception as exc:
                child.add('fault',kind=type(exc).__name__)
                result={'error':type(exc).__name__,'stop':'Check status and replay. Never retry an uncertain start.'}
        finally:
            child.seal()
        tip=session(child.dir)
        err=child.dir/'worker.stderr'
        stderr=err.read_bytes() if err.exists() else b''
        records=[json.loads(b)['summary'] for b in child.path.open('rb') if b'"event":"training_feedback"' in b]
        if seed and records:
            row,=records
            d=ROOT/'feedback'/row['id']
            assert verify_replay(d)==row and row['revision']==rev and row['task']==task and row['seed']==int(seed)
            result['summary']=row
            newfile(d/'worker.txt',stderr)
            newfile(d/'visible.jsonl',dump(dict(kind='episode_run',script=script,revision=rev,ns=row['start_ns']))+b'\n'+dump(dict(kind='episode_result',ns=row['end_ns'],result=result))+b'\n')
            receipt=project_tools(child,d)
            receipt['stderr']=filehash(d/'worker.txt')
            self.log.add('replay_artifacts',ticket=d.name,summary=filehash(d/'summary.json'),visible=filehash(d/'visible.jsonl'),robot=receipt)
        if stderr:result['worker_stderr_tail']=stderr[-8000:].decode('utf8','replace')
        self.log.add('model_return',id=idx,child=child.dir.name,tip=tip,result=result)
        return json.dumps(result,ensure_ascii=False)

def train():
    lock=exclusive()
    lab.RPC=StatusOnly
    gate(True)
    boundary=sorted((EV/'preflight/boundary').glob('*'))[-1]
    assert any(json.loads(l)['event']=='isolation_passed' for l in (boundary/'events.jsonl').open())
    assert Path('/run/train-uplink').is_socket()
    for old in (EV/'development').glob('*/events.jsonl'):
        for l in old.open('rb'):
            if b'"event":"replay_artifacts"' in l:
                row=json.loads(l)
                if 'robot' in row:
                    d=ROOT/'feedback'/row['ticket']
                    for key,n in [('tools','robot-tools.jsonl'),('times','tool-times.json'),('stderr','worker.txt')]:
                        assert row['robot'][key]==filehash(d/n)
                    for f in (d/'media').glob('*'):assert filehash(f)==f.name
    log=Log('development')
    try:
        log.add('admission',revision=snapshot()[0],mode='train',profile=filehash(ROOT/'PROFILE.sha256'),integration=filehash(ROOT/'integration/manifest.sha256'))
        prompt=(ROOT/'DEVELOPER.md').read_text()+'\n当前模式 TRAIN。'
        try:rc=cli(log,prompt,Connected(log),8*3600)
        except subprocess.TimeoutExpired:rc=124
        log.add('handoff',revision=snapshot()[0],rc=rc)
    finally:log.seal()
    print('Development',log.dir.name,session(log.dir),'exit',rc)
    return rc
if __name__=='__main__':
    if sys.argv[1]=='fixture':
        import fixture as synthetic
        synthetic.verify()
    elif sys.argv[1]=='train':sys.exit(train())
    else:raise ValueError()
