# Denseharness-L

**RoboMME-Plus · Agentic · Hybrid R10**  
A single model observes a tabletop scene, remembers earlier events and writes short control programs during each episode.

[Method](docs/method.md) · [Reproduce](RUN.md) · [Frozen policy](policy/platforms/plus) · [Development records](records/README.md) · [Evaluation history](provenance/README.md)

## What the robot sees

A front camera shows the table. A wrist camera moves with the gripper. The controller receives RGB-D frames, calibration, robot state, a language goal, control limits and public feedback. It can revisit the conditioning video and what happened since reset. The model infers object positions from these observations.

| Tool | Role |
| --- | --- |
| `observe` | Inspect a live view, an earlier frame, a crop or a contact sheet |
| `measure` | Backproject pixels using recorded depth and camera calibration |
| `run_python` | Compute on this episode’s history and run bounded feedback loops |
| `execute_actions` | Follow Cartesian waypoints with interpolation and optional stopping conditions |
| `notes` | Keep an episode-local account of identities, events and remaining work |

## Release scope

| Item | Value |
| --- | --- |
| Model | `gpt-6.3-astra` with high reasoning effort, Codex CLI 0.177.4 |
| Development | 50 released H5 demonstrations and 86 counted training starts on 16 tasks |
| Budget | At most 10 starts per task, including failed and interrupted work |
| Policy commit | `be1b7ed4bff10674d1e5e168a7d6811f7caca7c5` |
| Evaluation | One frozen policy, 16 tasks × 50 cases, `ee_pose`, 720 s per episode |
| Verification | No official benchmark result is claimed here |

The [training table](provenance/training-tasks.csv) measures development activity. It includes repeats, targeted revisions and failed starts. It cannot be used to estimate a held-out score.

## Check the release offline

```sh
/usr/bin/python3 -IB verify.py
/usr/bin/python3 -IB evaluate.py
```

Both commands are read-only and work without the development archives. See the [record guide](records/README.md) to download and verify the five separate GitHub Release assets. The second prints the evaluation plan. See [RUN.md](RUN.md) for actual execution and external dependencies.

The published policy is byte-identical to the saved program. The surrounding repository also contains the release launcher, training ledger, archive checksums and documentation. Its Git revision is separate from the original policy commit. The original template README inside `policy/` documents the generic template. Use the instructions at the root for this experiment.

## Attribution

Built from the shared DenseHarness template for [RoboMME-Plus](https://github.com/RoboMME/robomme_benchmark). The benchmark, dataset, model, CLI and credentials are supplied separately. No model weights were trained for this release.
