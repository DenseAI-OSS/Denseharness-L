"""Operator-owned, single-study workspace. Never extract a previous solution."""

from pathlib import Path
import json, os, shutil, subprocess, sys, zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
H = REPO / "harness"
ASSETS = HERE / "agent"
STARTER = "02c6cee2aa42f995d98a170c7d9f3c07d0f15467b283c1a2aaed45eaf5927454"
sys.path[:0] = [str(H / "trusted"), str(H / "campaign")]
from common import filehash, dump, digest, newfile, tree
from gateway import TASKS


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(p):
    return json.loads(p.read_bytes())


def starter():
    with zipfile.ZipFile(ASSETS / "starter.zip") as z:
        files = {n: z.read(n) for n in z.namelist()}
        require(len(files) == len(z.namelist()) == 51, "invalid starter")
    require(
        all(not Path(n).is_absolute() and ".." not in Path(n).parts for n in files),
        "unsafe starter",
    )
    manifest = {n: [digest(b), 0o600, len(b)] for n, b in files.items()}
    require(digest(dump(manifest)) == STARTER, "starter revision mismatch")
    return files


def git(bench, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(bench), *args]
    )


def documents(dest, directory, bench):
    spec = read(ASSETS / "documents.json")
    for path, name, expected in spec["files"]:
        require(Path(name).name == name and name.endswith(".md"), "document path")
        data = (
            (directory / name).read_bytes()
            if directory
            else git(bench, "show", spec["revision"] + ":" + path)
        )
        require(digest(data) == expected, "public document changed: " + name)
        newfile(dest / name, data)
    require(len(list(dest.iterdir())) == 7, "expected seven documents")


def inventory(engine):
    # Never traverse the mutable workspace, feedback or session logs here.
    out = {}
    links = {
        "venv/lib64": ("lib",),
        "venv/bin/python": ("python3", "python3.12"),
        "venv/bin/python3": ("/usr/bin/python3", "python3.12"),
        "venv/bin/python3.12": ("python3", "/usr/bin/python3.12"),
    }
    for n in (
        "inputs",
        "trusted",
        "integration",
        "campaign",
        "service",
        "DenseHarness-template",
        "plan.json",
        "DEVELOPER.md",
        "evidence/setup",
    ):
        root = engine / n
        require(root.exists() and not root.is_symlink(), "missing or linked " + n)
        for f in root.rglob("*") if root.is_dir() else [root]:
            k = str(f.relative_to(engine))
            if f.is_symlink():
                link = str(f.relative_to(engine / "inputs/runtime"))
                require(
                    os.readlink(f) in links.get(link, ()),
                    "unapproved runtime symlink " + link,
                )
                out[k] = "link:" + os.readlink(f)
            elif not f.is_dir():
                require(f.is_file() and f.stat().st_nlink == 1, "nonregular input")
                out[k] = filehash(f)
    require(
        (engine / "inputs/runtime/venv/bin/python").resolve(strict=True)
        == Path("/usr/bin/python3.12"),
        "unexpected interpreter",
    )
    return dump(out)


def init(run, args):
    tasks = args.tasks or sorted(TASKS)
    require(
        len(set(tasks)) == len(tasks) and set(tasks) <= TASKS, "invalid task selection"
    )
    rt = args.runtime.resolve(strict=True)
    demos = args.demos.resolve(strict=True)
    bench = args.benchmark.resolve() if args.benchmark else None
    require(args.documents or bench, "supply --documents or --benchmark")
    require(
        not run.is_relative_to(rt) and not run.is_relative_to(demos),
        "overlapping paths",
    )
    engine = run / "engine"
    for n in (
        "tmp",
        "work",
        "feedback",
        "evidence/setup",
        "evidence/revisions",
        "inputs/verified",
        "inputs/docs",
        "inputs/template",
        "DenseHarness-template",
    ):
        (engine / n).mkdir(parents=True, exist_ok=True)
    for n, b in starter().items():
        for parent in ["work", "inputs/template", "DenseHarness-template"]:
            f = engine / parent / n
            newfile(f, b)
            if parent == "work":
                f.chmod(0o600)
    require(digest(dump(tree(engine / "work"))) == STARTER, "initial revision")
    newfile(
        engine / "evidence/setup/template.json",
        dump({n: v[0] for n, v in tree(engine / "work").items()}),
    )
    newfile(engine / "evidence/setup/h5.sha256", (ASSETS / "h5.sha256").read_bytes())
    documents(engine / "inputs/docs", args.documents, bench)
    # Only the released simulator interface and isolated workers, no original policy.
    require(
        filehash(H / "manifests/freeze.json")
        == "c9c09c96099c7bba90ebe8302f26751faf1a9bb2ee9557f5cbe6772eb945546a",
        "unrecognized reference",
    )
    copied = 0
    baseline = read(H / "manifests/freeze.json")
    for n, expected in baseline["control"].items():
        if (
            n != "integration/manifest.sha256"
            and n.startswith(("service/", "trusted/", "integration/", "campaign/"))
            and (H / n).is_file()
        ):
            b = (H / n).read_bytes()
            require(digest(b) == expected, n)
            newfile(engine / n, b)
            copied += 1
    require(copied == 16, "unexpected worker inventory")
    for n in (
        "trusted/control.py",
        "integration/fixture.py",
        "integration/train.py",
        "integration/smoke.py",
    ):
        newfile(engine / n, (ASSETS / Path(n).name).read_bytes())
    newfile(
        engine / "integration/manifest.sha256",
        "".join(
            filehash(f) + "  integration/" + f.name + "\n"
            for f in sorted((engine / "integration").glob("*.py"))
        ).encode(),
    )
    prompt = (ASSETS / "DEVELOPER.md").read_bytes()
    if set(tasks) != TASKS:
        prompt += (
            "\n本次仅开发以下任务。覆盖要求和训练许可仅限于 "
            + "、".join(tasks)
            + "。其余任务禁止交互。\n"
        ).encode()
    newfile(engine / "DEVELOPER.md", prompt)
    plan = dict(
        tasks=tasks,
        setting="Hybrid",
        r_per_task=10,
        model=baseline["model"],
        reasoning_effort=baseline["reasoning"],
        benchmark=baseline["benchmark"],
        image=baseline["image"],
        starter=STARTER,
    )
    newfile(engine / "plan.json", dump(plan))
    for line in (H / "manifests/cli.sha256").read_text().splitlines():
        h, k = line.split()
        require(filehash(rt / "bin" / Path(k).name) == h, "CLI digest " + k)
        dest = engine / k
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rt / "bin" / Path(k).name, dest)
        dest.chmod(0o500)
    shutil.copytree(rt / "venv", engine / "inputs/runtime/venv", symlinks=True)
    require((engine / "inputs/runtime/venv/bin/python").is_file(), "missing venv")
    profile = inventory(engine)
    newfile(engine / "PROFILE.sha256", profile)
    newfile(
        run / "configuration.json",
        dump(
            dict(
                profile=digest(profile),
                demos=str(demos),
                plan=plan,
                operator={f.name: filehash(f) for f in HERE.glob("*.py")},
            )
        ),
    )
    return plan


def checked(run):
    config = read(run / "configuration.json")
    engine = run / "engine"
    require(
        engine.resolve() == engine
        and all(
            (engine / k).resolve() == engine / k and (engine / k).is_dir()
            for k in ("tmp", "evidence", "feedback", "work")
        ),
        "unsafe run path",
    )
    require(
        config["operator"] == {f.name: filehash(f) for f in HERE.glob("*.py")},
        "operator code changed",
    )
    require(
        digest(inventory(engine))
        == config["profile"]
        == filehash(engine / "PROFILE.sha256"),
        "runtime or input change",
    )
    require(config["plan"] == read(engine / "plan.json"), "plan changed")
    return config


def identity(run):
    auth = Path(os.environ["DHL_AUTH"])
    require(
        auth.is_absolute()
        and auth.is_file()
        and auth.resolve() == auth
        and not auth.stat().st_mode & 0o077
        and not auth.is_relative_to(REPO)
        and not auth.is_relative_to(run),
        "use external owner-only auth.json",
    )
    return auth


def check_host(args, plan):
    require(args.benchmark is not None, "supply --benchmark")
    root = args.benchmark.resolve(strict=True)
    require(
        ":" not in str(root)
        and git(root, "rev-parse", "HEAD").decode().strip() == plan["benchmark"],
        "benchmark revision",
    )
    git(root, "diff", "--quiet", "HEAD")
    image = subprocess.check_output(
        ["docker", "image", "inspect", plan["image"], "--format", "{{.Id}}"], text=True
    ).strip()
    require(image == plan["image"], "simulator image")
    return root
