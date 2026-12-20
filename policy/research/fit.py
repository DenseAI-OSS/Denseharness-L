"""Reproduce the wrist orientation approximation and swing direction observations."""
from pathlib import Path
import h5py
import numpy as np
from research.survey import split
from platforms.plus.geometry import q7


def main():
    rows = []
    for p in sorted(Path('/h5').glob('*.h5')):
        with h5py.File(p) as h:
            for e in h.values():
                samples = []
                for i in range(split(e),len(e)-1,12):
                    f = e[f'timestep_{i}/obs']
                    samples.append(np.r_[f['eef_state'][()].ravel(),f['joint_state'][()].ravel()])
                if 'SwingXtimes' in p.name:
                    print(e['setup/task_goal'][()],np.round(np.array(samples)[:,1],3))
                rows.extend(samples)
    a = np.array(rows)
    a = a[(np.cos(a[:,3])<-.98)&(abs(a[:,4])<.2)]
    x,y,z,_,_,w = a[:,:6].T
    def error(pred):
        return np.percentile(abs(np.angle(np.exp(1j*(pred-a[:,-1])))),[50,90,95,99])
    for offset in np.arange(.4,.86,.025):
        print(round(offset,3),error(np.pi/4-w+np.arctan2(y,x+offset)))
    print('vertical',len(a),'chosen',error(q7(x,y,w)))


if __name__=='__main__':
    main()
