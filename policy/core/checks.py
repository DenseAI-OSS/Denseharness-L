"""Resolve platform settings for shared geometric checks."""

from math import inf


DEFAULT_CHECK_LIMITS = {
    "max_reprojection_error_px": 2.0,
    "max_clearance_wrist_rotation_rad": 0.001,
}


def resolve_check_limits(checks):
    if not isinstance(checks, dict):
        raise ValueError("checks must be a table")
    limits = DEFAULT_CHECK_LIMITS | checks
    for name, value in limits.items():
        if name not in DEFAULT_CHECK_LIMITS:
            raise ValueError(f"Unknown check setting: checks.{name}")
        if value == "null":
            limits[name] = None
        elif value is not None and (type(value) not in (int, float) or not 0 <= value < inf):
            raise ValueError(f'checks.{name} must be a finite nonnegative number or "null"')
    return limits
