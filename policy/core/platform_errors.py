"""Render harness-generated platform errors at the host boundary."""

from .backend import ToolInputError


MESSAGES = {
    "task_instruction_missing": "The platform did not return a detailed task instruction.",
    "camera_requires_pinhole": "Measurement requires a pinhole camera.",
    "wrist_mount_not_fixed": "Measurement requires a wrist camera rigidly attached to the end effector.",
    "camera_profile_unsupported": "The camera profiles do not support measurement for {robot}.",
    "camera_distortion_unsupported": "The {camera} camera reports an unsupported distortion model ({model}).",
    "camera_profiles_unavailable": "The controller could not read the active RGB profiles for all cameras.",
    "camera_size_changed": "The camera image size has changed since calibration.",
    "camera_frame_unavailable": "The {camera} camera did not provide an RGB frame.",
    "camera_encoding_failed": "The controller could not encode the {camera} camera frame as JPEG.",
    "controller_timeout": "The {controller} controller timed out during {operation}.",
    "controller_disconnected": "The {controller} controller disconnected during {operation}.",
    "controller_already_configured": "The controller is already configured.",
    "controller_not_configured": "Configure the controller before requesting motion.",
    "invalid_arm_selection": "Controller setup requires a valid arm selection.",
    "invalid_speed": "Controller speed must be from 1 to 100 percent.",
    "control_check_timeout": "The control ownership check on port {port} timed out.",
    "control_check_failed": "The controller could not verify control ownership on port {port}: {reason}",
    "control_in_use": "Another session holds motion control ({owner}).",
    "arm_feedback_unavailable": "The controller did not receive fresh joint, flange, arm, or motor feedback.",
    "gripper_feedback_unavailable": "The controller did not receive fresh gripper feedback.",
    "gripper_opening_unavailable": "No valid opening feedback from the {arm} gripper.",
    "joint_limits_unavailable": "The controller did not report limits for joint {joint}.",
    "joint_limit_exceeded": "{arm} joint {joint} target {target_rad:g} rad is outside "
                            "[{min_rad:g}, {max_rad:g}] rad.",
    "joint_speed_limits_invalid": "The controller did not report valid joint speed limits.",
    "motion_window_too_long": "The joint action window exceeds the controller motion timeout.",
    "motion_timeout": "The controller timed out during {operation}.",
    "motion_status_error": "The controller reported {status} (code {status_code:#04x}) during {operation}.",
    "teach_mode": "The arm is in teach state {status} (code {status_code:#04x}).",
    "motors_disabled": "The arm motors are disabled.",
    "gripper_fault": "The gripper driver reported a fault.",
    "gripper_stroke_invalid": "The controller did not report a valid gripper stroke.",
    "gripper_width_out_of_range": "The requested gripper width exceeds the configured {max_mm:g} mm stroke.",
    "gripper_arm_unavailable": "Arm status is unavailable or the arm is in emergency stop.",
}


def platform_error(code: str, *, rejected: bool = False, **details):
    try:
        message = MESSAGES[code].format(**details)
    except (KeyError, ValueError, TypeError):
        message = f"The platform reported an invalid error payload ({code})."
    error_type = ToolInputError if rejected else RuntimeError
    return error_type(message)


def decode_platform_error(payload: str | dict, *, rejected: bool):
    error_type = ToolInputError if rejected else RuntimeError
    if isinstance(payload, str):
        return error_type(payload)
    if isinstance(payload, dict):
        code, details = payload.get("code"), payload.get("details")
        if isinstance(code, str) and isinstance(details, dict) and details.keys().isdisjoint({"code", "rejected"}):
            return platform_error(code, rejected=rejected, **details)
    return error_type("The controller sent a malformed error response.")
