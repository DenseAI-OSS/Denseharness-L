# Reproduce the frozen evaluation

## Scope and dependencies

The policy uses Codex CLI 0.177.4, model identifier `gpt-6.3-astra`, high reasoning effort and no fine-tuned weights. No immutable provider-side weight identifier was exposed. Access to the same model through the reviewer's billing route must be confirmed separately. The original study used a subscription. No credentials, model binaries or benchmark data are distributed here.

Use a dedicated Ubuntu 24.04 x86-64 host with Python 3.12, bubblewrap, libseccomp2, strace, GNU coreutils, Git and working nested unprivileged namespaces. Docker with NVIDIA GPU support and the GPU, Vulkan and EGL mounts in [evaluate.py](evaluate.py) is required for the simulator. The simulator checkout and image are provisioned separately by the benchmark operator.

| Runtime item | Original identifier |
| --- | --- |
| Benchmark | [a24474287350d93fb878b008948428f0fc804a2b](https://github.com/RoboMME/robomme_benchmark/tree/a24474287350d93fb878b008948428f0fc804a2b) |
| Image tag | `robomme:cuda12.4` |
| Image ID and runtime files | [freeze.json](provenance/freeze.json) and [runtime.json](provenance/runtime.json) |
| CLI executable digests | [cli.sha256](provenance/cli.sha256) |
| Python distribution versions | [requirements.txt](requirements.txt) |

## Prepare on a reviewer host

From the checkout root, use an interpreter at `/usr/bin/python3.12` with venv available. Supply the two matching Linux executables from an authorized Codex distribution. Never place authentication files inside the repository.

```bash
export CODEX_BIN_DIR=/path/to/authorized/codex-distribution
mkdir -p inputs/runtime/bin
install -m 700 "$CODEX_BIN_DIR/codex" inputs/runtime/bin/
install -m 700 "$CODEX_BIN_DIR/codex-code-mode-host" inputs/runtime/bin/
sha256sum --check provenance/cli.sha256
/usr/bin/python3.12 -m venv --without-pip inputs/runtime/venv
/usr/bin/python3.12 -m venv /tmp/dhl-package-installer
/tmp/dhl-package-installer/bin/python -m pip --python inputs/runtime/venv install --no-deps -r requirements.txt
/usr/bin/python3 -IB verify.py
/usr/bin/python3 -IB evaluate.py
```

Keep [frozen-extras.zip](provenance/frozen-extras.zip) in the checkout. The launcher restores the [complete frozen policy](provenance/README.md#reproduction-boundary) in a separate runtime directory. No manual extraction is needed.

Development archives are optional for running the frozen policy. See the [record guide](records/README.md) for archive verification.

Use the recorded runtime if available. Installing equal versions does not guarantee byte-identical builds. The original venv was created at `/venv` and is mounted there in the worker sandbox. No environment activation is required.

## Execute on the authorized reproduction host only

Set `DHL_AUTH` to the absolute path of an external, private CLI file for a dedicated evaluator identity. The transport copies it into a fresh temporary CLI home per episode. Check the assigned GPU is idle and reserve it exclusively. Use the benchmark team's prepared checkout, data and exact local image. A locally rebuilt image may have a different ID. The launcher will reject it.

```bash
export DHL_AUTH=/secure/reviewer-codex/auth.json
/usr/bin/python3 -IB evaluate.py --run \
  --benchmark /absolute/path/to/robomme_benchmark \
  --output /absolute/path/outside/repository/dhl-reproduction --gpu 0
```

Without `--run` the program only checks the release and lists the plan size. The command with `--run` consumes model quota. This reproduction launcher runs all 800 cases sequentially on a reserved GPU. The original campaign used eight concurrent, independent slots, staggered by five seconds. Reuse the same output directory to skip closed cases. A dispatch lacking a receipt stops the process for reconciliation. Never authorize a replay of an uncertain action. An episode is successful only when the native receipt reports success. Keep all other outcomes in the denominator.

## Limitations

The publication launcher was tested with offline integrity checks and a dry plan. This package has not been used for another benchmark evaluation. The original frozen worker, model host, wire format, observation adapter and prompt are retained. The public wrapper replaces the operator's multi-host SSH scheduler. Keep the output directory private. Do not publish authentication material or held-out logs.
