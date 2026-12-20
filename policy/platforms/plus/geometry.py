"""Public optical calibration. uv denotes array indices (column, row)."""
import numpy as np


def calibration(c):
    K = np.asarray(c["intrinsics"], float).reshape(3,3)
    T = np.asarray(c["camera_to_world"], float).reshape(-1,4)
    return K, T[:3,:3], T[:3,3]


def rays(c, uv):
    K, R, t = calibration(c)
    uv = np.asarray(uv, float)
    unit = np.ones((*uv.shape[:-1],1))
    return np.concatenate([uv+.5,unit],axis=-1) @ (R @ np.linalg.inv(K)).T, t


def world(c, uv, z=None):
    """Surface depth, or intersect a horizontal plane z. Handles (...,2)."""
    d, t = rays(c, uv)
    if z is None:
        u,v = np.moveaxis(np.rint(uv).astype(int), -1, 0)
        depth = c["depth_m"]
        if np.any((u<0)|(v<0)|(u>=depth.shape[1])|(v>=depth.shape[0])):
            raise ValueError("Pixel outside image")
        s = np.asarray(depth[v,u], float)
    else:
        s = (z-t[2])/d[...,2]
    return t + d * np.where((s>0)&np.isfinite(s),s,np.nan)[...,None]


def cloud(c):
    v,u = np.indices(c["depth_m"].shape)
    return world(c, np.stack([u,v],-1))


def project(c, xyz):
    K,R,t = calibration(c)
    q = (np.asarray(xyz)-t) @ R @ K.T
    return q[...,:2]/q[...,2:]-.5


def measure_pixels(c, pixels, plane_z=None, radius=0):
    if not 0 <= radius <= 20 or len(pixels)>256:
        raise ValueError("radius 0..20, at most 256 points")
    pts = []
    for u,v in pixels:
        p = world(c,[u,v],plane_z)
        point = dict(uv=[u,v], xyz=p.tolist() if np.isfinite(p).all() else None)
        if radius:
            x,y = round(u),round(v)
            vv,uu = np.mgrid[max(0,y-radius):y+radius+1,max(0,x-radius):x+radius+1]
            h,w = c["depth_m"].shape
            mask = (uu<w)&(vv<h)
            patch = world(c,np.stack([uu[mask],vv[mask]],-1))
            valid = patch[np.isfinite(patch).all(1)]
            if len(valid):
                point["z10_50_90"] = np.percentile(valid[:,2],[10,50,90]).tolist()
                point["median_xyz"] = np.median(valid,axis=0).tolist()
        pts.append(point)
    return pts


def q7(x, y, yaw):
    """Approximate last joint under vertical approach, from public H5 samples."""
    angle = np.pi/4 + np.arctan2(y, np.asarray(x)+.575) - np.asarray(yaw)
    return np.arctan2(np.sin(angle), np.cos(angle))


def shaft(camera, tcp):
    """Fit an approximately vertical cylindrical shaft in the overhead wrist cloud.

    Return local observations in world axes. Use only when at the raised
    reference pose, clear of other surfaces, with near-vertical wrist.
    """
    from scipy.optimize import least_squares
    p = (cloud(camera)-np.asarray(tcp)[:3])*1000.
    q = p[(np.linalg.norm(p[:,:,:2],axis=-1)<40)&(p[:,:,2]>-80)&(p[:,:,2]<100)]
    if len(q)<40:
        raise ValueError('Insufficient visible shaft')
    z = np.min(q[:,2])
    def residual(v):
        x,y,a,b = v
        direction = np.array([a,b,1.])
        direction /= np.linalg.norm(direction)
        return np.linalg.norm(np.cross(q-[x,y,z],direction),axis=-1)-8
    start = [*q[q[:,2]<z+6,:2].mean(0),0,0]
    v = least_squares(residual,start,bounds=([-40,-40,-1,-1],[40,40,1,1]),
                      loss='soft_l1',f_scale=.4).x
    x,y,a,b = v
    direction = np.array([a,b,1.])
    direction /= np.linalg.norm(direction)
    from scipy.spatial.transform import Rotation
    # Left multiply current wrist attitude by the shortest rotation that
    # takes the measured shaft axis onto world Z.
    align = Rotation.align_vectors(np.array([0.,0.,1.]),direction)[0]
    wrist = align * Rotation.from_euler('xyz',np.asarray(tcp)[3:6])
    lower = np.array([x,y,z])/1000
    return dict(lower_xyz=lower, up=direction, upright_rpy=wrist.as_euler('xyz'),
                upright_lower=align.apply(lower),
                error90_m=np.percentile(np.abs(residual(v)),90)/1000, points=len(q))
