"""Export annotated snapshots, trimmed MP4 clips, match log CSV, and sound feedback."""

from __future__ import annotations

import csv
import os
import threading
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .buffer import ReplayClip
from .config import LineStyleConfig
from .geometry import LineCalibration, Point2D

LOG_HEADERS = [
    "timestamp",
    "decision",
    "source",
    "frame_index",
    "total_frames",
    "clip_time_s",
    "bounce_x",
    "bounce_y",
    "signed_distance_px",
    "line_check",
    "snapshot_path",
    "clip_path",
]


def _hex_to_bgr(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    if len(cleaned) != 6:
        return (0, 234, 255)
    try:
        r = int(cleaned[0:2], 16)
        g = int(cleaned[2:4], 16)
        b = int(cleaned[4:6], 16)
        return (b, g, r)
    except ValueError:
        return (0, 234, 255)


def render_annotated_frame(
    frame_bgr: np.ndarray,
    line: LineCalibration | None,
    style: LineStyleConfig,
    bounce_point: Point2D | None = None,
    decision: str | None = None,
    frame_label: str = "",
) -> np.ndarray:
    """Burn the calibrated no-ball line, bounce marker, and decision banner onto a BGR copy."""
    out = frame_bgr.copy()
    h, w = out.shape[:2]

    if line and line.is_valid():
        a, b = line.extended_segment_px(w, h)
        color_bgr = _hex_to_bgr(style.color_hex)
        overlay = out.copy()
        cv2.line(
            overlay,
            (int(round(a.x)), int(round(a.y))),
            (int(round(b.x)), int(round(b.y))),
            color_bgr,
            max(1, int(style.thickness)),
            cv2.LINE_AA,
        )
        alpha = max(0.15, min(1.0, float(style.opacity)))
        cv2.addWeighted(overlay, alpha, out, 1.0 - alpha, 0, out)

        if style.show_labels:
            p1, p2 = line.pixel_endpoints(w, h)
            mid_x = (p1.x + p2.x) * 0.5
            mid_y = (p1.y + p2.y) * 0.5
            nb_n = line.unit_normal_px(w, h, line.no_ball_side)
            lg_n = line.unit_normal_px(w, h, -line.no_ball_side)
            offset = max(38.0, min(w, h) * 0.07)
            cv2.putText(
                out,
                "NO BALL",
                (int(mid_x + nb_n.x * offset) - 42, int(mid_y + nb_n.y * offset)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (60, 60, 255),
                2,
                cv2.LINE_AA,
            )
            cv2.putText(
                out,
                "LEGAL",
                (int(mid_x + lg_n.x * offset) - 32, int(mid_y + lg_n.y * offset)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (80, 230, 80),
                2,
                cv2.LINE_AA,
            )

    if bounce_point is not None:
        cx, cy = int(round(bounce_point.x)), int(round(bounce_point.y))
        cv2.circle(out, (cx, cy), 14, (0, 215, 255), 2, cv2.LINE_AA)
        cv2.line(out, (cx - 20, cy), (cx + 20, cy), (0, 215, 255), 1, cv2.LINE_AA)
        cv2.line(out, (cx, cy - 20), (cx, cy + 20), (0, 215, 255), 1, cv2.LINE_AA)
        cv2.circle(out, (cx, cy), 3, (0, 0, 255), -1, cv2.LINE_AA)

    if decision:
        text = decision.upper()
        is_nb = "NO" in text
        bg_color = (30, 30, 210) if is_nb else (35, 165, 55)
        banner_h = max(48, int(h * 0.09))
        cv2.rectangle(out, (0, 0), (w, banner_h), bg_color, -1)
        font_scale = max(0.9, banner_h / 44.0)
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_DUPLEX, font_scale, 3)
        cv2.putText(
            out,
            text,
            ((w - tw) // 2, (banner_h + th) // 2 - 2),
            cv2.FONT_HERSHEY_DUPLEX,
            font_scale,
            (255, 255, 255),
            3,
            cv2.LINE_AA,
        )

    if frame_label:
        cv2.putText(
            out,
            frame_label,
            (14, h - 16),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (240, 240, 240),
            2,
            cv2.LINE_AA,
        )

    return out


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in text.strip().lower()).strip("_") or "event"


def save_snapshot_png(
    export_dir: str | Path,
    frame_bgr: np.ndarray,
    decision: str | None = None,
    line: LineCalibration | None = None,
    style: LineStyleConfig | None = None,
    bounce_point: Point2D | None = None,
    frame_label: str = "",
) -> Path:
    """Save an annotated PNG snapshot into ``<export_dir>/snapshots``."""
    target_dir = Path(export_dir) / "snapshots"
    target_dir.mkdir(parents=True, exist_ok=True)
    annotated = render_annotated_frame(
        frame_bgr,
        line=line,
        style=style or LineStyleConfig(),
        bounce_point=bounce_point,
        decision=decision,
        frame_label=frame_label,
    )
    out_path = target_dir / f"{_stamp()}_{_slug(decision or 'freeze')}.png"
    ok = cv2.imwrite(str(out_path), annotated)
    if not ok:
        raise RuntimeError(f"Failed to write snapshot: {out_path}")
    return out_path


def export_clip_mp4(
    export_dir: str | Path,
    clip: ReplayClip,
    start_idx: int,
    end_idx: int,
    line: LineCalibration | None = None,
    style: LineStyleConfig | None = None,
    burn_line: bool = True,
    decision: str | None = None,
    slowmo_factor: float = 1.0,
    progress_cb=None,
) -> Path:
    """Export trimmed clip range [start_idx, end_idx] to an MP4 file."""
    target_dir = Path(export_dir) / "clips"
    target_dir.mkdir(parents=True, exist_ok=True)
    s = max(0, min(clip.frame_count - 1, int(start_idx)))
    e = max(s, min(clip.frame_count - 1, int(end_idx)))
    out_fps = max(5.0, min(120.0, float(clip.fps) * max(0.05, float(slowmo_factor))))
    w, h = clip.width, clip.height
    out_path = target_dir / f"{_stamp()}_{_slug(decision or 'clip')}.mp4"

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(out_path), fourcc, out_fps, (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"Could not open MP4 writer for {out_path}")
    try:
        total = e - s + 1
        st = style or LineStyleConfig()
        for offset, idx in enumerate(range(s, e + 1), start=1):
            frame = clip.get_frame(idx)
            if frame is None:
                continue
            if burn_line and (line is not None or decision):
                frame = render_annotated_frame(
                    frame,
                    line=line if burn_line else None,
                    style=st,
                    decision=decision,
                    frame_label=f"Frame {idx + 1}/{clip.frame_count}  {clip.timestamp_of(idx):.3f}s",
                )
            writer.write(frame)
            if progress_cb and (offset % 5 == 0 or offset == total):
                progress_cb(offset, total)
    finally:
        writer.release()
    return out_path


def append_match_log(
    export_dir: str | Path,
    decision: str,
    source: str,
    frame_index: int,
    total_frames: int,
    clip_time_s: float,
    bounce_point: Point2D | None = None,
    signed_distance_px: float | None = None,
    line_check: str = "",
    snapshot_path: str | Path | None = None,
    clip_path: str | Path | None = None,
) -> Path:
    """Append a structured decision row to ``<export_dir>/match_log.csv``."""
    base = Path(export_dir)
    base.mkdir(parents=True, exist_ok=True)
    csv_path = base / "match_log.csv"
    write_header = not csv_path.exists()
    with csv_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_HEADERS)
        if write_header:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "decision": decision,
                "source": source,
                "frame_index": frame_index,
                "total_frames": total_frames,
                "clip_time_s": f"{clip_time_s:.3f}",
                "bounce_x": f"{bounce_point.x:.1f}" if bounce_point else "",
                "bounce_y": f"{bounce_point.y:.1f}" if bounce_point else "",
                "signed_distance_px": (
                    f"{signed_distance_px:.2f}" if signed_distance_px is not None else ""
                ),
                "line_check": line_check,
                "snapshot_path": str(snapshot_path) if snapshot_path else "",
                "clip_path": str(clip_path) if clip_path else "",
            }
        )
    return csv_path


def play_decision_sound(decision: str) -> None:
    """Non-blocking short audio cue on Windows (no-op on other OS)."""
    if os.name != "nt":
        return

    def _beep() -> None:
        try:
            import winsound

            if "NO" in decision.upper():
                winsound.Beep(440, 140)
                winsound.Beep(320, 220)
            else:
                winsound.Beep(880, 130)
                winsound.Beep(1175, 160)
        except Exception:
            pass

    threading.Thread(target=_beep, daemon=True).start()
