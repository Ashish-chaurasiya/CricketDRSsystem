"""Thread-safe rolling RAM frame buffer and exact-stepping ReplayClip."""

from __future__ import annotations

import bisect
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class BufferedFrame:
    """Single stored video frame (either raw BGR ndarray or JPEG bytes)."""

    timestamp: float  # monotonic seconds
    data: np.ndarray | bytes
    is_jpeg: bool
    width: int
    height: int
    size_bytes: int

    def decode(self) -> np.ndarray | None:
        if not self.is_jpeg:
            return self.data  # type: ignore[return-value]
        arr = np.frombuffer(self.data, dtype=np.uint8)  # type: ignore[arg-type]
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def encode_frame(
    frame_bgr: np.ndarray,
    mode: str = "jpeg",
    jpeg_quality: int = 90,
    timestamp: float | None = None,
) -> BufferedFrame:
    """Pack a BGR frame into a BufferedFrame using JPEG or raw storage."""
    ts = time.monotonic() if timestamp is None else timestamp
    h, w = frame_bgr.shape[:2]
    if mode == "raw":
        arr = frame_bgr.copy()
        return BufferedFrame(
            timestamp=ts,
            data=arr,
            is_jpeg=False,
            width=w,
            height=h,
            size_bytes=int(arr.nbytes),
        )
    q = max(40, min(100, int(jpeg_quality)))
    ok, buf = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), q])
    if not ok:
        arr = frame_bgr.copy()
        return BufferedFrame(
            timestamp=ts,
            data=arr,
            is_jpeg=False,
            width=w,
            height=h,
            size_bytes=int(arr.nbytes),
        )
    payload = buf.tobytes()
    return BufferedFrame(
        timestamp=ts,
        data=payload,
        is_jpeg=True,
        width=w,
        height=h,
        size_bytes=len(payload),
    )


class ReplayClip:
    """Immutable snapshot of frames supporting exact frame-by-frame access & LRU cache."""

    def __init__(
        self,
        frames: list[BufferedFrame],
        source_label: str = "Live Buffer",
        nominal_fps: float = 30.0,
        cache_size: int = 96,
        created_at: float | None = None,
    ) -> None:
        self._frames = frames
        self.source_label = source_label
        self.created_at = time.time() if created_at is None else created_at
        self._cache_size = max(8, int(cache_size))
        self._cache: OrderedDict[int, np.ndarray] = OrderedDict()
        self._lock = threading.Lock()
        self.fps = self._estimate_fps(nominal_fps)

    def _estimate_fps(self, fallback: float) -> float:
        if len(self._frames) >= 2:
            dt = self._frames[-1].timestamp - self._frames[0].timestamp
            if dt > 0.05:
                est = (len(self._frames) - 1) / dt
                if 1.0 <= est <= 480.0:
                    return est
        return max(1.0, float(fallback))

    def __len__(self) -> int:
        return len(self._frames)

    @property
    def frame_count(self) -> int:
        return len(self._frames)

    @property
    def width(self) -> int:
        return self._frames[0].width if self._frames else 0

    @property
    def height(self) -> int:
        return self._frames[0].height if self._frames else 0

    @property
    def duration_seconds(self) -> float:
        if len(self._frames) < 2:
            return 0.0
        dt = self._frames[-1].timestamp - self._frames[0].timestamp
        if dt > 0:
            return dt
        return len(self._frames) / max(self.fps, 1.0)

    @property
    def total_bytes(self) -> int:
        return sum(f.size_bytes for f in self._frames)

    def timestamp_of(self, index: int) -> float:
        """Relative timestamp (seconds) from clip start for the given frame index."""
        if not self._frames:
            return 0.0
        idx = max(0, min(len(self._frames) - 1, index))
        t0 = self._frames[0].timestamp
        dt = self._frames[idx].timestamp - t0
        if dt >= 0 and (idx == 0 or dt > 0):
            return dt
        return idx / max(self.fps, 1.0)

    def abs_timestamp_of(self, index: int) -> float:
        """Absolute monotonic capture timestamp (seconds) for cross-camera sync."""
        if not self._frames:
            return 0.0
        idx = max(0, min(len(self._frames) - 1, int(index)))
        return self._frames[idx].timestamp

    def index_for_abs_timestamp(self, abs_ts: float, offset_frames: int = 0) -> int:
        """Return frame index closest to ``abs_ts``, adjusted by ``offset_frames``."""
        if not self._frames:
            return 0
        # BufferedFrame timestamps are monotonic; bisect finds insertion point in O(log n)
        hi = bisect.bisect_left([f.timestamp for f in self._frames], abs_ts)
        if hi <= 0:
            best = 0
        elif hi >= len(self._frames):
            best = len(self._frames) - 1
        else:
            before = self._frames[hi - 1].timestamp
            after = self._frames[hi].timestamp
            best = hi - 1 if abs(abs_ts - before) <= abs(after - abs_ts) else hi
        return max(0, min(len(self._frames) - 1, best + int(offset_frames)))

    def get_frame(self, index: int) -> np.ndarray | None:
        """Return exact decoded BGR frame at ``index`` with LRU caching."""
        if not self._frames:
            return None
        idx = max(0, min(len(self._frames) - 1, int(index)))
        with self._lock:
            cached = self._cache.get(idx)
            if cached is not None:
                self._cache.move_to_end(idx)
                return cached
        decoded = self._frames[idx].decode()
        if decoded is None:
            return None
        with self._lock:
            self._cache[idx] = decoded
            self._cache.move_to_end(idx)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return decoded

    def slice_clip(self, start_idx: int, end_idx: int) -> ReplayClip:
        """Return a new ReplayClip spanning [start_idx, end_idx] inclusive."""
        if not self._frames:
            return ReplayClip([], self.source_label, self.fps)
        s = max(0, min(len(self._frames) - 1, int(start_idx)))
        e = max(s, min(len(self._frames) - 1, int(end_idx)))
        return ReplayClip(
            frames=self._frames[s : e + 1],
            source_label=self.source_label,
            nominal_fps=self.fps,
            created_at=self.created_at,
        )


class RollingFrameBuffer:
    """Thread-safe circular RAM buffer bounded by both duration and max memory."""

    def __init__(
        self,
        duration_seconds: float = 6.0,
        max_bytes: int = 512 * 1024 * 1024,
        mode: str = "jpeg",
        jpeg_quality: int = 90,
    ) -> None:
        self._lock = threading.Lock()
        self._frames: deque[BufferedFrame] = deque()
        self._total_bytes = 0
        self.duration_seconds = max(1.0, float(duration_seconds))
        self.max_bytes = max(16 * 1024 * 1024, int(max_bytes))
        self.mode = mode if mode in ("jpeg", "raw") else "jpeg"
        self.jpeg_quality = max(40, min(100, int(jpeg_quality)))

    def configure(
        self,
        duration_seconds: float | None = None,
        max_bytes: int | None = None,
        mode: str | None = None,
        jpeg_quality: int | None = None,
    ) -> None:
        with self._lock:
            if duration_seconds is not None:
                self.duration_seconds = max(1.0, float(duration_seconds))
            if max_bytes is not None:
                self.max_bytes = max(16 * 1024 * 1024, int(max_bytes))
            if mode is not None and mode in ("jpeg", "raw"):
                self.mode = mode
            if jpeg_quality is not None:
                self.jpeg_quality = max(40, min(100, int(jpeg_quality)))
            self._evict_locked()

    def push(self, frame_bgr: np.ndarray, timestamp: float | None = None) -> BufferedFrame:
        bf = encode_frame(
            frame_bgr,
            mode=self.mode,
            jpeg_quality=self.jpeg_quality,
            timestamp=timestamp,
        )
        with self._lock:
            # Handle resolution change cleanly by keeping buffer consistent
            if self._frames and (
                self._frames[-1].width != bf.width or self._frames[-1].height != bf.height
            ):
                self._frames.clear()
                self._total_bytes = 0
            self._frames.append(bf)
            self._total_bytes += bf.size_bytes
            self._evict_locked()
        return bf

    def _evict_locked(self) -> None:
        if not self._frames:
            return
        newest_ts = self._frames[-1].timestamp
        cutoff = newest_ts - self.duration_seconds
        while len(self._frames) > 2 and (
            self._frames[0].timestamp < cutoff or self._total_bytes > self.max_bytes
        ):
            removed = self._frames.popleft()
            self._total_bytes -= removed.size_bytes
        if self._total_bytes < 0:
            self._total_bytes = 0

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()
            self._total_bytes = 0

    def stats(self) -> tuple[int, float, int]:
        """Return (frame_count, spanned_seconds, total_bytes)."""
        with self._lock:
            count = len(self._frames)
            if count < 2:
                return count, 0.0, self._total_bytes
            span = max(0.0, self._frames[-1].timestamp - self._frames[0].timestamp)
            return count, span, self._total_bytes

    def snapshot(self, source_label: str = "Live Buffer", nominal_fps: float = 30.0) -> ReplayClip:
        """Clone current rolling buffer into an immutable ReplayClip."""
        with self._lock:
            copied = list(self._frames)
        return ReplayClip(frames=copied, source_label=source_label, nominal_fps=nominal_fps)


def load_video_file_into_clip(
    file_path: str,
    max_frames: int = 1200,
    jpeg_quality: int = 92,
    start_frame: int = 0,
    progress_cb=None,
) -> ReplayClip:
    """Load a video file into an exact frame-addressable ReplayClip.

    For long videos (> max_frames), reads ``max_frames`` starting at ``start_frame``
    to keep RAM bounded and scrubbing instantaneous.
    """
    cap = cv2.VideoCapture(file_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video file: {file_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if fps <= 0.1 or fps > 480.0:
            fps = 30.0
        total_reported = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if start_frame > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        expected = min(max_frames, max(0, total_reported - start_frame)) if total_reported > 0 else max_frames
        frames: list[BufferedFrame] = []
        idx = 0
        while idx < max_frames:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            ts = idx / fps
            frames.append(encode_frame(frame, mode="jpeg", jpeg_quality=jpeg_quality, timestamp=ts))
            idx += 1
            if progress_cb and (idx % 10 == 0 or idx == expected):
                progress_cb(idx, expected)
        if not frames:
            raise RuntimeError(f"No readable video frames found in: {file_path}")
        return ReplayClip(
            frames=frames,
            source_label=file_path.replace("\\", "/").split("/")[-1],
            nominal_fps=fps,
        )
    finally:
        cap.release()
