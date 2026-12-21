"""Unit tests for geometry and no-ball line classification."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cricket_drs.geometry import LineCalibration, Point2D, compute_intersection_px


class TestGeometry(unittest.TestCase):
    def test_vertical_line_classification_and_flip(self) -> None:
        # Vertical line at x=500 on a 1000x600 image
        line = LineCalibration.from_pixels(500, 100, 500, 500, 1000, 600, no_ball_side=-1)
        left = line.classify_point(460, 300, 1000, 600, tolerance_px=2.0)
        right = line.classify_point(540, 300, 1000, 600, tolerance_px=2.0)
        on_line = line.classify_point(501.0, 300, 1000, 600, tolerance_px=2.0)

        self.assertEqual(on_line.verdict, "ON LINE")
        self.assertAlmostEqual(abs(left.signed_distance_px), 40.0, places=3)
        self.assertAlmostEqual(abs(right.signed_distance_px), 40.0, places=3)
        self.assertNotEqual(left.verdict, right.verdict)

        prev_left = left.verdict
        line.flip_sides()
        flipped_left = line.classify_point(460, 300, 1000, 600, tolerance_px=2.0)
        self.assertNotEqual(flipped_left.verdict, prev_left)

    def test_normalized_roundtrip_scales_to_new_resolution(self) -> None:
        line = LineCalibration.from_pixels(320, 0, 320, 360, 640, 360, no_ball_side=1)
        p1, p2 = line.pixel_endpoints(1280, 720)
        self.assertAlmostEqual(p1.x, 640.0)
        self.assertAlmostEqual(p2.y, 720.0)

    def test_intersection_exact(self) -> None:
        pt = compute_intersection_px(
            Point2D(0, 0),
            Point2D(10, 10),
            Point2D(0, 10),
            Point2D(10, 0),
        )
        self.assertIsNotNone(pt)
        assert pt is not None
        self.assertAlmostEqual(pt.x, 5.0)
        self.assertAlmostEqual(pt.y, 5.0)

        parallel = compute_intersection_px(
            Point2D(0, 0),
            Point2D(10, 0),
            Point2D(0, 5),
            Point2D(10, 5),
        )
        self.assertIsNone(parallel)


if __name__ == "__main__":
    unittest.main()
