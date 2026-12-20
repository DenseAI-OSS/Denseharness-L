"""Plus bindings for the five DenseHarness MCP tools."""
import asyncio
import base64
from io import BytesIO
import json
from pathlib import Path
import sys
import time
from typing import Literal

import numpy as np
from PIL import Image, ImageDraw
from mcp.types import ImageContent, TextContent
from pydantic import JsonValue

from core.backend import ToolInputError
from core.mcp_tools import TOOL_NAMES, notes
from core.mcp_tools.run_python import RobotSession, run_worker
from .backend import execute
from .geometry import measure_pixels
from .history import CAMERAS


def resolve(rows, i):
    if not -len(rows)<=i<len(rows):
        raise ToolInputError(f"Index {i} out of range for {len(rows)} retained frames")
    return i % len(rows)


def select(rows, indices, times, count):
    if not rows:
        raise ToolInputError("No frames for this phase")
    if sum(bool(x) for x in (indices,times,count))>1:
        raise ToolInputError("Choose indices, times_s or overview")
    if count:
        if not 1<=count<=32:
            raise ToolInputError("overview 1..32")
        indices = np.linspace(0,len(rows)-1,min(len(rows),count)).round().astype(int).tolist()
    if times:
        ts = np.array([r["timestamp_s"] for r in rows])
        indices = [int(np.argmin(abs(ts-t))) for t in times]
    if len(indices or [])>32:
        raise ToolInputError("At most 32 frames per sheet")
    return [resolve(rows,i) for i in indices or [-1]]


def render(history,phase,ids,cameras,crop,scale,depth,calibration):
    if not set(cameras)<=set(CAMERAS) or len(cameras)>2 or scale not in (1,2,3,4):
        raise ToolInputError("Use front/wrist and scale 1..4")
    frames, tiles = [], []
    key = "depth_m" if depth else "rgb"
    for i in ids:
        f = history.frame(phase,i,cameras,[key])
        cams = f.pop("cameras")
        frames.append(f)
        if calibration:
            f["calibration"] = {}
        for name,c in cams.items():
            a = c.pop(key)
            if calibration:
                f["calibration"][name] = c
            if crop is not None:
                x,y,u,v = crop
                if not (0<=x<u<=a.shape[1] and 0<=y<v<=a.shape[0]):
                    raise ToolInputError("Crop must fit original image")
                a = a[y:v,x:u]
            if depth:
                mask = np.isfinite(a)&(a>0)
                lo,hi = np.percentile(a[mask],[2,98]) if mask.any() else (0,1)
                a = np.where(mask,255*np.clip((hi-a)/max(hi-lo,1e-6),0,1),0).astype('uint8')
            tile = Image.fromarray(a).convert("RGB")
            if scale>1:
                tile = tile.resize((tile.width*scale,tile.height*scale),Image.Resampling.NEAREST)
            tiles.append((tile, f"{name} #{i} {f['timestamp_s']:.3f}s"))
    if not tiles:
        return frames,None
    w,h = max(t.width for t,_ in tiles), max(t.height for t,_ in tiles)+18
    cols = min(len(tiles),max(1,min(8,1536//w)),int(np.ceil(np.sqrt(len(tiles)))))
    if len(cameras)==2:
        cols = max(2,cols-cols%2)
    sheet = Image.new("RGB",(w*cols,h*((len(tiles)+cols-1)//cols)))
    draw = ImageDraw.Draw(sheet)
    for i,(tile,label) in enumerate(tiles):
        x,y = (i%cols)*w, (i//cols)*h
        draw.text((x+2,y+1),label)
        sheet.paste(tile,(x,y+18))
    stream = BytesIO()
    sheet.save(stream,format="PNG")
    return frames,ImageContent(type="image",mimeType="image/png",
                               data=base64.b64encode(stream.getvalue()).decode())


def register(mcp,episode,tools=TOOL_NAMES):
    if tuple(tools)!=TOOL_NAMES:
        raise ValueError("Plus requires the five native tools")
    b = episode.backend
    history = b.history
    scratch = {}
    lock = asyncio.Lock()

    def check():
        if b.ended:
            raise ToolInputError("Episode ended")

    @mcp.tool(structured_output=False)
    async def observe(cameras:list[str]|None=None, phase:str="exec",indices:list[int]|None=None,
                      times_s:list[float]|None=None,overview:int=0,crop:list[int]|None=None,
                      scale:int=1,depth:bool=False,include_calibration:bool=False):
        """Live status and labelled RGB contact sheet. Default latest exec, front and wrist.
        Set cameras=[] for state only. phase video or exec. Use retained indices (-1 last),
        nearest original times_s or overview=N uniformly spaced indices (max 32).
        crop=[left,top,right,bottom] exclusive, scale 1..4 (reduced to fit large sheets, actual scale in result). depth=true shows near bright.
        Per-frame calibration in original pixels. State at top is always current.
        """
        check()
        ids = select(history.rows[phase],indices,times_s,overview)
        views = list(CAMERAS) if cameras is None else cameras
        # Budget by actual crop area. Retain all requested instants.
        if views and 1 <= scale <= 4:
            h,w = history.blocks[phase][ids[0]][views[0]]["rgb"][2][:2]
            if crop is not None:
                left,top,right,bottom = crop
                w,h = right-left,bottom-top
            while scale > 1 and len(ids)*len(views)*w*h*scale**2 > 64*256**2:
                scale -= 1
        frames,image = render(history,phase,ids,views,crop,scale,depth,include_calibration)
        data = dict(b.status(),frames=frames,crop=crop,scale=scale)
        return [TextContent(type="text",text=json.dumps(data))]+([image] if image else [])

    @mcp.tool()
    async def measure(pixels:list[list[float]],camera:str="front",phase:str="exec",
                      index:int=-1,plane_z:float|None=None,radius:int=0)->dict:
        """Backproject original [u,v] pixels with that frame's depth or a world plane_z (m).
        Optional radius in pixels gives nearby surface median XYZ and height percentiles."""
        check()
        i = resolve(history.rows[phase],index)
        f = history.frame(phase,i,[camera],["depth_m"])
        return dict(index=i,timestamp_s=f["timestamp_s"],points=measure_pixels(
            f["cameras"][camera],pixels,plane_z,radius))

    @mcp.tool()
    async def execute_actions(actions:list[list[float]],intermediate_steps:list[int]|None=None,
                              repeat_last:int=0,smooth:bool=True,max_position_error_m:float|None=None,
                              min_width:float|None=None,max_width:float|None=None,min_joint4:float|None=None)->dict:
        """Absolute native [x,y,z,roll,pitch,yaw,grip] in m, extrinsic xyz rad, -1 closed to +1 open.
        intermediate_steps gives total ticks per segment including endpoint (default one).
        Start at measured pose, shortest rotation, ease unless smooth=false. Grip applied throughout
        each segment. Optional pause when position error exceeds limit or mean measured finger
        width (m) leaves bounds. min_joint4 pauses at or below that joint angle (rad). Up to 320 ticks. [] permanently stops this episode."""
        if lock.locked():
            raise ToolInputError("Another script is running")
        return execute(episode,actions,intermediate_steps,repeat_last,smooth,
                       max_position_error_m,min_width,max_width,min_joint4)

    notes.register(mcp,episode)

    @mcp.tool()
    async def run_python(code:str,inputs:JsonValue=None,mode:Literal["control","compute"]="control")->dict:
        """Fresh isolated Python. Set result or define main(inputs, robot) returning JSON.
        Globals np, ndi (scipy.ndimage), math, world(c,uv,z=None), project(c,xyz), cloud(c), q7(x,y,yaw) estimates joint 7 for vertical approach.
        In control mode r=robot. r.state(), r.series(phase='video',start=0,end=None,stride=1),
        r.frame(phase='exec',index=-1,cameras=('front','wrist'),fields=('rgb','depth_m')),
        r.cam(name='front',phase='exec',index=-1,fields=('rgb','depth_m')) returns a camera dict.
        r.measure(pixels,...), r.execute_actions(actions,...), r.move(a,n=1,hold=0,**limits),
        r.save(key,json_value), r.load(key). Print diagnostics. Max 320 ticks combined, 110s.
        Compute mode has no robot, main(inputs). No files, network or subprocesses."""
        check()
        if lock.locked():
            raise ToolInputError("Another script is running")
        async with lock:
            session = RobotSession(mcp,episode)
            session.deadline = min(time.monotonic()+110,b.deadline,b.progress)
            async def frame(phase,index,cameras,fields):
                check()
                if len(cameras)>2 or len(fields)>2:
                    raise ToolInputError("Use up to two cameras and fields")
                f = history.frame(phase,resolve(history.rows[phase],index),cameras,fields)
                for c in f["cameras"].values():
                    for name in set(fields):
                        a = c[name]
                        c[name] = dict(data=base64.b64encode(a.tobytes()).decode(),
                                       dtype=a.dtype.str,shape=a.shape)
                return f

            async def series(phase,start,end,stride):
                check()
                return history.rows[phase][start:end:stride]

            async def state():
                return b.status()

            async def act(actions,intermediate_steps=None,repeat_last=0,smooth=True,
                          max_position_error_m=None,min_width=None,max_width=None,min_joint4=None):
                return execute(episode,actions,intermediate_steps,repeat_last,smooth,
                               max_position_error_m,min_width,max_width,min_joint4,session=session)

            async def save(key,value):
                check()
                if not isinstance(key,str) or len(json.dumps({**scratch,key:value},allow_nan=False))>1_000_000:
                    raise ToolInputError("Use string key and under 1 MB total JSON memory")
                scratch[key] = value
                return True

            async def load(key):
                check()
                return scratch.get(key)

            methods = dict(state=state,series=series,frame=frame,execute_actions=act,
                           measure=measure,save=save,load=load) if mode=="control" else {}
            # No platform descriptors, paths, user env or credentials passed to the worker.
            command = [sys.executable,"-I","-B","-u",str(Path(__file__).with_name("worker.py").resolve())]
            env = {"OPENBLAS_NUM_THREADS":"1","OMP_NUM_THREADS":"1","MKL_NUM_THREADS":"1"}
            try:
                answer = await run_worker(session,dict(code=code,inputs=inputs,mode=mode),methods,
                                          command=command,env=env,ended=lambda:b.ended)
            except Exception as exc:
                answer = dict(status="error",error=str(exc),executed_steps=session.executed_steps)
            answer["live"] = b.status()
            answer["ended"] = b.ended
            return answer
