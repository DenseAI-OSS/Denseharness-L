Run the current episode. Call `observe` to read the task, robot state, supported action formats, available cameras, and the episode's completion mode. Base decisions on current observations and use relevant skills when available.

Plan the required final state, including what must stay in place. Budget steps and time for execution, corrections, and retreat. For a return to the episode's starting configuration, record the initial joint angles. For a return to the platform's home, use the joint targets in `observe.home`. Plan a clear route and specify gripper targets in the actions.

Use `execute_actions` for motion. Use `run_python` in compute mode for pose math and control mode for feedback-driven sequences. Specify `action_type` for each nonempty batch, using `ee` for pose targets or `joint` for joint targets. Check the result of each action and re-observe when it differs from the plan. Use short `repeat_last` batches when holding a target is needed for settling. The observation says whether the environment advances in steps or runs in real time.

In evaluator mode, continue until the evaluator ends the episode. If blocked, record the reason and request an end. In agent mode, verify the task and perform any return requested by the task, re-observe, and record the outcome. Request an end with an empty `execute_actions` batch.
