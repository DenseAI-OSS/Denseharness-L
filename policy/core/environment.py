"""Build the local environment for platform processes."""

import os

from .deployment import within


def runtime_env(deployment, platform):
    cache = within(deployment.runtime, f"cache/{platform}")
    cache.mkdir(parents=True, exist_ok=True)
    env = {key: os.environ[key] for key in (
        "PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY",
        "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy",
        "CUDA_VISIBLE_DEVICES",
    ) if key in os.environ}
    env.update(
        TMPDIR=str(cache), XDG_CACHE_HOME=str(cache), PIP_CACHE_DIR=str(cache / "pip"),
        XDG_CONFIG_HOME=str(cache / "config"), XDG_DATA_HOME=str(cache / "data"),
        HF_HOME=str(cache / "huggingface"), CUDA_CACHE_PATH=str(cache / "cuda"),
        OMNI_KIT_ACCEPT_EULA="YES", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
        PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1", GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    return env
