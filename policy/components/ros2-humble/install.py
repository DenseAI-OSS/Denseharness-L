"""Provide the local ROS filesystem to native child processes."""

def ros_command(prefix, arguments):
    """Use the unpacked ROS prefix at its native location inside a subprocess."""
    root = prefix / "sysroot"
    return [
        "bwrap", "--die-with-parent", "--ro-bind", "/", "/", "--dev", "/dev", "--tmpfs", "/opt",
        "--ro-bind", root / "opt/ros/humble", "/opt/ros/humble",
        "--bind", prefix, prefix, "--",
        "bash", "-c",
        'source /opt/ros/humble/setup.bash || exit; '
        'export LD_LIBRARY_PATH="$1/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"; '
        'export PYTHONPATH="$1/usr/lib/python3/dist-packages:${PYTHONPATH:-}"; '
        'export CMAKE_PREFIX_PATH="$1/usr:${CMAKE_PREFIX_PATH:-}"; shift; exec "$@"',
        "denseharness-ros", root, *arguments,
    ]
