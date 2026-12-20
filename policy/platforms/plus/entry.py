"""The trusted operator supplies a synchronous driver for one fresh model session."""
from contextlib import contextmanager
from pathlib import Path
import signal
import time

from mcp.server.fastmcp.server import FastMCP, Settings
from core.agent import select_agent
from core.deployment import Deployment
from core.episode import Episode
from core.mcp_tools import register_tools
from .backend import PlusBackend
from .tools import register

ROOT = Path(__file__).resolve().parents[2]


class Expired(BaseException):
    pass


@contextmanager
def wall_clock():
    """One dedicated main-thread controller process per episode."""
    def expire(signum,frame):
        raise Expired()
    if signal.getitimer(signal.ITIMER_REAL)[0]:
        raise RuntimeError("Use a dedicated controller process with a free real timer")
    old = signal.signal(signal.SIGALRM,expire)
    try:
        yield lambda seconds: signal.setitimer(signal.ITIMER_REAL,max(.001,seconds))
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old)


def assets():
    dep = Deployment(ROOT)
    config = dep.config("plus")
    agent = config["agent"]
    skills,names,prompt = select_agent(dep.platform("plus").path,agent)
    instructions = [prompt.read_text()]
    instructions.extend((path/"SKILL.md").read_text() for path in skills.values())
    return dict(model=agent["model"],model_reasoning_effort=agent["model_reasoning_effort"],
                prompt="\n\n".join(instructions)),names


def build(backend,names):
    episode = Episode(backend)
    episode.platform_tools = register
    episode.deadline = backend.deadline
    Settings.model_rebuild()
    mcp = FastMCP("robot")
    register_tools(mcp,episode,tools=names)
    return episode,mcp


def run_episode(initial,step,drive):
    """initial is one reset packet. Caller owns close and all logging."""
    with wall_clock() as arm:
        arm(600)
        b = PlusBackend(initial,step)
        del initial
        ep = None
        def refresh():
            if b.reason is not None:
                # Retain the already armed deadline until the driver unwinds.
                return
            seconds = min(b.deadline,b.progress)-time.monotonic()
            arm(min(seconds,180) if b.pending else seconds)
        try:
            b.arm_timer = refresh
            refresh()
            spec,names = assets()
            ep,mcp = build(b,names)
            if not b.ended:
                drive(mcp=mcp,ended=lambda:b.ended,**spec)
            b.stop("driver returned")
        except Expired:
            b.stop("controller timeout")
        finally:
            if ep is not None:
                ep.close()
            out = b.status()
            b.history.close()
    return out


def train(task,seed,drive):
    """TRAIN operator only. One counted attempt. No driver or credential discovery."""
    import trainlab
    info = trainlab.status(task)
    if not info["enabled"] or seed not in info["training_seeds"]:
        raise ValueError("Training unavailable or seed outside training_seeds")
    try:
        with wall_clock() as arm:
            arm(600)
            initial = trainlab.reset(task,seed)
        return run_episode(initial,trainlab.step,drive)
    finally:
        with wall_clock() as arm:
            arm(180)
            trainlab.close()
