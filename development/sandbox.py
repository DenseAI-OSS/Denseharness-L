"""Outer sandbox. The developer's command sandbox and CLI host are nested inside it."""

from contextlib import ExitStack
from pathlib import Path
import json, subprocess, tempfile, time
from study import identity, require
from host import serve, Tunnel
from lab import base, ro, BINS


class Journal:
    def __init__(self, run):
        self.run = run
        self.path = run / "operator.jsonl"

    def add(self, event, **kw):
        with self.path.open("a") as fp:
            print(json.dumps(dict(ns=time.time_ns(), event=event, **kw)), file=fp)


def launch(run, config, action, backend=None):
    engine = run / "engine"
    journal = Journal(run)
    target = Path("/opt/review/study")
    cmd = {
        "check": ["trusted/control.py", "verify"],
        "offline": ["trusted/control.py", "offline"],
        "train": ["integration/train.py", "train"],
        "probe": ["integration/train.py", "fixture"],
        "audit": ["trusted/control.py", "integrity"],
        "smoke": ["integration/smoke.py"],
    }[action]
    with ExitStack() as ctx:
        tmp = Path(
            ctx.enter_context(tempfile.TemporaryDirectory(prefix="review-", dir="/tmp"))
        )
        b = [
            v
            for v in base()
            if v not in ("--disable-userns", "--assert-userns-disabled")
        ]
        for name in sorted(set(BINS + ["awk", "python3", "strace", "bwrap", "sh"])):
            f = Path("/usr/bin") / name
            if f.is_file() and not f.stat().st_mode & 0o6000:
                b += ro(f.resolve(), f)
        cert = "/etc/ssl/certs/ca-certificates.crt"
        b += ro(cert, cert) + [
            "--dir",
            str(target),
            "--dir",
            "/home/lab/.codex",
            "--dir",
            "/run/controlled",
            "--chdir",
            str(target),
        ]
        for k in (
            "trusted",
            "service",
            "integration",
            "plan.json",
            "DEVELOPER.md",
            "PROFILE.sha256",
            "DenseHarness-template",
            "inputs/docs",
            "inputs/runtime",
            "inputs/template",
            "work",
            "tmp",
            "feedback",
            "evidence",
        ):
            rw = (
                k in ("tmp", "evidence")
                or (k == "work" and action in ("check", "offline", "train"))
                or (k == "feedback" and action == "train")
            )
            b += ["--bind" if rw else "--ro-bind", str(engine / k), str(target / k)]
        for line in (engine / "evidence/setup/h5.sha256").read_text().splitlines():
            _, name = line.split()
            f = Path(config["demos"]) / name
            require(
                f.resolve() == f and f.is_file() and f.stat().st_nlink == 1,
                "invalid demo " + name,
            )
            b += ro(f, target / "inputs/verified" / name)
        if action in ("train", "offline", "probe"):
            ctx.enter_context(serve(tmp / "tls", Tunnel, journal, None))
            b += ro(identity(run), "/home/lab/.codex/auth.json") + ro(
                tmp / "tls", "/run/approved-tls"
            )
        if action == "train":
            from training import Uplink

            ctx.enter_context(serve(tmp / "train", Uplink, journal, backend))
            b += ro(tmp / "train", "/run/train-uplink")
        for k, v in dict(
            PATH="/usr/bin",
            HOME="/home/lab",
            LANG="C.UTF-8",
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
            PYTHONDONTWRITEBYTECODE="1",
        ).items():
            b += ["--setenv", k, v]
        journal.add("start", action=action, profile=config["profile"])
        result = subprocess.run(
            b + ["--", "/usr/bin/python3", "-EBs", *cmd],
            cwd="/",
            env={"PATH": "/usr/bin"},
            stdin=subprocess.DEVNULL,
        )
        journal.add("exit", action=action, rc=result.returncode)
        result.check_returncode()
