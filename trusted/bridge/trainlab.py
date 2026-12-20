"""Development-only client and streaming, read-only replay. No test channel."""
import base64,hashlib,json,socket,zlib,os,re
from pathlib import Path
import numpy as np
ROOT=Path('/feedback')
def decode(f):
    for cam in f['cameras'].values():
        for k in ('rgb','depth_m'):
            a=cam[k]
            cam[k]=np.frombuffer(zlib.decompress(base64.b64decode(a['block'])),dtype=a['dtype']).reshape(a['shape'])
        for k in ('camera_to_world','intrinsics'):cam[k]=np.asarray(cam[k])
    return f
def _call(op,**kw):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(650);s.connect('/run/train.sock')
        s.sendall(json.dumps(dict(op=op,**kw),allow_nan=False).encode()+b'\n')
        with s.makefile('rb') as f:
            h=json.loads(f.readline())
            if not h['ok']:raise RuntimeError(h['error'])
            r=h['result']
            if 'frames' in h:
                r['frames']=[decode(json.loads(f.readline())) for _ in range(h['frames'])]
            return r
def status(task):return _call('status',task=task)
def reset(task,seed):return _call('reset',task=task,seed=int(seed))
def observe():return _call('observe')
def step(action):return _call('step',action=list(map(float,action)))
def close():return _call('close')
def _dir(key):
    if not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('training ID')
    return ROOT/key
def runs(task=None):
    for f in sorted(ROOT.glob('*/summary.json'),key=lambda p:p.stat().st_mtime_ns):
        r=json.loads(f.read_bytes())
        if task is None or r['task']==task:yield r
def trace(key):
    with (_dir(key)/'events.jsonl').open('rb') as f:
        for line in f:yield json.loads(line)
def frames(key,phase=None):
    for event in trace(key):
        if 'packet' not in event:continue
        p=_dir(key)/event['packet']
        with p.open('rb') as f:
            h=json.loads(f.readline())
            for _ in range(h.get('frames',0)):
                row=json.loads(f.readline())
                if phase in (None,row['phase']):yield decode(row)
def tools(key):
    p=_dir(key)/'visible.jsonl'
    if p.exists():
        with p.open('rb') as f:
            for row in f:yield json.loads(row)
def compare(task):
    return [{k:v for k,v in r.items() if k not in ('goal',)} for r in runs(task)]
def robot_tools(key):
    p=_dir(key)/'robot-tools.jsonl'
    if p.exists():
        with p.open('rb') as f:
            for row in f:yield json.loads(row)
