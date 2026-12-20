"""Materialize locked sources and platform-specific dependency environments."""

import importlib.util
import json
import re
import shlex
import subprocess
import tarfile
from contextlib import contextmanager, nullcontext
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory

from . import apt
from .deployment import check_offline_platform, installation_time, site_packages, within
from .environment import runtime_env


SOURCE_RECORD = ".denseharness-source.json"


def run(args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)


@contextmanager
def staging(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".prepare-", dir=directory) as temp:
        yield Path(temp)


def archive_record(path):
    if not path.is_file():
        return {}
    try:
        with tarfile.open(path) as material:
            return {key.removeprefix("DenseHarness."): value for key, value in material.pax_headers.items()
                    if key.startswith("DenseHarness.")}
    except tarfile.TarError as error:
        raise ValueError(f"Invalid source archive: {path}") from error


def source_matches(entry, record):
    if "ref" in entry:
        return bool(record.get("revision") and record.get("ref") == entry["ref"]
                    and record.get("url") == entry["url"])
    return record.get("revision") == entry["revision"]


def source_headers(record):
    return {f"DenseHarness.{key}": record[key] for key in ("revision", "ref", "url") if key in record}


def archive_source(entry, output, environment):
    if source_matches(entry, archive_record(output)):
        return
    ref = entry.get("ref")
    if ref:
        run(["git", "check-ref-format", f"refs/heads/{ref}"], env=environment)
        target = f"refs/heads/{ref}"
    else:
        target = entry["revision"]
        if not re.fullmatch(r"[0-9a-f]{40}", target):
            raise ValueError(f"Source {entry['name']} requires a full commit ID or a branch ref")
    with staging(output.parent) as stage:
        checkout = stage / "checkout"
        run(["git", "init", "-q", checkout], env=environment)
        git = ["git", "-C", checkout]
        if entry.get("lfs"):
            run([*git, "lfs", "install", "--local"], env=environment)
        run([*git, "remote", "add", "origin", entry["url"]], env=environment)
        run([*git, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", target], env=environment)
        checkout_env = environment | ({"GIT_LFS_SKIP_SMUDGE": "1"} if entry.get("lfs") else {})
        run([*git, "checkout", "--quiet", "--detach", "FETCH_HEAD"], env=checkout_env)
        record = {"revision": run([*git, "rev-parse", "HEAD"], env=environment,
                                  capture_output=True, text=True).stdout.strip()}
        if ref:
            record.update(ref=ref, url=entry["url"])
        if entry.get("submodules"):
            run([*git, "submodule", "update", "--init", "--recursive", "--depth=1",
                 "--", *entry["submodules"]], env=environment)
        path = entry.get("path", ".")
        if entry.get("lfs"):
            run([*git, "lfs", "pull", "--include", f"{path}/**", "--exclude", ""], env=environment)
            files = run([*git, "lfs", "ls-files", "--include", f"{path}/**", "--exclude", ""],
                        env=environment, capture_output=True, text=True).stdout
            if any(line.split(maxsplit=2)[1] == "-" for line in files.splitlines() if line.strip()):
                raise RuntimeError(f"Incomplete Git LFS download for {entry['name']}")
        tree = within(checkout, path, description="source path")
        if not tree.is_dir():
            raise ValueError(f"Missing source directory {path} for {entry['name']}")

        def portable_member(member):
            name = Path(member.name)
            if ".git" in name.parts:
                return None
            if member.issym():
                link = Path(member.linkname)
                if link.is_absolute() or not (tree / name.parent / link).resolve().is_relative_to(tree):
                    return None
            return member

        archive = stage / "source.tar"
        with tarfile.open(archive, "w", dereference=False, pax_headers=source_headers(record)) as material:
            material.add(tree, arcname=".", filter=portable_member)
        archive.replace(output)


def artifact_directory(deployment, unit):
    return within(deployment.runtime, f"downloads/{unit.name}")


def source_archive(deployment, unit, entry):
    return within(artifact_directory(deployment, unit), f"{entry['name']}.tar")


def source_record(tree):
    marker = tree / SOURCE_RECORD
    return json.loads(marker.read_text()) if marker.is_file() else {}


def archive_local_source(tree, record, output):
    with staging(output.parent) as stage:
        archive = stage / "source.tar"
        with tarfile.open(archive, "w", dereference=True, pax_headers=source_headers(record)) as material:
            for name in record["files"]:
                path = within(tree, name, description="local source file")
                if not path.is_file():
                    raise ValueError(f"Missing local source file: {name}")
                material.add(path, arcname=path.relative_to(tree).as_posix())
        archive.replace(output)


def artifact_names(units, group):
    selected = [item for unit in units for item in unit.manifest.get(group, ())]
    return list(dict.fromkeys(selected))


def prepare_sources(deployment, unit, environment, *, bundle):
    for entry in unit.manifest.get("sources", ()):
        archive = source_archive(deployment, unit, entry)
        if not deployment.offline:
            tree = deployment.source_directory(unit, entry["name"])
            record = source_record(tree)
            if "ref" in entry and record.get("files") and "ref" not in record:
                head = run(["git", "ls-remote", "--exit-code", "--refs", entry["url"],
                            f"refs/heads/{entry['ref']}"], env=environment, capture_output=True, text=True)
                if head.stdout.split()[0] == record["revision"]:
                    record.update(ref=entry["ref"], url=entry["url"])
                    (tree / SOURCE_RECORD).write_text(json.dumps(record) + "\n")
            if source_matches(entry, record):
                if not bundle:
                    continue
                if record.get("files") and not source_matches(entry, archive_record(archive)):
                    archive_local_source(tree, record, archive)
            archive_source(entry, archive, environment)
        if not source_matches(entry, archive_record(archive)):
            raise ValueError(f"Missing source {unit.name}/{entry['name']}")
        yield archive


def recipe(unit, function):
    path = unit.path / "install.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(f"_install_{unit.name.replace('/', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, function, None)


def wheelhouse(deployment, platform, group):
    return within(deployment.runtime, f"downloads/python/{platform}/{group}")


def wheel_material(deployment, platform, groups, indexes, environment, *, pins=(), links=()):
    for group, requirements in groups.items():
        wheels = wheelhouse(deployment, platform, group)
        group_indexes = indexes if group in ("runtime", "platform") else []
        group_pins = pins if group == "platform" else ()
        cached = wheels / "wheels.lock"
        manifest_key = json.dumps([requirements, group_indexes, group_pins] if group_pins
                                  else [requirements, group_indexes])
        lock = json.loads(cached.read_text()) if cached.is_file() else {}
        if not deployment.offline and lock.get("requirements") != manifest_key:
            with staging(wheels.parent) as stage:
                builder = stage / "venv"
                run(["python3.11", "-m", "venv", "--copies", builder], env=environment)
                args = [builder / "bin/python", "-m", "pip", "wheel",
                        "--index-url", "https://pypi.org/simple", "--wheel-dir", stage]
                for index in group_indexes:
                    args.extend(("--extra-index-url", index))
                if group in ("runtime", "platform"):
                    for directory in links:
                        if directory.is_dir():
                            args.extend(("--find-links", directory))
                if group_pins:
                    constraint = stage / "constraints.txt"
                    constraint.write_text("\n".join(group_pins) + "\n")
                    args.extend(("--constraint", constraint))
                run([*args, *requirements], env=environment | {"PIP_USE_PEP517": "1"})
                wheels.mkdir(exist_ok=True)
                packages = sorted(stage.glob("*.whl"))
                for path in packages:
                    path.replace(wheels / path.name)
                lock = {"requirements": manifest_key, "files": [path.name for path in packages]}
                (stage / "wheels.lock").write_text(json.dumps(lock, indent=2) + "\n")
                (stage / "wheels.lock").replace(cached)
        if lock.get("requirements") != manifest_key:
            raise ValueError(f"Missing or stale Python wheel index for {platform}/{group}")
        yield cached
        for name in lock["files"]:
            path = within(wheels, name)
            if not path.is_file():
                raise ValueError(f"Missing Python wheel: {name}")
            yield path


def wheel_distributions(paths):
    distributions = {}
    for path in paths:
        if Path(path).suffix == ".whl":
            name, version = Path(path).name.split("-", 2)[:2]
            distributions[name.lower().replace("_", "-")] = version
    return distributions


def platform_groups(units, shared_units):
    requirements = artifact_names([unit for unit in units if not unit.manifest.get("isolated_python")], "python")
    if shared_units:
        shared_requirements = set(artifact_names(shared_units, "python"))
        requirements = [req for req in requirements if req not in shared_requirements]
    return {("platform" if shared_units else "runtime"): requirements} if requirements else {}


def version_pins(versions):
    return [f"{name}=={version}" for name, version in sorted(versions.items())]


def component_material(deployment, key, units, environment):
    return wheel_material(deployment, f"components/{key}", {"runtime": artifact_names(units, "python")},
                          artifact_names(units, "python_indexes"), environment)


def prepare(deployment, platform, units, *, bundle=False, installed_base=None):
    environment = runtime_env(deployment, platform)
    shared = deployment.shared_python(units)
    artifacts = []
    shared_units = []
    links = ()
    if shared:
        key, shared_units = shared
        if installed_base is None:
            with deployment.lock(f"component.{key}"):
                artifacts.extend(component_material(deployment, key, shared_units, environment))
            links = (wheelhouse(deployment, f"components/{key}", "runtime"),)
    groups = platform_groups(units, shared_units)
    if installed_base is not None:
        groups.pop("platform", None)
    artifacts.extend(wheel_material(deployment, platform, groups, artifact_names(units, "python_indexes"),
                                    environment, pins=version_pins(wheel_distributions(artifacts)), links=links))
    for unit in units:
        if bundle and unit.manifest.get("isolated_python"):
            with deployment.lock(f"component.{unit.path.name}"):
                artifacts.extend(component_material(deployment, unit.path.name, [unit], environment))
        if unit.manifest.get("sources"):
            with deployment.lock(f"source.{unit.name.replace('/', '.')}"):
                artifacts.extend(prepare_sources(deployment, unit, environment, bundle=bundle))
        if prepare_unit := recipe(unit, "prepare"):
            artifacts.extend(prepare_unit(deployment, unit, environment))
    return artifacts + apt.prepare(deployment, platform, units, environment)


def extract_sources(deployment, unit):
    sources = {}
    for entry in unit.manifest.get("sources", ()):
        destination = deployment.source_directory(unit, entry["name"])
        if not source_matches(entry, source_record(destination)):
            archive = source_archive(deployment, unit, entry)
            with staging(destination.parent) as stage:
                tree = stage / "tree"
                tree.mkdir()
                with tarfile.open(archive) as material:
                    record = {key: material.pax_headers[f"DenseHarness.{key}"]
                              for key in ("revision", "ref", "url") if f"DenseHarness.{key}" in material.pax_headers}
                    for member in material:
                        target = within(tree, member.name, description="archive member")
                        if member.issym():
                            within(tree, target.parent / member.linkname, description="archive link")
                        elif not (member.isfile() or member.isdir()):
                            raise ValueError(f"Unsupported archive member: {member.name}")
                        material.extract(member, tree)
                (tree / SOURCE_RECORD).write_text(json.dumps(record) + "\n")
                previous = stage / "previous"
                if destination.exists():
                    destination.rename(previous)
                try:
                    tree.rename(destination)
                except OSError:
                    if previous.exists():
                        previous.rename(destination)
                    raise
        sources[entry["name"]] = destination
    return sources


def install(deployment, platform):
    units = deployment.closure(platform)
    with deployment.lock(platform):
        install_units(deployment, platform, units)


def read_installation(marker):
    try:
        return json.loads(marker.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def write_installation(marker, record):
    with staging(marker.parent) as stage:
        updated = stage / marker.name
        updated.write_text(json.dumps(record, indent=2) + "\n")
        updated.replace(marker)


def local_distributions(interpreter):
    return {
        re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower(): dist.version
        for dist in metadata.distributions(path=[str(site_packages(interpreter))])
    }


def installation_inputs(units):
    files = {}
    for unit in units:
        names = list(unit.manifest.get("install_inputs", ()))
        if (unit.path / "install.py").is_file():
            names.append("install.py")
        files.update({f"{unit.name}/{name}": within(unit.path, name).stat().st_mtime_ns for name in names})
    return {"manifests": {unit.name: unit.manifest for unit in units}, "inputs": files}


def sources_ready(deployment, units):
    return all(source_matches(entry, source_record(deployment.source_directory(unit, entry["name"])))
               for unit in units for entry in unit.manifest.get("sources", ()))


def environment_ready(interpreter):
    return (interpreter.is_file() and (interpreter.parent / "pip").is_file()
            and (site_packages(interpreter) / "pip").is_dir())


def shared_recipe(units):
    fields = ("python", "python_indexes", "sources", "editable", "build_env")
    return {unit.name: {name: unit.manifest[name] for name in fields if name in unit.manifest}
            for unit in units}


def installed_shared_packages(deployment, key, units):
    interpreter = deployment.component_interpreter(key)
    marker = deployment.component_installed(key)
    with deployment.lock(f"component.{key}"):
        record = read_installation(marker)
        if (record.get("recipe") != shared_recipe(units) or not environment_ready(interpreter)
                or not sources_ready(deployment, units)):
            return None
        packages = record.get("packages")
        if packages is None:
            return None
        installed = local_distributions(interpreter)
        if any(installed.get(name) != version for name, version in packages.items()):
            return None
        return packages, marker.stat().st_mtime_ns


def ensure_venv(interpreter, environment):
    if not environment_ready(interpreter):
        run(["python3.11", "-m", "venv", "--copies", interpreter.parents[1]], env=environment)


def locked_wheels(directory):
    return [within(directory, name) for name in json.loads((directory / "wheels.lock").read_text())["files"]]


def install_wheels(interpreter, wheels, environment, *, target=None):
    if not wheels:
        return
    flags = ["--target", target, "--upgrade"] if target is not None else []
    run([interpreter, "-m", "pip", "install", "--no-index", "--no-deps", *flags, *wheels], env=environment)


def install_private(deployment, platform, interpreter, requirements, indexes, base, environment):
    directory = wheelhouse(deployment, platform, "platform")
    pins = version_pins(base)
    lock = read_installation(directory / "wheels.lock")
    material = json.dumps([requirements, indexes, pins] if pins else [requirements, indexes])
    if lock.get("requirements") == material and all((directory / name).is_file() for name in lock["files"]):
        paths = wheel_material(deployment, platform, {"platform": requirements}, indexes, environment, pins=pins)
        install_platform_wheels(interpreter, [path for path in paths if path.suffix == ".whl"], base, environment)
        return
    with staging(Path(environment["TMPDIR"])) as work:
        constraints = work / "constraints.txt"
        constraints.write_text("\n".join(pins) + "\n")
        args = [interpreter, "-m", "pip", "install", "--index-url", "https://pypi.org/simple",
                "--constraint", constraints]
        for index in indexes:
            args.extend(("--extra-index-url", index))
        run([*args, *requirements], env=environment)


def install_platform_wheels(interpreter, wheels, base, environment):
    versions = wheel_distributions(wheels)
    for name in versions.keys() & base.keys():
        if versions[name] != base[name]:
            raise ValueError(f"{name} {versions[name]} conflicts with the shared Python version {base[name]}")
    install_wheels(interpreter, [path for path in wheels if wheel_distributions([path]).keys().isdisjoint(base)],
                   environment)


def install_editable(unit, interpreter, sources, environment):
    packages = unit.manifest.get("editable", {})
    if packages:
        run([interpreter, "-m", "pip", "install", "--no-deps", "--no-build-isolation",
             *(argument for source, paths in packages.items() for path in paths
               for argument in ("-e", within(sources[source], path)))],
            env=environment | unit.manifest.get("build_env", {}))


def install_shared(deployment, key, units, interpreter, sources, environment):
    directory = wheelhouse(deployment, f"components/{key}", "runtime")
    marker = deployment.component_installed(key)
    with deployment.lock(f"component.{key}"):
        wheels = locked_wheels(directory)
        packages = wheel_distributions(wheels)
        record = {"recipe": shared_recipe(units), "packages": packages}
        installed = local_distributions(interpreter)
        if (read_installation(marker) == record and environment_ready(interpreter)
                and all(installed.get(name) == version for name, version in packages.items())):
            print(f"Using installed component environment {marker.parent}", flush=True)
            return packages, marker.stat().st_mtime_ns
        marker.unlink(missing_ok=True)
        ensure_venv(interpreter, environment)
        install_wheels(interpreter, wheels, environment)
        build_env = environment | {"PIP_NO_INDEX": "1", "PIP_FIND_LINKS": str(directory)}
        for unit in units:
            install_editable(unit, interpreter, sources[unit.name], build_env)
        write_installation(marker, record)
        return packages, marker.stat().st_mtime_ns


def install_isolated(deployment, unit):
    key = unit.path.name
    if not deployment.offline and installed_shared_packages(deployment, key, [unit]) is not None:
        return
    environment = runtime_env(deployment, key)
    with deployment.lock(f"component.{key}"):
        list(component_material(deployment, key, [unit], environment))
    install_shared(deployment, key, [unit], deployment.component_interpreter(key), {unit.name: {}}, environment)


def install_units(deployment, platform, units):
    if deployment.offline:
        check_offline_platform(deployment, platform)
    for unit in units:
        if unit.manifest.get("isolated_python"):
            install_isolated(deployment, unit)
    prefix = deployment.environment(platform)
    installed = deployment.installed(platform)
    previous = read_installation(installed)
    interpreter = deployment.interpreter(platform)
    shared_path = site_packages(interpreter) / "denseharness-shared.pth"
    shared = deployment.shared_python(units)
    shared_units = shared[1] if shared else []
    shared_names = {unit.name for unit in shared_units}
    if shared and any(unit.manifest.get("editable") for unit in units if unit.name not in shared_names):
        raise ValueError("Editable packages on a shared Python runtime must be declared by its components")
    groups = platform_groups(units, shared_units)
    inputs = installation_inputs(units)
    missing = [deployment.root / path for path in previous.get("outputs", ())
               if not (deployment.root / path).exists()]
    previous_base = installed_shared_packages(deployment, *shared) if shared and not deployment.offline else None
    installed_base, shared_time = previous_base if previous_base is not None else (None, None)
    platform_time = installation_time(installed)
    shared_interpreter = deployment.component_interpreter(shared[0]) if shared else None
    shared_link = f"import site; site.addsitedir({str(site_packages(shared_interpreter))!r})\n" if shared else None
    if (not deployment.offline and platform_time is not None and previous.get("definition") == inputs and not missing
            and environment_ready(interpreter) and sources_ready(deployment, units)
            and (not shared or (installed_base is not None and shared_path.is_file()
                               and shared_path.read_text() == shared_link
                               and shared_time <= platform_time))):
        print(f"Using installed {platform} in {prefix}", flush=True)
        return
    artifacts = prepare(deployment, platform, units, installed_base=installed_base)
    environment = runtime_env(deployment, platform)
    prefix.mkdir(parents=True, exist_ok=True)
    installed.unlink(missing_ok=True)
    ensure_venv(interpreter, environment)
    shared_path.unlink(missing_ok=True)
    sources = {}
    for unit in units:
        if unit.manifest.get("sources"):
            with deployment.lock(f"source.{unit.name.replace('/', '.')}"):
                sources[unit.name] = extract_sources(deployment, unit)
        else:
            sources[unit.name] = {}
    base = {}
    if shared:
        if previous_base is None:
            base, shared_time = install_shared(deployment, shared[0], shared_units, shared_interpreter, sources, environment)
        else:
            base = installed_base
        duplicates = sorted(local_distributions(interpreter).keys() & base.keys())
        if duplicates:
            run([interpreter, "-m", "pip", "uninstall", "--yes", *duplicates], env=environment)
        shared_path.write_text(shared_link)
    for group, requirements in groups.items():
        if group == "platform" and installed_base is not None:
            install_private(deployment, platform, interpreter, requirements, artifact_names(units, "python_indexes"),
                            base, environment)
            continue
        wheel_dir = wheelhouse(deployment, platform, group)
        wheels = locked_wheels(wheel_dir)
        if group == "platform":
            install_platform_wheels(interpreter, wheels, base, environment)
            continue
        install_wheels(interpreter, wheels, environment)
    apt.unpack(prefix, artifacts, environment, repair=any(path.is_relative_to(prefix / "sysroot") for path in missing))
    environment.update(PIP_NO_INDEX="1", PIP_FIND_LINKS=str(wheelhouse(deployment, platform, "runtime")))
    outputs = []
    for unit in units:
        if install_unit := recipe(unit, "install"):
            paths = install_unit(deployment, unit, platform, prefix, interpreter, sources[unit.name], environment)
            outputs.extend(path.relative_to(deployment.root).as_posix() for path in paths or ())
        if not shared:
            install_editable(unit, interpreter, sources[unit.name], environment)
    with (deployment.lock(f"component.{shared[0]}") if shared else nullcontext()):
        if shared and installation_time(deployment.component_installed(shared[0])) != shared_time:
            raise RuntimeError(
                f"The shared {shared[0]} environment changed. Run ./denseharness install --platform {platform} again"
            )
        write_installation(installed, {"definition": inputs, "outputs": outputs})
    print(f"Installed {platform} in {prefix}")


def command_file(path, arguments):
    path.write_text("#!/bin/sh\nexec " + shlex.join(map(str, arguments)) + ' "$@"\n')
    path.chmod(0o755)
