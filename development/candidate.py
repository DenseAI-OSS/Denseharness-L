"""Seal and test only the newly generated program, with no development mounts."""

import subprocess, shutil, time, json
from study import (
    require,
    newfile,
    check_host,
    identity,
    read,
    digest,
    dump,
    filehash,
    tree,
)
from training import container, reconcile


def last_revision(engine, expected):
    last = sorted((engine / "evidence/development").glob("*/events.jsonl"))[-1]
    with last.open() as fp:
        events = list(map(json.loads, fp))
    (admission,) = [e for e in events if e["event"] == "admission"]
    require(admission["mode"] == expected, "unexpected development stage")
    (handoff,) = [e for e in events if e["event"] == "handoff"]
    require(handoff["rc"] == 0, "incomplete handoff")
    return handoff["revision"]


def freeze(run, config):
    plan = config["plan"]
    ledger = reconcile(run, plan)
    require(
        all(ledger["counts"][t] > 0 for t in plan["tasks"]),
        "incomplete training coverage",
    )
    engine = run / "engine"
    rev = last_revision(engine, "train")
    source = engine / "evidence/revisions" / rev
    manifest = tree(source)
    require(
        digest(dump(manifest)) == rev and manifest == tree(engine / "work"),
        "workspace differs from selection",
    )
    chosen = read(source / "FINAL.json")
    require(
        chosen["complete"] is True
        and chosen["selected"] == "current"
        and "episode.py" in manifest
        and chosen["evidence"] in manifest
        and manifest[chosen["evidence"]][2] > 0,
        "missing final decision",
    )
    dest = run / "sealed"
    dest.mkdir()
    shutil.copytree(source, dest / "policy")
    require(tree(dest / "policy") == manifest, "unstable policy")
    newfile(dest / "ledger.json", dump(ledger))
    newfile(dest / "policy.json", dump(manifest))
    seal = dict(
        plan,
        revision=rev,
        profile=config["profile"],
        ledger=filehash(dest / "ledger.json"),
        configuration=filehash(run / "configuration.json"),
        sessions=filehash(engine / "evidence/sessions.jsonl"),
        sealed_ns=time.time_ns(),
    )
    newfile(dest / "freeze.json", dump(seal))
    newfile(run / "FROZEN", (filehash(dest / "freeze.json") + "\n").encode())


def verify(run):
    dest = run / "sealed"
    seal = (run / "FROZEN").read_text().strip()
    require(filehash(dest / "freeze.json") == seal, "changed seal")
    f = read(dest / "freeze.json")
    require(
        f["configuration"] == filehash(run / "configuration.json")
        and f["sessions"] == filehash(run / "engine/evidence/sessions.jsonl"),
        "study changed",
    )
    require(
        filehash(dest / "ledger.json") == f["ledger"]
        and filehash(dest / "policy.json") == f["revision"]
        and tree(dest / "policy") == read(dest / "policy.json"),
        "changed candidate or ledger",
    )
    return seal, f


def test(run, args):
    seal, f = verify(run)
    pairs = [(t, i) for i in range(50) for t in f["tasks"]]
    print("Generated candidate", seal, len(pairs), "cases")
    if not args.run:
        return
    import transport

    bench = check_host(args, f)
    identity(run)
    transport.D = run / "engine"
    transport.RELEASE = run / "sealed"
    out = run / "test"
    out.mkdir(exist_ok=True)
    receipts = []
    for task, i in pairs:
        k = task + "-%02d" % i
        where = out / k
        if where.exists():
            require((where / "receipt.json").is_file(), "unresolved dispatch " + k)
            row = read(where / "receipt.json")
            require(
                (row["task"], row["idx"], row["freeze"]) == (task, i, seal),
                "receipt mismatch",
            )
            native = where / "result/native.json"
            require(
                (filehash(native) if native.exists() else None) == row["native_sha256"],
                "changed native receipt",
            )
            receipts.append(row)
            continue
        verify(run)
        cmd = container(bench, args.gpu) + ["-e", "PYTHONPATH=/benchmark/src"]
        native = where / "result"
        for p, to, mode in [
            (transport.D / "campaign/simulator.py", "/entry/simulator.py", "ro"),
            (transport.D / "service/public_io.py", "/entry/public_io.py", "ro"),
            (native, "/result", "rw"),
        ]:
            cmd += ["-v", f"{p}:{to}:{mode}"]
        cmd += [f["image"], "-Bu", "/entry/simulator.py", task, str(i)]
        where.mkdir()
        native.mkdir()
        item = dict(task=task, idx=i, freeze=seal, start_ns=time.time_ns())
        newfile(where / "claim.json", dump(item))
        with (
            (where / "stderr").open("xb") as err,
            subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=err,
                bufsize=0,
            ) as proc,
        ):
            try:
                rc = transport.worker(proc, task, seal, where)
            finally:
                if not proc.stdin.closed:
                    proc.stdin.close()
                proc.wait(timeout=30)
        result = native / "native.json"
        row = (
            read(result) if result.exists() else dict(task=task, idx=i, status="error")
        )
        require((row["task"], row["idx"]) == (task, i), "case mismatch")
        item.update(
            end_ns=time.time_ns(),
            worker=rc,
            status=row["status"],
            native_sha256=filehash(result) if result.exists() else None,
        )
        newfile(where / "receipt.json", dump(item))
        receipts.append(item)
        require(
            rc == 0 and result.exists(),
            "closed worker error at " + k + "; reconcile before continuing",
        )
    print(
        "Closed",
        len(receipts),
        "Success",
        sum(r["status"] == "success" for r in receipts),
    )
