# What was frozen and what changed

The deployed agent is identical across both evaluation seals. [Policy manifest](policy.json) · [Training ledger](ledger.json) · [Evaluation seal](freeze.json)

| Item | SHA-256 |
| --- | --- |
| Initial evaluation seal | `17c10cf9d01dae59cea11b2464b1cd1335d8fdbcc7d9edcc0db30208e3f3c2e0` |
| Restarted evaluation seal | `c9c09c96099c7bba90ebe8302f26751faf1a9bb2ee9557f5cbe6772eb945546a` |
| Policy inventory | `a19a8e89fdac380a9177da9203a3861908f39e0fa3e511da4bcb4e2ccbe038fd` |
| Training ledger | `5aa8c21714589f8a2cd0ed7e9097cbe0587774feea41f124ff0fb8b933c3aa7f` |

## Initial transport failure and restart

The initial evaluation closed one dispatch before the first observation handshake completed. The operator saw a KeyError. The exact missing field remains unconfirmed. The other 799 cases were undispatched. The original batch and receipts were retained.

The operator changed one of 45 frozen control files, [the simulator adapter](../campaign/simulator.py). The [patch](restart/observation-only.patch) requests depth, intrinsic calibration and extrinsic calibration for both cameras. Synthetic inputs and Original RoboMME were used for diagnosis. These checks do not establish full equivalence of the real Plus interfaces. No new training took place. The 82 policy files, tools, prompts, skills, model configuration and dependency inventory stayed fixed.

The restarted batch began with all 800 cases undispatched. One public index overlaps with the aborted batch. Only the restarted batch enters the reported denominator. The restart is disclosed for Check 3 review. It has no advance official approval.

[Initial seal](restart/freeze.json) · [Aborted batch](restart/v1-termination.json) · [New batch](restart/v2-before.json) · [Lineage](restart/v2-lineage.json)

## Interruption within the restarted batch

On 20 December 2026 a worker exited before handshake. Dispatch paused and the 118 existing receipts were reconciled and retained. A service startup attempt produced no dispatches. Execution continued from dispatch 119 with the same seal, ledger and order. A monitoring process was added outside the policy. No failed episode was replaced. [Operator note](restart/recovery-01.md)

## Reproduction boundary

The policy commit is `be1b7ed4bff10674d1e5e168a7d6811f7caca7c5`. The original commit text is in [policy.commit](policy.commit). The top-level publication revision includes additional material. Git does not retain owner-only modes, so the launcher restores them on a separate execution copy.

The repository shows 50 policy files directly. The [supplement](frozen-extras.zip) stores the other 32 files at their original policy-relative paths, including the generic template README, the early offline handoff, training reports, research scripts and unused platform components. The training labels V1 through V8 refer to development iterations. The two evaluation seals above concern the simulator adapter and restart.

[verify.py](../verify.py) checks the supplement and the combined file inventory against the original [policy manifest](policy.json). Before running a reproduction, [evaluate.py](../evaluate.py) restores all 82 files and their recorded permissions under `runtime-copy/policy/` and verifies that tree. Leave the supplement in place. Unpacking it inside `policy/` would duplicate entries.

The original candidate and included runtime controls are byte-preserved. The files under `source/` document operator logic with site-specific names removed. The public launcher replaces private SSH placement and authentication file locations. The launcher's output is a separate reproduction. Only credentials supplied outside this repository should be used.
