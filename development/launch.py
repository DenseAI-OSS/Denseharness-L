"""Repeat development on a dedicated reviewer host, never in a submitted run."""

import argparse, fcntl, os, sys
from pathlib import Path

if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
    raise SystemExit("Use /usr/bin/python3 -IB development/launch.py")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import study, sandbox, training, candidate
from study import require


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action",
        choices=[
            "init",
            "check",
            "smoke",
            "probe",
            "offline",
            "prepare",
            "train",
            "status",
            "freeze",
            "test",
        ],
    )
    p.add_argument(
        "--root",
        type=Path,
        required=True,
        help="new private directory outside the repository",
    )
    p.add_argument(
        "--runtime",
        type=Path,
        default=study.H / "inputs/runtime",
        help="prepared CLI and Python venv (init)",
    )
    p.add_argument(
        "--demos", type=Path, help="directory containing 16 released H5 files (init)"
    )
    p.add_argument(
        "--documents",
        type=Path,
        help="seven verified public documents (init); otherwise read via Git",
    )
    p.add_argument("--benchmark", type=Path, help="trusted, pinned simulator checkout")
    p.add_argument(
        "--tasks",
        choices=sorted(study.TASKS),
        nargs="+",
        help="restrict a new study at init",
    )
    p.add_argument("--gpu", default="0")
    p.add_argument(
        "--run", action="store_true", help="explicitly enable model or test execution"
    )
    return p


def main(args):
    action = args.action
    run = args.root.absolute()
    require(
        run.resolve() == run
        and not run.is_relative_to(study.REPO)
        and ":" not in str(run),
        "use a clean, absolute external path",
    )
    require(not args.tasks or action == "init", "task selection is fixed at init")
    require(
        action in ("offline", "train", "probe", "test") or not args.run,
        "unexpected --run",
    )
    if action in ("offline", "train", "probe"):
        require(args.run, "model access requires --run")
    if action == "init":
        require(args.demos is not None, "supply --demos")
        run.mkdir(mode=0o700)
    else:
        # Reject unrelated directories (including historical frozen runs) before writing anything.
        require(
            (run / "configuration.json").is_file() and (run / "engine").is_dir(),
            "unrecognized study",
        )
    require(
        run.stat().st_uid == os.getuid() and not run.stat().st_mode & 0o077,
        "private study directory required",
    )
    with (run / "operator.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action == "init":
            print("Created independent study", study.init(run, args))
            return
        cfg = study.checked(run)
        plan = cfg["plan"]
        if action == "test":
            candidate.test(run, args)
            return
        if action == "status":
            if (run / "grant.json").exists():
                print("Starts", training.reconcile(run, plan)["counts"])
            if (run / "FROZEN").exists():
                print("Sealed", candidate.verify(run)[0])
            else:
                print("Development open")
            return
        require(
            not (run / "FROZEN").exists() and not (run / "sealed").exists(),
            "training permanently closed",
        )
        if action == "prepare":
            sandbox.launch(run, cfg, "audit")
            candidate.last_revision(run / "engine", "offline")
            require(
                (run / "engine/work/HANDOFF.md").is_file(), "missing offline handoff"
            )
            training.prepare(run, args, plan)
            return
        if action == "freeze":
            sandbox.launch(run, cfg, "audit")
            candidate.freeze(run, cfg)
            print("Sealed", candidate.verify(run)[0])
            return
        if action == "train":
            training.reconcile(run, plan)
            service = training.Service(run, args, plan)
            sandbox.launch(run, cfg, action, service)
            print("Starts", training.reconcile(run, plan)["counts"])
            require(not service.failed, "training service stopped abnormally")
            return
        if action == "offline":
            require(not (run / "simulator").exists(), "offline phase already closed")
        sandbox.launch(run, cfg, action)


if __name__ == "__main__":
    main(parser().parse_args())
