"""Resolve the prompt, project skills and robot tools for one platform run."""

from pathlib import Path

from .deployment import IDENTIFIER, read_toml, within
from .mcp_tools import TOOL_NAMES


ASSETS = Path(__file__).with_name("assets")
REQUIRED_TOOLS = ("observe", "execute_actions")
CODEX_MODEL_SETTINGS = ("model", "model_reasoning_effort")


def read_codex_settings():
    return read_toml(ASSETS / "codex.toml")


def _names(config, key, default):
    values = config.get(key, default)
    if not isinstance(values, list) or not all(isinstance(name, str) for name in values):
        raise ValueError(f"agent.{key} must be a list of names")
    if len(set(values)) != len(values):
        raise ValueError(f"agent.{key} contains duplicate names")
    return values


def select_agent(platform, config):
    if not isinstance(config, dict):
        raise ValueError("agent must be a table")
    unknown_keys = config.keys() - {"skills", "mcp_tools", *CODEX_MODEL_SETTINGS}
    if unknown_keys:
        raise ValueError(f"Unknown agent settings: {', '.join(sorted(unknown_keys))}")
    for name in CODEX_MODEL_SETTINGS:
        if name in config and (not isinstance(config[name], str) or not config[name].strip()):
            raise ValueError(f"agent.{name} must be a nonempty string")

    tools = _names(config, "mcp_tools", list(TOOL_NAMES))
    unknown_tools = set(tools).difference(TOOL_NAMES)
    if unknown_tools:
        raise ValueError(f"Unknown agent.mcp_tools: {', '.join(sorted(unknown_tools))}")
    missing_tools = [name for name in REQUIRED_TOOLS if name not in tools]
    if missing_tools:
        raise ValueError(f"agent.mcp_tools must include {', '.join(missing_tools)}")

    default_skills = sorted(path.parent.name for path in ASSETS.glob("skills/*/SKILL.md"))
    skills = {}
    for name in _names(config, "skills", default_skills):
        if not IDENTIFIER.fullmatch(name):
            raise ValueError(f"Invalid agent.skills name: {name!r}")
        directory = Path("skills") / name
        for root in (platform, ASSETS):
            if within(root, directory / "SKILL.md", description="agent.skills").is_file():
                skills[name] = root / directory
                break
        else:
            raise ValueError(f"Unknown agent.skills name: {name!r}")

    prompt_file = within(platform, "prompt.md", description="prompt")
    if not prompt_file.is_file():
        prompt_file = ASSETS / "prompt.md"
    return skills, tuple(tools), prompt_file
