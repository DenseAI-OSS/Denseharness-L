"""Single-use, pipe-only Linux worker. Preload numerical modules before isolation."""
import os
import sys
import resource
import ctypes
import base64
import json
import math
import itertools
import collections
import statistics
import time
import traceback
from pathlib import Path

resource.setrlimit(resource.RLIMIT_AS, (1024**3,1024**3))
import numpy as np
from scipy import ndimage as ndi, optimize, signal, spatial, interpolate, stats
from scipy.spatial.transform import Rotation, Slerp
from scipy.optimize import linear_sum_assignment
from scipy.spatial import ConvexHull, cKDTree
from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parent))
from geometry import cloud, world, project, q7, shaft
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"core"/"mcp_tools"))
from _python_worker import Robot, encode_message, read_message


def isolate():
    # Linux x86-64 classic BPF. Deny opening files, networking, creating
    # processes, signalling and process inspection. Apply to all threads.
    if sys.platform != "linux" or os.uname().machine != "x86_64":
        raise RuntimeError("Worker requires Linux x86-64")
    class Filter(ctypes.Structure):
        _fields_ = [("code",ctypes.c_ushort),("jt",ctypes.c_ubyte),
                    ("jf",ctypes.c_ubyte),("k",ctypes.c_uint32)]
    class Program(ctypes.Structure):
        _fields_ = [("len",ctypes.c_ushort),("filter",ctypes.POINTER(Filter))]
    # read/write/close/fstat/lseek, memory, local signals, clocks, futex,
    # process IDs, resource accounting, entropy, exit. Only stdio pipes inherited.
    allowed = (0,1,3,5,8,9,10,11,12,13,14,15,19,20,24,25,28,35,39,
               60,96,98,186,202,204,228,229,230,231,318)
    rules = [Filter(0x20,0,0,4), Filter(0x15,1,0,0xc000003e),
             Filter(6,0,0,0x80000000), Filter(0x20,0,0,0)]
    for number in allowed:
        rules.extend([Filter(0x15,0,1,number), Filter(6,0,0,0x7fff0000)])
    rules.append(Filter(6,0,0,0x50001))
    filters = (Filter*len(rules))(*rules)
    prog = Program(len(rules), filters)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38,1,0,0,0) or libc.syscall(317,1,1,ctypes.byref(prog)):
        raise RuntimeError("Worker isolation unavailable")


def plain(x):
    if isinstance(x,(np.ndarray,np.generic)):
        return x.tolist()
    raise TypeError(f"Use JSON values, got {type(x).__name__}")


class Arm(Robot):
    def rpc(self,method,**kw):
        return self._call(method,**json.loads(json.dumps(kw,default=plain,allow_nan=False)))

    def state(self):
        return self.rpc("state")

    def series(self,phase="video",start=0,end=None,stride=1):
        return self.rpc("series",phase=phase,start=start,end=end,stride=stride)

    def frame(self,phase="exec",index=-1,cameras=("front","wrist"),fields=("rgb","depth_m")):
        if isinstance(cameras,str):
            cameras = [cameras]
        if isinstance(fields,str):
            fields = [fields]
        f = self.rpc("frame",phase=phase,index=index,cameras=cameras,fields=fields)
        for c in f["cameras"].values():
            for k in fields:
                img = c[k]
                c[k] = np.frombuffer(base64.b64decode(img["data"]),img["dtype"]).reshape(img["shape"]).copy()
            for k in ("intrinsics","camera_to_world"):
                c[k] = np.asarray(c[k])
        return f

    def cam(self,name="front",phase="exec",index=-1,fields=("rgb","depth_m")):
        return self.frame(phase,index,name,fields)["cameras"][name]

    def observe(self,cameras=None,include_calibration=True):
        return self.frame(cameras=cameras) if cameras else self.state()

    def measure(self,pixels,camera="front",phase="exec",index=-1,plane_z=None,radius=0):
        return self.rpc("measure",pixels=pixels,camera=camera,phase=phase,index=index,plane_z=plane_z,radius=radius)

    def execute_actions(self,actions,intermediate_steps=None,repeat_last=0,smooth=True,**limits):
        return self.rpc("execute_actions",actions=actions,intermediate_steps=intermediate_steps,
                        repeat_last=repeat_last,smooth=smooth,**limits)

    def move(self,a,n=1,hold=0,**kw):
        return self.execute_actions([a],[n],hold,**kw)

    def save(self,key,value):
        return self.rpc("save",key=key,value=value)

    def load(self,key):
        return self.rpc("load",key=key)


def main():
    with os.fdopen(os.dup(1),"wb") as stream:
        os.dup2(2,1)
        job = read_message()
        # Load lazily imported numeric helpers before closing file access.
        np.percentile([1,2],50)
        np.linalg.inv(np.eye(3))
        np.polyfit([0,1],[0,1],1)
        np.random.default_rng(0)
        ndi.label(np.ones((2,2)))
        isolate()
        try:
            ns = dict(__name__="policy",np=np,ndi=ndi,math=math,cloud=cloud,world=world,
                      project=project,q7=q7,shaft=shaft,inputs=job["inputs"])
            args = [job["inputs"]]
            if job["mode"]=="control":
                ns["robot"] = ns["r"] = Arm(stream)
                args.append(ns["robot"])
            exec(compile(job["code"],"<run_python>","exec"),ns)
            result = ns["main"](*args) if callable(ns.get("main")) else ns.get("result")
            msg = encode_message({"result":json.loads(json.dumps(result,default=plain,allow_nan=False))})
        except Exception as exc:
            lines = [str(n) for frame,n in traceback.walk_tb(exc.__traceback__) if frame.f_code.co_filename=="<run_python>"]
            msg = encode_message({"error":f"script lines {lines} {type(exc).__name__}: {exc}"[:2000]})
        stream.write(msg)


if __name__=="__main__":
    main()
