"""Serialize MCP requests on the thread that owns the platform."""

import time
from concurrent.futures import Future
from dataclasses import dataclass
from queue import Empty, Queue
from threading import Event, Lock

from .backend import Backend, Calibration, ToolInputError
from .checks import DEFAULT_CHECK_LIMITS


@dataclass(frozen=True)
class Capture:
    id: int
    image_sizes: dict[str, tuple[int, int]]
    calibration: dict[str, Calibration]


class Episode:
    def __init__(self, backend: Backend, *, checks=None):
        self.backend = backend
        self.checks = DEFAULT_CHECK_LIMITS.copy() if checks is None else checks
        self.requests = Queue()
        self.stopping = Event()
        self.request_lock = Lock()
        self.deadline = None
        self.ended = backend.ended
        self.finish_requested = False
        self.step_count = 0
        self.python_control_active = False
        self.capture_id = 0
        self.latest_capture: Capture | None = None
        self.last_gripper_commands: dict[str, tuple[float, ...]] = {}

    def timed_out(self):
        return self.deadline is not None and time.monotonic() >= self.deadline

    def save_capture(self, sizes, calibration):
        self.capture_id += 1
        self.latest_capture = Capture(self.capture_id, sizes, calibration)
        return self.capture_id

    def request(self, operation, *args):
        reply = Future()
        with self.request_lock:
            if self.stopping.is_set():
                reply.set_exception(ToolInputError("The episode has ended."))
            else:
                self.requests.put((operation, args, reply))
        return reply

    def run_request(self):
        try:
            operation, args, reply = self.requests.get(timeout=0.2)
        except Empty:
            return
        if not reply.set_running_or_notify_cancel():
            return
        try:
            reply.set_result(operation(*args))
        except ToolInputError as error:
            reply.set_exception(error)
        except BaseException as error:
            reply.set_exception(error)
            raise

    def take_action(self, action_type, action, stop_requested):
        result = self.backend.step(action_type, action, stop_requested)
        if result.executed_steps:
            self.step_count += result.executed_steps
            self.latest_capture = None
            self.last_gripper_commands = {
                key: tuple(values) for key, values in action.items() if key.endswith("ee_joint_state")
            }
        self.ended = self.backend.ended
        return (None if self.ended else result.state), result.rejection

    def finish(self):
        self.latest_capture = None
        self.finish_requested = True
        self.ended = True

    def close(self):
        with self.request_lock:
            self.stopping.set()
            while True:
                try:
                    _, _, reply = self.requests.get_nowait()
                except Empty:
                    break
                reply.cancel()
