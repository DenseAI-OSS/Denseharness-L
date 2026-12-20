"""Triangulate matched points in the head and one wrist image."""

import asyncio
from typing import Literal

import numpy as np
from scipy.optimize import least_squares

from ..checks import DEFAULT_CHECK_LIMITS
from ..episode import ToolInputError


def triangulate(intrinsics, optical_poses, pixels, *,
                max_reprojection_error_px=DEFAULT_CHECK_LIMITS["max_reprojection_error_px"]):
    pixels = np.asarray(pixels, dtype=float)
    intrinsics = np.asarray(intrinsics, dtype=float)
    principal_points = intrinsics[:, :2, 2]
    focal_px = intrinsics[:, (0, 1), (0, 1)]
    optical_poses = np.asarray(optical_poses, dtype=float)
    rotations = np.asarray([pose[:3, :3] for pose in optical_poses])
    origins = np.asarray([pose[:3, 3] for pose in optical_poses])
    optical_rays = np.column_stack(((pixels - principal_points) / focal_px, np.ones(2)))
    rays = np.einsum("nij,nj->ni", rotations, optical_rays)
    rays /= np.linalg.norm(rays, axis=1, keepdims=True)
    ray_a, ray_b = rays
    angle = np.degrees(np.arctan2(np.linalg.norm(np.cross(ray_a, ray_b)), abs(ray_a @ ray_b)))
    if angle < 5:
        raise ToolInputError("Triangulation angle is below 5 degrees. Move the wrist for a wider view and observe again.")

    distances = np.linalg.lstsq(np.column_stack((ray_a, -ray_b)), origins[1] - origins[0], rcond=None)[0]
    initial = np.mean(origins + rays * distances[:, None], axis=0)

    def in_optical_frames(point):
        return np.einsum("nij,ni->nj", rotations, point - origins)

    def residual(point):
        optical = in_optical_frames(point)
        projected = optical[:, :2] / optical[:, 2, None] * focal_px + principal_points
        return (projected - pixels).ravel()

    if np.any(distances <= 0) or np.any(in_optical_frames(initial)[:, 2] <= 0):
        raise ToolInputError("The intersection is behind a camera. Check the selected pixels.")
    fit = least_squares(residual, initial, method="lm")
    if not fit.success or not np.isfinite(fit.x).all():
        raise ToolInputError("Triangulation did not converge. Choose clearer views and observe again.")
    if np.any(in_optical_frames(fit.x)[:, 2] <= 0):
        raise ToolInputError("The fitted point is behind a camera. Check the selected pixels.")
    errors = np.linalg.norm(fit.fun.reshape(2, 2), axis=1)
    if max_reprojection_error_px is not None and np.any(errors > max_reprojection_error_px):
        raise ToolInputError(
            f"Reprojection error exceeds {max_reprojection_error_px:g} pixels. "
            "Select the same physical point in both views."
        )
    min_singular_value = np.linalg.svd(fit.jac, compute_uv=False)[-1]
    if not np.isfinite(min_singular_value) or min_singular_value <= 0:
        raise ToolInputError("The point is poorly constrained. Move the wrist for a wider view and observe again.")
    return fit.x, errors


def measure_points(episode, capture_id, wrist_camera, head_uv, wrist_uv):
    if episode.ended:
        raise ToolInputError("The episode has ended.")
    capture = episode.latest_capture
    if capture is None or capture.id != capture_id:
        raise ToolInputError("Capture missing or stale. Observe cam_head and the selected wrist together.")
    names = ("cam_head", wrist_camera)
    if not all(name in capture.image_sizes for name in names):
        raise ToolInputError("The capture must include cam_head and the selected wrist image.")
    if missing := set(names) - capture.calibration.keys():
        raise ToolInputError(f"Camera calibration unavailable for {', '.join(sorted(missing))}.")
    intrinsics = [capture.calibration[name]["intrinsics"] for name in names]
    poses = [capture.calibration[name]["optical_to_env"] for name in names]

    def solve(head_pixel, wrist_pixel):
        pixels = (head_pixel, wrist_pixel)
        for name, (u, v) in zip(names, pixels, strict=True):
            width, height = capture.image_sizes[name]
            if not (0 <= u <= width - 1 and 0 <= v <= height - 1):
                raise ToolInputError(f"{name} pixel is outside the original image.")
        point, errors = triangulate(
            intrinsics, poses, pixels, max_reprojection_error_px=episode.checks["max_reprojection_error_px"],
        )
        return {
            "xyz_m": point.tolist(),
            "frame": "env",
            "reprojection_error_px": dict(zip(names, errors.tolist())),
        }

    if isinstance(head_uv, tuple) and isinstance(wrist_uv, tuple):
        return solve(head_uv, wrist_uv)
    if not (isinstance(head_uv, list) and isinstance(wrist_uv, list) and 0 < len(head_uv) == len(wrist_uv)):
        raise ToolInputError("Pass one pixel per view or nonempty pixel lists of equal length.")
    points = []
    for head_pixel, wrist_pixel in zip(head_uv, wrist_uv, strict=True):
        try:
            points.append(solve(head_pixel, wrist_pixel))
        except ToolInputError as error:
            points.append({"error": str(error)})
    return {"points": points}


def register(mcp, episode):
    from pydantic import FiniteFloat

    pixel = tuple[FiniteFloat, FiniteFloat]

    @mcp.tool()
    async def measure(
        capture_id: int,
        wrist_camera: Literal["cam_left_wrist", "cam_right_wrist"],
        head_uv: pixel | list[pixel],
        wrist_uv: pixel | list[pixel],
    ) -> dict:
        """Measure visible points in 3D. Observe cam_head and one wrist together.

        Pass the capture_id from the JSON response of that observe call. It expires after
        any executed action or a newer image capture.
        Select the same physical point in both original images. Pixels are [column, row],
        with [0, 0] at the upper-left pixel. Choose either wrist.
        Pass one pixel per view for one result. To compare several points, pass two
        equal-length pixel lists. Results come back in `points` in the input order,
        with an `error` for any point that could not be measured.
        Each result has `xyz_m`, a 3D scene point in meters, and `frame`, set to `env`.
        `reprojection_error_px` gives each camera's pixel distance from the selected
        pixel to the projected 3D point. Verify that both selected pixels show the
        same physical feature. If you cannot identify it, move the wrist and observe again.
        """
        return await asyncio.wrap_future(
            episode.request(measure_points, episode, capture_id, wrist_camera, head_uv, wrist_uv)
        )
