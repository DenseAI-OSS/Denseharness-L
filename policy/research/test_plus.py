"""No simulator or model calls. Exercise the actual MCP binding and isolated worker."""
import asyncio
import json
import numpy as np
import pytest

from platforms.plus.backend import PlusBackend, trajectory, execute, ToolInputError
from platforms.plus.entry import run_episode, build, assets
from platforms.plus.geometry import world, project, cloud
from platforms.plus.history import History
from core.episode import Episode
from core.mcp_tools import TOOL_NAMES


def frame(i,phase="exec"):
    c = dict(rgb=np.full((8,8,3),i%256,np.uint8),depth_m=np.full((8,8),.4+i*.0001),
             intrinsics=np.array([[8,0,4],[0,8,4],[0,0,1]]),
             camera_to_world=np.diag([1.,-1.,-1.,1.]))
    return dict(phase=phase,timestamp_s=i/20,eef_state=[0,0,.3,-np.pi,0,0],
                joint_state=[0]*7,gripper_state=[.04,.04],cameras={"front":c,"wrist":c})


def packet(i=0,**kw):
    return dict(goal="fixture",control_step=i,max_control_steps=450,
                terminated=False,truncated=False,success=False,frames=[frame(i)])|kw


A = [0,0,.2,np.pi,0,0,-1]


def test_history():
    h = History()
    h.ingest(packet(frames=[frame(i,"video") for i in range(1023)]+[frame(0)]), True)
    assert [r["timestamp_s"] for r in h.rows["video"]]==[i/20 for i in range(0,1023,2)]
    for i in range(1,535):
        h.ingest(packet(i))
    assert len(h.rows["exec"])==535
    for phase,i,j in [("exec",531,531),("video",0,0),("video",511,1022)]:
        for name,c in h.frame(phase,i)["cameras"].items():
            for k,a in c.items():
                np.testing.assert_array_equal(a,frame(j)["cameras"][name][k])
    h.close()


def test_geometry():
    c=frame(0)["cameras"]["front"]
    uv=[[0,4],[2,3],[6,2]]
    np.testing.assert_allclose(project(c,world(c,uv)),uv,atol=1e-7)
    np.testing.assert_allclose(world(c,uv,z=-.4),world(c,uv))
    np.testing.assert_allclose(cloud(c)[3,2],world(c,[2,3]))


def test_interpolation():
    p=trajectory(frame(0)["eef_state"],[A],[10],4,True)
    assert len(p)==14 and p[-5:]==[A]*5
    assert all(abs(abs(a[3])-np.pi)<1e-6 and a[6]==-1 for a in p)
    assert p[4][2]==pytest.approx(.25)


def test_guardrails():
    calls=[]
    def send(a):
        calls.append(a)
        return packet(len(calls))
    b=PlusBackend(packet(),send)
    e=Episode(b)
    for bad in [A[:-1],[0]*6+[2],[np.nan]*7]:
        with pytest.raises(ValueError):
            execute(e,[A,bad])
    with pytest.raises(ValueError):
        execute(e,[A],[321])
    assert not calls
    q=execute(e,[A],[20],max_position_error_m=.02)
    assert q["pause"] and 0<len(calls)<20
    assert execute(e,[])["ended"]
    with pytest.raises(ToolInputError):
        execute(e,[A])
    b.history.close()


@pytest.mark.parametrize("stop",["terminated","truncated","success","lost","repeated","limit","missing"])
def test_stop(stop):
    calls=[]
    def send(a):
        calls.append(a)
        if stop=="lost":
            raise OSError("transport")
        if stop=="repeated":
            return packet(0)
        if stop=="limit":
            return packet(1,max_control_steps=1)
        if stop=="missing":
            return {}
        return packet(1,**{stop:True})
    b=PlusBackend(packet(),send)
    e=Episode(b)
    if stop=="lost":
        with pytest.raises(OSError):
            execute(e,[A],[10])
    else:
        assert execute(e,[A],[10])["ended"]
    with pytest.raises(ToolInputError):
        execute(e,[A])
    assert len(calls)==1
    b.history.close()


@pytest.mark.parametrize("first,last",[(None,600),(10,190),(599,720)])
def test_wall(first,last):
    clock=[0]
    b=PlusBackend(packet(),lambda a:packet(1),now=lambda:clock[0])
    if first:
        clock[0]=first
        execute(Episode(b),[A])
    clock[0]=last-.01
    assert not b.status()["ended"]
    clock[0]=last
    assert b.ended
    b.history.close()


def test_mcp():
    calls=[]
    def send(a):
        calls.append(a)
        return packet(len(calls),terminated=len(calls)==5)
    def driver(mcp,prompt,model,model_reasoning_effort,ended):
        assert model=="gpt-6.3-astra" and model_reasoning_effort=="high"
        assert "512" in prompt and not ended()
        async def tool(name,**kw):
            content=await mcp.call_tool(name,kw)
            return json.loads(content[0].text)
        async def run():
            assert set(t.name for t in await mcp.list_tools())==set(TOOL_NAMES)
            assert (await tool("notes"))["notes"]==[]
            await tool("notes",text="progress")
            a=await mcp.call_tool("observe",dict(phase="video",overview=2,scale=2,crop=[0,0,6,6]))
            assert a[1].type=="image"
            assert (await tool("observe",cameras=[],phase="video",times_s=[.051]))["frames"][0]["index"]==1
            assert (await tool("measure",pixels=[[1,2]],radius=1))["points"][0]["xyz"][2]==-.4
            q=await tool("run_python",code="""
from scipy.optimize import linear_sum_assignment
from scipy.spatial.transform import Rotation
tmp=123
assert r.load('x') is None
assert len(r.series())==2
assert r.frame('video',1)['cameras']['front']['rgb'][0,0,0]==1
assert cloud(r.cam())[0,0,2]==-.4
assert r.measure([[1,2]])['points'][0]['xyz'][2]==-.4
r.save('x',np.arange(3))
print('ok')
result=r.move(inputs,2)
""",inputs=A)
            assert q["status"]=="ok" and q["executed_steps"]==2, q
            q=await tool("run_python",code="""
assert 'tmp' not in globals()
assert r.load('x')==[0,1,2]
assert len(r.series('exec'))==3
assert r.state()['control_step']==2
result=ndi.label(np.eye(4))[1]
""")
            assert q["result"]==4,q
            assert (await tool("execute_actions",actions=[A],intermediate_steps=[10]))["ended"]
            assert ended()
        asyncio.run(run())
    out=run_episode(packet(frames=[frame(0,"video"),frame(1,"video"),frame(0)]),send,driver)
    assert out["terminated"] and len(calls)==5
    def next_session(mcp,**kwargs):
        n=asyncio.run(mcp.call_tool("notes",{}))
        assert json.loads(n[0].text)=={"notes":[]}
        q=asyncio.run(mcp.call_tool("run_python",dict(code="result=[r.load('x'),len(r.series())]")))
        assert json.loads(q[0].text)["result"]==[None,0]
    run_episode(packet(),send,next_session)


def test_python_cap():
    calls=[]
    def send(a):
        calls.append(a)
        return packet(len(calls))
    def driver(mcp,**kwargs):
        code="r.move(inputs,319)\nr.move(inputs,2)"
        q=asyncio.run(mcp.call_tool("run_python",dict(code=code,inputs=A)))
        data=json.loads(q[0].text)
        assert data["executed_steps"]==319 and "320" in data["error"],data
    run_episode(packet(),send,driver)
    assert len(calls)==319


def test_no_send_after_loss_in_python():
    sent=[]
    def send(a):
        sent.append(a)
        raise OSError("uncertain transmission")
    def driver(mcp,**kwargs):
        q=asyncio.run(mcp.call_tool("run_python",dict(code="r.move(inputs,3)",inputs=A)))
        d=json.loads(q[0].text)
        assert d["ended"] and d["status"]=="error"
    out=run_episode(packet(),send,driver)
    assert len(sent)==1 and "uncertain" in out["stop"]


def test_nonuniform_video_timestamps():
    from platforms.plus.history import sample
    ts=np.linspace(1,20,1500)**2
    ids=sample([dict(timestamp_s=t) for t in ts])
    assert ids[0]==0 and ids[-1]==len(ts)-1 and len(ids)<=512
    expected=np.linspace(ts[0],ts[-1],512)
    assert max(min(abs(ts[ids]-t)) for t in expected)<max(np.diff(ts))


def test_terminal_interrupts_script():
    def driver(mcp,**kwargs):
        code="r.move(inputs,5)\nraise RuntimeError('continued')"
        q=asyncio.run(mcp.call_tool("run_python",dict(code=code,inputs=A)))
        d=json.loads(q[0].text)
        assert d["status"]=="ended" and d["executed_steps"]==1,d
    out=run_episode(packet(),lambda a:packet(1,terminated=True,success=True),driver)
    assert out["success"]


def test_wrist():
    from platforms.plus.geometry import q7
    x,y,w = -.44,.194,-.89
    assert q7(x,y,w)>2.6
    assert abs(q7(x,y,w+np.pi))<1.
    assert np.allclose(q7(x,y,w+2*np.pi),q7(x,y,w))


def test_json_lines(monkeypatch,capsys):
    import io,sys
    from episode import drive
    requests = [dict(name="observe",arguments=dict(indices=[0]*8,scale=4,crop=[0,0,6,6])),
                dict(name="run_python",arguments=dict(code="result=q7(0,0,0)")),
                dict(name="execute_actions",arguments=dict(actions=[A])),
                dict(name="execute_actions",arguments=dict(actions=[A]))]
    monkeypatch.setattr(sys,'stdin',io.StringIO(''.join(json.dumps(v)+'\n' for v in requests)))
    sent=[]
    def send(a):
        sent.append(a)
        return packet(1,terminated=True)
    run_episode(packet(),send,drive)
    intro,obs,py,act = map(json.loads,capsys.readouterr().out.splitlines())
    assert {t['name'] for t in intro['tools']}==set(TOOL_NAMES)
    assert obs['content'][1]['type']=='image'
    assert json.loads(obs['content'][0]['text'])['scale']==4
    assert json.loads(py['content'][0]['text'])['result']==pytest.approx(np.pi/4)
    assert json.loads(act['content'][0]['text'])['ended'] and len(sent)==1


def test_shaft_orientation():
    from platforms.plus.geometry import shaft
    from scipy.spatial.transform import Rotation
    # Known cylinder radius and tilt, sampled with a synthetic depth grid.
    from unittest.mock import patch
    t,h = np.meshgrid(np.linspace(0,2*np.pi,60),np.linspace(.02,.09,30))
    rot = Rotation.from_euler('xy',[-.23,.12])
    p = rot.apply(np.c_[.008*np.cos(t.ravel()),.008*np.sin(t.ravel()),h.ravel()])
    base = np.array([np.pi,0.,0.])
    with patch("platforms.plus.geometry.cloud",return_value=p.reshape(30,60,3)):
        f = shaft({},np.r_[np.zeros(3),base])
    R = Rotation.from_euler('xyz',f['upright_rpy'])*Rotation.from_euler('xyz',base).inv()
    np.testing.assert_allclose((R*rot).apply([0,0,1]),[0,0,1],atol=1e-5)


def test_joint_pause():
    calls=[]
    def send(a):
        calls.append(a)
        f=frame(len(calls))
        f['joint_state'][3]=-3.01-.02*len(calls)
        return packet(len(calls),frames=[f])
    def drive(mcp,**kw):
        code="result=r.move(inputs,10,min_joint4=-3.063)"
        q=asyncio.run(mcp.call_tool('run_python',dict(code=code,inputs=A)))
        d=json.loads(q[0].text)
        assert d['result']['pause']=='joint 4' and len(calls)==3
        q=asyncio.run(mcp.call_tool('execute_actions',dict(actions=[A],min_joint4=-3.063)))
        assert json.loads(q[0].text)['pause']=='joint 4' and len(calls)==4
    run_episode(packet(),send,drive)
