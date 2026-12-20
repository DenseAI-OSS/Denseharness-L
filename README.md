# Denseharness-L

**A lightweight agentic robot harness built to unlock foundation model capabilities on [RoboMME-Plus](https://github.com/RoboMME/robomme_benchmark).**

`Target Benchmark: RoboMME-Plus` · `Track: Agentic` · `Setting: Hybrid (R10)`

[Method](docs/method.md) · [Run Guide](RUN.md) · [Policy Implementation](policy/platforms/plus)

---

## Overview

**Denseharness-L** is an open-source robotic control harness designed for **RoboMME-Plus**, targeting the **Agentic** track under the **Hybrid (R10)** adaptation setting (released demonstrations plus at most 10 online simulator rollouts per task during development).

Rather than building heavy task pipelines or training task-specific policies, Denseharness-L keeps the harness thin and general. A single foundation model observes a tabletop scene, revisits past events, computes in calibrated 3D space, and writes short closed-loop control programs on the fly—sharing the exact same prompt, skills, and tools across all 16 tasks.

---

## Design Philosophy: Light Harness, Strong Base Model

Most of the intelligence should live in the foundation model, not in brittle scaffolding. Denseharness-L follows four core principles:

- **Thin scaffolding, full model agency.** One general-purpose model (`gpt-6.3-astra`, high reasoning effort) owns the entire episode end to end: semantic reasoning, event memory, perception code, trajectory planning, execution, and recovery. There are no fine-tuned weights and no task-specific branches.
- **Minimal, orthogonal tool surface.** Instead of dozens of specialized robot APIs, the model interacts with the environment through just five composable MCP primitives: `observe`, `measure`, `run_python`, `execute_actions`, and `notes`.
- **Guidance over hardcoding.** Domain knowledge is packaged into three concise, general-purpose skills (`memory`, `perception`, `motion`) that offer workflows and physical priors as hypotheses to verify—never rigid scripts or silent action overrides.
- **Stateless across episodes.** Working memory exists strictly within the current episode and resets cleanly before the next one.

---

## Optimizations for RoboMME-Plus

RoboMME-Plus stresses long-horizon memory, occluded or swapped object identities, 3D visual grounding, and responsive tabletop manipulation. Denseharness-L focuses its engineering effort on four targeted bottlenecks:

### 1. Historical Information Access
- **Lossless episode spooling:** Separates the initial conditioning `video` (up to 512 uniformly timestamped frames preserving both endpoints) from live `exec` steps (every control step retained losslessly with original timestamps, robot state, and calibrated RGB-D).
- **Fast local retrieval:** Separates lightweight state/metadata queries (`series`) from on-demand image and depth streaming (`frame`, `cam`), enabling dense temporal analysis without extra simulator RPCs.

### 2. Historical Information Summarization
- **Multi-scale visual browsing:** `observe` generates labeled contact sheets (`overview`, up to 32 frames) and supports direct lookup by retained frame index or original timestamp (`times_s`), letting the model scan long histories cheaply before zooming into key transitions.
- **Structured episode memory:** `notes` maintains an append-only progress and identity log that survives context compaction, while `run_python` provides an episode-local JSON store (`r.save` / `r.load`) for intermediate event summaries and reusable helper code.

### 3. RGB-D Observation Optimization
- **Dual-view calibrated sensing:** Exposes synchronized `front` and `wrist` RGB-D streams together with per-frame camera intrinsics and `camera_to_world` extrinsics.
- **Resolution-aware visual packing:** Automatically budgets contact-sheet scaling by actual cropped pixel area so high-magnification crops stay sharp without overflowing payload limits, with optional normalized depth visualization.
- **First-class 3D geometry:** Built-in optical backprojection (`measure`, `world`, `cloud`, `project`) accounts for pixel-center alignment, supports world-plane intersection and local surface neighborhood statistics, and lets the model reason directly in metric robot coordinates.

### 4. Action & Execution Optimization
- **Smooth batched Cartesian control:** Native absolute `ee_pose` trajectories (`[x, y, z, roll, pitch, yaw, grip]`) support multi-waypoint batching, smoothstep translational easing, shortest-path rotational interpolation (Slerp), and explicit holds.
- **Closed-loop execution in code:** `run_python` lets the model run bounded feedback loops (up to 320 control ticks per call at 20 Hz), coupling live re-localization, pose tracking, and motion updates inside a single turn.
- **Sensor-guarded motion:** Action batches support optional real-time pause conditions on tracking error, gripper finger width bounds, and kinematic joint margins, stopping early and returning live state so the model can recover cleanly.

---

## The Five-Tool Interface

| Tool | Purpose |
| --- | --- |
| `observe` | Inspect live or historical views, overview contact sheets, cropped zooms, or depth maps |
| `measure` | Backproject pixels to metric 3D coordinates using calibrated depth or a horizontal plane |
| `run_python` | Analyze episode history, process calibrated RGB-D clouds, and run bounded closed-loop control |
| `execute_actions` | Execute interpolated Cartesian `ee_pose` trajectories with optional sensor pause guards |
| `notes` | Record and recall episode-local progress, object identities, counts, and next steps |

---

## Configuration & Setup

| Component | Setting |
| --- | --- |
| Base model | `gpt-6.3-astra` (`reasoning_effort = high`) via Codex CLI `0.177.4` |
| Task suite | 16 RoboMME-Plus tabletop manipulation tasks |
| Action space | Native `ee_pose` (20 Hz stepped simulation, 720 s wall-clock budget per episode) |
| Track & setting | RoboMME-Plus · **Agentic** · **Hybrid (R10)** (offline demos + ≤ 10 rollouts/task) |
| Policy weights | None (zero task-specific fine-tuning) |

### Repository Layout

```text
Denseharness-L/
├── policy/
│   ├── core/                # Shared DenseHarness core runtime & MCP abstractions
│   ├── platforms/plus/      # RoboMME-Plus adapter, 5-tool bindings, geometry, history, prompt & skills
│   └── episode.py           # Single-session JSON-lines episode entrypoint
├── campaign/                # Simulator adapter and episode transport
├── docs/method.md           # Detailed methodology and empirical findings
├── evaluate.py              # Local evaluation runner (dry-run by default)
└── RUN.md                   # Environment dependencies and execution instructions
```

> **Note:** The upstream template README and earlier development notes are preserved in the [frozen snapshot](provenance/README.md#reproduction-boundary). Follow this root `README.md` and [RUN.md](RUN.md) for Denseharness-L.

### Quick Start

Preview the evaluation plan locally (read-only; requires no simulator, GPU, or API credentials):

```bash
python3 -IB evaluate.py
```

For full host prerequisites, runtime installation, and running episodes against the RoboMME-Plus simulator, see [RUN.md](RUN.md).

---

## Results

> **Status:** Full evaluation on RoboMME-Plus (16 tasks × 50 held-out episodes) is currently in progress. No official benchmark score is claimed yet; final numbers will be reported here once evaluation completes.

| Track | Setting | Action Space | Overall Success Rate | Status |
| --- | --- | --- | :---: | --- |
| Agentic | Hybrid (R10) | `ee_pose` | _TBD_ | In progress |

<!-- Per-task results table to be filled after full evaluation completes. -->

---

## Attribution

Built on the shared DenseHarness template for [RoboMME-Plus](https://github.com/RoboMME/robomme_benchmark). The benchmark simulator, datasets, model access, and CLI binaries are distributed separately.
