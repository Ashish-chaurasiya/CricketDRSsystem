"""Unit tests for RollingFrameBuffer and ReplayClip."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cricket_drs.buffer import RollingFrameBuffer, load_video_file_into_clip


def _make_numbered_frame(idx: int, w: int = 160, h: int = 90) -> np.ndarray:
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :, 0] = (idx * 17) % 255
    img[:, :, 1] = (idx * 31) % 255
    cv2.putText(img, str(idx), (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
    return img


class TestBuffer(unittest.TestCase):
    def test_duration_eviction_and_snapshot_immutability(self) -> None:
        buf = RollingFrameBuffer(duration_seconds=2.0, max_bytes=64 * 1024 * 1024, mode="jpeg")
        # Push 20 frames spanning 4.0 seconds (0.2s apart)
        for i in range(20):
            buf.push(_make_numbered_frame(i), timestamp=i * 0.2)

        count, span, total_bytes = buf.stats()
        self.assertLessEqual(span, 2.25)
        self.assertGreaterEqual(count, 10)
        self.assertGreater(total_bytes, 0)

        clip = buf.snapshot(source_label="test", nominal_fps=5.0)
        original_count = clip.frame_count
        # Push more frames to live buffer — snapshot must remain untouched
        buf.clear()
        self.assertEqual(clip.frame_count, original_count)
        self.assertEqual(buf.stats()[0], 0)

        frame0 = clip.get_frame(0)
        self.assertIsNotNone(frame0)
        assert frame0 is not None
        self.assertEqual(frame0.shape, (90, 160, 3))

    def test_raw_mode_and_slice_clip(self) -> None:
        buf = RollingFrameBuffer(duration_seconds=10.0, max_bytes=64 * 1024 * 1024, mode="raw")
        for i in range(8):
            buf.push(_make_numbered_frame(i), timestamp=i * 0.1)
        clip = buf.snapshot()
        sliced = clip.slice_clip(2, 5)
        self.assertEqual(sliced.frame_count, 4)
        self.assertAlmostEqual(sliced.timestamp_of(0), 0.0)
        self.assertAlmostEqual(sliced.timestamp_of(3), 0.3, places=2)

    def test_load_video_file_into_clip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vid_path = Path(tmp) / "sample.mp4"
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(str(vid_path), fourcc, 30.0, (160, 90))
            for i in range(12):
                writer.write(_make_numbered_frame(i, 160, 90))
            writer.release()

            clip = load_video_file_into_clip(str(vid_path), max_frames=100)
            self.assertEqual(clip.frame_count, 12)
            self.assertEqual(clip.width, 160)
            self.assertEqual(clip.height, 90)


if __name__ == "__main__":
    unittest.main()
