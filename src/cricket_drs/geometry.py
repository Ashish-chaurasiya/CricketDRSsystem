"""2D geometry helpers for no-ball line calibration and side classification."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from .config import LineCalibrationData

SideVerdict = Literal["NO BALL", "LEGAL", "ON LINE"]


@dataclass(frozen=True)
class Point2D:
    x: float
    y: float


@dataclass(frozen=True)
class LineClassification:
    verdict: SideVerdict
    signed_distance_px: float
    closest_point: Point2D


@dataclass
class LineCalibration:
    """Calibrated no-ball line stored in normalized [0..1] image coordinates."""

    p1: Point2D
    p2: Point2D
    no_ball_side: int = -1  # -1 or +1 relative to (p2 - p1) x (pt - p1)

    @classmethod
    def from_pixels(
        cls,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        width: int,
        height: int,
        no_ball_side: int = -1,
    ) -> LineCalibration:
        w = max(float(width), 1.0)
        h = max(float(height), 1.0)
        return cls(
            p1=Point2D(x1 / w, y1 / h),
            p2=Point2D(x2 / w, y2 / h),
            no_ball_side=-1 if no_ball_side < 0 else 1,
        )

    @classmethod
    def from_data(cls, data: LineCalibrationData) -> LineCalibration:
        return cls(
            p1=Point2D(data.x1, data.y1),
            p2=Point2D(data.x2, data.y2),
            no_ball_side=-1 if data.no_ball_side < 0 else 1,
        )

    def to_data(self) -> LineCalibrationData:
        return LineCalibrationData(
            x1=self.p1.x,
            y1=self.p1.y,
            x2=self.p2.x,
            y2=self.p2.y,
            no_ball_side=-1 if self.no_ball_side < 0 else 1,
        )

    def pixel_endpoints(self, width: int, height: int) -> tuple[Point2D, Point2D]:
        return (
            Point2D(self.p1.x * width, self.p1.y * height),
            Point2D(self.p2.x * width, self.p2.y * height),
        )

    def is_valid(self, min_norm_length: float = 0.01) -> bool:
        return math.hypot(self.p2.x - self.p1.x, self.p2.y - self.p1.y) >= min_norm_length

    def flip_sides(self) -> None:
        self.no_ball_side = -self.no_ball_side

    def signed_distance_px(self, x: float, y: float, width: int, height: int) -> float:
        """Signed perpendicular distance in pixels from point (x, y) to the line.

        Positive matches the cross product sign of ``(p2 - p1) x (pt - p1)``.
        """
        a, b = self.pixel_endpoints(width, height)
        dx = b.x - a.x
        dy = b.y - a.y
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return 0.0
        cross = dx * (y - a.y) - dy * (x - a.x)
        return cross / length

    def unit_normal_px(self, width: int, height: int, side: int) -> Point2D:
        """Unit normal vector pointing toward the requested cross-product side (+1 or -1)."""
        a, b = self.pixel_endpoints(width, height)
        dx = b.x - a.x
        dy = b.y - a.y
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return Point2D(0.0, -1.0)
        # For vector (dx, dy), cross((dx, dy), (-dy, dx)) = dx^2 + dy^2 > 0
        nx, ny = -dy / length, dx / length
        if side < 0:
            nx, ny = -nx, -ny
        return Point2D(nx, ny)

    def extended_segment_px(
        self, width: int, height: int
    ) -> tuple[Point2D, Point2D]:
        """Extend the calibrated line across the full image rectangle."""
        a, b = self.pixel_endpoints(width, height)
        dx = b.x - a.x
        dy = b.y - a.y
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return a, b
        ux, uy = dx / length, dy / length
        diag = math.hypot(width, height) * 1.5
        return (
            Point2D(a.x - ux * diag, a.y - uy * diag),
            Point2D(a.x + ux * diag, a.y + uy * diag),
        )

    def closest_point_px(self, x: float, y: float, width: int, height: int) -> Point2D:
        a, b = self.pixel_endpoints(width, height)
        dx = b.x - a.x
        dy = b.y - a.y
        len_sq = dx * dx + dy * dy
        if len_sq < 1e-9:
            return a
        t = ((x - a.x) * dx + (y - a.y) * dy) / len_sq
        return Point2D(a.x + t * dx, a.y + t * dy)

    def classify_point(
        self,
        x: float,
        y: float,
        width: int,
        height: int,
        tolerance_px: float = 2.0,
    ) -> LineClassification:
        dist = self.signed_distance_px(x, y, width, height)
        closest = self.closest_point_px(x, y, width, height)
        if abs(dist) <= max(0.0, tolerance_px):
            return LineClassification("ON LINE", dist, closest)
        is_no_ball = (dist > 0 and self.no_ball_side > 0) or (
            dist < 0 and self.no_ball_side < 0
        )
        return LineClassification("NO BALL" if is_no_ball else "LEGAL", dist, closest)


def compute_intersection_px(
    p1: Point2D, p2: Point2D, p3: Point2D, p4: Point2D
) -> Point2D | None:
    """Line-line intersection between (p1, p2) and (p3, p4), or None if near-parallel."""
    x1, y1 = p1.x, p1.y
    x2, y2 = p2.x, p2.y
    x3, y3 = p3.x, p3.y
    x4, y4 = p4.x, p4.y
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-6:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / denom
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / denom
    return Point2D(px, py)
