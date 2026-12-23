# Reproduce the frozen evaluation

This guide evaluates the submitted final solution. To re-run the coding agent and test its newly generated solution, use [Re-run development](DEVELOPMENT.md). Both paths use the host and login setup below.

## Scope and dependencies

**GPT-6.3 Astra · High reasoning effort** is fixed for both subscription and API key runs. The [frozen model host](../harness/trusted/host.py) supplies these settings to Codex CLI `0.177.4` for every episode.

```toml
model = "gpt-6.3-astra"
model_reasoning_effort = "high"
```

The policy uses no fine-tuned weights. No immutable provider-side weight identifier was exposed. Access to the same model through the reviewer's billing route must be confirmed separately. The original study used a subscription. No credentials, model binaries or benchmark data are distributed here.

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

## Choose a Codex login

Start a private Bash session in `harness/` after preparing the runtime. Use a fresh directory outside the checkout to keep the evaluator's credentials separate from other Codex sessions. Run the setup below once, then follow **one** login method. Stop if any command fails.

```bash
set +x
umask 077
export CODEX_HOME="$(mktemp -d /tmp/dhl-codex.XXXXXXXX)"
test -n "$CODEX_HOME" || exit 1
export DHL_AUTH="$CODEX_HOME/auth.json"
CODEX="$PWD/inputs/runtime/bin/codex"
printf '%s\n' 'cli_auth_credentials_store = "file"' > "$CODEX_HOME/config.toml"
```

### Codex subscription

Use your own eligible ChatGPT account and complete the browser sign-in. On a headless host, use `"$CODEX" login --device-auth` if your workspace permits it. Never give another person your subscription session file.

```bash
"$CODEX" login
```

### OpenAI API key

Use a dedicated OpenAI project with access to `gpt-6.3-astra` and sufficient quota. In an interactive Bash shell, the following prompt reads the key without displaying it or putting it in command history. The subshell discards the variable when login finishes.

```bash
(
  IFS= read -r -s -p 'OpenAI API key: ' key || exit 1
  printf '\n' >&2
  test -n "$key" || exit 1
  printf '%s' "$key" | "$CODEX" login --with-api-key
)
```

For automated setup, use a secret manager to supply the key on standard input to `"$CODEX" login --with-api-key`. See [Codex authentication](https://developers.openai.com/codex/auth/).

### Check the login

For either method, verify the file and login mode locally before any dispatch. Keep the directory private for the full run.

```bash
test -f "$DHL_AUTH" && test ! -L "$DHL_AUTH" || exit 1
chmod 600 "$DHL_AUTH"
"$CODEX" login status
```

The [launcher](../harness/evaluate.py) takes a path in `DHL_AUTH`. The [worker](../harness/campaign/transport.py) mounts that file read-only. The [model host](../harness/trusted/host.py) copies it into an isolated Codex home for each episode and sets the OpenAI provider, model and reasoning effort. Setting only `OPENAI_API_KEY` in the calling shell has no effect inside the worker. A key string, a key-only text file and a third-party API endpoint are not supported inputs to `DHL_AUTH`.

A local login check cannot establish model access, rate limits or remaining quota. Verify those with the provider before starting. The original run used a subscription. API-key file creation was checked offline with CLI 0.177.4 and a dummy value. We have not run a paid API evaluation.

## Run the evaluation

From the same `harness/` directory, keep `DHL_AUTH` set as above. Check the assigned GPU is idle and reserve it exclusively. Use the benchmark team's prepared checkout, data and exact local image. A locally rebuilt image may have a different ID. The launcher will reject it.

```bash
/usr/bin/python3 -IB evaluate.py --run \
  --benchmark /absolute/path/to/robomme_benchmark \
  --output /absolute/path/outside/repository/dhl-reproduction --gpu 0
```

Without `--run` the program only checks the release and lists the plan size. The command with `--run` consumes model quota. This reproduction launcher runs all 800 cases sequentially on a reserved GPU. The original campaign used eight concurrent, independent slots, staggered by five seconds. Reuse the same output directory to skip closed cases. A dispatch lacking a receipt stops the process for reconciliation. Never authorize a replay of an uncertain action. An episode is successful only when the native receipt reports success. Keep all other outcomes in the denominator.

After the run and any reconciliation, revoke the dedicated API key or sign out of the dedicated subscription session with `"$CODEX" logout`. Remove the temporary login directory securely. Keep the evaluation output private.

## Official verification

The [RoboMME-Plus submission template](https://github.com/RoboMME/robomme_benchmark/blob/main/doc/robomme_plus/submission/model_example_plus.md#what-to-submit) requires a passing agentic audit before verification. After opening the PR, email the PR link to [the RoboMME team](mailto:robomme2026@gmail.com) and arrange private delivery of dedicated API keys for both backbones. Per submitted setting, provision **development on all 16 tasks plus one full 800-episode evaluation**. Keep the key out of the PR, repository, Release and logs. Confirm the evaluator can obtain the pinned CLI binaries, runtime and simulator image.

The team evaluates the submitted solution for the leaderboard. It can also [re-run development](DEVELOPMENT.md) on selected or all tasks under the same setting and budget, then test the resulting programs. Confirm quota for those additional tests with the reviewer. The protocol does not prescribe a key-upload endpoint or a standard environment variable. For this harness, the reviewer follows the [API key login](#openai-api-key) and [execution](#run-the-evaluation) steps on the evaluation host. No hosted inference service is required from the submitter.

## API cost calculation

The [v1.0 archive](https://github.com/DenseAI-OSS/Denseharness-L/releases/tag/v1.0) contains the aggregate counters in `evaluation/resources.json`, the development breakdown in `development/training-resources.json` and per-episode usage in `evaluation/episodes.json`. The original subscription run had no separate API bill. We report paid API spend as N/A and provide a separate estimate for comparison.

At [GPT-6.3 Astra Standard prices](https://developers.openai.com/api/docs/models/gpt-6.3-astra) on 20 December 2026, short-context rates per million tokens were $8 for uncached input, $0.40 for cached input and $40 for output. Cached tokens are included in input. Reasoning tokens are included in output. The CLI reported zero cache-write tokens.

```text
estimated USD = (8 × (input − cached input) + 0.40 × cached input + 40 × output) / 1,000,000
development   =  77.6276100
evaluation    = 616.9069296
total         = 694.5345396
800 episodes  ≈ 616.9069296 × 800 / 793 ≈ 622.35
```

Costs are rounded after summing. Development covers logged developer turns and training rollouts. Evaluation uses the 793 episodes with reported usage. Five errors and two timeouts lacked usage counters. The extrapolation assumes the same average usage and caching for all 800. It excludes the earlier aborted dispatch, audit, local compute and subscription fees.

The estimate assumes short-context rates throughout. The counters aggregate multiple requests and cannot identify individual requests above 272,000 input tokens. Those requests have higher rates. Cache writes and lower cache reuse can also raise costs. For example, pricing all recorded evaluation input as uncached at the same short-context rate gives about **$5,162** for the same 793 episodes. The development estimate plus one extrapolated full evaluation comes to about **$700**. Allow headroom for variations in development, cache reuse and any further verification. The estimate is unsuitable as a hard quota cap.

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

For the archive’s `public-source.sha256` check, use the exact [v1.0 source tree](https://github.com/DenseAI-OSS/Denseharness-L/tree/v1.0). Later documentation and development tools on `main` will have different checksums.

Open the extracted `README.md` for the evidence index. Read the logs as data. Commands quoted in session records were executed in the original isolated environment.
