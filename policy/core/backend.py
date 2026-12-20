"""The data exchanged between a platform and the shared MCP tools."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol, TypedDict

import numpy as np


class ToolInputError(ValueError):
    """A rejected tool request."""


State = dict[str, list[float]]
ActionType = Literal["ee", "joint"]


class Calibration(TypedDict):
    intrinsics: list[list[float]]
    optical_to_env: list[list[float]]


@dataclass(frozen=True)
class ActionGeometry:
    """Pose reference and gripper geometry, with offsets and axes local to the pose."""

    frame_origin: Literal["simulation_origin", "left_arm_base", "right_arm_base"]
    reference: Literal["link", "tcp"]
    link_name: str | None = None
    tcp_point: Literal["closed_fingertip_midpoint"] | None = None
    tcp_axes: Literal["flange"] | None = None
    finger_forward_axis: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"] | None = None
    finger_opening_axis: Literal["X", "Y", "Z"] | None = None
    grasp_center_offset_m: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class Observation:
    instruction: str
    state: State
    images: dict[str, np.ndarray]
    calibration: dict[str, Calibration] = field(default_factory=dict)


@dataclass(frozen=True)
class StepResult:
    executed_steps: int = 0
    state: State | None = None
    rejection: dict | None = None


class Backend(Protocol):
    action_geometry: ActionGeometry
    action_dimensions: dict[ActionType, dict[str, int]]
    home_joint_targets: State
    cameras: Sequence[str]
    completion_mode: Literal["evaluator", "agent"]
    clock: Literal["stepped", "real_time"]
    # Optional automatic step count for each EE segment, starting at the measured pose.
    ee_step_counts: Callable[[State, Sequence[State]], list[int]] | None

    @property
    def remaining_steps(self) -> int: ...

    @property
    def ended(self) -> bool: ...

    def observe(self, cameras: Sequence[str]) -> Observation: ...

    def step(self, action_type: ActionType, action: State, stop_requested: Callable[[], bool]) -> StepResult: ...
