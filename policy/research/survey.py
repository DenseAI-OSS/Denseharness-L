"""Offline summaries only. Never imported by the platform."""
from pathlib import Path
import h5py
import numpy as np
from PIL import Image, ImageDraw


def split(e):
    lo, hi = 0, len(e)-1
    while lo < hi:
        m = (lo+hi)//2
        if np.asarray(e[f'timestep_{m}/info/is_video_demo'][()]).item():
            lo = m+1
        else:
            hi = m
    return lo


def row(e, i):
    t = e[f'timestep_{i}']
    return np.concatenate([t[k][()].ravel() for k in ('obs/eef_state','obs/gripper_state','action/eef_action')])


def survey():
    for p in sorted(Path('/h5').glob('*.h5')):
        name = p.stem.split('_')[-1]
        stats = []
        with h5py.File(p) as h:
            for e in h.values():
                first, end = split(e), len(e)-1
                # Keep only small numeric records. Read sensors from one instant at a time.
                a = np.stack([row(e, i) for base in range(first,end,128)
                              for i in range(base,min(end,base+128))])
                ee, act = a[:,:3], a[:,8:11]
                d = np.linalg.norm(np.diff(act,axis=0),axis=1)*1000
                err = np.linalg.norm(act-ee,axis=1)*1000
                close = np.flatnonzero(np.diff(np.sign(a[:,-1]))<0)+1
                lag = [np.median(np.linalg.norm(act[:-n]-ee[n:],axis=1)) for n in range(1,10)]
                stats.append([first,len(a),*np.percentile(d,[90,99]),np.percentile(err,95),np.argmin(lag)+1,
                              act[:,2].min()*1000,len(close)])
                if e.name.endswith('_0'):
                    test = sorted(set([int(np.argmin(act[:,2])),*close[:3],*np.where(np.diff(np.sign(a[:,-1]))>0)[0][:2]]))
                    print(name,'events',[(int(i),a[i,8:].round(4).tolist(),a[min(i+10,len(a)-1),6:8].round(4).tolist()) for i in test])
        print(name,'video exec d90 d99 err95 lag minZ closes')
        print(np.round(stats,1),flush=True)


if __name__ == '__main__':
    survey()
