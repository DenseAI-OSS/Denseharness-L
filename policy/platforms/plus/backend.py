"""Only reset and step replies enter this adapter."""
import time
from math import dist
from numbers import Integral

import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from core.backend import ActionGeometry, Observation, StepResult, ToolInputError
from .history import History, CAMERAS, STATES

PUBLIC = ("goal","control_step","max_control_steps","terminated","truncated","success",
          "error_message","failure_reason")
CAP = 320


def trajectory(start, actions, counts, repeat, smooth):
    """Validate the entire input before sending anything. Grip changes at segment start."""
    if counts is None:
        counts = [1]*len(actions)
    if len(actions) != len(counts) or any(type(n) is not int or n<1 for n in counts):
        raise ToolInputError("Use one positive integer per segment")
    if type(repeat) is not int or repeat<0 or (not actions and repeat):
        raise ToolInputError("Invalid repeat_last")
    if sum(counts)+repeat>CAP:
        raise ToolInputError("Split into batches of at most 320 ticks")
    path = []
    a = np.asarray(start, float)
    if a.shape != (6,) or not np.isfinite(a).all():
        raise ToolInputError("Invalid measured TCP")
    for target,n in zip(actions,counts):
        b = np.asarray(target, float)
        if b.shape != (7,) or not np.isfinite(b).all() or abs(b[6])>1:
            raise ToolInputError("Use finite [x,y,z,roll,pitch,yaw,grip], grip in [-1,1]")
        if n>1:
            f = np.arange(1,n)/n
            if smooth:
                f = f*f*(3-2*f)
            rot = Rotation.from_euler("xyz", [a[3:6], b[3:6]])
            rpy = Slerp([0,1],rot)(f).as_euler("xyz")
            xyz = a[:3]+(b[:3]-a[:3])*f[:,None]
            path.extend(np.column_stack((xyz,rpy,np.full(n-1,b[6]))).tolist())
        path.append(b.tolist())
        a = b
    if repeat:
        path.extend([path[-1]]*repeat)
    return path


class PlusBackend:
    action_geometry = ActionGeometry("simulation_origin","tcp")
    action_dimensions = {"ee":{"ee_pose":6,"ee_joint_state":1}}
    home_joint_targets = {}
    cameras = CAMERAS
    completion_mode = "evaluator"
    clock = "stepped"
    ee_step_counts = None

    def __init__(self, initial, send, now=time.monotonic):
        self.now = now
        self.send = send
        self.deadline = now()+720
        self.progress = self.deadline-120
        self.history = History()
        self.reason = None
        self.last_action = None
        self.pending = False
        self.feedback = {}
        self.arm_timer = lambda: None
        try:
            self.accept(initial, True)
        except BaseException:
            self.history.close()
            raise

    def stop(self, reason):
        if self.reason is None:
            self.reason = reason

    def accept(self, packet, initial):
        previous = self.feedback.get("control_step")
        self.feedback = {k:packet[k] for k in PUBLIC if k in packet}
        if self.feedback.get("terminated") or self.feedback.get("truncated") or self.feedback.get("success"):
            self.stop("terminal")
        step, limit = packet.get("control_step"), packet.get("max_control_steps")
        if not isinstance(step, Integral) or not isinstance(limit, Integral):
            self.stop("missing control limits")
        elif step>=limit:
            self.stop("step limit")
        elif not initial and step != previous+1:
            self.stop("unconfirmed step")
        elif any(packet.get(k) is None for k in ("terminated","truncated")):
            self.stop("missing terminal status")
        elif packet.get("error_message") or packet.get("failure_reason"):
            self.stop("public error")
        if not self.history.ingest(packet, initial):
            self.stop("missing execution frame")
        if not initial and self.reason is None:
            if self.now() >= min(self.deadline,self.progress):
                self.stop("wall limit")
            else:
                self.progress = self.now()+180
                self.arm_timer()

    @property
    def ended(self):
        if self.now() >= min(self.deadline,self.progress):
            self.stop("wall limit")
        return self.reason is not None

    @property
    def remaining_steps(self):
        if self.ended:
            return 0
        return int(self.feedback["max_control_steps"]-self.feedback["control_step"])

    @property
    def state(self):
        live = self.history.rows["exec"]
        return {k:live[-1][k] for k in STATES} if live else {}

    def status(self):
        now = self.now()
        status = dict(self.feedback, ended=self.ended, stop=self.reason,
                      remaining_steps=self.remaining_steps, seconds_left=round(max(0,self.deadline-now),2),
                      progress_s=round(max(0,min(self.deadline,self.progress)-now),2),
                      last_action=self.last_action, **self.state)
        for phase,rows in self.history.rows.items():
            status[phase] = dict(count=len(rows), times=[rows[0]["timestamp_s"],rows[-1]["timestamp_s"]] if rows else [])
        return status

    def observe(self, cameras):
        if self.ended:
            raise ToolInputError("Episode ended")
        f = self.history.frame(cameras=cameras, fields=["rgb"])
        return Observation(self.feedback.get("goal",""), self.state,
            {k:v["rgb"] for k,v in f["cameras"].items()},
            {k:dict(intrinsics=v["intrinsics"],optical_to_env=v["camera_to_world"])
             for k,v in f["cameras"].items()})

    def step(self, action_type, action, stop_requested):
        if action_type!="ee":
            raise ToolInputError("Only native ee_pose is supported")
        command = action["ee_pose"] + action["ee_joint_state"]
        if self.ended or self.pending or stop_requested():
            return StepResult()
        self.pending = True
        try:
            self.arm_timer()
            packet = self.send(command)
            self.pending = False
            self.last_action = command
            self.accept(packet, False)
            return StepResult(1,self.state)
        except BaseException:
            self.stop("uncertain step or invalid reply; do not retry")
            raise
        finally:
            self.pending = False
            self.arm_timer()


def execute(episode, actions, intermediate_steps=None, repeat_last=0, smooth=True,
            max_position_error_m=None, min_width=None, max_width=None, min_joint4=None, *, session=None):
    b = episode.backend
    if b.ended:
        raise ToolInputError("Episode ended")
    path = trajectory(b.state["eef_state"], actions, intermediate_steps, repeat_last, smooth)
    if session and len(path)+session.executed_steps>CAP:
        raise ToolInputError("Python call would exceed 320 ticks")
    if len(path)>b.remaining_steps:
        raise ToolInputError(f"Only {b.remaining_steps} execution ticks left")
    for limit in (max_position_error_m,min_width,max_width):
        if limit is not None and (not np.isfinite(limit) or limit<0):
            raise ToolInputError("Feedback limits must be finite and nonnegative")
    if min_joint4 is not None and (not np.isfinite(min_joint4) or len(b.state["joint_state"] or [])<4):
        raise ToolInputError("Need finite min_joint4 and measured joint_state")
    if not path:
        b.stop("agent stopped")
        episode.finish()
    start = episode.step_count
    peak = 0.
    pause = None
    def cancel():
        return episode.stopping.is_set() or bool(session and session.should_stop())
    try:
        for target in path:
            if cancel() or b.ended:
                pause = "cancelled or deadline"
                break
            episode.take_action("ee",dict(ee_pose=target[:6],ee_joint_state=target[6:]),cancel)
            if b.ended:
                break
            error = dist(target[:3], b.state["eef_state"][:3])
            peak = max(peak,error)
            width = b.state["gripper_state"]
            joints = b.state["joint_state"] or []
            if min_joint4 is not None and (len(joints)<4 or joints[3]<=min_joint4):
                pause = "joint 4"
            elif max_position_error_m is not None and error>max_position_error_m:
                pause = "position error"
            elif min_width is not None and (not width or np.mean(width)<min_width):
                pause = "below min_width"
            elif max_width is not None and (not width or np.mean(width)>max_width):
                pause = "above max_width"
            if pause:
                break
    finally:
        if session:
            session.executed_steps += episode.step_count-start
    return dict(b.status(),executed_steps=episode.step_count-start,pause=pause,peak_error_m=peak)
