"""Check vertical clearance for a fixed-orientation EE traverse."""

from math import isclose
from typing import Annotated, Literal

from pydantic import BaseModel, Field, FiniteFloat
from scipy.spatial.transform import Rotation

from ...episode import ToolInputError
from ..measure import measure_points


class PixelMatch(BaseModel, extra="forbid"):
    head_uv: tuple[FiniteFloat, FiniteFloat]
    wrist_uv: tuple[FiniteFloat, FiniteFloat]


class VerticalClearance(BaseModel, extra="forbid"):
    """Check one arm against a known obstacle using matched original-image pixels."""

    pose_key: str
    capture_id: int
    wrist_camera: Literal["cam_left_wrist", "cam_right_wrist"]
    moving_low: Annotated[list[PixelMatch], Field(min_length=1)]
    obstacle_high: Annotated[list[PixelMatch], Field(min_length=1)]
    margin_m: Annotated[FiniteFloat, Field(gt=0)]


def check_vertical_clearance(episode, current, segments, options):
    pose_key = options.pose_key
    first_target = segments[0][1]
    if not pose_key.endswith("ee_pose") or pose_key not in first_target:
        raise ToolInputError("vertical_clearance.pose_key must name an EE pose in the action batch.")

    grip_key = pose_key.removesuffix("pose") + "joint_state"
    if episode.last_gripper_commands.get(grip_key) != tuple(first_target[grip_key]):
        raise ToolInputError(
            "Set the crossing gripper command in a separate action outside the obstacle, then observe again."
        )

    start_pose = current[pose_key]
    start_z = float(start_pose[2])
    rotation_limit = episode.checks["max_clearance_wrist_rotation_rad"]
    if rotation_limit is not None:
        inverse_rotation = Rotation.from_quat(start_pose[3:], scalar_first=True).inv()
    lowest_z = start_z
    limiting_step = step = 0
    for _, target, count in segments:
        pose = target[pose_key]
        if rotation_limit is not None:
            rotation = Rotation.from_quat(pose[3:], scalar_first=True)
            if (inverse_rotation * rotation).magnitude() > rotation_limit:
                raise ToolInputError(
                    "Keep the checked wrist orientation fixed. "
                    f"The allowed rotation is {rotation_limit:g} radians. Turn in clear space and observe again."
                )
        step += count
        # The eased position interpolation is monotone along each straight segment.
        if pose[2] < lowest_z:
            lowest_z = pose[2]
            limiting_step = step

    matches = options.moving_low + options.obstacle_high
    result = measure_points(
        episode, options.capture_id, options.wrist_camera,
        [match.head_uv for match in matches], [match.wrist_uv for match in matches],
    )
    heights = []
    for index, point in enumerate(result["points"], 1):
        if "error" in point:
            raise ToolInputError(
                f"Cannot measure vertical_clearance point {index}. {point['error']} Reobserve from a clear side view."
            )
        heights.append(point["xyz_m"][2])

    moving_count = len(options.moving_low)
    gap = min(heights[:moving_count]) - max(heights[moving_count:]) + (lowest_z - start_z)
    ok = gap >= options.margin_m or isclose(gap, options.margin_m, rel_tol=0, abs_tol=1e-9)
    return {
        "ok": ok,
        "min_gap_m": gap,
        "margin_m": options.margin_m,
        "raise_by_m": 0.0 if ok else options.margin_m - gap,
        "limiting_step": limiting_step,
    }
