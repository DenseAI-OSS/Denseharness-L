"""Single-use evaluation endpoint. Public observations only. No access to training or policy state."""
import contextlib, json, os, signal, sys, time
from pathlib import Path
import numpy as np
from public_io import project, require

def timeout(*args):
    raise TimeoutError()

def remaining(end):
    left=end-time.monotonic()
    if left<=0:raise TimeoutError()
    signal.setitimer(signal.ITIMER_REAL,left)

def first(v):
    return v[0] if isinstance(v,(list,tuple)) else v

def at(obs,key,i,dims):
    value=obs[key]
    if isinstance(value,(tuple,list)) and value and np.ndim(value[0])>=dims:
        return value[i]
    a=np.asarray(value)
    if a.ndim>dims:return a[i]
    return a

def public_frame(obs,i,t,phase):
    row=dict(phase=phase,timestamp_s=float(t),cameras={})
    for name in ['eef_state','gripper_state','joint_state']:
        row[name]=np.asarray(at(obs,name,i,1)).reshape(-1)
    for side in ['front','wrist']:
        key=side+'_'
        rgb=at(obs,key+'rgb',i,3)
        k=np.asarray(at(obs,key+'intrinsics',i,2),dtype=float)
        if key+'camera_to_world' in obs:
            T=np.asarray(at(obs,key+'camera_to_world',i,2),dtype=float)
        else:
            E=np.asarray(at(obs,key+'camera_extrinsic',i,2),dtype=float)
            if E.shape==(3,4):E=np.vstack([E,[0,0,0,1]])
            T=np.linalg.inv(E)
        if key+'depth_m' in obs:
            z=np.asarray(at(obs,key+'depth_m',i,2))
        else:
            z=np.asarray(at(obs,key+'depth',i,2))
            if z.dtype==np.int16:z=z.astype(np.float32)*.001
        row['cameras'][side]=dict(rgb=rgb,depth_m=z.squeeze(),intrinsics=k,camera_to_world=T)
    return row

def exported(source,keys):
    for name in keys:
        for suffix in ('','_list'):
            if name+suffix in source:return source[name+suffix]
    return None

def fields(obs,info):
    # Only projected robot sensors. Never copy or enumerate arbitrary info.
    out={}
    for k in ['joint_state','eef_state','gripper_state','timestamp_s']:
        v=exported(obs,[k])
        if v is not None:out[k]=v
    for side in ('front','wrist'):
        for field,names in dict(rgb=['rgb'],depth=['depth'],depth_m=['depth_m'],
               intrinsics=['camera_intrinsic','camera_intrinsics','intrinsics','intrinsic'],
               camera_extrinsic=['camera_extrinsic','camera_extrinsics','world_to_camera'],
               camera_to_world=['camera_to_world']).items():
            keys=[side+'_'+name for name in names]
            v=exported(obs,keys)
            if v is None and field in ('intrinsics','camera_to_world','camera_extrinsic'):
                v=exported(info,keys)
            if v is None and 'cameras' in obs and side in obs['cameras']:
                v=exported(obs['cameras'][side],names)
            if v is not None:out[side+'_'+field]=v
    return out

def control_limit(obs,info):
    for source in [info,obs]:
        v=exported(source,['max_control_steps','control_step_limit','step_limit','max_steps'])
        if v is not None:
            val=int(first(v))
            require(val>0)
            return val
    raise ValueError('control limit not provided')

def observation(obs,info,done,trunc,initial,step,goal,limit):
    obs=fields(obs,info)
    n=len(obs['front_rgb']) if np.ndim(obs['front_rgb'][0])==3 else 1
    require(n>=1)
    def frame(i):
        ts=at(obs,'timestamp_s',i,0) if 'timestamp_s' in obs else (i if initial else step)/20
        return public_frame(obs,i,ts,'video' if i<n-1 else 'exec')
    if initial and n>513:
        idx=[round(i*(n-2)/511) for i in range(512)]+[n-1]
    else:idx=list(range(n)) if initial else [n-1]
    result=dict(goal=goal,control_step=step,max_control_steps=limit,frames=[frame(i) for i in idx],
                success=bool(info.get('status')=='success'),terminated=bool(done),truncated=bool(trunc),
                error_message=info.get('error_message'),failure_reason=info.get('failure_reason'))
    head,frames=project(result)
    if initial:
        head['video_indices']=idx[:-1]
        head['source_video_count']=n-1
    return head,frames

def run(factory,task,index,src,dst,receipt):
    signal.signal(signal.SIGALRM,timeout)
    env=None
    status='error'
    step=0
    init=True
    end=time.monotonic()+600
    start_ns=time.time_ns()
    try:
        remaining(end)
        while raw:=src.readline(4096):
            q=json.loads(raw)
            op=q['op']
            if op=='close':
                dst.write(b'{"ok":true,"result":true}\n')
                dst.flush()
                break
            if init:
                require(q=={'op':'reset'})
                env=factory(task,dataset='test',action_space='ee_pose').make_env_for_episode(
                    index,
                    include_front_depth=True,
                    include_wrist_depth=True,
                    include_front_camera_extrinsic=True,
                    include_wrist_camera_extrinsic=True,
                    include_front_camera_intrinsic=True,
                    include_wrist_camera_intrinsic=True)
                obs,info=env.reset()
                t=time.monotonic()
                deadline=t+720
                progress=t+600
                end=min(deadline,progress)
                remaining(end)
                goal=first(info['task_goal'])
                limit=control_limit(obs,info)
                done=trunc=False
                status='interrupted'
            elif op=='step':
                require(set(q)=={'op','action'} and len(q['action'])==7 and np.isfinite(q['action']).all())
                remaining(min(end,time.monotonic()+180))
                obs,_,done,trunc,info=env.step(np.asarray(q['action'],dtype=np.float64))
                progress=time.monotonic()+180
                end=min(deadline,progress)
                remaining(end)
                if done or trunc:status='success' if info.get('status')=='success' else 'failure'
            else:require(q=={'op':'observe'})
            step=int(first(info['control_step'])) if 'control_step' in info else step+int(op=='step')
            head,frames=observation(obs,info,done,trunc,init,step,goal,limit)
            init=False
            def send(obj):dst.write(json.dumps(obj,separators=(',',':'),allow_nan=False).encode()+b'\n')
            send(dict(ok=True,result=head,frames=head['video_count']+1))
            for frame in frames:send(frame)
            dst.flush()
            if done or trunc:break
    except TimeoutError:status='timeout'
    except Exception as exc:
        print('public interface error',type(exc).__name__,file=sys.stderr)
        if status not in ('success','failure'):status='error'
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        try:
            if env is not None:env.close()
        finally:
            with receipt.open('x') as fp:
                json.dump(dict(task=task,idx=index,status=status,start_ns=start_ns,end_ns=time.time_ns(),steps=step),fp,sort_keys=True)
                fp.flush()
                os.fsync(fp.fileno())

if __name__=='__main__':
    wire=os.fdopen(os.dup(1),'wb')
    os.dup2(2,1)
    with wire,contextlib.redirect_stdout(sys.stderr):
        from robomme_plus import BenchmarkEnvBuilder
        run(BenchmarkEnvBuilder,sys.argv[1],int(sys.argv[2]),sys.stdin.buffer,wire,Path('/result/native.json'))
