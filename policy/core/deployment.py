"""Resolve, install and export the same dependency graph."""

import fcntl
import importlib
import json
import re
import shutil
import tomllib
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .checks import resolve_check_limits


IDENTIFIER = re.compile(r"[a-z][a-z0-9_-]*\Z")


def within(root, path, *, description="path"):
    root = root.resolve()
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"{description} leaves {root}: {path}")
    return resolved


def read_toml(path):
    with path.open("rb") as handle:
        return tomllib.load(handle)


@dataclass(frozen=True)
class Unit:
    name: str
    path: Path
    manifest: dict


class Deployment:
    def __init__(self, root):
        self.root = root.resolve()
        self.runtime = within(self.root, ".runtime")
        self.offline = (self.root / "offline.json").is_file()

    def platforms(self, *, runnable_only=False):
        return sorted(path.parent.name for path in (self.root / "platforms").glob("*/manifest.toml")
                      if IDENTIFIER.fullmatch(path.parent.name)
                      and (not runnable_only or read_toml(within(self.root, path)).get("entrypoint")))

    def platform(self, name):
        if name not in self.platforms():
            raise ValueError(f"Unknown platform {name!r}. Available: {', '.join(self.platforms())}")
        return self.unit(f"platforms/{name}")

    def unit(self, name):
        parts = name.split("/")
        recognized = name == "core" or (
            len(parts) == 2 and parts[0] in ("components", "platforms") and IDENTIFIER.fullmatch(parts[1])
        )
        if not recognized:
            raise ValueError(f"Invalid dependency {name!r}")
        path = within(self.root, name, description="plugin location")
        return Unit(name, path, read_toml(within(path, "manifest.toml")))

    def resolve(self, *names):
        ordered = {}
        active = set()

        def visit(unit):
            if unit.name in active:
                raise ValueError(f"Dependency cycle at {unit.name}")
            if unit.name in ordered:
                return
            active.add(unit.name)
            for name in unit.manifest.get("requires", ()):
                if not name.startswith("components/") and name != "core":
                    raise ValueError(f"{unit.name} cannot depend on {name}")
                visit(self.unit(name))
            active.remove(unit.name)
            ordered[unit.name] = unit

        for name in names:
            visit(self.unit(name))
        return list(ordered.values())

    def closure(self, platform):
        return self.resolve("core", self.platform(platform).name)

    def shared_python(self, units):
        shared = [unit.name for unit in units if unit.name.startswith("components/")
                  and unit.manifest.get("shared_python") is True]
        if not shared:
            return None
        if len(shared) > 1:
            raise ValueError(f"Use one shared Python component per platform. Found {', '.join(shared)}")
        profile = shared[0]
        return profile.split("/")[1], [
            unit for unit in self.resolve("core", profile) if not unit.manifest.get("isolated_python")
        ]

    def config(self, platform):
        from .agent import CODEX_MODEL_SETTINGS, read_codex_settings

        config = read_toml(within(self.platform(platform).path, "config.toml"))
        agent = config.get("agent", {})
        if not isinstance(agent, dict):
            raise ValueError("agent must be a table")
        defaults = read_codex_settings()
        config["agent"] = {name: defaults[name] for name in CODEX_MODEL_SETTINGS} | agent
        config["checks"] = resolve_check_limits(config.get("checks", {}))
        return config

    def unit_runtime(self, name):
        return within(self.runtime, name)

    def source_directory(self, unit, name):
        return within(self.unit_runtime(unit.name), f"sources/{name}")

    def environment(self, platform):
        return self.unit_runtime(f"platforms/{platform}")

    def component_environment(self, key):
        return self.unit_runtime(f"components/{key}")

    def component_interpreter(self, key):
        return within(self.component_environment(key), "venv/bin/python")

    def interpreter(self, platform):
        return within(self.environment(platform), "venv/bin/python")

    def component_installed(self, key):
        return self.component_environment(key) / "installed.json"

    def installed(self, platform):
        return self.environment(platform) / "installed.json"

    @contextmanager
    def lock(self, platform):
        directory = within(self.runtime, "locks")
        directory.mkdir(parents=True, exist_ok=True)
        with within(directory, f"{platform}.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


def installation_time(marker):
    try:
        return marker.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def check_offline_platform(deployment, platform):
    manifest = json.loads((deployment.root / "offline.json").read_text())
    if manifest["platform"] != platform:
        raise ValueError(f"This offline deployment was exported for {manifest['platform']}")


def copy_unit(source, target):
    def ignore(directory, entries):
        return {name for name in entries if name.startswith(".") or name == "__pycache__"
                or name.endswith((".pyc", ".pyo"))}

    for path in source.rglob("*"):
        if path.is_symlink() and not any(part.startswith(".") for part in path.relative_to(source).parts):
            raise ValueError(f"Plugin export requires regular files: {path}")
    shutil.copytree(source, target, ignore=ignore)


def export(deployment, platform, output, *, offline):
    if platform is None:
        if offline:
            raise ValueError("--offline requires --platform")
        components = sorted(f"components/{path.parent.name}"
                            for path in (deployment.root / "components").glob("*/manifest.toml")
                            if IDENTIFIER.fullmatch(path.parent.name))
        units = deployment.resolve("core", *components)
    else:
        units = deployment.closure(platform)
    output = output.expanduser().absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Export output already exists: {output}")
    if any(output.resolve().is_relative_to(unit.path) for unit in units):
        raise ValueError("Export to a directory outside the selected plugin directories")
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        deployment.lock(platform) if offline else nullcontext(),
        TemporaryDirectory(prefix=".denseharness-export-", dir=output.parent) as workspace,
    ):
        stage = Path(workspace) / "deployment"
        stage.mkdir()
        for name in ("denseharness", "README.md", ".gitignore"):
            shutil.copy2(deployment.root / name, stage / name)
        for unit in units:
            copy_unit(unit.path, stage / unit.name)
        (stage / "platforms").mkdir(exist_ok=True)
        shutil.copy2(deployment.root / "platforms/__init__.py", stage / "platforms/__init__.py")
        if offline:
            if deployment.offline:
                check_offline_platform(deployment, platform)
            from .provision import prepare

            artifacts = prepare(deployment, platform, units, bundle=True)
            for artifact in artifacts:
                name = artifact.relative_to(deployment.runtime)
                destination = stage / ".runtime" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(artifact, destination)
            (stage / "offline.json").write_text(json.dumps({"platform": platform}, indent=2) + "\n")
        stage.rename(output)
    return output


def launch(deployment, platform, config):
    from .agent import select_agent
    from .hosts.codex import CodexHost

    selected = deployment.platform(platform)
    select_agent(selected.path, config.get("agent", {}))
    config = config | {"checks": resolve_check_limits(config.get("checks", {}))}
    units = deployment.closure(platform)
    shared = deployment.shared_python(units)
    installed = installation_time(deployment.installed(platform))
    shared_installed = installation_time(deployment.component_installed(shared[0])) if shared else None
    interpreter = deployment.interpreter(platform)
    if (installed is None or not interpreter.is_file()
            or any(not deployment.component_interpreter(unit.path.name).is_file()
                   for unit in units if unit.manifest.get("isolated_python"))
            or (shared and (shared_installed is None or shared_installed > installed
                            or not (site_packages(interpreter) / "denseharness-shared.pth").is_file()))):
        raise RuntimeError(f"Run ./denseharness install --platform {platform} in this deployment")
    CodexHost(deployment.root).preflight()
    entrypoint = selected.manifest["entrypoint"]
    module, function = entrypoint.split(":", 1)
    if not module.startswith(f"platforms.{platform}."):
        raise ValueError(f"Platform entrypoint must belong to platforms/{platform}")
    return getattr(importlib.import_module(module), function)(deployment, config)


def site_packages(interpreter):
    return interpreter.parents[1] / "lib/python3.11/site-packages"
