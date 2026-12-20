"""Compare peak TCP speed and free sliding deceleration on a released recording."""
from research.geometry_check import camera, h5py, split, row, np, cloud


def analyze(e,start,end):
    states = np.array([row(e,i) for i in range(start,end)])
    speed = np.linalg.norm(np.diff(states[:,:3],axis=0),axis=1)*1000
    k = speed.argmax()
    centers=[]
    for j in range(k-3,k+15):
        c = camera(e,start+j,'front')
        p = cloud(c)*1000
        r,g,b = c['rgb'].transpose(2,0,1)
        centers.append(p[(r>100)&(g<30)&(b<30)&(p[:,:,2]>39),:2].mean(0))
    ds = np.linalg.norm(np.diff(centers,axis=0),axis=1)
    print('TCP',speed[k-3:k+5].round(2),'cube',ds.round(2))
    print('distance',np.linalg.norm(centers[-1]-centers[0]),'coasting deceleration',
          np.mean(-np.diff(ds[np.argmax(ds):np.flatnonzero(ds>1)[-1]+1])))


if __name__=='__main__':
    with h5py.File('/h5/record_dataset_MoveCube.h5') as h:
        e=h['episode_4']
        analyze(e,0,split(e))
        analyze(e,split(e),len(e)-1)
