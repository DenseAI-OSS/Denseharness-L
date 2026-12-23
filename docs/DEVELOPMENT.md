# Re-run development

Use this path to have a fresh coding agent build a new program under **Hybrid R10**. To reproduce the reported evaluation with the submitted policy, follow [Run the evaluation](RUN.md#run-the-evaluation) separately. The original records remain in [v1.0](https://github.com/DenseAI-OSS/Denseharness-L/releases/tag/v1.0).

| Stage | Agent / framework | Backbone model and version |
| --- | --- | --- |
| Development | Denseharness-L developer and rollout workers, Codex CLI 0.177.4 | OpenAI `gpt-6.3-astra`, High |
| Inference (testing) | Denseharness-L episode worker, Codex CLI 0.177.4 | OpenAI `gpt-6.3-astra`, High |

The hosted model has no exposed weight revision. Model output, selected programs, rollout counts and costs may vary. The original 86 starts and 747 successes describe one historical run. Neither is a stopping condition.

## Inputs and trust boundary

Use a dedicated reviewer host. The operator provisions the following inputs before starting the agent.

1. Follow [host preparation](RUN.md#prepare-on-a-reviewer-host) for the exact Linux dependencies, CLI executables and clean Python environment. The development launcher uses `harness/inputs/runtime` by default. To supply the same `bin/` and `venv/` layout outside the checkout, pass `--runtime /absolute/path` at initialization.
2. Obtain the [released H5 training data](https://huggingface.co/datasets/Yinpei/robomme_plus_data_h5). Place the 16 regular files from [h5.sha256](../development/agent/h5.sha256) in a single read-only directory. Materialize any dataset cache links. Even subset runs use the same 50 public demonstrations.
3. Use a clean, operator-controlled [simulator checkout](https://github.com/RoboMME/robomme_benchmark/tree/a24474287350d93fb878b008948428f0fc804a2b) with the prepared assets and exact Docker image from [freeze.json](../harness/manifests/freeze.json). The account must be able to run Docker with its own UID/GID. Reserve an idle NVIDIA GPU with the Vulkan and EGL mounts listed in [training.py](../development/training.py). Keep simulator files outside the agent workspace.
4. The operator reads seven public documents from Git revision `3447fda0874059a278509b141e2fdab856a7a360` in that checkout. If its history is shallow, fetch that commit before initialization or pass `--documents /absolute/path` with the seven flat files named and hashed in [documents.json](../development/agent/documents.json). The simulator stays on its own pinned revision.

The [launcher](../development/launch.py) verifies the [51-file starting template](../development/agent/starter.zip) against the recorded initial revision `02c6cee2aa42f995d98a170c7d9f3c07d0f15467b283c1a2aaed45eaf5927454`. The developer gets the [original instructions](../development/agent/DEVELOPER.md), a phase marker, any subset restriction and the [training tool contract](../development/agent/train.py). The operator creates a new workspace. The agent's command sandbox cannot see the published solution, previous runs, benchmark source, held-out material, login files or the host's Docker socket.

## Initialize and check

Run in Bash from the repository root after host preparation. If still in `harness/`, return to the root with `cd ..`. Replace the paths below. Use a fresh absolute directory under a private parent outside the checkout. Keep the same directory for the entire run, including interruptions.

```bash
set -euo pipefail
umask 077
BENCH=/absolute/path/to/robomme_benchmark
DEMOS=/absolute/path/to/plus-h5
RUN=/absolute/path/to/private/review-01
review() { /usr/bin/python3 -IB development/launch.py "$@" --root "$RUN"; }
review init --benchmark "$BENCH" --demos "$DEMOS"
review check
review smoke
review status
```

For a selected subset, replace **only** the initialization command above with the following command. Task selection is fixed for the run. The operator restricts both simulator access and the generated program's test plan to these tasks.

```bash
review init --benchmark "$BENCH" --demos "$DEMOS" --tasks BinFill MoveCube
```

`check` verifies demonstration hashes, isolation and the 50-episode inventory. `smoke` tests the synthetic robot interface and replay. Neither invokes a model or a simulator. Without any external inputs, run the repository checks with `/usr/bin/python3 -IB -m unittest discover -s development/tests`.

## Develop and seal

Use the [subscription or API login instructions](RUN.md#choose-a-codex-login) from `harness/` and return to the checkout root. Keep `DHL_AUTH` set to an absolute, owner-only auth file outside both the checkout and study. Only the trusted model host receives it. Use dedicated access for each stage as agreed with the reviewer. An optional `review probe --run` checks the rollout CLI on a synthetic endpoint and consumes model quota.

```bash
review offline --run
review prepare --benchmark "$BENCH"
review train --benchmark "$BENCH" --gpu 0 --run
review status
review freeze
review test
```

- **Offline** uses the model and public demonstrations without simulator access. The developer writes `HANDOFF.md`. The operator verifies the session before preparing the official `benchmark_io` study with a fresh counter.
- **Train** uses the same developer workspace. The agent reads the handoff, queries training seeds and requests `episode-check TASK` or `episode-run TASK TRAINING_SEED`. A real rollout uses a fresh model and a read-only revision. The [controller](../harness/service/controller.py) binds each start to that revision and enforces at most ten starts per task, including failures and interruptions. A status query or synthetic check consumes no start. The local Docker bridge replaces the historical remote scheduler.
- **Freeze** requires training coverage of every selected task, a successful handoff, reconciled counts, feedback and revision receipts, an `episode.py` entry point and the agent's `FINAL.json` pointing to its selection report. The operator seals that program under `$RUN/sealed/`. A sealed study rejects development commands.
- **Test** without `--run` verifies the seal and prints the new program's plan size. Expect 50 cases per selected task, or 800 by default.

If a clean session ends before selection, continue the relevant phase in the same study. Never initialize a replacement ledger, edit agent output manually, remove a receipt or retry an uncertain dispatch. If reconciliation fails, preserve the entire directory for review and stop.

## Test the newly generated program

The following command spends inference quota and uses the selected GPU. Run only after the operator has reviewed the freeze. Keep test outputs away from all development sessions.

```bash
review test --benchmark "$BENCH" --gpu 0 --run
review status
```

The test worker receives the sealed candidate with no development data, feedback or training endpoint. Each case has a claim and a receipt. Resume with the same command to skip closed cases. An unresolved claim stops dispatch. Only native successes count. Testing a generated program is separate from the official 800-case run of the [submitted final solution](RUN.md#run-the-evaluation).

## Evidence and limits

Preserve the private run directory, including `operator.jsonl`, `engine/evidence/` (sessions, commands, revisions and model output), `engine/feedback/`, `simulator/study/`, `receipts/`, `sealed/`, `FROZEN` and `test/`. Review paths, credentials and held-out content before exporting anything. Follow the [RoboMME-Plus audit process](https://github.com/RoboMME/robomme_benchmark/blob/main/doc/robomme_plus/agentic_development.md) for each new study. A local integrity check does not confer an audit verdict.

The reviewer launcher was checked with the public demonstration set and a synthetic development, seal and worker exercise. The Docker/GPU path and paid API access still need validation on a provisioned reviewer host. See [verification and quota](RUN.md#official-verification).
