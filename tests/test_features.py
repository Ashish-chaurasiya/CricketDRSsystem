"""Tests for 4-camera config, synced timestamps, recording, thumbnails, and Quad View UI."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtWidgets import QApplication

from cricket_drs.buffer import ReplayClip, RollingFrameBuffer, encode_frame
from cricket_drs.capture import CameraDevice, CaptureWorker
from cricket_drs.config import AppSettings, LineCalibrationData, SourceConfig
from cricket_drs.geometry import LineCalibration
from cricket_drs.ui.main_window import MainWindow
from cricket_drs.ui.source_dialog import SourceDialog
from cricket_drs.ui.timeline import ReviewTimeline

_APP = QApplication.instance() or QApplication([])


def _make_clip(color_base: int, timestamps: list[float], label: str) -> ReplayClip:
    frames = [
        encode_frame(
            np.full((180, 320, 3), (color_base, 80 + i * 8, 40), dtype=np.uint8),
            mode="jpeg",
            jpeg_quality=90,
            timestamp=ts,
        )
        for i, ts in enumerate(timestamps)
    ]
    return ReplayClip(frames, source_label=label, nominal_fps=30.0)


class TestMultiCamFeatures(unittest.TestCase):
    def test_per_camera_calibrations_do_not_leak(self) -> None:
        settings = AppSettings()
        cal1 = LineCalibrationData(x1=0.4, y1=0.1, x2=0.4, y2=0.9, no_ball_side=-1)
        cal2 = LineCalibrationData(x1=0.6, y1=0.1, x2=0.6, y2=0.9, no_ball_side=1)
        k1 = SourceConfig(mode="camera", camera_name="Iriun Webcam").key()
        k2 = SourceConfig(mode="camera", camera_name="Iriun Webcam #2").key()
        k3 = SourceConfig(mode="camera", camera_name="Iriun Webcam #3").key()

        settings.set_calibration(k1, cal1)
        settings.set_calibration(k2, cal2)
        self.assertAlmostEqual(settings.get_calibration(k1).x1, 0.4)  # type: ignore[union-attr]
        self.assertAlmostEqual(settings.get_calibration(k2).x1, 0.6)  # type: ignore[union-attr]
        self.assertIsNone(settings.get_calibration(k3))

        settings.set_calibration(k1, None)
        self.assertIsNone(settings.get_calibration(k1))
        self.assertIsNotNone(settings.get_calibration(k2))

    def test_timestamp_sync_and_offset(self) -> None:
        clip = _make_clip(20, [10.0, 10.1, 10.2, 10.3, 10.4], "cam")
        self.assertEqual(clip.index_for_abs_timestamp(10.21), 2)
        self.assertEqual(clip.index_for_abs_timestamp(10.21, offset_frames=1), 3)
        self.assertEqual(clip.index_for_abs_timestamp(10.21, offset_frames=-2), 0)
        self.assertEqual(clip.index_for_abs_timestamp(99.0), 4)

    def test_capture_worker_record_start_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vid = Path(tmp) / "rec_test.mp4"
            writer = cv2.VideoWriter(str(vid), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (160, 90))
            for i in range(45):
                img = np.full((90, 160, 3), (i * 4 % 255, 100, 60), dtype=np.uint8)
                writer.write(img)
            writer.release()

            src = SourceConfig(mode="file", file_path=str(vid), requested_fps=30)
            buf = RollingFrameBuffer(duration_seconds=3.0, max_bytes=32 * 1024 * 1024)
            worker = CaptureWorker(src, buf)
            worker.start()
            try:
                time.sleep(0.25)
                self.assertFalse(worker.is_recording())
                worker.start_recording()
                self.assertTrue(worker.is_recording())
                time.sleep(0.4)
                clip = worker.stop_recording(source_label="rec_test", nominal_fps=30.0)
                self.assertFalse(worker.is_recording())
                self.assertGreaterEqual(clip.frame_count, 4)
            finally:
                worker.stop()
                worker.wait(2000)

    def test_source_dialog_auto_assign_4_iriun_cams(self) -> None:
        fake_cams = [
            CameraDevice(0, "HP TrueVision HD Camera", "dshow"),
            CameraDevice(1, "Iriun Webcam", "dshow"),
            CameraDevice(2, "Iriun Webcam #2", "dshow"),
            CameraDevice(3, "Iriun Webcam #3", "dshow"),
            CameraDevice(4, "Iriun Webcam #4", "dshow"),
        ]
        settings = AppSettings()
        with patch("cricket_drs.ui.source_dialog.enumerate_cameras", return_value=fake_cams):
            dlg = SourceDialog(settings.ensure_slots())
            try:
                dlg._auto_assign_iriun()
                dlg._on_accept()
                out = dlg.selected_slots()
                self.assertEqual(len(out), 4)
                self.assertTrue(all(s.enabled for s in out))
                self.assertEqual([s.source.camera_name for s in out], [
                    "Iriun Webcam",
                    "Iriun Webcam #2",
                    "Iriun Webcam #3",
                    "Iriun Webcam #4",
                ])
            finally:
                dlg.close()

    def test_quad_view_synced_review_thumbnails_and_line_removal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = AppSettings(export_dir=tmp, sound_enabled=False, auto_save_snapshot_on_decision=True, auto_save_all_cameras_on_decision=True)
            for i in range(4):
                sl = settings.get_slot(i)
                sl.enabled = True
                sl.source.camera_name = f"Iriun #{i + 1}"

            win = MainWindow(settings=settings)
            try:
                clips = {i: _make_clip(20 + i * 25, [100.0 + k * 0.05 for k in range(10)], f"C{i+1}") for i in range(4)}
                win._enter_review_with_clips(clips, start_at_end=False)
                self.assertEqual(win.view_mode, "quad")
                self.assertEqual(len(win._visible_slot_ids()), 4)

                # Independent playback: stepping/playing CAM 1 leaves CAM 2 paused
                self.assertEqual(win.active_slot, 0)
                win._step_frame(3)
                self.assertEqual(win.slot_frame_indices[0], 3)
                self.assertEqual(win.slot_frame_indices[1], 0)

                # Start playing CAM 1, then switch to CAM 2 -> auto-pauses CAM 1 at frame 3
                win._start_playback()
                self.assertTrue(win.is_playing)
                win._select_slot(1)
                self.assertFalse(win.is_playing)
                self.assertEqual(win.slot_frame_indices[0], 3)
                self.assertEqual(win.slot_frame_indices[1], 0)

                # Stepping/playing CAM 2 only moves CAM 2, CAM 1 stays frozen at frame 3
                win._step_frame(5)
                self.assertEqual(win.slot_frame_indices[0], 3)
                self.assertEqual(win.slot_frame_indices[1], 5)

                # Switching back to CAM 1 restores CAM 1's frame 3
                win._select_slot(0)
                self.assertEqual(win.current_frame_idx, 3)

                # Switch cleanly between 1, 2 (any pair), and 4 cameras on the grid
                win._set_view_mode("dual")
                self.assertEqual(win.view_mode, "dual")
                self.assertEqual(len(win._visible_slot_ids()), 2)
                win._set_dual_slot(1, 2)  # Show CAM 1 + CAM 3 side-by-side
                self.assertEqual(win._visible_slot_ids(), [0, 2])
                win._set_dual_slot(0, 2)  # Swaps cleanly instead of duplicating CAM 3
                self.assertEqual(len(set(win._visible_slot_ids())), 2)
                win._on_cam_tab_clicked(3)  # Click C4 in dual mode brings CAM 4 on screen
                self.assertIn(3, win._visible_slot_ids())

                # Focus single cam and hover thumbnail
                win._focus_slot(0)
                self.assertEqual(win.view_mode, "focus")
                line = LineCalibration.from_pixels(160, 10, 160, 170, 320, 180, no_ball_side=-1)
                win.canvases[0].set_line(line)
                win._on_line_calibrated(0, line)
                self.assertTrue(win.remove_line_top_btn.isEnabled())
                self.assertIsNone(win.lines[1])  # independent per camera!

                pix = win.timeline.get_thumbnail_pixmap(3)
                self.assertIsNotNone(pix)
                assert pix is not None
                self.assertFalse(pix.isNull())

                # Decision saves all 4 active camera snapshots
                win._make_decision("NO BALL")
                snaps = list((Path(tmp) / "snapshots").glob("*.png"))
                self.assertEqual(len(snaps), 4)

                # Remove line on CAM 1 only
                win._clear_line()
                self.assertIsNone(win.lines[0])
                self.assertFalse(win.remove_line_top_btn.isEnabled())

                # Back to Quad View & live
                win._set_view_mode("quad")
                win._return_to_live()
            finally:
                win.close()

    def test_timeline_hover_caption(self) -> None:
        clip = _make_clip(30, [i / 30.0 for i in range(10)], "thumb")
        tl = ReviewTimeline()
        tl.resize(500, 38)
        tl.set_clip_provider(clip)
        tl.set_range(clip.frame_count)
        tl._update_hover_preview(250.0)
        self.assertEqual(tl._hover_frame, 4)
        self.assertIn("Frame 5 / 10", tl._popup.caption_label.text())
        tl.set_clip_provider(None)
        self.assertIsNone(tl._hover_frame)


if __name__ == "__main__":
    unittest.main()
