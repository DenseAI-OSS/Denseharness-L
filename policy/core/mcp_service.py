"""Run the common MCP server against the platform over a private connection."""

import importlib.metadata
import secrets
import socket
import sys
import time
from contextlib import contextmanager
from multiprocessing.connection import Connection
from pathlib import Path
from threading import Thread

import uvicorn
from mcp.server.fastmcp.server import FastMCP, Settings
from starlette.responses import Response

from .backend import ToolInputError
from .episode import Episode
from .mcp_tools import register_tools


class RemoteBackend:
    def __init__(self, channel, settings, *, automatic_ee_steps=False):
        self.channel = channel
        for name, value in settings.items():
            setattr(self, name, value)
        self.ee_step_counts = self._ee_step_counts if automatic_ee_steps else None

    def call(self, method, arguments, stop_requested=None):
        self.channel.send((method, arguments))
        cancelled = False
        while not self.channel.poll(0.02):
            if not cancelled and stop_requested is not None and stop_requested():
                self.channel.send(("cancel", ()))
                cancelled = True
        status, value, self.remaining_steps, self.ended = self.channel.recv()
        if status == "rejected":
            raise ToolInputError(value)
        if status == "fault":
            raise RuntimeError(value)
        return value

    def observe(self, cameras):
        return self.call("observe", (cameras,))

    def _ee_step_counts(self, current, actions):
        return self.call("ee_step_counts", (current, actions))

    def step(self, action_type, action, stop_requested):
        return self.call("step", (action_type, action), stop_requested)


@contextmanager
def serve_mcp(episode, *, mcp_tools, worker_prefix, shared_site):
    token = secrets.token_urlsafe(24)
    authorization = f"Bearer {token}".encode()
    Settings.model_rebuild()
    mcp = FastMCP("robot", stateless_http=True, json_response=True, log_level="WARNING")
    register_tools(mcp, episode, tools=mcp_tools, worker_prefix=worker_prefix, shared_site=shared_site)
    app = mcp.streamable_http_app()

    async def authenticated(scope, receive, send):
        credential = dict(scope.get("headers", ())).get(b"authorization", b"")
        if scope["type"] == "http" and not secrets.compare_digest(credential, authorization):
            await Response(status_code=401)(scope, receive, send)
            return
        await app(scope, receive, send)

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            authenticated, access_log=False, log_level="warning", timeout_graceful_shutdown=3,
        ))
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not worker.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("The episode MCP endpoint did not start")
                time.sleep(0.02)
            yield f"http://127.0.0.1:{port}/mcp", token
        finally:
            episode.close()
            server.should_exit = True
            worker.join(timeout=5)


def main(fd):
    with Connection(fd) as channel:
        settings, worker_prefix, shared_site, automatic_ee_steps, mcp_tools, checks = channel.recv()
        episode = Episode(RemoteBackend(channel, settings, automatic_ee_steps=automatic_ee_steps), checks=checks)
        with serve_mcp(episode, mcp_tools=mcp_tools, worker_prefix=Path(worker_prefix),
                       shared_site=Path(shared_site) if shared_site else None) as (url, token):
            channel.send((url, token, importlib.metadata.version("mcp")))
            try:
                episode.deadline = channel.recv()
                while not episode.ended and not episode.timed_out():
                    if channel.poll():
                        channel.recv()
                        raise RuntimeError("Unexpected message from the platform")
                    episode.run_request()
                if episode.finish_requested:
                    reason = "finished"
                elif not episode.ended:
                    reason = "episode_timeout"
                else:
                    reason = "evaluator_finished" if episode.backend.completion_mode == "evaluator" else "step_limit_reached"
                channel.send(("finish", (reason,)))
                # Keep the HTTP endpoint alive while the final tool reply is delivered.
                channel.recv()
            except EOFError:
                return


if __name__ == "__main__":
    main(int(sys.argv[1]))
