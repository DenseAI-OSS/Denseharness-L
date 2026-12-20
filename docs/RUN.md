# Reproduce the frozen evaluation

## Scope and dependencies

The policy uses Codex CLI 0.177.4, model identifier `gpt-6.3-astra`, high reasoning effort and no fine-tuned weights. No immutable provider-side weight identifier was exposed. Access to the same model through the reviewer's billing route must be confirmed separately. The original study used a subscription. No credentials, model binaries or benchmark data are distributed here.

Use a dedicated Ubuntu 24.04 x86-64 host with Python 3.12, bubblewrap, libseccomp2, strace, GNU coreutils, Git and working nested unprivileged namespaces. Docker with NVIDIA GPU support and the GPU, Vulkan and EGL mounts in [evaluate.py](../harness/evaluate.py) is required for the simulator. The simulator checkout and image are provisioned separately by the benchmark operator.

| Runtime item | Original identifier |
| --- | --- |
| Benchmark | [a24474287350d93fb878b008948428f0fc804a2b](https://github.com/RoboMME/robomme_benchmark/tree/a24474287350d93fb878b008948428f0fc804a2b) |
| Image tag | `robomme:cuda12.4` |
| Image ID and runtime files | [freeze.json](../harness/manifests/freeze.json) and [runtime.json](../harness/manifests/runtime.json) |
| CLI executable digests | [cli.sha256](../harness/manifests/cli.sha256) |
| Python distribution versions | [requirements.txt](../harness/requirements.txt) |

## Prepare on a reviewer host

Run the following blocks in the same shell, starting at the checkout root. Use an interpreter at `/usr/bin/python3.12` with venv available. Supply the two matching Linux executables from an authorized Codex distribution. Never place authentication files inside the repository.

```bash
cd harness
export CODEX_BIN_DIR=/path/to/authorized/codex-distribution
mkdir -p inputs/runtime/bin
install -m 700 "$CODEX_BIN_DIR/codex" inputs/runtime/bin/
install -m 700 "$CODEX_BIN_DIR/codex-code-mode-host" inputs/runtime/bin/
sha256sum --check manifests/cli.sha256
/usr/bin/python3.12 -m venv --without-pip inputs/runtime/venv
/usr/bin/python3.12 -m venv /tmp/dhl-package-installer
/tmp/dhl-package-installer/bin/python -m pip --python inputs/runtime/venv install --no-deps -r requirements.txt
/usr/bin/python3 -IB verify.py
/usr/bin/python3 -IB evaluate.py
```

Keep [frozen-extras.zip](../harness/manifests/frozen-extras.zip) in place. The launcher combines the 50 tracked policy files with 32 archived files in a separate `harness/runtime-copy/` directory. It verifies the complete inventory against the original [policy manifest](../harness/manifests/policy.json) and restores the recorded permissions. No release downloads are required for evaluation.

Use the recorded runtime if available. Installing equal versions does not guarantee byte-identical builds. The original venv was created at `/venv` and is mounted there in the worker sandbox. No environment activation is required.

## Execute on the authorized reproduction host only

From the same `harness/` directory, set `DHL_AUTH` to the absolute path of an external, private CLI file for a dedicated evaluator identity. The transport copies it into a fresh temporary CLI home per episode. Check the assigned GPU is idle and reserve it exclusively. Use the benchmark team's prepared checkout, data and exact local image. A locally rebuilt image may have a different ID. The launcher will reject it.

```bash
export DHL_AUTH=/secure/reviewer-codex/auth.json
/usr/bin/python3 -IB evaluate.py --run \
  --benchmark /absolute/path/to/robomme_benchmark \
  --output /absolute/path/outside/repository/dhl-reproduction --gpu 0
```

Without `--run` the program only checks the release and lists the plan size. The command with `--run` consumes model quota. This reproduction launcher runs all 800 cases sequentially on a reserved GPU. The original campaign used eight concurrent, independent slots, staggered by five seconds. Reuse the same output directory to skip closed cases. A dispatch lacking a receipt stops the process for reconciliation. Never authorize a replay of an uncertain action. An episode is successful only when the native receipt reports success. Keep all other outcomes in the denominator.

## Limitations

The publication launcher was tested with offline integrity checks and a dry plan. This package has not been used for another benchmark evaluation. The original frozen worker, model host, wire format, observation adapter and prompt are retained. The public wrapper replaces the operator's multi-host SSH scheduler. Keep the output directory private. Do not publish authentication material or held-out logs.


## Verify the records

The [v1.0 records release](https://github.com/DenseAI-OSS/Denseharness-L/releases/tag/v1.0) contains the development export, evaluation receipts, audit report and supporting evidence. Download both files to an empty directory outside the checkout and run these commands there.

```bash
sha256sum -c Denseharness-L-records-v1.0.tar.gz.sha256
tar -xzf Denseharness-L-records-v1.0.tar.gz
cd Denseharness-L-records-v1.0
sha256sum --quiet -c SHA256SUMS
```

Open the extracted `README.md` for the evidence index. Read the logs as data. Commands quoted in session records were executed in the original isolated environment.
