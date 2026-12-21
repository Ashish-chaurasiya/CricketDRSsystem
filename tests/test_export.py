"""Unit tests for snapshot PNG, trimmed MP4 export, and CSV match log."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cricket_drs.buffer import ReplayClip, encode_frame
from cricket_drs.config import LineStyleConfig
from cricket_drs.export import append_match_log, export_clip_mp4, save_snapshot_png
from cricket_drs.geometry import LineCalibration, Point2D


class TestExport(unittest.TestCase):
    def test_snapshot_mp4_and_csv_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            line = LineCalibration.from_pixels(160, 0, 160, 180, 320, 180, no_ball_side=-1)
            style = LineStyleConfig()
            frames = []
            for i in range(10):
                img = np.full((180, 320, 3), (30, 50, 30), dtype=np.uint8)
                cv2.circle(img, (100 + i * 10, 90), 8, (0, 255, 255), -1)
                frames.append(encode_frame(img, mode="jpeg", jpeg_quality=90, timestamp=i / 30.0))

            clip = ReplayClip(frames, source_label="unit", nominal_fps=30.0)
            snap = save_snapshot_png(
                tmp,
                clip.get_frame(3),  # type: ignore[arg-type]
                decision="NO BALL",
                line=line,
                style=style,
                bounce_point=Point2D(130, 90),
                frame_label="Frame 4/10",
            )
            self.assertTrue(snap.exists())
            loaded = cv2.imread(str(snap))
            self.assertIsNotNone(loaded)

            mp4 = export_clip_mp4(
                tmp,
                clip,
                start_idx=2,
                end_idx=7,
                line=line,
                style=style,
                burn_line=True,
                decision="NO BALL",
                slowmo_factor=0.5,
            )
            self.assertTrue(mp4.exists())
            self.assertGreater(mp4.stat().st_size, 0)

            csv_path = append_match_log(
                tmp,
                decision="NO BALL",
                source="unit",
                frame_index=3,
                total_frames=10,
                clip_time_s=0.1,
                bounce_point=Point2D(130, 90),
                signed_distance_px=-30.0,
                line_check="NO BALL",
                snapshot_path=snap,
                clip_path=mp4,
            )
            with csv_path.open("r", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["decision"], "NO BALL")
            self.assertEqual(rows[0]["line_check"], "NO BALL")


if __name__ == "__main__":
    unittest.main()
