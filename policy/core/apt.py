"""Download and unpack Debian runtime packages without installing to the host."""

import getpass
import json

from .deployment import within


def prepare(deployment, platform, units, environment):
    from .provision import run, staging

    packages = sorted({p for unit in units for p in unit.manifest.get("apt", {}).get("packages", ())})
    if not packages:
        return []
    directory = within(deployment.runtime, f"downloads/deb/{platform}")
    lock_path = directory / "deb.lock"
    lock = json.loads(lock_path.read_text()) if lock_path.is_file() else {}
    if not deployment.offline and lock.get("packages") != packages:
        with staging(directory.parent) as temp:
            for name in ("lists/partial", "archives/partial", "parts"):
                (temp / name).mkdir(parents=True)
            (temp / "status").touch()
            sources = []
            for unit in units:
                for row in unit.manifest.get("apt", {}).get("sources", ()):
                    key = within(unit.path, row["key"])
                    sources.append(f"deb [arch=amd64 signed-by={key}] {row['repo']} {row['suite']} {row['parts']}")
            (temp / "sources.list").write_text("\n".join(sources) + "\n")
            apt = ["apt-get"]
            for key, value in {
                "Dir::Etc::sourcelist": temp / "sources.list",
                "Dir::Etc::sourceparts": temp / "parts",
                "Dir::Etc::parts": temp / "parts",
                "Dir::Etc::main": "/dev/null",
                "Dir::State::status": temp / "status",
                "Dir::State::lists": temp / "lists",
                "Dir::Cache::archives": temp / "archives",
                "Dir::Cache::pkgcache": "",
                "Dir::Cache::srcpkgcache": "",
                "APT::Install-Recommends": "false",
                "Acquire::Retries": "3",
                "Acquire::Languages": "none",
                "Acquire::IndexTargets::deb::DEP-11::DefaultEnabled": "false",
                "Acquire::IndexTargets::deb::CNF::DefaultEnabled": "false",
                "APT::Sandbox::User": getpass.getuser(),
            }.items():
                apt.extend(("-o", f"{key}={value}"))
            run([*apt, "update"], env=environment)
            run([*apt, "--yes", "--download-only", "install", *packages], env=environment)
            archives = sorted((temp / "archives").glob("*.deb"))
            if not archives:
                raise RuntimeError("APT did not download the declared ROS runtime")
            lock = {"packages": packages, "files": [path.name for path in archives]}
            directory.mkdir(exist_ok=True)
            for path in archives:
                path.replace(directory / path.name)
            (temp / "deb.lock").write_text(json.dumps(lock, indent=2) + "\n")
            (temp / "deb.lock").replace(lock_path)
    if lock.get("packages") != packages:
        raise ValueError(f"Missing Debian package lock for {platform}")
    material = [lock_path]
    for name in lock["files"]:
        path = within(directory, name)
        if not path.is_file():
            raise ValueError(f"Missing Debian package: {name}")
        material.append(path)
    return material


def unpack(prefix, files, environment, *, repair=False):
    from .provision import run

    debs = [path for path in files if path.suffix == ".deb"]
    if not debs:
        return
    root = prefix / "sysroot"
    stamp = prefix / "deb-installed"
    package_files = "".join(f"{path.name}\n" for path in sorted(debs))
    if not repair and root.is_dir() and stamp.is_file() and stamp.read_text() == package_files:
        return
    stamp.unlink(missing_ok=True)
    root.mkdir(exist_ok=True)
    for path in debs:
        run(["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--bind", root, root,
             "--", "dpkg-deb", "--extract", path, root], env=environment)
    stamp.write_text(package_files)

