"""Public training wire. Each returned frame is an independent compressed record."""
import base64,math,json,re,zlib
import numpy as np

def require(v):
    if not v:raise ValueError('invalid public data')

def encode(x):
    return dict(shape=list(x.shape),dtype=x.dtype.str,block=base64.b64encode(zlib.compress(x.tobytes(),1)).decode())

def vector(x,n):
    a=np.asarray(x)
    require(a.shape==(n,) and a.dtype.kind in 'fi' and np.isfinite(a).all())
    return a.tolist()

def frame(f,phase):
    require(type(f)==dict and f['phase'] in (('execution','exec','live') if phase=='exec' else ('video_demo','video','conditioning','demo')))
    ts=f.get('timestamp_s',f.get('timestamp'))
    if ts is None:ts=f['frame_index']/20
    require(type(ts) in (float,int) and math.isfinite(ts) and ts>=0)
    out=dict(phase=phase,timestamp_s=ts,eef_state=vector(f['eef_state'],6),joint_state=vector(f['joint_state'],7),gripper_state=vector(f['gripper_state'],2),cameras={})
    for name in ('front','wrist'):
        c=f['cameras'][name]
        rgb,z,K,T=(np.asarray(c[k]) for k in ('rgb','depth_m','intrinsics','camera_to_world'))
        require(rgb.dtype==np.uint8 and rgb.shape==(256,256,3))
        require(z.shape==rgb.shape[:2] and z.dtype.kind=='f' and z.dtype.itemsize in (4,8))
        require(K.shape==(3,3) and T.shape==(4,4) and all(a.dtype.kind=='f' and np.isfinite(a).all() for a in (K,T)))
        require(K[0,0]>0 and K[1,1]>0 and np.allclose(T[3],[0,0,0,1]))
        require(np.allclose(T[:3,:3].T@T[:3,:3],np.eye(3),atol=1e-4) and np.linalg.det(T[:3,:3])>0)
        out['cameras'][name]=dict(rgb=encode(rgb),depth_m=encode(z),intrinsics=K.tolist(),camera_to_world=T.tolist())
    return out

def feedback(s):
    # Only native public top-level text. Never serialize exception objects or arbitrary info.
    if not s:return ''
    if type(s)!=str or len(s)>1024 or not s.isprintable() or re.search(r'(?i)(traceback|/|\\|\.py\b|\.json\b|\.sqlite|private|secret|password|token|api.key|oracle|hidden|metadata|seed|subgoal|object.pose|[{}\[\]]|robomme_plus|sk-\w{12})',s):
        return '[withheld non-public diagnostic]'
    return s

def project(x):
    require(type(x)==dict and type(x['goal'])==str)
    rows=list(x.get('frames') or [])
    if not rows or rows[-1]['phase'] not in ('exec','live','execution'):rows.append(x['current'])
    n=len(rows)-1
    ids=list(range(n)) if n<=512 else [round(i*(n-1)/511) for i in range(512)]
    out=dict(goal=x['goal'],control_step=x['control_step'],max_control_steps=x['max_control_steps'],
             terminated=x['terminated'],truncated=x['truncated'],success=x.get('success'),
             error_message=feedback(x.get('error_message')),failure_reason=feedback(x.get('failure_reason')),
             video_count=len(ids),source_video_count=n,video_indices=ids)
    require(all(type(out[k])==int and out[k]>=0 for k in ('control_step','max_control_steps')))
    require(out['max_control_steps']>0 and all(type(out[k])==bool for k in ('terminated','truncated')))
    require(out['success'] is None or type(out['success'])==bool)
    def packets():
        prev=-1
        for i in ids:
            f=frame(rows[i],'video')
            require(f['timestamp_s']>prev)
            prev=f['timestamp_s']
            yield f
        yield frame(rows[-1],'exec')
    return out,packets()
