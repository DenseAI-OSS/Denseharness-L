"""Execute one script and proxy its robot calls over the worker's pipes."""

import base64
import json
import os
import resource
import sys
from threading import Lock


MAX_MESSAGE_BYTES = 8 * 1024 * 1024


def encode_message(message):
    data = (json.dumps(message, allow_nan=False, separators=(",", ":")) + "\n").encode()
    if len(data) > MAX_MESSAGE_BYTES:
        raise ValueError("Python tool message exceeds 8 MiB.")
    return data


class Robot:
    def __init__(self, stream):
        self._stream = stream
        self._lock = Lock()

    def _call(self, method, **arguments):
        with self._lock:
            self._stream.write(encode_message({"method": method, "arguments": arguments}))
            self._stream.flush()
            reply = read_message()
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply["result"]

    def observe(self, cameras=None, include_calibration=False):
        import numpy as np

        observation = self._call("observe", cameras=cameras, include_calibration=include_calibration)
        observation["images"] = {
            name: np.frombuffer(base64.b64decode(image["data"]), dtype=image["dtype"])
            .reshape(image["shape"]).copy()
            for name, image in observation["images"].items()
        }
        return observation

    def measure(self, capture_id, wrist_camera, head_uv, wrist_uv):
        return self._call(
            "measure", capture_id=capture_id, wrist_camera=wrist_camera, head_uv=head_uv, wrist_uv=wrist_uv,
        )

    def execute_actions(
        self, actions, action_type=None, repeat_last=0, intermediate_steps=None,
        max_grip_change=None, max_position_error_m=None, max_joint_error_rad=None, vertical_clearance=None,
    ):
        return self._call(
            "execute_actions", actions=actions, action_type=action_type, repeat_last=repeat_last,
            intermediate_steps=intermediate_steps, max_grip_change=max_grip_change,
            max_position_error_m=max_position_error_m, max_joint_error_rad=max_joint_error_rad,
            vertical_clearance=vertical_clearance,
        )


def read_message():
    data = sys.stdin.buffer.readline(MAX_MESSAGE_BYTES + 1)
    if not data or len(data) > MAX_MESSAGE_BYTES:
        raise ValueError("Missing or oversized Python tool message.")
    return json.loads(data)


def main():
    memory_limit = 1024**3
    resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
    with os.fdopen(os.dup(1), "wb") as stream:
        os.dup2(2, 1)
        try:
            job = read_message()
            namespace = {"__name__": "policy"}
            exec(compile(job["code"], "<run_python>", "exec"), namespace)
            entry = namespace.get("main")
            if not callable(entry):
                raise ValueError("Define a callable main in your script.")
            args = [job["inputs"]]
            if job["mode"] == "control":
                args.append(Robot(stream))
            result = encode_message({"result": entry(*args)})
        except Exception as error:
            result = encode_message({"error": f"{type(error).__name__}: {error}"[:2048]})
        stream.write(result)


if __name__ == "__main__":
    main()
