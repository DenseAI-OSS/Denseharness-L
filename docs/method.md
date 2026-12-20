# Denseharness-L · Remembering where to act

A robot may see an object disappear under a cover and then watch two identical covers exchange places. A precise grasp can still be wrong if the model remembers only the original location. Denseharness-L lets one model reconstruct the relevant events, check current geometry and execute the next action from the same episode history.

## Recover the event before measuring the target

The initial video and live execution have separate indices. At reset, the transport retains up to 512 evenly spaced video timestamps including both endpoints. Live frames follow actual control steps. The model can start with a contact sheet, inspect nearby frames, and use robot state changes to identify a lift or release. A small Python program can test several possible identity assignments around an occlusion. Ambiguity remains visible to the planner.

## Convert the selected pixel into a physical target

For an image coordinate `(u,v)`, a measured depth `z` in metres and camera matrix `K`, the camera point is `z K⁻¹ [u,v,1]ᵀ`. Applying the recorded camera-to-world transform places it in the robot frame. Local depth samples help detect a point at an object boundary. Wrist observations can refine a distant front view. A point on an object’s surface and its grasp centre generally differ.

## Keep feedback inside the control loop

The model can write a short program to update a target after each action, compare commanded and measured poses and stop if the gripper or a joint reaches a chosen bound. The simulator advances at 20 Hz when an action executes. A Python call may advance up to 320 ticks within 110 seconds, subject to the remaining episode budget. A failed transmission never licenses an automatic action replay.

## Learn from a bounded development record

The developer used released demonstrations and budgeted interactions to refine motion advice, geometry helpers and verification. One example was fitting a tool shaft from wrist depth and accounting for the offset between the wrist and the point that draws. Another was checking whether a moving destination had settled before counting a visit. These are measurements and hypotheses from development. The executing model must check them against the current scene.

All 16 tasks share the same model configuration, prompt, skills and tools. The system uses no learned task-specific weights. Training attempts include repeats and failures. No state from a previous evaluation episode is passed to the next one.

## Limits

Depth discontinuities, long occlusions and missed short events can still cause errors. A control loop can run out of time even when physical steps remain. The adapter can derive timestamps from the 20 Hz clock when native timestamps are absent.

## Evaluation

The shared policy completed 747 of 800 episodes successfully (93.38%) in a local Hybrid R10 evaluation. Nine tasks reached 50/50. The largest remaining gaps were RouteStick (29/50) and MoveCube (36/50). The RoboMME team has not verified the score.

[Per-task results](../README.md#results) · [Implementation](../policy/platforms/plus) · [Records and audit](https://github.com/DenseAI-OSS/Denseharness-L/releases/tag/v1.0)
