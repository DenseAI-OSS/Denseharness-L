"""Run one episode on the caller's platform thread."""

import json
import socket
import subprocess
import time
from contextlib import contextmanager, nullcontext
from multiprocessing.connection import Connection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from .agent import select_agent
from .backend import StepResult, ToolInputError
from .checks import resolve_check_limits
from .deployment import Deployment, site_packages, within
from .environment import runtime_env
from .hosts.codex import CodexHost


def relay_mcp_output(stream, log):
    for line in stream:
        log.write(line)
        log.flush()
        if line.startswith("[CodexMCP] "):
            print(line, end="", flush=True)


@contextmanager
def start_mcp(deployment, platform, backend, log_path, *, mcp_tools, checks):
    shared = deployment.shared_python(deployment.closure(platform))
    shared_site = site_packages(deployment.component_interpreter(shared[0])) if shared else None
    worker_prefix = deployment.interpreter(platform).parents[1]
    settings = {name: getattr(backend, name) for name in (
        "action_geometry", "action_dimensions", "home_joint_targets", "cameras",
        "completion_mode", "clock", "remaining_steps", "ended",
    )}
    automatic_ee_steps = callable(getattr(backend, "ee_step_counts", None))
    # This descriptor is inherited only by the trusted MCP service.
    parent, child = socket.socketpair()
    with child, Connection(parent.detach()) as channel, log_path.open("w") as log:
        service = subprocess.Popen(
            [deployment.component_interpreter("mcp-runtime"), "-B", "-s", "-m", "core.mcp_service", str(child.fileno())],
            cwd=deployment.root, env=runtime_env(deployment, "mcp-runtime"), pass_fds=(child.fileno(),),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace",
        )
        child.close()
        output = Thread(target=relay_mcp_output, args=(service.stdout, log), daemon=True)
        output.start()
        try:
            try:
                channel.send((settings, worker_prefix, shared_site, automatic_ee_steps, mcp_tools, checks))
                if not channel.poll(10):
                    raise RuntimeError(f"The episode MCP endpoint did not start. See {log_path}")
                url, token, version = channel.recv()
            except (EOFError, OSError) as error:
                raise RuntimeError(f"The episode MCP endpoint did not start. See {log_path}") from error
            yield channel, url, token, version
        finally:
            channel.close()
            try:
                service.wait(timeout=5)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait()
            output.join()
            service.stdout.close()


def dispatch(channel, backend, method, arguments, should_stop):
    cancelled = False

    def stop_requested():
        nonlocal cancelled
        if not cancelled and channel.poll():
            try:
                cancelled = channel.recv() == ("cancel", ())
                if not cancelled:
                    raise RuntimeError("Unexpected MCP message during an action")
            except EOFError:
                cancelled = True
        return cancelled or should_stop()

    try:
        if method in ("observe", "ee_step_counts"):
            if should_stop():
                raise ToolInputError("The episode has ended.")
            value = getattr(backend, method)(*arguments)
        elif method == "step":
            value = StepResult() if stop_requested() else backend.step(*arguments, stop_requested)
        else:
            raise RuntimeError(f"Unknown MCP request: {method}")
    except ToolInputError as error:
        channel.send(("rejected", str(error), backend.remaining_steps, backend.ended))
    except Exception as error:
        try:
            channel.send(("fault", str(error), 0, True))
        except OSError:
            pass
        raise
    else:
        channel.send(("ok", value, backend.remaining_steps, backend.ended))


def supervise(channel, backend, process, deadline, error_path, mcp_log):
    def timed_out():
        return deadline is not None and time.monotonic() >= deadline

    def stopping():
        return process.poll() is not None or timed_out()

    while True:
        if channel.poll(0.05):
            try:
                method, arguments = channel.recv()
            except (EOFError, OSError) as error:
                raise RuntimeError(f"The episode MCP service exited. See {mcp_log}") from error
            if method == "finish":
                return arguments[0]
            if method != "cancel":
                dispatch(channel, backend, method, arguments, stopping)
        status = process.poll()
        if status is not None:
            if status != 0:
                raise RuntimeError(f"Codex exited with status {status}. See {error_path}")
            return "codex_exited_early"
        if timed_out():
            return "episode_timeout"


def write_run_report(run_dir, report):
    with TemporaryDirectory(prefix=".run-", dir=run_dir) as folder:
        draft = Path(folder) / "run.json"
        draft.write_text(json.dumps(report, indent=2) + "\n")
        draft.replace(run_dir / draft.name)


def run_episode(root, backend, run_dir, *, platform, config, record=None, host=None):
    deployment = Deployment(root)
    agent = config.get("agent", {})
    skills, mcp_tools, prompt_file = select_agent(
        deployment.platform(platform).path, agent,
    )
    checks = resolve_check_limits(config.get("checks", {}))
    host = host or CodexHost(root, agent=agent)
    host.preflight()
    run_dir = within(root, run_dir, description="run directory")
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "codex.jsonl"
    error_path = run_dir / "codex.stderr.log"
    mcp_log = run_dir / "mcp.log"
    scratch = within(root, ".runtime/work")
    scratch.mkdir(parents=True, exist_ok=True)
    report = {
        "config": config | {"agent": {"skills": list(skills), "mcp_tools": list(mcp_tools)}, "checks": checks},
        "session": {
            "platform": platform, "codex": host.version, "model": host.settings["model"],
            "model_reasoning_effort": host.settings["model_reasoning_effort"],
        },
        "result": {"termination": None},
    }
    reason = "aborted"
    try:
        with (
            TemporaryDirectory(prefix=f"{platform}-", dir=scratch) as temp,
            log_path.open("w") as log,
            error_path.open("w") as errors,
            start_mcp(deployment, platform, backend, mcp_log,
                      mcp_tools=mcp_tools, checks=checks) as (channel, url, token, version),
        ):
            report["session"]["mcp"] = version
            write_run_report(run_dir, report)
            with record() if record else nullcontext():
                timeout = config["timeout"]
                deadline = time.monotonic() + timeout if timeout else None
                channel.send(deadline)
                process = host.launch(Path(temp), url, token, log, errors, skills=skills, prompt_file=prompt_file)
                try:
                    print(f"[CodexMCP] Started Codex. Events: {log_path}", flush=True)
                    reason = supervise(channel, backend, process, deadline, error_path, mcp_log)
                finally:
                    host.stop(process)
    finally:
        report["result"]["termination"] = reason
        write_run_report(run_dir, report)
    return reason
