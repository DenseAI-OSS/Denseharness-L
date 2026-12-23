"""Synthetic endpoint. No simulator, no training uplink, no physical actions."""
from common import *
import socketserver, zlib, base64, tempfile
from host import serve
from robot import run_episode, NAMES

def array(dims,dt,size):
    return dict(shape=dims,dtype=dt,block=base64.b64encode(zlib.compress(bytes(size))).decode())

class Fake(socketserver.StreamRequestHandler):
    def handle(self):
        cam=dict(rgb=array([256,256,3],'|u1',256*256*3),depth_m=array([256,256],'<f4',256*256*4),
            intrinsics=[[100,0,128],[0,100,128],[0,0,1]],camera_to_world=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]])
        frame=dict(phase='exec',timestamp_s=0,eef_state=[0]*6,joint_state=[0]*7,gripper_state=[0]*2,cameras=dict(front=cam,wrist=cam))
        steps=0
        while line:=self.rfile.readline():
            q=json.loads(line)
            if q['op']=='close':
                self.wfile.write(dump(dict(ok=True,result=True))+b'\n')
                return
            if q['op']=='step':steps+=1
            head=dict(goal='Synthetic transport fixture',control_step=steps,max_control_steps=10,terminated=steps>=1,truncated=False,
                      success=False,error_message='',failure_reason='',video_count=0,source_video_count=0,video_indices=[])
            self.wfile.write(dump(dict(ok=True,result=head,frames=1))+b'\n'+dump(frame)+b'\n')

PROGRAM="""import os,sys,json,trainlab
from pathlib import Path
assert all(not os.path.lexists(p) for p in ('/identity','/h5','/feedback','/run/mcp','/run/approved-tls','/mnt/operator','/evidence','/study','/private'))
assert os.statvfs('/work').f_flag & os.ST_RDONLY
x=trainlab.reset(sys.argv[1],0)
assert x['frames'][0]['cameras']['front']['rgb'].shape==(256,256,3)
tools=[dict(name=n,description='Synthetic interface test '+n,inputSchema=dict(type='object',properties={},additionalProperties=False)) for n in NAMES]
print(json.dumps(dict(prompt='Synthetic interface verification. Call only observe once, no arguments. Report the resulting test marker and stop.',tools=tools)))
for l in sys.stdin:
 assert json.loads(l)['name']=='observe'
 assert trainlab.step([0]*7)['terminated']
 print(json.dumps(dict(content=[dict(type='text',text='SYNTHETIC-STEP-OK')])))
"""
def fixture(log,folder=None,task='BinFill',model=True):
    with tempfile.TemporaryDirectory(dir='/tmp') as td:
        tmp=Path(td)
        if folder is None:
            folder=tmp/'program'
            newfile(folder/'episode.py',PROGRAM.replace('NAMES',repr(sorted(NAMES))).encode())
        output=tmp/'feedback'
        output.mkdir()
        with serve(tmp/'mock',Fake,log,None):
            row=run_episode(log,folder,task,digest(dump(tree(folder))),0,0,tmp/'mock',output,model=model)
        import shutil
        shutil.copytree(output,log.dir/'packets')
        return row

def verify():
    log=Log('preflight/robot')
    try:
        s=fixture(log)
        assert s['steps']==1 and s['terminal']
        assert any(b'SYNTHETIC-STEP-OK' in b and b'mcp_response' in b for b in log.path.open('rb'))
        print('Synthetic CLI, isolated worker and terminal step verified',log.dir.name)
    finally:log.seal()
