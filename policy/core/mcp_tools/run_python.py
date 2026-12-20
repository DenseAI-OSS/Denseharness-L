"""Run Python in an isolated process with access to the episode's public tools."""

import asyncio
import base64
import json
import sys
import time
from contextlib import suppress
from pathlib import Path
from threading import Event
from typing import Literal

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import JsonValue, TypeAdapter

from ..episode import ToolInputError
from ._python_worker import MAX_MESSAGE_BYTES, encode_message
from .execute_actions import ActionBatch, apply_actions
from .observe import read_observation


TIME_LIMIT_S = 60
STEP_LIMIT = 128
MAX_LOG_BYTES = 8192
CAMERAS = TypeAdapter(list[str] | None)


def worker_command(worker_prefix=None, shared_site=None):
    prefix = worker_prefix or Path(sys.prefix)
    venv_config = prefix / "pyvenv.cfg"
    venv_mount = ["--ro-bind", str(venv_config), "/runtime/pyvenv.cfg"] if venv_config.is_file() else []
    shared_mount = ["--ro-bind", str(shared_site), str(shared_site)] if shared_site else []
    worker = Path(__file__).with_name("_python_worker.py").resolve()
    return [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--symlink", "usr/bin", "/bin", "--ro-bind", str(prefix / "bin"), "/runtime/bin",
        "--ro-bind", str(prefix / "lib"), "/runtime/lib", "--ro-bind", str(worker), "/worker.py",
        *venv_mount, *shared_mount, "--dev", "/dev", "--dir", "/work", "--remount-ro", "/", "--chdir", "/work",
        "--setenv", "OPENBLAS_NUM_THREADS", "1", "--setenv", "OMP_NUM_THREADS", "1",
        "--setenv", "OPENCV_FOR_THREADS_NUM", "1",
        "/runtime/bin/python", "-I", "-B", "-u", "/worker.py",
    ]


class RobotSession:
    def __init__(self, mcp, episode):
        self.mcp = mcp
        self.episode = episode
        deadline = time.monotonic() + TIME_LIMIT_S
        self.deadline = min(deadline, episode.deadline) if episode.deadline is not None else deadline
        self.cancelled = Event()
        self.executed_steps = 0
        self.pending = None

    def should_stop(self):
        return self.cancelled.is_set() or time.monotonic() >= self.deadline

    async def observe(self, cameras=None, include_calibration=False):
        cameras = CAMERAS.validate_python(cameras) or []
        if not isinstance(include_calibration, bool):
            raise ToolInputError("include_calibration must be a boolean.")
        data, frames = await asyncio.wrap_future(
            self.episode.request(read_observation, self.episode, cameras, include_calibration)
        )
        data["images"] = {
            name: {"shape": frame.shape, "dtype": frame.dtype.str, "data": base64.b64encode(frame.tobytes()).decode()}
            for name, frame in zip(cameras, frames, strict=True)
        }
        return data

    async def _call_json_tool(self, name, arguments):
        response = await self.mcp.call_tool(name, arguments)
        content = response[0] if isinstance(response, tuple) else response
        return json.loads(content[0].text)

    async def measure(self, **arguments):
        return await self._call_json_tool("measure", arguments)

    async def execute_actions(self, **arguments):
        batch = ActionBatch.model_validate(arguments)
        future = self.episode.request(self._apply_actions, batch)
        reply = asyncio.wrap_future(future)
        self.pending = (future, reply)
        try:
            return await asyncio.shield(reply)
        finally:
            if reply.done():
                self.pending = None

    def _apply_actions(self, batch):
        start = self.episode.step_count
        try:
            return apply_actions(
                self.episode, batch,
                step_limit=STEP_LIMIT - self.executed_steps,
                should_stop=self.should_stop,
            )
        finally:
            self.executed_steps += self.episode.step_count - start

    async def stop(self):
        self.cancelled.set()
        if self.pending is not None:
            future, reply = self.pending
            if not future.cancel():
                with suppress(Exception):
                    await asyncio.shield(reply)


async def read_log(stream, log):
    while data := await stream.read(4096):
        log.extend(data[:MAX_LOG_BYTES - len(log)])


async def exchange(worker, job, methods, *, ended=None):
    worker.stdin.write(encode_message(job))
    await worker.stdin.drain()
    while raw := await worker.stdout.readline():
        message = json.loads(raw)
        if not isinstance(message, dict):
            raise ValueError("Invalid Python worker message.")
        if "error" in message:
            return {"status": "error", "error": str(message["error"])[:2048]}
        if "result" in message:
            return {"status": "ok", "result": message["result"]}
        try:
            name, arguments = message.get("method"), message.get("arguments")
            if not isinstance(name, str) or name not in methods or not isinstance(arguments, dict):
                raise ValueError("Robot method unavailable or arguments invalid.")
            value = await methods[name](**arguments)
            if ended is not None and ended():
                return {"status": "ended", "result": value}
            data = encode_message({"result": value})
        except (TypeError, ValueError, ToolError) as error:
            data = encode_message({"error": str(error)[:2048]})
        worker.stdin.write(data)
        await worker.stdin.drain()
    return {"status": "error", "error": "The isolated Python worker exited without returning a result."}


async def run_worker(session, job, methods, *, worker_prefix=None, shared_site=None, command=None, env=None, ended=None):
    worker = None
    log = bytearray()
    try:
        async with asyncio.timeout(session.deadline - time.monotonic()):
            worker = await asyncio.create_subprocess_exec(
                *(command or worker_command(worker_prefix, shared_site)), env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, limit=MAX_MESSAGE_BYTES,
            )
            log_reader = asyncio.create_task(read_log(worker.stderr, log))
            response = await exchange(worker, job, methods, ended=ended)
    except TimeoutError:
        response = {"status": "timeout", "error": "Python execution reached its time limit."}
    except (OSError, ValueError) as error:
        response = {"status": "error", "error": str(error)[:2048]}
    finally:
        session.cancelled.set()
        if worker is not None:
            with suppress(ProcessLookupError):
                worker.kill()
            # Drain both pipes before waiting for the transport to close.
            while await worker.stdout.read(8192):
                pass
            await log_reader
            await worker.wait()
        await session.stop()
    return {
        **response, "log": log.decode(errors="replace"),
        "executed_steps": session.executed_steps, "ended": session.episode.ended,
    }


def register(mcp, episode, *, worker_prefix=None, shared_site=None):
    lock = asyncio.Lock()

    @mcp.tool()
    async def run_python(
        code: str, inputs: JsonValue = None, mode: Literal["compute", "control"] = "control",
    ) -> dict:
        """Run isolated Python for computation or closed-loop robot control.

        Return a JSON value from main. In compute mode, define main(inputs). It receives
        only the supplied data, and direct MCP actions can run while it computes.
        In control mode (the default), define main(inputs, robot). Direct MCP action
        requests are rejected until the script returns. For example:
        def main(inputs, robot):
            observation = robot.observe(["cam_head"])
            return {"shape": list(observation["images"]["cam_head"].shape)}

        robot.observe(cameras=None, include_calibration=False) returns current state and RGB NumPy images.
        Set include_calibration=True for pixel intrinsics and camera poses from that capture.
        When the measure tool is enabled, robot.measure(capture_id, wrist_camera, head_uv, wrist_uv)
        uses the current capture.
        robot.execute_actions(actions, action_type="ee" or "joint", ...) shares the
        native execute_actions options and result. Specify action_type for each nonempty
        batch. The same optional feedback limits apply.
        One call can use up to 60 seconds. Control mode also has a limit of 128 action
        steps, including repeats and interpolation. The episode's limits still apply.
        """
        if lock.locked():
            raise ToolInputError("A Python script is already running in this episode.")
        async with lock:
            if episode.ended:
                raise ToolInputError("The episode has ended.")
            session = RobotSession(mcp, episode)
            episode.python_control_active = mode == "control"
            try:
                methods = {}
                if episode.python_control_active:
                    enabled = {tool.name for tool in await mcp.list_tools()}
                    methods = {
                        name: getattr(session, name)
                        for name in ("observe", "measure", "execute_actions") if name in enabled
                    }
                return await run_worker(session, {"code": code, "inputs": inputs, "mode": mode},
                                        methods, worker_prefix=worker_prefix, shared_site=shared_site)
            finally:
                episode.python_control_active = False
