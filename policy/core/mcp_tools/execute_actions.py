import asyncio
import time
from functools import partial
from itertools import chain
from math import dist
from threading import Event
from typing import Annotated

import numpy as np
from pydantic import BaseModel, Field, FiniteFloat
from scipy.spatial.transform import Rotation, Slerp

from ..backend import ActionType, ToolInputError
from .action_checks import run_action_checks
from .action_checks.vertical_clearance import VerticalClearance


NativeAction = dict[str, list[FiniteFloat]]
StepCount = Annotated[int, Field(ge=0)]
SegmentStepCount = Annotated[int, Field(gt=0, strict=True)]
GripChangeLimit = Annotated[FiniteFloat, Field(gt=0, le=1)]
ErrorLimit = Annotated[FiniteFloat, Field(gt=0)]


class ActionBatch(BaseModel, extra="forbid"):
    actions: list[NativeAction]
    action_type: ActionType | None = None
    repeat_last: StepCount = 0
    intermediate_steps: list[SegmentStepCount] | None = None
    max_grip_change: GripChangeLimit | None = None
    max_position_error_m: ErrorLimit | None = None
    max_joint_error_rad: ErrorLimit | None = None
    vertical_clearance: VerticalClearance | None = None


def interpolate_segment(start, end, count):
    if count == 1:
        yield end
        return
    rotations = {
        key: Slerp([0, 1], Rotation.from_quat([start[key][3:], end[key][3:]], scalar_first=True))
        for key in start if key.endswith("ee_pose")
    }
    for index in range(1, count):
        fraction = index / count
        fraction = fraction**2 * (3 - 2 * fraction)
        action = dict(start)
        for key, rotation in rotations.items():
            position = (1 - fraction) * np.asarray(start[key][:3]) + fraction * np.asarray(end[key][:3])
            quaternion = rotation(fraction).as_quat(scalar_first=True)
            action[key] = [*position.tolist(), *quaternion.tolist()]
        yield action
    yield end


def ee_segments(backend, current, actions, intermediate_steps):
    pose_keys = [key for key in actions[0] if key.endswith("ee_pose")]
    for key in pose_keys:
        pose = np.asarray(current[key])
        if not np.isfinite(pose).all() or not np.isclose(np.linalg.norm(pose[3:]), 1, atol=0.01):
            raise ToolInputError("A measured EE pose is invalid. Observe again.")

    plan = getattr(backend, "ee_step_counts", None)
    counts = plan(current, actions) if plan is not None else [1] * len(actions)
    if intermediate_steps is not None:
        counts = [max(automatic, requested) for automatic, requested in zip(counts, intermediate_steps, strict=True)]
    start = {**actions[0], **{key: current[key] for key in pose_keys}}
    segments = []
    for end, count in zip(actions, counts, strict=True):
        segments.append((start, end, count))
        start = end
    return segments


def apply_actions(episode, batch: ActionBatch, *, step_limit=None, should_stop=None):
    def stop_requested():
        return episode.stopping.is_set() or episode.timed_out() or (should_stop is not None and should_stop())

    if episode.ended:
        raise ToolInputError("The episode has ended.")
    backend = episode.backend
    actions = batch.actions
    action_type = batch.action_type
    dimensions = {}
    if actions:
        if action_type is None:
            raise ToolInputError("Specify action_type for a nonempty action batch.")
        if action_type not in backend.action_dimensions:
            raise ToolInputError(f"Unsupported action_type {action_type!r}. Available: {list(backend.action_dimensions)}")
        dimensions = backend.action_dimensions[action_type]
    repeat_last = batch.repeat_last
    intermediate_steps = batch.intermediate_steps
    max_grip_change = batch.max_grip_change
    max_position_error_m = batch.max_position_error_m
    if repeat_last and not actions:
        raise ToolInputError("repeat_last requires at least one action.")
    is_ee = action_type == "ee"
    if intermediate_steps is not None and (not is_ee or not actions or len(intermediate_steps) != len(actions)):
        raise ToolInputError("Provide one intermediate_steps entry per target in a nonempty EE batch.")
    if (max_grip_change is not None or max_position_error_m is not None) and not (is_ee and actions):
        raise ToolInputError("Feedback limits require a nonempty absolute EE batch.")
    if batch.max_joint_error_rad is not None and not (action_type == "joint" and actions):
        raise ToolInputError("max_joint_error_rad requires a nonempty joint batch.")
    checks = {"vertical_clearance": batch.vertical_clearance} if batch.vertical_clearance is not None else {}
    if checks and not (is_ee and actions):
        raise ToolInputError("Action checks require a nonempty absolute EE batch.")

    for action in actions:
        if action.keys() != dimensions.keys():
            raise ToolInputError(f"Action fields must be {list(dimensions)}")
        for key, length in dimensions.items():
            values = action[key]
            if len(values) != length or not np.isfinite(values).all():
                raise ToolInputError(f"{key} must contain {length} finite numbers.")
            if key.endswith("ee_pose") and not np.isclose(
                np.linalg.norm(values[3:]), 1, atol=0.01
            ):
                raise ToolInputError(f"{key} must contain a unit quaternion when interpolating.")

    start = episode.step_count
    submitted = len(actions) + repeat_last
    waypoints = actions
    grip_reference = {}
    if is_ee and actions:
        grip_keys = [key for key in dimensions if key.endswith("ee_joint_state")]
        if any(action[key] != actions[0][key] for action in actions[1:] for key in grip_keys):
            raise ToolInputError("Keep gripper commands fixed in an EE batch. Send gripper changes separately.")
        current = backend.observe(()).state
        if max_grip_change is not None:
            grip_reference = {key: current[key][0] for key in grip_keys if actions[0][key] == [0]}
            if not grip_reference:
                raise ToolInputError("max_grip_change requires a gripper commanded closed with [0].")
        segments = ee_segments(backend, current, actions, intermediate_steps)
        submitted = sum(count for _, _, count in segments) + repeat_last
        waypoints = chain.from_iterable(interpolate_segment(*segment) for segment in segments)
    allowed = backend.remaining_steps
    if step_limit is not None:
        allowed = min(allowed, step_limit)
    if submitted > allowed:
        raise ToolInputError(f"Requested {submitted} action steps with only {allowed} available.")

    check_results = run_action_checks(episode, current, segments, checks) if checks else {}
    state = ik_rejection = None
    grip_change = {}
    position_error = {}
    joint_error = {}
    if not actions and not stop_requested():
        episode.finish()
    targets = ()
    if all(report["ok"] for report in check_results.values()):
        targets = chain(waypoints, (actions[-1] for _ in range(repeat_last)))
    for action in targets:
        if stop_requested():
            break
        state, ik_rejection = episode.take_action(action_type, action, stop_requested)
        if ik_rejection is not None or episode.ended or state is None:
            break
        if grip_reference or max_position_error_m is not None:
            changes = {key: state[key][0] - reference for key, reference in grip_reference.items()}
            grip_change = {key: change for key, change in changes.items() if abs(change) > max_grip_change}
            if max_position_error_m is not None:
                errors = {key: dist(state[key][:3], target[:3])
                          for key, target in action.items() if key.endswith("ee_pose")}
                position_error = {key: error for key, error in errors.items() if error > max_position_error_m}
            if grip_change or position_error:
                break
    else:
        if batch.max_joint_error_rad is not None and state is not None and episode.step_count - start == submitted:
            for key, target in actions[-1].items():
                if key.endswith("arm_joint_state"):
                    error = max(abs(actual - desired) for actual, desired in zip(state[key], target, strict=True))
                    if error > batch.max_joint_error_rad:
                        joint_error[key] = error
    if state is not None:
        state = {key: state[key] for key in dimensions}
    result = {
        "executed_steps": episode.step_count - start,
        "remaining_steps": backend.remaining_steps,
        "ended": episode.ended,
        "state": state,
    }
    if episode.deadline is not None:
        result["remaining_time_s"] = max(0, int(episode.deadline - time.monotonic()))
    if grip_change:
        result["grip_change"] = grip_change
    if position_error:
        result["position_error_m"] = position_error
    if joint_error:
        result["joint_error_rad"] = joint_error
    if ik_rejection is not None:
        result.update(ik_rejection)
    result.update(check_results)
    print(f"[CodexMCP] execute_actions submitted={submitted} {result}", flush=True)
    return result


def register(mcp, episode):
    @mcp.tool()
    async def execute_actions(
        actions: list[NativeAction],
        action_type: ActionType | None = None,
        repeat_last: StepCount = 0,
        intermediate_steps: list[SegmentStepCount] | None = None,
        max_grip_change: GripChangeLimit | None = None,
        max_position_error_m: ErrorLimit | None = None,
        max_joint_error_rad: ErrorLimit | None = None,
        vertical_clearance: VerticalClearance | None = None,
    ) -> dict:
        """Execute native actions and report executed and remaining action steps and time left.

        For a nonempty batch, select action_type="ee" or "joint". Use the corresponding
        fields and lengths from observe.action_dimensions for every action in the batch.
        A later batch can select a different type.
        repeat_last optionally executes the final action this many additional times.
        A platform may add automatic steps starting at the measured EE pose.
        Use intermediate_steps only when the motion needs smaller steps.
        The optional intermediate_steps sets the minimum number of action steps to reach
        each submitted EE target. Give one count per target. For [A, B], [2, 3] requests
        at least 2 steps from the measured EE pose to A and at least 3 steps from A to B.
        Inserted steps follow straight segments and shortest rotations.
        Each executed target and repeat consumes one action step. Plan clearance first.
        Keep gripper commands fixed in an EE batch and send gripper changes separately.
        Set max_grip_change after a grasp settles. If a gripper
        commanded closed with [0] changes measured opening by more than this amount from
        the start of the batch, stop after that step and report the signed changes in grip_change.
        Pass max_position_error_m to stop an EE batch after exceeding your tracking limit
        and report position_error_m. Joint actions use the platform's execution cadence.
        Pass max_joint_error_rad to check the final measured joint angles, including repeats,
        and report joint_error_rad for arms that exceed the limit.
        If the platform reports ik_failed, the batch stops before executing that action.
        Read state for the current robot state.
        For a traverse over a known obstacle, pass vertical_clearance with the moving lower
        points and obstacle upper points from one fresh head-and-wrist capture. Keep the
        checked wrist orientation and the last gripper command. A batch with too little
        clearance executes zero steps and reports vertical_clearance.raise_by_m.

        The returned object has a top-level `state` field. It contains the measured values
        after the last executed step or at IK rejection, using the same fields as one input action.
        If no final measurement was taken, `state` is null. Gripper inputs specify target
        openings, and `state` reports actual openings. Keep commanding [0] to maintain closure.
        An empty batch ends the episode.
        A running Python control script has exclusive action access. Retry after it returns.
        """
        if episode.python_control_active:
            raise ToolInputError("A Python control script is running. Retry after it returns.")
        batch = ActionBatch(
            actions=actions, action_type=action_type, repeat_last=repeat_last, intermediate_steps=intermediate_steps,
            max_grip_change=max_grip_change, max_position_error_m=max_position_error_m,
            max_joint_error_rad=max_joint_error_rad, vertical_clearance=vertical_clearance,
        )
        cancelled = Event()
        request = partial(apply_actions, should_stop=cancelled.is_set)
        try:
            return await asyncio.wrap_future(
                episode.request(request, episode, batch)
            )
        except asyncio.CancelledError:
            cancelled.set()
            raise
