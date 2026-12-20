"""Lossless per-episode spool. No live observation RPCs for historical reads."""
import tempfile
import zlib

import numpy as np

CAMERAS = ("front", "wrist")
STATES = ("eef_state", "joint_state", "gripper_state")


def sample(video):
    if len(video) <= 512:
        return range(len(video))
    times = np.array([v["timestamp_s"] for v in video], dtype=float)
    if not np.isfinite(times).all() or np.any(np.diff(times) < 0):
        raise ValueError("Expected ordered video timestamps")
    if times[-1] == times[0]:
        return np.linspace(0, len(video)-1, 512).round().astype(int).tolist()
    # Nearest frame to each uniformly spaced instant, retaining both endpoints.
    grid = np.linspace(times[0], times[-1], 512)
    right = np.searchsorted(times, grid).clip(1, len(times)-1)
    ids = right - (grid-times[right-1] < times[right]-grid)
    ids[0], ids[-1] = 0, len(video)-1
    return np.unique(ids).tolist()


class History:
    def __init__(self):
        self.file = tempfile.TemporaryFile()
        self.rows = {"video": [], "exec": []}
        self.blocks = {"video": [], "exec": []}

    def close(self):
        self.file.close()
        for phase in self.rows:
            self.rows[phase].clear()
            self.blocks[phase].clear()

    def append(self, f, source, step=None):
        phase = f["phase"]
        row = dict(phase=phase, index=len(self.rows[phase]), source_index=int(source),
                   timestamp_s=float(f["timestamp_s"]), control_step=step)
        for name in STATES:
            row[name] = np.asarray(f[name], float).reshape(-1).tolist() if f.get(name) is not None else None
        block = {}
        self.file.seek(0, 2)
        for name in CAMERAS:
            c = f["cameras"][name]
            cam = {k: np.asarray(c[k], float).tolist() for k in ("intrinsics","camera_to_world")}
            for key in ("rgb", "depth_m"):
                a = np.asarray(c[key])
                if not a.dtype.kind in "fui":
                    raise ValueError("Expected numeric camera data")
                if key == "depth_m" and a.ndim == 3:
                    a = a.squeeze(-1)
                raw = zlib.compress(a.tobytes(), 1)
                cam[key] = (self.file.tell(), len(raw), a.shape, a.dtype.str)
                self.file.write(raw)
            block[name] = cam
        self.rows[phase].append(row)
        self.blocks[phase].append(block)

    def ingest(self, packet, initial=False):
        frames = list(packet.get("frames") or ())
        if initial:
            video = [f for f in frames if f["phase"] == "video"]
            for i in sample(video):
                self.append(video[i], i)
        live = [f for f in frames if f["phase"] == "exec"]
        for f in live:
            self.append(f, len(self.rows["exec"]), packet.get("control_step"))
        return bool(live)

    def frame(self, phase="exec", index=-1, cameras=CAMERAS, fields=("rgb","depth_m")):
        row = self.rows[phase][index]
        out = dict(row, cameras={})
        for name in cameras:
            c = self.blocks[phase][index][name]
            view = {k:c[k] for k in ("intrinsics","camera_to_world")}
            for k in fields:
                if k not in ("rgb","depth_m"):
                    raise ValueError("Expected rgb or depth_m")
                offset, size, shape, dtype = c[k]
                self.file.seek(offset)
                view[k] = np.frombuffer(zlib.decompress(self.file.read(size)), dtype).reshape(shape)
            out["cameras"][name] = view
        return out
