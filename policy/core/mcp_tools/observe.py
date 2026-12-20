import asyncio
import base64
import json
from io import BytesIO
from typing import Annotated

from PIL import Image
from pydantic import Field

from ..backend import ActionGeometry
from ..episode import ToolInputError


Crop = Annotated[list[int], Field(min_length=4, max_length=4)]


def describe_action_units(geometry: ActionGeometry) -> str:
    origin = {
        "simulation_origin": "simulation origin",
        "left_arm_base": "left-arm base",
        "right_arm_base": "right-arm base",
    }[geometry.frame_origin]
    reference = {
        "link": geometry.link_name or "the reference link",
        "tcp": "the calibrated TCP",
    }[geometry.reference]
    description = (
        f"ee_pose is the absolute pose of {reference} [x,y,z,qw,qx,qy,qz] in the env frame, "
        f"with position in meters, origin at the {origin}, and +Z up. "
        "Joint angles are in radians. ee_joint_state reports measured gripper opening or commands target opening. "
        "Gripper openings range from [0] closed to [1] fully open."
    )
    offset_text = None
    if geometry.grasp_center_offset_m is not None:
        offset = ", ".join(f"{value:g}" for value in geometry.grasp_center_offset_m)
        offset_text = f"[{offset}]"
    tcp_point = "midpoint between the closed fingertips" if geometry.tcp_point == "closed_fingertip_midpoint" else None
    fields = [
        ("TCP point", tcp_point),
        ("TCP axes", "parallel to the flange axes" if geometry.tcp_axes == "flange" else None),
        ("outward axis between fingers", geometry.finger_forward_axis),
        ("finger opening axis", f"±{geometry.finger_opening_axis}" if geometry.finger_opening_axis else None),
        ("nominal grasp center offset (m)", offset_text),
    ]
    entries = ", ".join(f"{label} = {value}" for label, value in fields if value is not None)
    if entries:
        return f"{description} End-effector geometry (local frame) [{entries}]."
    return description


def read_observation(episode, cameras, include_calibration=False, crops=None):
    if episode.ended:
        raise ToolInputError("The episode has ended.")
    crops = crops or {}
    if crops.keys() - set(cameras):
        raise ToolInputError("Crops must name cameras requested in the same call.")
    backend = episode.backend
    if unknown := set(cameras) - set(backend.cameras):
        raise ToolInputError(f"Unknown RGB cameras: {', '.join(sorted(unknown))}")
    observed = backend.observe(cameras)
    rgb = observed.images
    data = {
        "detailed_instruction": observed.instruction,
        "state": observed.state,
        "available_cameras": list(backend.cameras),
        "images_in_order": cameras,
        "action_dimensions": backend.action_dimensions,
        "home": {"action_type": "joint", "targets": backend.home_joint_targets},
        "action_units": describe_action_units(backend.action_geometry),
        "completion_mode": backend.completion_mode,
        "clock": backend.clock,
    }
    frames = []
    if cameras:
        sizes = {name: (rgb[name].shape[1], rgb[name].shape[0]) for name in cameras}
        for camera in cameras:
            frame = rgb[camera]
            if camera in crops:
                left, top, right, bottom = crops[camera]
                width, height = sizes[camera]
                if not (0 <= left < right <= width and 0 <= top < bottom <= height):
                    raise ToolInputError(f"Crop for {camera} must fit the {width}x{height} image.")
                frame = frame[top:bottom, left:right]
            frames.append(frame)
        if crops:
            data["image_crops"] = crops
        if include_calibration:
            data["camera_calibration"] = observed.calibration
        data.update(capture_id=episode.save_capture(sizes, observed.calibration), image_sizes=sizes)
    elif include_calibration:
        data["camera_calibration"] = {}
    print(f"[CodexMCP] observe cameras={cameras}", flush=True)
    return data, frames


def register(mcp, episode):
    from mcp.types import ImageContent, TextContent

    @mcp.tool(structured_output=False)
    async def observe(
        cameras: list[str] | None = None, include_calibration: bool = False,
        crops: dict[str, Crop] | None = None,
    ) -> list[TextContent | ImageContent]:
        """Capture current state and requested RGB images.

        State includes measured end-effector poses and arm joint angles. action_dimensions
        lists the action fields and lengths by type. home gives joint targets for the arms.
        If cameras are requested, the JSON response includes a capture_id for the returned images.
        For measure, request cam_head and the chosen wrist camera in one call.
        Pass include_calibration=true to get camera_calibration for supported cameras in this capture.
        Each entry contains 3x3 pixel intrinsics and a 4x4 optical_to_env transform, in meters.
        Optical axes are right, down, forward. Pixel coordinates are [column, row].
        For a close-up, crops maps a requested camera to [left, top, right, bottom] in
        original pixels, with right and bottom exclusive. To pass a cropped pixel to
        measure, add [left, top]. Calibration and image_sizes describe the original frame.
        """
        data, frames = await asyncio.wrap_future(
            episode.request(read_observation, episode, cameras or [], include_calibration, crops)
        )
        content = [TextContent(type="text", text=json.dumps(data))]
        for frame in frames:
            with BytesIO() as image:
                Image.fromarray(frame).save(image, format="PNG")
                encoded = base64.b64encode(image.getvalue()).decode("ascii")
            content.append(ImageContent(type="image", data=encoded, mimeType="image/png"))
        return content
