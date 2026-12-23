# Denseharness-L

**GPT-6.3 Astra · High reasoning effort**

A lightweight agentic robot harness built to unlock foundation model capabilities on [RoboMME-Plus](https://github.com/RoboMME/robomme_benchmark).

`Target Benchmark: RoboMME-Plus` · `Track: Agentic` · `Setting: Hybrid (R10)`

[Method](#method) · [Re-run development](docs/DEVELOPMENT.md) · [Evaluate the frozen policy](docs/RUN.md) · [Policy Implementation](policy/platforms/plus)

---

## Overview

**Denseharness-L** is a robotic control harness designed for **RoboMME-Plus**, targeting the **Agentic** track under the **Hybrid (R10)** adaptation setting (released demonstrations plus at most 10 online simulator rollouts per task during development).

The **L** in Denseharness-L stands for both **Long-memory** and **Light**.

- **Long-memory** lets the model revisit the opening video, inspect earlier observations and consult its notes throughout an episode. All memory resets before the next episode.
- **Light** means one foundation model, five tools and the same prompt and skills across all 16 tasks. The model writes short control programs as it works, without task-specific fine-tuning.

---

## Results

With **GPT-6.3 Astra** set to **High** reasoning effort, Denseharness-L completed **747/800 episodes successfully (93.38%)** in our local RoboMME-Plus Hybrid R10 evaluation. One shared policy solved all 50 cases on 9 of the 16 tasks. These results have not been verified by the RoboMME team.

| Suite | Successes | Success rate |
| --- | ---: | ---: |
| Counting | 196/200 | 98.00% |
| Permanence | 196/200 | 98.00% |
| Reference | 193/200 | 96.50% |
| Imitation | 162/200 | 81.00% |
| **Overall** | **747/800** | **93.38%** |

<details open>
<summary><strong>Per-task results and development budget</strong></summary>

| Suite | Task | Development starts | Successes | Success rate |
| --- | --- | ---: | ---: | ---: |
| Counting | BinFill | 4 | 48/50 | 96.00% |
| Counting | PickXtimes | 4 | 48/50 | 96.00% |
| Counting | SwingXtimes | 7 | 50/50 | 100.00% |
| Counting | StopCube | 4 | 50/50 | 100.00% |
| Permanence | VideoUnmask | 4 | 50/50 | 100.00% |
| Permanence | VideoUnmaskSwap | 4 | 50/50 | 100.00% |
| Permanence | ButtonUnmask | 4 | 50/50 | 100.00% |
| Permanence | ButtonUnmaskSwap | 8 | 46/50 | 92.00% |
| Reference | PickHighlight | 4 | 43/50 | 86.00% |
| Reference | VideoRepick | 4 | 50/50 | 100.00% |
| Reference | VideoPlaceButton | 6 | 50/50 | 100.00% |
| Reference | VideoPlaceOrder | 5 | 50/50 | 100.00% |
| Imitation | MoveCube | 10 | 36/50 | 72.00% |
| Imitation | InsertPeg | 4 | 47/50 | 94.00% |
| Imitation | PatternLock | 8 | 50/50 | 100.00% |
| Imitation | RouteStick | 6 | 29/50 | 58.00% |
| **Overall** | **16 tasks** | **86** | **747/800** | **93.38%** |

All 33 failures, 11 timeouts, 4 interruptions, and 5 errors count toward the 800 episodes. Development used 50 released demonstrations and 86 simulator starts, with at most 10 starts per task.

</details>

[Development logs, evaluation records, and audit report](https://github.com/DenseAI-OSS/Denseharness-L/releases/tag/v1.0) · [Archive verification](docs/RUN.md#verify-the-records)

### Estimated API cost

We used a Codex subscription. The table shows token counts and their estimated cost at [GPT-6.3 Astra Standard API rates](https://developers.openai.com/api/docs/models/gpt-6.3-astra) on 20 December 2026.

| Phase | Uncached input | Cached input | Output | Estimated USD |
| --- | ---: | ---: | ---: | ---: |
| Development, including training rollouts | 3,494,612 | 77,568,885 | 466,079 | $77.63 |
| Evaluation, 793 episodes with usage data | 28,705,480 | 598,095,424 | 3,700,623 | $616.91 |
| **Total recorded usage** | **32,200,092** | **675,664,309** | **4,166,702** | **$694.53** |

At the same average cost per episode, **800 evaluation episodes would cost about $622**. Seven episodes lacked usage data. All 800 count toward the score. Actual API charges depend on cache hits and context length. See the [rates, assumptions and calculation](docs/RUN.md#api-cost-calculation).

---

## Method

Suppose two identical covers change places after one hides the target. A precise grasp at the original location will miss. The model first uses a contact sheet to locate the exchange, then checks nearby video frames to track the correct cover. It measures the new target in 3D with calibrated RGB-D observations and uses a short Python loop to adjust the approach as the gripper moves. The episode history stays available through the last action.

The same four principles guide all 16 tasks.

- **Thin scaffolding, full model agency.** One general-purpose model (`gpt-6.3-astra`, high reasoning effort) owns the entire episode end to end: semantic reasoning, event memory, perception code, trajectory planning, execution, and recovery. There are no fine-tuned weights and no task-specific branches.
- **Minimal, orthogonal tool surface.** Instead of dozens of specialized robot APIs, the model interacts with the environment through just five composable MCP primitives: `observe`, `measure`, `run_python`, `execute_actions`, and `notes`.
- **Reusable skills.** Domain knowledge is packaged into three concise, general-purpose skills (`memory`, `perception`, `motion`) that offer workflows and physical priors as hypotheses to verify—never rigid scripts or silent action overrides.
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
| Base model | **GPT-6.3 Astra** (`gpt-6.3-astra`) via Codex CLI `0.177.4` |
| Reasoning effort | **High** (`model_reasoning_effort = "high"`) |
| Task suite | 16 RoboMME-Plus tabletop manipulation tasks |
| Action space | Native `ee_pose` (20 Hz stepped simulation, 720 s wall-clock budget per episode) |
| Track & setting | RoboMME-Plus · **Agentic** · **Hybrid (R10)** (offline demos + ≤ 10 rollouts/task) |
| Policy weights | None (zero task-specific fine-tuning) |

### Quick Start

Preview all 800 cases without a simulator, GPU, or credentials.

```bash
python3 -IB harness/evaluate.py
```

### Re-run development

| Stage | Agent / framework | Backbone model and version |
| --- | --- | --- |
| Development | Denseharness-L developer and rollout workers, Codex CLI 0.177.4 | `gpt-6.3-astra` · High |
| Inference (testing) | Denseharness-L episode worker, Codex CLI 0.177.4 | `gpt-6.3-astra` · High |

Use the [Development Harness](development/launch.py) and [step-by-step guide](docs/DEVELOPMENT.md) to start from the original template, develop on selected tasks or all 16 under Hybrid R10, then seal and test the generated program. Each study has its own simulator counter, evidence and outputs. A new run can produce a different policy.

### Reproduce the evaluation

[Prepare the reviewer host](docs/RUN.md#prepare-on-a-reviewer-host), then choose one Codex sign-in method.

| Access | How to authenticate |
| --- | --- |
| [Codex subscription](docs/RUN.md#codex-subscription) | Run `codex login` with an eligible ChatGPT account. We used this route for the reported run. |
| [OpenAI API key](docs/RUN.md#openai-api-key) | Pass a dedicated project key to `codex login --with-api-key` via standard input. Confirm access to `gpt-6.3-astra` before dispatch. |

Both routes use the same frozen policy. Set `DHL_AUTH` to the resulting private `auth.json` **file path** outside the checkout, then [run the 800 episodes](docs/RUN.md#run-the-evaluation). The worker does not inherit `OPENAI_API_KEY`. See [official verification](docs/RUN.md#official-verification) for the review process and access requirements.

Start with the [Plus entry point](policy/platforms/plus/entry.py) to see how the [prompt](policy/platforms/plus/prompt.md), [skills](policy/platforms/plus/skills), and [tools](policy/platforms/plus/tools.py) work together.

---

## Authors

- [Xuanhan Wang](https://github.com/Wanna-13e)

## Attribution

Built on the shared DenseHarness template for [RoboMME-Plus](https://github.com/RoboMME/robomme_benchmark). The benchmark simulator, datasets, model access, and CLI binaries are distributed separately.

## License

DenseAI-OSS releases the project software, including the DenseHarness starting template, the shared policy and both harnesses, under the [PolyForm Noncommercial License 1.0.0](LICENSE). You may use, modify and share the software for noncommercial purposes under its terms. When sharing a copy, include the license or its URL and preserve any required notices. The license also covers the organizations listed in its **Noncommercial Organizations** section, regardless of funding source. Contact DenseAI-OSS for commercial uses outside the license.

The same terms apply to copies of this software in the v1.0 records. This grant does not cover the archive as a whole, session transcripts, third-party materials, the benchmark, datasets, external dependencies or hosted models. Their respective terms continue to apply.
