"""Make Debian MoveIt CMake files resolve their local sysroot dependencies."""

import re


SYSTEM_PATH = re.compile(r'(?<=[\s";])(/usr/(?:include|lib/x86_64-linux-gnu)(?:/[^\s";)]+)?)')


def install(deployment, unit, platform, prefix, interpreter, sources, environment):
    root = prefix / "sysroot"

    def local_path(match):
        original = match[1]
        name = original.rsplit("/", 1)[-1]
        # Keep the standard C runtime and linker scripts paired with the host compiler.
        if name.startswith(("libc.so", "libm.so", "libpthread.so", "libdl.so")):
            return original
        local = root / original.lstrip("/")
        return local.as_posix() if local.exists() else original

    for directory in (root / "opt/ros/humble/share", root / "usr/lib/x86_64-linux-gnu/cmake"):
        for path in directory.rglob("*.cmake"):
            if not path.is_symlink():
                original = path.read_text()
                updated = SYSTEM_PATH.sub(local_path, original)
                if updated != original:
                    path.write_text(updated)
