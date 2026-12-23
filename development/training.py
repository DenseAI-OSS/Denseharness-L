"""Trusted local Docker bridge for the official benchmark_io study."""

import os, contextlib, json, re, select, socketserver, sqlite3, subprocess

from study import TASKS, check_host, dump, filehash, newfile, read, require
from gateway import validate


def container(bench, gpu=None):
    args = [
        "timeout",
        "-k",
        "10",
        "1950",
        "docker",
        "run",
        "--rm",
        "-i",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--read-only",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "384",
        "--memory",
        "20g",
        "--shm-size",
        "1g",
        "--tmpfs",
        "/tmp:rw,size=4g",
        "-e",
        "HOME=/tmp",
        "-e",
        "OMP_NUM_THREADS=1",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-v",
        f"{bench}:/benchmark:ro",
        "-w",
        "/benchmark",
        "--entrypoint",
        "/app/.venv/bin/python",
    ]
    if gpu is None:
        return args + ["-e", "NVIDIA_VISIBLE_DEVICES=void"]
    require(gpu.isdigit(), "one GPU index required")

    def query(q):
        return subprocess.check_output(
            ["nvidia-smi", "-i", gpu, q, "--format=csv,noheader,nounits"], text=True
        ).strip()

    require(
        int(query("--query-gpu=memory.used")) <= 50
        and not query("--query-compute-apps=pid"),
        "GPU busy",
    )
    return args + [
        "--gpus",
        "device=" + gpu,
        "-e",
        "CUDA_VISIBLE_DEVICES=0",
        "-e",
        "NVIDIA_DRIVER_CAPABILITIES=all",
        "-v",
        "/etc/vulkan/icd.d/nvidia_icd.json:/etc/vulkan/icd.d/nvidia_icd.json:ro",
        "-v",
        "/usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro",
    ]


def prepare(run, args, plan):
    bench = check_host(args, plan)
    host = run / "simulator"
    host.mkdir()  # Never replace or reinitialize an existing ledger.
    (run / "receipts").mkdir()
    cmd = container(bench) + [
        "-e",
        "PYTHONPATH=/benchmark/src:/benchmark/scripts/plus_eval",
        "-v",
        f"{host}:/run-local:rw",
        plan["image"],
        "-B",
        "-m",
        "benchmark_io.prepare",
        "--root",
        "/run-local/study",
        "--method",
        "Denseharness-L",
        "--setting",
        "hybrid",
        "--budget",
        "10",
    ]
    with (run / "prepare.log").open("xb") as fp:
        subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=fp,
            stderr=subprocess.STDOUT,
            check=True,
        )
    study = host / "study/study.json"
    info = read(study)
    require(
        info["budget"] == 10
        and info["method"] == "Denseharness-L"
        and info["setting"] in ("demo&interaction", "hybrid", "Hybrid")
        and set(info["records"]) == TASKS,
        "study mismatch",
    )
    newfile(
        run / "grant.json",
        dump(dict(scope="training-only", study_sha256=filehash(study))),
    )
    require(not any(reconcile(run, plan)["counts"].values()), "nonempty study")


def reconcile(run, plan):
    study = run / "simulator/study"
    require(
        read(run / "grant.json")["study_sha256"] == filehash(study / "study.json"),
        "study changed",
    )
    counts = dict.fromkeys(sorted(TASKS), 0)
    with contextlib.closing(
        sqlite3.connect((study / "attempts.sqlite3").as_uri() + "?mode=ro", uri=True)
    ) as db:
        counts.update(db.execute("SELECT task,count(*) FROM attempts GROUP BY task"))
        require(
            not db.execute(
                "SELECT 1 FROM attempts WHERE ended IS NULL LIMIT 1"
            ).fetchone(),
            "unresolved attempt",
        )
    require(
        counts.keys() == TASKS
        and all(
            0 <= n <= 10 and (not n or t in plan["tasks"]) for t, n in counts.items()
        ),
        "budget or task violation",
    )
    rows = {}
    locks = {t + ".lock" for t in plan["tasks"]}
    for d in (run / "receipts").iterdir():
        if (
            d.name in locks
            and d.is_file()
            and not d.is_symlink()
            and d.stat().st_size == 0
        ):
            continue
        require(
            d.is_dir() and re.fullmatch("[a-f0-9]{32}", d.name), "unrecognized receipt"
        )
        row = read(d / "before.json")
        require(
            read(d / "accounted.json")["count"] == row["ordinal"]
            and read(d / "closed.json")["started"] is True,
            "unresolved receipt",
        )
        rev = row["revision"]
        require(
            re.fullmatch("[0-9a-f]{64}", rev)
            and filehash(run / "engine/evidence/revisions" / (rev + ".json")) == rev,
            "unbound revision",
        )
        feedback = read(run / "engine/feedback" / d.name / "summary.json")
        require(
            feedback["id"] == d.name
            and feedback["split"] == "train"
            and all(row[k] == feedback[k] for k in ["task", "seed", "revision"]),
            "feedback mismatch",
        )
        rows[d.name] = row
    require(
        set(rows) == {p.name for p in (run / "engine/feedback").iterdir()}
        and sum(counts.values()) == len(rows),
        "unreconciled starts",
    )
    for t, n in counts.items():
        require(
            sorted(r["ordinal"] for r in rows.values() if r["task"] == t)
            == list(range(1, n + 1)),
            "missing or duplicate receipt",
        )
    return dict(counts=counts, rows=rows)


class Service:
    def __init__(self, run, args, plan):
        self.run = run
        self.plan = plan
        self.bench = check_host(args, plan)
        self.gpu = args.gpu
        self.failed = False

    def command(self, request):
        op = request["op"]
        require(
            not self.failed and not (self.run / "FROZEN").exists(), "training closed"
        )
        require(
            op in ("status", "reset") and request["task"] in self.plan["tasks"],
            "task outside selected subset",
        )
        require(
            re.fullmatch("[0-9a-f]{32}", request["ticket"])
            and re.fullmatch("[0-9a-f]{64}", request["revision"]),
            "invalid binding",
        )
        rev = self.run / "engine/evidence/revisions" / (request["revision"] + ".json")
        require(filehash(rev) == request["revision"], "unknown revision")
        cmd = container(self.bench, self.gpu if op == "reset" else None)
        for name, to, mode in [
            ("engine/service", "/bridge", "ro"),
            ("grant.json", "/grant.json", "ro"),
            ("simulator/study", "/run-local/study", "rw"),
            ("receipts", "/receipts", "rw"),
        ]:
            cmd += ["-v", f"{self.run / name}:{to}:{mode}"]
        return cmd + [
            "-e",
            "PYTHONPATH=/benchmark/src:/benchmark/scripts/plus_eval",
            self.plan["image"],
            "-Bu",
            "/bridge/controller.py",
        ]


class Uplink(socketserver.StreamRequestHandler):
    # Never prefetch subsequent request bytes from the local socket.
    rbufsize = 0

    def handle(self):
        server = self.server
        backend = server.backend
        self.request.settimeout(660)
        line = self.rfile.readline(8192)
        require(line.endswith(b"\n"), "short request")
        q = json.loads(line)
        validate({k: v for k, v in q.items() if k not in ("revision", "ticket")})
        with server.command_lock:
            cmd = backend.command(q)
            server.journal.add(
                "training_open", op=q["op"], ticket=q["ticket"], revision=q["revision"]
            )
            with (backend.run / "simulator.log").open("ab") as err:
                with subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=err,
                    bufsize=0,
                ) as proc:
                    try:
                        proc.stdin.write(line)
                        while True:
                            ready = select.select(
                                [self.request, proc.stdout], [], [], 660
                            )[0]
                            if not ready:
                                break
                            if self.request in ready:
                                data = self.request.recv(4096)
                                if not data:
                                    break
                                proc.stdin.write(data)
                            if proc.stdout in ready:
                                data = proc.stdout.read(262144)
                                if not data:
                                    break
                                self.request.sendall(data)
                    finally:
                        proc.stdin.close()
                        try:
                            proc.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            proc.terminate()
                            proc.wait()
                        server.journal.add(
                            "training_exit", ticket=q["ticket"], rc=proc.returncode
                        )
                        if proc.returncode:
                            backend.failed = True
