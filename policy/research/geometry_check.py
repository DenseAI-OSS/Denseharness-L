"""Compare observed surfaces with TCP state and demonstrated actions."""
from research.survey import Path, h5py, split, row, np
from platforms.plus.geometry import cloud, project
from scipy import ndimage as ndi


def camera(e,i,name):
    t=e[f'timestep_{i}/obs']
    E=t[name+'_camera_extrinsic'][()]
    return dict(intrinsics=e['setup/'+name+'_camera_intrinsic'][()],
                camera_to_world=np.linalg.inv(np.vstack([E,[0,0,0,1]])),
                depth_m=t[name+'_depth'][()].squeeze()/1000,
                rgb=t[name+'_rgb'][()])


if __name__=='__main__':
    for name in ['PatternLock','RouteStick','PickXtimes','ButtonUnmask','VideoUnmask','BinFill']:
        with h5py.File('/h5/record_dataset_'+name+'.h5') as h:
            for e in h.values():
                m=split(e)
                if name in ('PatternLock','RouteStick'):
                    for i in [0,m]:
                        cam=camera(e,i,'wrist')
                        xyz=cloud(cam)
                        tcp=row(e,i)[:3]
                        near=(np.linalg.norm(xyz[:,:,:2]-tcp[:2],axis=-1)<.025)&(xyz[:,:,2]>.2)
                        print(name,i,'wrist tool delta',np.round(np.nanpercentile((xyz-tcp)[near], [0,5,50,95],axis=0),4) if near.any() else None)
                    continue
                c=camera(e,m,'front')
                xyz=cloud(c)
                z=xyz[:,:,2]
                a=np.stack([row(e,k) for k in range(m,min(m+250,len(e)-1))])
                first=np.flatnonzero(a[:,-1]<0)[0]
                ref=a[first,8:11] if a[first,10]<.1 else a[np.argmin(a[:120,10]),8:11]
                mask=np.linalg.norm(xyz[:,:,:2]-ref[:2],axis=2)<.035
                top=np.nanpercentile(z[mask],95)
                pts=xyz[mask&(np.abs(z-top)<.002)]
                print(name,'top,reference,delta mm',np.round(np.r_[np.mean(pts,axis=0),ref,np.mean(pts,axis=0)-ref]*1000,1))
