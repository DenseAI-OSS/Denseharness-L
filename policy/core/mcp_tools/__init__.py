"""Register the selected tools from the public robot tool suite."""

from importlib import import_module


TOOL_NAMES = ("observe", "execute_actions", "measure", "notes", "run_python")


def register_tools(mcp, episode, *, tools=TOOL_NAMES, worker_prefix=None, shared_site=None):
    if getattr(episode, "platform_tools", None) is not None:
        return episode.platform_tools(mcp, episode, tools)
    for name in tools:
        tool = import_module(f".{name}", __name__)
        if name == "run_python":
            tool.register(mcp, episode, worker_prefix=worker_prefix, shared_site=shared_site)
        else:
            tool.register(mcp, episode)
