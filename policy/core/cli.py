"""Parse only the selected platform's configuration fields."""

import argparse
import subprocess
import sys
import tomllib
from pathlib import Path

from .deployment import Deployment, export, launch


def config_flags(parser, entries, prefix=()):
    for key, value in entries.items():
        path = (*prefix, key)
        if isinstance(value, dict):
            config_flags(parser, value, path)
            continue
        name = ".".join(path)
        flag = "--" + name.replace("_", "-")
        aliases = [flag] if flag == f"--{name}" else [flag, f"--{name}"]
        parser.add_argument(*aliases, dest=name, metavar="VALUE", default=argparse.SUPPRESS,
                            help=f"Override {name} (default: {value!r})")


def override(config, path, argument):
    group = config
    for part in path[:-1]:
        group = group[part]
    key = path[-1]
    original = group[key]
    if isinstance(original, str):
        group[key] = argument
        return
    check_limit = path[0] == "checks"
    if check_limit and argument == "null":
        group[key] = None
        return
    try:
        value = tomllib.loads(f"value = {argument}")["value"]
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"Invalid value for {'.'.join(path)}: {argument}") from error
    if not check_limit and type(value) is not type(original):
        raise ValueError(f"{'.'.join(path)} expects {type(original).__name__}")
    group[key] = value


def main(root, argv):
    command = argv[0] if argv and argv[0] in ("install", "export") else "run"
    args = argv[1:] if command != "run" else argv
    deployment = Deployment(root)
    try:
        platforms = deployment.platforms(runnable_only=command == "run")
        parser = argparse.ArgumentParser(
            prog="denseharness" if command == "run" else f"denseharness {command}",
            allow_abbrev=False, description="Run, install, or export DenseHarness",
        )
        parser.add_argument("--platform", required=command != "export", choices=platforms,
                            help="Omit to export the common skeleton" if command == "export" else None)
        if command == "export":
            parser.add_argument("--output", type=Path, required=True)
            parser.add_argument("--offline", action="store_true",
                                help="Include installation materials for the selected platform")
            options = parser.parse_args(args)
            print(export(deployment, options.platform, options.output, offline=options.offline))
        elif command == "install":
            from .provision import install

            options = parser.parse_args(args)
            install(deployment, options.platform)
        else:
            preliminary = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
            preliminary.add_argument("--platform", choices=platforms)
            selected, _ = preliminary.parse_known_args(args)
            config = deployment.config(selected.platform) if selected.platform else {}
            config_flags(parser, config)
            options = vars(parser.parse_args(args))
            platform = options.pop("platform")
            for path, argument in options.items():
                override(config, path.split("."), argument)
            return launch(deployment, platform, config) or 0
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"denseharness: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
