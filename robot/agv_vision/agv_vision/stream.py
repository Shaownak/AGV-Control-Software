"""On-demand video: frames -> ffmpeg (H.264, libx264 ultrafast/zerolatency; the Pi 5 has no hardware encoder) ->
RTSP publish to the local MediaMTX, which serves it to the PC over WebRTC (WHEP). Runs only while someone watches:
the agent starts it on a VideoRequest and stops it 15 s after the last keepalive; this module also stops by itself
after `idle_timeout_s` without a start/keepalive (agent gone), so a forgotten stream never keeps encoding.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .sources import Frame


@dataclass(frozen=True)
class StreamParams:
    rtsp_base: str = "rtsp://127.0.0.1:8554"
    path: str = "agv_01_front"
    width: int = 1280
    height: int = 720
    fps: float = 15.0
    bitrate_kbps: int = 1500
    idle_timeout_s: float = 20.0

    def __post_init__(self) -> None:
        if not (100 <= self.bitrate_kbps <= 20000 and self.idle_timeout_s > 0):
            raise ValueError("bitrate_kbps must be in [100, 20000] and idle_timeout_s > 0")

    @property
    def url(self) -> str:
        return f"{self.rtsp_base}/{self.path}"


def ffmpeg_command(p: StreamParams) -> list[str]:
    gop = max(1, round(p.fps))  # a key frame every second: viewers join fast
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{p.width}x{p.height}", "-r", f"{p.fps:g}", "-i", "-",
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-pix_fmt", "yuv420p",
            "-b:v", f"{p.bitrate_kbps}k", "-g", str(gop), "-bf", "0",
            "-f", "rtsp", "-rtsp_transport", "tcp", p.url]


class StreamPublisher:
    def __init__(self, p: StreamParams, clock: Callable[[], float] = time.monotonic,
                 command: Callable[[StreamParams], Sequence[str]] = ffmpeg_command) -> None:
        self.p, self.clock, self.command = p, clock, command
        self.proc: subprocess.Popen[bytes] | None = None
        self.last_request = -1.0
        self.frames_sent = 0
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def request(self) -> None:
        """Start (or keep alive) the stream."""
        with self._lock:
            self.last_request = self.clock()
            if not self.active:
                self.proc = subprocess.Popen(list(self.command(self.p)), stdin=subprocess.PIPE,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.frames_sent = 0

    def stop(self) -> None:
        with self._lock:
            proc, self.proc = self.proc, None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
                proc.wait(timeout=3)
            except (subprocess.TimeoutExpired, OSError):
                proc.kill()

    def push(self, frame: Frame) -> None:
        """Send one frame if streaming; stops on idle timeout or a dead encoder."""
        if self.proc is None:
            return
        if self.clock() - self.last_request > self.p.idle_timeout_s or not self.active:
            self.stop()
            return
        if frame.shape[1] != self.p.width or frame.shape[0] != self.p.height:
            return  # the encoder was started for another size
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write(frame.tobytes())
            self.frames_sent += 1
        except (BrokenPipeError, OSError):
            self.stop()
