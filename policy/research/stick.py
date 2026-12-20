"""Estimate stick angle, grid offset and drawing height from public recordings."""
from research.geometry_check import camera, h5py, split, row, np, cloud, ndi
from platforms.plus.geometry import shaft
from scipy.signal import find_peaks


def main():
    for name in ('PatternLock','RouteStick'):
        with h5py.File('/h5/record_dataset_'+name+'.h5') as h:
            for e in h.values():
                m = split(e)
                f = shaft(camera(e,m,'wrist'),row(e,m)[:6])
                d,z = f['up'],f['lower_xyz'][2]
                a = np.stack([row(e,j) for j in range(m,len(e)-1)])
                print(name,e.name,f)
                if name=='PatternLock':
                    P = cloud(camera(e,m,'front'))
                    l,n = ndi.label((P[:,:,2]>.003)&(P[:,:,2]<.03),np.ones((3,3)))
                    q = np.array([np.median(P[l==i,:2],axis=0) for i in range(1,n+1) if (l==i).sum()>12])
                    speed = np.linalg.norm(np.diff(a[:,8:11],axis=0),axis=1)
                    knots = a[find_peaks(-speed,distance=13,prominence=.002)[0],8:10]
                    diff = q[None,:,:]-knots[:,None,:]
                    offsets = diff[np.arange(len(knots)),np.argmin(np.linalg.norm(diff,axis=2),axis=1)]
                    print('median dot minus knot vs estimate',np.median(offsets,axis=0),[.006,0]+f['upright_lower'][:2])
                    estimate = .070-z+.1*(1-d[2])
                else:
                    estimate = .070-.85*(z-.001)
                print('median TCP z vs estimate',np.median(a[:,2]),estimate)


if __name__=='__main__':
    main()
