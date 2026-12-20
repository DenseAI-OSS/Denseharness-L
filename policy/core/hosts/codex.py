"""Drive the native CLI with its official configuration and authentication."""

import json
import os
import shutil
import signal
import subprocess
from contextlib import suppress

from ..agent import ASSETS, CODEX_MODEL_SETTINGS, read_codex_settings
from ..deployment import copy_unit, within


VERSION = "0.172.0"
ENV_KEYS = {
    "PATH", "LANG", "LC_ALL", "LC_CTYPE", "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTPS_PROXY",
    "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "all_proxy", "no_proxy",
}


def inline_toml(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{inline_toml(key)} = {inline_toml(item)}"
                                 for key, item in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(map(inline_toml, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


class CodexHost:
    def __init__(self, root, *, agent=None):
        self.codex_home = within(root, ".codex", description="Codex home")
        self.settings = read_codex_settings()
        if agent is not None:
            self.settings.update({name: agent[name] for name in CODEX_MODEL_SETTINGS if name in agent})

    def preflight(self):
        result = subprocess.run(["codex", "--version"], check=True, text=True, stdout=subprocess.PIPE)
        self.version = result.stdout.strip()
        if self.version.split()[-1:] != [VERSION]:
            raise RuntimeError(f"DenseHarness requires Codex CLI {VERSION}, found {self.version}")
        if not within(self.codex_home, "auth.json", description="Codex login").is_file():
            raise RuntimeError(f'Run CODEX_HOME="{self.codex_home}" codex login in this deployment')

    def launch(self, workdir, url, token, log, errors, *, skills, prompt_file):
        skill_root = workdir / ".agents" / "skills"
        skill_root.mkdir(parents=True)
        for name, source in skills.items():
            copy_unit(source, skill_root / name)
        shutil.copyfile(ASSETS / "base_instructions.md", workdir / "base_instructions.md")
        settings = self.settings.copy()
        settings.update({
            "model_instructions_file": str(workdir / "base_instructions.md"),
            "sqlite_home": str(workdir),
            "log_dir": str(workdir),
            "mcp_servers": {"robot": {**settings["mcp_servers"]["robot"], "url": url}},
        })
        args = ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config",
                "--ignore-rules", "--json"]
        for key, value in settings.items():
            args.extend(("-c", f"{key}={inline_toml(value)}"))
        env = {key: os.environ[key] for key in ENV_KEYS if key in os.environ}
        no_proxy = ",".join(filter(None, (env.get("NO_PROXY"), env.get("no_proxy"), "127.0.0.1")))
        env.update(CODEX_HOME=str(self.codex_home), DENSEHARNESS_MCP_TOKEN=token, NO_PROXY=no_proxy,
                   no_proxy=no_proxy, TMPDIR=str(workdir),
                   RUST_LOG="warn,opentelemetry_sdk=off,opentelemetry_otlp=off")
        return subprocess.Popen(
            [*args, "--", prompt_file.read_text()],
            cwd=workdir, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=errors,
            start_new_session=True,
        )

    def stop(self, process):
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
