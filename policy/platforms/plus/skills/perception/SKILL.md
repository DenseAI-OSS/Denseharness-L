---
name: perception
description: Localize objects and contact surfaces in calibrated RGB-D.
---
## Measure before acting

observe(phase="video",overview=12,cameras=["front"]) yields labelled images. Inspect a few indices with crop=[left,top,right,bottom], scale=3, or depth=true (near bright). measure uses original [column,row] in the named camera. Use plane_z for flat markings at known height. Cross-check wrist versus front, which can have different visibility. Use the calibration at the exact time of each image.

In run_python, c=r.cam("front") or r.cam("wrist","video",i). c has rgb uint8 HxWx3, depth_m HxW, intrinsics, camera_to_world. P=cloud(c) gives HxWx3 world xyz. p=world(c,[u,v]) uses depth, world(c,uv,z=height) intersects a plane, project(c,xyz) reverses this. Pixel centers included. +Z up. Inspect finite points and color in both cameras. Cast RGB to float before subtraction. Estimate support height from a histogram, then cluster raised surfaces or colors. Example for a height band you choose from data

    X,Y,Z = np.moveaxis(P,-1,0)
    labels,n = ndi.label(np.abs(Z-height)<tolerance,np.ones((3,3)))
    for j,sl in enumerate(ndi.find_objects(labels),1):
        q = labels[sl]==j
        xyz = P[sl][q]
        print(j,len(xyz),xyz.mean(0).round(4),np.ptp(xyz,axis=0).round(4),np.median(c['rgb'][sl][q],0))

Check image crops to assign semantics to clusters. Colored sides bias centroids toward the camera. Fit top faces in world XY. For square yaw, minimize bounding rectangle area across angles modulo pi/2, average the rotated extrema, rotate center back. For thin parts, fit the long direction and inspect both ends. Estimate dimensions and uncertainty. Watch for the robot itself, shadows, adjacent objects, occlusion and multiple surface heights. Re-measure from overhead if needed.
