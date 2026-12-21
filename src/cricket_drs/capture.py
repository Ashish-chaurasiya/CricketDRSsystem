"""Multi-source video capture worker (USB/webcam, Wi-Fi/Hotspot URL, video file)."""

from __future__ import annotations

import os
import socket
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal

from .buffer import BufferedFrame, ReplayClip, RollingFrameBuffer
from .config import SourceConfig


@dataclass(frozen=True)
class CameraDevice:
    index: int
    name: str
    backend: str


def get_local_ip_addresses() -> list[str]:
    """Return likely LAN / hotspot IPv4 addresses of this laptop."""
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.2)
            s.connect(("8.8.8.8", 80))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def _backend_flag(name: str) -> int:
    key = (name or "auto").lower()
    if key == "dshow" and hasattr(cv2, "CAP_DSHOW"):
        return int(cv2.CAP_DSHOW)
    if key == "msmf" and hasattr(cv2, "CAP_MSMF"):
        return int(cv2.CAP_MSMF)
    return int(cv2.CAP_ANY)


def enumerate_cameras(max_index: int = 8) -> list[CameraDevice]:
    """Enumerate cameras with exact OS friendly names (Iriun Webcam, #2, #3, #4, etc.).

    Uses Qt ``QMediaDevices.videoInputs()`` first so we never have to open/steal active
    virtual webcams just to list their names, falling back to OpenCV probing if empty.
    """
    try:
        from PySide6.QtMultimedia import QMediaDevices

        qt_cams = QMediaDevices.videoInputs()
        if qt_cams:
            devices: list[CameraDevice] = []
            for idx, info in enumerate(qt_cams):
                desc = info.description().strip() or f"Camera #{idx}"
                devices.append(CameraDevice(index=idx, name=desc, backend="dshow" if os.name == "nt" else "auto"))
            return devices
    except Exception:
        pass

    devices = []
    preferred_backends: list[tuple[str, int]] = []
    if os.name == "nt" and hasattr(cv2, "CAP_DSHOW"):
        preferred_backends.append(("dshow", int(cv2.CAP_DSHOW)))
    preferred_backends.append(("auto", int(cv2.CAP_ANY)))

    prev_log_level = None
    if hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
        try:
            prev_log_level = cv2.utils.logging.getLogLevel()
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
        except Exception:
            prev_log_level = None

    found_indices: set[int] = set()
    try:
        for backend_name, flag in preferred_backends:
            for idx in range(max_index):
                if idx in found_indices:
                    continue
                cap = cv2.VideoCapture(idx, flag)
                try:
                    if cap.isOpened():
                        ok, _ = cap.read()
                        if ok:
                            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                            label = f"Camera #{idx}" + (f" ({w}x{h})" if w and h else "")
                            devices.append(CameraDevice(index=idx, name=label, backend=backend_name))
                            found_indices.add(idx)
                finally:
                    cap.release()
    finally:
        if prev_log_level is not None:
            try:
                cv2.utils.logging.setLogLevel(prev_log_level)
            except Exception:
                pass
    devices.sort(key=lambda d: d.index)
    return devices


def resolve_camera_index(source: SourceConfig) -> int:
    """Resolve OpenCV camera index matching ``source.camera_name`` when available."""
    target_name = (source.camera_name or "").strip().lower()
    if target_name:
        cams = enumerate_cameras()
        for cam in cams:
            if cam.name.strip().lower() == target_name:
                return cam.index
        for cam in cams:
            if target_name in cam.name.strip().lower():
                return cam.index
    return int(source.camera_index)


def open_capture(source: SourceConfig) -> cv2.VideoCapture | None:
    """Open an OpenCV VideoCapture matching the requested SourceConfig."""
    if source.mode == "camera":
        cam_idx = resolve_camera_index(source)
        backends = [_backend_flag(source.camera_backend)]
        if os.name == "nt" and source.camera_backend == "auto" and hasattr(cv2, "CAP_DSHOW"):
            backends = [int(cv2.CAP_DSHOW), int(cv2.CAP_ANY)]
        for flag in backends:
            cap = cv2.VideoCapture(cam_idx, flag)
            if cap.isOpened():
                if source.requested_width > 0:
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(source.requested_width))
                if source.requested_height > 0:
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(source.requested_height))
                if source.requested_fps > 0:
                    cap.set(cv2.CAP_PROP_FPS, int(source.requested_fps))
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                return cap
            cap.release()
        return None

    if source.mode == "url":
        url = source.stream_url.strip()
        if not url:
            return None
        # Encourage low-latency FFmpeg capture for RTSP/HTTP streams
        if url.lower().startswith("rtsp://"):
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|fflags;nobuffer")
        cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG if hasattr(cv2, "CAP_FFMPEG") else cv2.CAP_ANY)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(url)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap
        cap.release()
        return None

    if source.mode == "file":
        path = source.file_path.strip()
        if not path or not os.path.exists(path):
            return None
        cap = cv2.VideoCapture(path)
        if cap.isOpened():
            return cap
        cap.release()
        return None

    return None


class CaptureWorker(QThread):
    """Background thread reading frames continuously into the RollingFrameBuffer."""

    frame_ready = Signal(np.ndarray, float)  # preview BGR frame, measured FPS
    status_changed = Signal(str, str)  # state ("connecting"|"connected"|"reconnecting"|"stopped"|"error"), message
    buffer_stats = Signal(int, float, int)  # frames, spanned_sec, bytes
    recording_stats = Signal(bool, int, float, int)  # active, frame_count, elapsed_s, bytes

    def __init__(
        self,
        source: SourceConfig,
        buffer: RollingFrameBuffer,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.source = source
        self.buffer = buffer
        self._stop_event = threading.Event()
        self._emit_preview = True
        self._lock = threading.Lock()
        self.current_fps: float = float(source.requested_fps or 30.0)
        self.resolution: tuple[int, int] = (0, 0)

        # Manual SPACE-to-start / SPACE-to-stop recording accumulator
        self._is_recording: bool = False
        self._recording_frames: list[BufferedFrame] = []
        self._recording_bytes: int = 0
        self._recording_max_bytes: int = max(512, int(source.max_buffer_mb) * 2) * 1024 * 1024
        self._recording_start_ts: float = 0.0

    def is_recording(self) -> bool:
        with self._lock:
            return self._is_recording

    def start_recording(self) -> None:
        with self._lock:
            self._recording_frames = []
            self._recording_bytes = 0
            self._recording_start_ts = time.monotonic()
            self._is_recording = True

    def cancel_recording(self) -> None:
        with self._lock:
            self._is_recording = False
            self._recording_frames = []
            self._recording_bytes = 0

    def stop_recording(
        self,
        source_label: str = "Recording",
        nominal_fps: float = 30.0,
    ) -> ReplayClip:
        with self._lock:
            self._is_recording = False
            frames = self._recording_frames
            self._recording_frames = []
            self._recording_bytes = 0
        return ReplayClip(
            frames=frames,
            source_label=source_label,
            nominal_fps=nominal_fps or self.current_fps,
        )

    def set_emit_preview(self, enabled: bool) -> None:
        """Pause UI preview emissions while reviewing a clip (buffer keeps recording)."""
        with self._lock:
            self._emit_preview = bool(enabled)

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        self.buffer.configure(
            duration_seconds=self.source.buffer_seconds,
            max_bytes=self.source.max_buffer_mb * 1024 * 1024,
            mode=self.source.buffer_mode,
            jpeg_quality=self.source.jpeg_quality,
        )

        last_preview_emit = 0.0
        last_stats_emit = 0.0
        fps_window_start = time.monotonic()
        fps_frame_count = 0
        measured_fps = float(self.source.requested_fps or 30.0)

        while not self._stop_event.is_set():
            self.status_changed.emit("connecting", f"Connecting to {self.source.label()}...")
            cap = open_capture(self.source)
            if cap is None:
                msg = f"Cannot open {self.source.label()}"
                if self.source.mode == "file" or not self.source.auto_reconnect:
                    self.status_changed.emit("error", msg)
                    break
                self.status_changed.emit("reconnecting", f"{msg} — retrying...")
                self._stop_event.wait(1.5)
                continue

            # For video files, pace playback to file FPS so the rolling buffer behaves realistically
            file_fps = 30.0
            if self.source.mode == "file":
                reported = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
                if 1.0 <= reported <= 240.0:
                    file_fps = reported
                measured_fps = file_fps
                self.current_fps = file_fps

            self.status_changed.emit("connected", f"Live: {self.source.label()}")
            consecutive_failures = 0
            next_file_tick = time.monotonic()

            try:
                while not self._stop_event.is_set():
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        if self.source.mode == "file":
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            consecutive_failures += 1
                            if consecutive_failures > 5:
                                break
                            continue
                        consecutive_failures += 1
                        if consecutive_failures >= 15:
                            break
                        self._stop_event.wait(0.03)
                        continue

                    consecutive_failures = 0
                    now = time.monotonic()
                    h, w = frame.shape[:2]
                    self.resolution = (w, h)

                    buffered = self.buffer.push(frame, timestamp=now)
                    with self._lock:
                        if self._is_recording:
                            if (
                                self._recording_frames
                                and (
                                    self._recording_frames[-1].width != buffered.width
                                    or self._recording_frames[-1].height != buffered.height
                                )
                            ):
                                self._recording_frames.clear()
                                self._recording_bytes = 0
                            if self._recording_bytes + buffered.size_bytes <= self._recording_max_bytes:
                                self._recording_frames.append(buffered)
                                self._recording_bytes += buffered.size_bytes

                    fps_frame_count += 1
                    elapsed_fps = now - fps_window_start
                    if elapsed_fps >= 0.5:
                        measured_fps = fps_frame_count / elapsed_fps
                        self.current_fps = measured_fps
                        fps_window_start = now
                        fps_frame_count = 0

                    with self._lock:
                        should_emit = self._emit_preview
                    if should_emit and (now - last_preview_emit) >= 0.016:
                        last_preview_emit = now
                        self.frame_ready.emit(frame, measured_fps)

                    if (now - last_stats_emit) >= 0.15:
                        last_stats_emit = now
                        count, span, total_bytes = self.buffer.stats()
                        self.buffer_stats.emit(count, span, total_bytes)
                        with self._lock:
                            if self._is_recording:
                                rec_count = len(self._recording_frames)
                                rec_bytes = self._recording_bytes
                                rec_elapsed = max(0.0, now - self._recording_start_ts)
                                self.recording_stats.emit(True, rec_count, rec_elapsed, rec_bytes)

                    if self.source.mode == "file":
                        next_file_tick += 1.0 / max(file_fps, 1.0)
                        sleep_for = next_file_tick - time.monotonic()
                        if sleep_for > 0.001:
                            self._stop_event.wait(sleep_for)
                        elif sleep_for < -0.5:
                            next_file_tick = time.monotonic()
            finally:
                cap.release()

            if self._stop_event.is_set():
                break
            if self.source.mode == "file" or not self.source.auto_reconnect:
                self.status_changed.emit("error", f"Disconnected from {self.source.label()}")
                break
            self.status_changed.emit("reconnecting", f"Signal lost ({self.source.label()}) — reconnecting...")
            self._stop_event.wait(1.0)

        self.status_changed.emit("stopped", "Disconnected")
