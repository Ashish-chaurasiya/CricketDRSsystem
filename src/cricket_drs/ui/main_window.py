"""Main window for Box Cricket Mini-DRS: 4-camera Iriun Quad View & synced review."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __version__
from ..buffer import ReplayClip, RollingFrameBuffer, load_video_file_into_clip
from ..capture import CaptureWorker
from ..config import (
    MAX_CAMERA_SLOTS,
    PLAYBACK_SPEEDS,
    AppSettings,
    CameraSlotConfig,
    LineStyleConfig,
    SourceConfig,
    load_settings,
    save_settings,
)
from ..export import (
    append_match_log,
    export_clip_mp4,
    play_decision_sound,
    save_snapshot_png,
)
from ..geometry import LineCalibration, Point2D
from .canvas import VideoCanvas
from .source_dialog import SourceDialog
from .timeline import ReviewTimeline


class FileLoadWorker(QThread):
    finished_clip = Signal(int, object)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(self, slot_id: int, path: str, max_frames: int = 1200, parent=None) -> None:
        super().__init__(parent)
        self.slot_id = int(slot_id)
        self.path = path
        self.max_frames = max_frames

    def run(self) -> None:
        try:
            clip = load_video_file_into_clip(
                self.path,
                max_frames=self.max_frames,
                progress_cb=lambda cur, tot: self.progress.emit(cur, tot),
            )
            self.finished_clip.emit(self.slot_id, clip)
        except Exception as exc:
            self.failed.emit(str(exc))


class ExportClipWorker(QThread):
    finished_path = Signal(str)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(
        self,
        export_dir: str,
        clip: ReplayClip,
        start_idx: int,
        end_idx: int,
        line: LineCalibration | None,
        style: LineStyleConfig,
        burn_line: bool,
        decision: str | None,
        slowmo_factor: float,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.export_dir = export_dir
        self.clip = clip
        self.start_idx = start_idx
        self.end_idx = end_idx
        self.line = line
        self.style = style
        self.burn_line = burn_line
        self.decision = decision
        self.slowmo_factor = slowmo_factor

    def run(self) -> None:
        try:
            out = export_clip_mp4(
                export_dir=self.export_dir,
                clip=self.clip,
                start_idx=self.start_idx,
                end_idx=self.end_idx,
                line=self.line,
                style=self.style,
                burn_line=self.burn_line,
                decision=self.decision,
                slowmo_factor=self.slowmo_factor,
                progress_cb=lambda c, t: self.progress.emit(c, t),
            )
            self.finished_path.emit(str(out))
        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    """Box Cricket Mini-DRS desktop app supporting up to 4 synchronized cameras."""

    def __init__(self, settings: AppSettings | None = None, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings or load_settings()
        self.settings.ensure_slots()
        self.setWindowTitle(f"{__app_name__} v{__version__} (4-Cam)")
        self.resize(1380, 840)
        self.setMinimumSize(1040, 680)

        # Per-slot capture state
        self.buffers: dict[int, RollingFrameBuffer] = {
            i: RollingFrameBuffer(
                duration_seconds=self.settings.get_slot(i).source.buffer_seconds,
                max_bytes=self.settings.get_slot(i).source.max_buffer_mb * 1024 * 1024,
                mode=self.settings.get_slot(i).source.buffer_mode,
                jpeg_quality=self.settings.get_slot(i).source.jpeg_quality,
            )
            for i in range(MAX_CAMERA_SLOTS)
        }
        self.workers: dict[int, CaptureWorker] = {}
        self.last_live_frames: dict[int, np.ndarray] = {}
        self.live_fps: dict[int, float] = {i: 0.0 for i in range(MAX_CAMERA_SLOTS)}
        self.buffer_stats_map: dict[int, tuple[int, float, int]] = {
            i: (0, 0.0, 0) for i in range(MAX_CAMERA_SLOTS)
        }
        self.slot_states: dict[int, str] = {i: "idle" for i in range(MAX_CAMERA_SLOTS)}

        self.file_worker: FileLoadWorker | None = None
        self.export_worker: ExportClipWorker | None = None

        # View & review state
        self.mode: str = "live"  # "live" | "review"
        self.view_mode: str = self.settings.layout_mode if self.settings.layout_mode in ("focus", "dual", "quad") else "quad"
        raw_dual = [int(x) for x in self.settings.dual_slots if 0 <= int(x) < MAX_CAMERA_SLOTS][:2]
        self.dual_slots: list[int] = raw_dual if len(raw_dual) == 2 and raw_dual[0] != raw_dual[1] else [0, 1]
        self.active_slot: int = self._first_enabled_slot_id()
        self.active_clips: dict[int, ReplayClip] = {}
        self.slot_frame_indices: dict[int, int] = {i: 0 for i in range(MAX_CAMERA_SLOTS)}
        self.slot_trim_in: dict[int, int] = {i: 0 for i in range(MAX_CAMERA_SLOTS)}
        self.slot_trim_out: dict[int, int] = {i: 0 for i in range(MAX_CAMERA_SLOTS)}
        self.current_frame_idx: int = 0
        self.trim_in: int = 0
        self.trim_out: int = 0
        self.is_playing: bool = False
        self.is_recording: bool = False
        self.recording_start_ts: float = 0.0
        self.playback_speed: float = 0.25
        self.playback_anchor_wall: float = 0.0
        self.playback_anchor_frame_ts: float = 0.0

        # Per-slot calibrations & markers
        self.lines: dict[int, LineCalibration | None] = {i: None for i in range(MAX_CAMERA_SLOTS)}
        self.marked_bounce_points: dict[int, Point2D | None] = {i: None for i in range(MAX_CAMERA_SLOTS)}
        self.marked_bounce_frames: dict[int, int | None] = {i: None for i in range(MAX_CAMERA_SLOTS)}
        self.current_decision: str | None = None

        self.play_timer = QTimer(self)
        self.play_timer.setInterval(15)
        self.play_timer.timeout.connect(self._on_playback_tick)

        self._build_ui()
        self._setup_shortcuts()
        self._load_all_lines()
        self._apply_line_style()
        self._rebuild_grid_layout()
        self._sync_ui_mode()
        self._sync_active_slot_ui()
        self.statusBar().showMessage(
            "Ready — click 'Sources' to auto-assign your 4 Iriun Webcams, or 'Open Video' to test."
        )

    # ------------------------------------------------------------------ Helpers

    def _first_enabled_slot_id(self) -> int:
        for s in self.settings.ensure_slots():
            if s.enabled:
                return s.slot_id
        return 0

    def _enabled_slot_ids(self) -> list[int]:
        ids = [s.slot_id for s in self.settings.ensure_slots() if s.enabled]
        return ids or [0]

    def _visible_slot_ids(self) -> list[int]:
        if self.view_mode == "focus":
            return [self.active_slot]
        if self.view_mode == "dual":
            a, b = self.dual_slots[0], self.dual_slots[1]
            if a == b:
                b = (a + 1) % MAX_CAMERA_SLOTS
            return [a, b]
        if self.mode == "review" and self.active_clips:
            return sorted(self.active_clips.keys())
        return self._enabled_slot_ids()

    def _master_clip(self) -> ReplayClip | None:
        if self.active_slot in self.active_clips:
            return self.active_clips[self.active_slot]
        if self.active_clips:
            first_id = sorted(self.active_clips.keys())[0]
            return self.active_clips[first_id]
        return None

    def _master_slot_id(self) -> int | None:
        if self.active_slot in self.active_clips:
            return self.active_slot
        if self.active_clips:
            return sorted(self.active_clips.keys())[0]
        return None

    def _active_canvas(self) -> VideoCanvas:
        return self.canvases[self.active_slot]

    # ------------------------------------------------------------------ UI Build

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Build the 4 VideoCanvas instances before top bar references them
        self.canvases: list[VideoCanvas] = []
        for i in range(MAX_CAMERA_SLOTS):
            cv_w = VideoCanvas(slot_id=i)
            cv_w.zoom_changed.connect(lambda f, sid=i: self._on_zoom_changed(sid, f))
            cv_w.line_calibrated.connect(lambda line, sid=i: self._on_line_calibrated(sid, line))
            cv_w.bounce_marked.connect(lambda pt, sid=i: self._on_bounce_marked(sid, pt))
            cv_w.calibration_progress.connect(lambda m: self.statusBar().showMessage(m))
            cv_w.slot_clicked.connect(self._select_slot)
            cv_w.slot_double_clicked.connect(self._on_slot_double_clicked)
            self.canvases.append(cv_w)

        outer.addWidget(self._build_top_bar())

        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)

        center_col = QVBoxLayout()
        center_col.setContentsMargins(0, 0, 0, 0)
        center_col.setSpacing(0)

        self.grid_host = QWidget()
        self.grid_host.setStyleSheet("background-color: #07090d;")
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(2, 2, 2, 2)
        self.grid_layout.setSpacing(3)
        center_col.addWidget(self.grid_host, 1)

        center_col.addWidget(self._build_bottom_bar())
        mid.addLayout(center_col, 1)

        mid.addWidget(self._build_sidebar())
        outer.addLayout(mid, 1)

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("topBar")
        bar.setFixedHeight(50)
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(6)

        title = QLabel("MINI-DRS")
        title.setObjectName("appTitle")
        row.addWidget(title)

        self.status_pill = QLabel("IDLE")
        self.status_pill.setObjectName("pillInfo")
        row.addWidget(self.status_pill)

        # Layout switcher: 1 (Single) | 2 (Dual) | 4 (Quad)
        self.view_single_btn = QPushButton("1")
        self.view_single_btn.setObjectName("viewTab")
        self.view_single_btn.setCheckable(True)
        self.view_single_btn.setFixedWidth(28)
        self.view_single_btn.setToolTip("Show 1 camera (full screen)")
        self.view_single_btn.clicked.connect(lambda: self._set_view_mode("focus"))
        row.addWidget(self.view_single_btn)

        self.view_dual_btn = QPushButton("2")
        self.view_dual_btn.setObjectName("viewTab")
        self.view_dual_btn.setCheckable(True)
        self.view_dual_btn.setFixedWidth(28)
        self.view_dual_btn.setToolTip("Show 2 cameras side-by-side (D)")
        self.view_dual_btn.clicked.connect(lambda: self._set_view_mode("dual"))
        row.addWidget(self.view_dual_btn)

        self.quad_btn = QPushButton("4")
        self.quad_btn.setObjectName("viewTab")
        self.quad_btn.setCheckable(True)
        self.quad_btn.setFixedWidth(28)
        self.quad_btn.setToolTip("Show up to 4 cameras in Quad 2×2 grid (Q)")
        self.quad_btn.clicked.connect(lambda: self._set_view_mode("quad"))
        row.addWidget(self.quad_btn)

        self.cam_tab_btns: list[QPushButton] = []
        for i in range(MAX_CAMERA_SLOTS):
            b = QPushButton(f"C{i + 1}")
            b.setObjectName("viewTab")
            b.setCheckable(True)
            b.setToolTip(f"Show / select CAM {i + 1} (F{i + 1})")
            b.clicked.connect(lambda _=False, sid=i: self._on_cam_tab_clicked(sid))
            self.cam_tab_btns.append(b)
            row.addWidget(b)

        self.source_btn = QPushButton("Sources")
        self.source_btn.setObjectName("btnPrimary")
        self.source_btn.setToolTip("Configure up to 4 cameras (Iriun #1–#4, USB, Wi-Fi, Files)")
        self.source_btn.clicked.connect(self._open_source_dialog)
        row.addWidget(self.source_btn)

        self.open_file_btn = QPushButton("Open Video")
        self.open_file_btn.setToolTip("Open a video file into the currently selected camera slot")
        self.open_file_btn.clicked.connect(self._quick_open_video)
        row.addWidget(self.open_file_btn)

        self.calibrate_top_btn = QPushButton("Calibrate (C)")
        self.calibrate_top_btn.setCheckable(True)
        self.calibrate_top_btn.clicked.connect(self._toggle_calibrate_mode)
        row.addWidget(self.calibrate_top_btn)

        self.flip_top_btn = QPushButton("Flip (F)")
        self.flip_top_btn.clicked.connect(self._flip_line_sides)
        row.addWidget(self.flip_top_btn)

        self.remove_line_top_btn = QPushButton("Remove Line")
        self.remove_line_top_btn.setToolTip("Remove calibrated line on the selected camera")
        self.remove_line_top_btn.clicked.connect(self._clear_line)
        row.addWidget(self.remove_line_top_btn)

        row.addStretch()

        self.buffer_pill = QLabel("BUF 0 MB")
        self.buffer_pill.setObjectName("pillInfo")
        row.addWidget(self.buffer_pill)

        self.zoom_btn = QPushButton("100% (R)")
        self.zoom_btn.setToolTip("Click or press R to reset zoom and pan on active camera")
        self.zoom_btn.clicked.connect(lambda: self._active_canvas().reset_view())
        row.addWidget(self.zoom_btn)

        return bar

    def _build_bottom_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("bottomBar")
        v = QVBoxLayout(bar)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(6)

        # Live strip
        self.live_strip = QWidget()
        live_row = QHBoxLayout(self.live_strip)
        live_row.setContentsMargins(0, 2, 0, 2)
        live_row.setSpacing(8)
        self.live_info_label = QLabel(
            "Click 'Sources' to auto-assign your 4 Iriun cameras. Press SPACE to start/stop synced recording."
        )
        self.live_info_label.setObjectName("muted")
        live_row.addWidget(self.live_info_label)
        live_row.addStretch()

        self.freeze_btn = QPushButton("Freeze Buffer")
        self.freeze_btn.setObjectName("btnFreeze")
        self.freeze_btn.setToolTip("Instant snapshot of all active rolling buffers")
        self.freeze_btn.clicked.connect(self._freeze_live_to_review)
        live_row.addWidget(self.freeze_btn)

        self.record_btn = QPushButton("● START REC  (SPACE)")
        self.record_btn.setObjectName("btnRecord")
        self.record_btn.clicked.connect(self._toggle_recording)
        live_row.addWidget(self.record_btn)
        v.addWidget(self.live_strip)

        # Review strip
        self.review_strip = QWidget()
        rv = QVBoxLayout(self.review_strip)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(5)

        self.timeline = ReviewTimeline()
        self.timeline.frame_scrubbed.connect(self._on_timeline_scrubbed)
        rv.addWidget(self.timeline)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(5)

        self.btn_jump_in = QPushButton("|<")
        self.btn_jump_in.setFixedWidth(32)
        self.btn_jump_in.clicked.connect(lambda: self._seek_frame(self.trim_in, pause=True))
        ctrl.addWidget(self.btn_jump_in)

        self.btn_prev = QPushButton("← -1f")
        self.btn_prev.clicked.connect(lambda: self._step_frame(-1))
        ctrl.addWidget(self.btn_prev)

        self.btn_play = QPushButton("Play (SPACE)")
        self.btn_play.setObjectName("btnPrimary")
        self.btn_play.setMinimumWidth(100)
        self.btn_play.clicked.connect(self._toggle_play_pause)
        ctrl.addWidget(self.btn_play)

        self.btn_next = QPushButton("+1f →")
        self.btn_next.clicked.connect(lambda: self._step_frame(1))
        ctrl.addWidget(self.btn_next)

        self.btn_jump_out = QPushButton(">|")
        self.btn_jump_out.setFixedWidth(32)
        self.btn_jump_out.clicked.connect(lambda: self._seek_frame(self.trim_out, pause=True))
        ctrl.addWidget(self.btn_jump_out)

        self.loop_btn = QPushButton("Loop (P)")
        self.loop_btn.setCheckable(True)
        self.loop_btn.setChecked(self.settings.loop_playback)
        self.loop_btn.clicked.connect(self._toggle_loop)
        ctrl.addWidget(self.loop_btn)

        ctrl.addSpacing(6)
        self.speed_buttons: dict[float, QPushButton] = {}
        for idx, spd in enumerate(PLAYBACK_SPEEDS, start=1):
            b = QPushButton(f"{spd:g}x")
            b.setObjectName("speedBtn")
            b.setCheckable(True)
            b.setToolTip(f"Speed {spd:g}x (key {idx})")
            b.setChecked(abs(spd - self.playback_speed) < 1e-6)
            b.clicked.connect(lambda _=False, s=spd: self._set_speed(s))
            self.speed_buttons[spd] = b
            ctrl.addWidget(b)

        ctrl.addStretch()

        self.trim_in_btn = QPushButton("In (I)")
        self.trim_in_btn.clicked.connect(self._set_trim_in)
        ctrl.addWidget(self.trim_in_btn)

        self.trim_out_btn = QPushButton("Out (O)")
        self.trim_out_btn.clicked.connect(self._set_trim_out)
        ctrl.addWidget(self.trim_out_btn)

        self.cut_btn = QPushButton("Cut")
        self.cut_btn.setToolTip("Keep only trimmed In→Out span on active clip")
        self.cut_btn.clicked.connect(self._cut_to_trim)
        ctrl.addWidget(self.cut_btn)

        self.reset_trim_btn = QPushButton("Reset Trim")
        self.reset_trim_btn.clicked.connect(self._reset_trim)
        ctrl.addWidget(self.reset_trim_btn)

        self.back_live_btn = QPushButton("Live (Esc)")
        self.back_live_btn.clicked.connect(self._return_to_live)
        ctrl.addWidget(self.back_live_btn)

        rv.addLayout(ctrl)
        v.addWidget(self.review_strip)
        return bar

    def _build_sidebar(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName("sideScroll")
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(306)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        container = QWidget()
        container.setObjectName("sideContainer")
        v = QVBoxLayout(container)
        v.setContentsMargins(10, 8, 10, 12)
        v.setSpacing(8)

        # 1. Active camera, dual picker & sync card
        cam_box = QGroupBox("GRID && ACTIVE CAMERA")
        cv = QVBoxLayout(cam_box)
        cv.setSpacing(6)
        self.active_cam_label = QLabel("CAM 1 · No-Ball Line")
        self.active_cam_label.setStyleSheet("font-weight:700; color:#38bdf8;")
        cv.addWidget(self.active_cam_label)

        # Dual (2-camera) side-by-side slot selectors
        self.dual_picker_widget = QWidget()
        dp_row = QHBoxLayout(self.dual_picker_widget)
        dp_row.setContentsMargins(0, 0, 0, 0)
        dp_row.setSpacing(4)
        dp_row.addWidget(QLabel("2-Cam:"))
        self.dual_left_combo = QComboBox()
        self.dual_right_combo = QComboBox()
        for i in range(MAX_CAMERA_SLOTS):
            self.dual_left_combo.addItem(f"CAM {i + 1}", i)
            self.dual_right_combo.addItem(f"CAM {i + 1}", i)
        self.dual_left_combo.setCurrentIndex(self.dual_slots[0])
        self.dual_right_combo.setCurrentIndex(self.dual_slots[1])
        self.dual_left_combo.currentIndexChanged.connect(lambda idx: self._set_dual_slot(0, idx))
        self.dual_right_combo.currentIndexChanged.connect(lambda idx: self._set_dual_slot(1, idx))
        dp_row.addWidget(self.dual_left_combo, 1)
        dp_row.addWidget(QLabel("+"))
        dp_row.addWidget(self.dual_right_combo, 1)
        cv.addWidget(self.dual_picker_widget)

        sync_row = QHBoxLayout()
        sync_row.addWidget(QLabel("Sync nudge:"))
        btn_sync_m = QPushButton("-1f")
        btn_sync_m.setFixedWidth(38)
        btn_sync_m.clicked.connect(lambda: self._nudge_sync_offset(-1))
        self.sync_val_lbl = QLabel("0f")
        self.sync_val_lbl.setObjectName("pillInfo")
        self.sync_val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_sync_p = QPushButton("+1f")
        btn_sync_p.setFixedWidth(38)
        btn_sync_p.clicked.connect(lambda: self._nudge_sync_offset(1))
        btn_sync_rst = QPushButton("0")
        btn_sync_rst.setFixedWidth(28)
        btn_sync_rst.setToolTip("Reset sync offset to 0 frames")
        btn_sync_rst.clicked.connect(lambda: self._set_sync_offset(0))
        sync_row.addWidget(btn_sync_m)
        sync_row.addWidget(self.sync_val_lbl)
        sync_row.addWidget(btn_sync_p)
        sync_row.addWidget(btn_sync_rst)
        cv.addLayout(sync_row)
        v.addWidget(cam_box)

        # 2. Decision card
        dec_box = QGroupBox("UMPIRE DECISION")
        dv = QVBoxLayout(dec_box)
        dv.setSpacing(7)

        dec_row = QHBoxLayout()
        self.btn_legal = QPushButton("LEGAL  (L)")
        self.btn_legal.setObjectName("btnLegal")
        self.btn_legal.clicked.connect(lambda: self._make_decision("LEGAL"))
        self.btn_no_ball = QPushButton("NO BALL  (N)")
        self.btn_no_ball.setObjectName("btnNoBall")
        self.btn_no_ball.clicked.connect(lambda: self._make_decision("NO BALL"))
        dec_row.addWidget(self.btn_legal)
        dec_row.addWidget(self.btn_no_ball)
        dv.addLayout(dec_row)

        self.decision_readout = QLabel("No call yet")
        self.decision_readout.setObjectName("muted")
        self.decision_readout.setWordWrap(True)
        dv.addWidget(self.decision_readout)

        clr_dec_btn = QPushButton("Clear Banner")
        clr_dec_btn.clicked.connect(self._clear_decision)
        dv.addWidget(clr_dec_btn)

        self.chk_auto_snap = QCheckBox("Save PNG snapshot on decision")
        self.chk_auto_snap.setChecked(self.settings.auto_save_snapshot_on_decision)
        self.chk_auto_snap.toggled.connect(self._on_pref_changed)
        dv.addWidget(self.chk_auto_snap)

        self.chk_auto_all = QCheckBox("Save ALL active camera PNGs")
        self.chk_auto_all.setChecked(self.settings.auto_save_all_cameras_on_decision)
        self.chk_auto_all.toggled.connect(self._on_pref_changed)
        dv.addWidget(self.chk_auto_all)

        self.chk_auto_clip = QCheckBox("Save active trimmed MP4 on decision")
        self.chk_auto_clip.setChecked(self.settings.auto_save_clip_on_decision)
        self.chk_auto_clip.toggled.connect(self._on_pref_changed)
        dv.addWidget(self.chk_auto_clip)

        self.chk_sound = QCheckBox("Decision beep cue")
        self.chk_sound.setChecked(self.settings.sound_enabled)
        self.chk_sound.toggled.connect(self._on_pref_changed)
        dv.addWidget(self.chk_sound)
        v.addWidget(dec_box)

        # 3. No-Ball Line card (per selected camera)
        line_box = QGroupBox("NO-BALL LINE (SELECTED CAM)")
        lv = QVBoxLayout(line_box)
        lv.setSpacing(6)

        lbtn_row = QHBoxLayout()
        self.cal_side_btn = QPushButton("Calibrate (C)")
        self.cal_side_btn.setCheckable(True)
        self.cal_side_btn.clicked.connect(self._toggle_calibrate_mode)
        self.flip_side_btn = QPushButton("Flip Side (F)")
        self.flip_side_btn.clicked.connect(self._flip_line_sides)
        lbtn_row.addWidget(self.cal_side_btn)
        lbtn_row.addWidget(self.flip_side_btn)
        lv.addLayout(lbtn_row)

        mark_row = QHBoxLayout()
        self.mark_bounce_btn = QPushButton("Mark Tap (M)")
        self.mark_bounce_btn.setCheckable(True)
        self.mark_bounce_btn.clicked.connect(self._toggle_mark_bounce_mode)
        self.clear_mark_btn = QPushButton("Clear Tap")
        self.clear_mark_btn.clicked.connect(self._clear_bounce_marker)
        mark_row.addWidget(self.mark_bounce_btn)
        mark_row.addWidget(self.clear_mark_btn)
        lv.addLayout(mark_row)

        self.mark_readout = QLabel("Right-click camera to measure ball tap vs line.")
        self.mark_readout.setObjectName("muted")
        self.mark_readout.setWordWrap(True)
        lv.addWidget(self.mark_readout)

        style_row = QHBoxLayout()
        self.color_btn = QPushButton(" Line Color")
        self.color_btn.clicked.connect(self._pick_line_color)
        style_row.addWidget(self.color_btn)
        self.clear_line_btn = QPushButton("Remove Line")
        self.clear_line_btn.clicked.connect(self._clear_line)
        style_row.addWidget(self.clear_line_btn)
        lv.addLayout(style_row)

        th_row = QHBoxLayout()
        th_row.addWidget(QLabel("Width:"))
        self.thickness_slider = QSlider(Qt.Orientation.Horizontal)
        self.thickness_slider.setRange(1, 10)
        self.thickness_slider.setValue(self.settings.line_style.thickness)
        self.thickness_slider.valueChanged.connect(self._on_style_slider_changed)
        th_row.addWidget(self.thickness_slider)
        lv.addLayout(th_row)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Opacity:"))
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(20, 100)
        self.opacity_slider.setValue(int(self.settings.line_style.opacity * 100))
        self.opacity_slider.valueChanged.connect(self._on_style_slider_changed)
        op_row.addWidget(self.opacity_slider)
        lv.addLayout(op_row)

        tol_row = QHBoxLayout()
        tol_row.addWidget(QLabel("On-line tol (px):"))
        self.tol_spin = QDoubleSpinBox()
        self.tol_spin.setRange(0.0, 20.0)
        self.tol_spin.setSingleStep(0.5)
        self.tol_spin.setValue(self.settings.line_style.tolerance_px)
        self.tol_spin.valueChanged.connect(self._on_style_slider_changed)
        tol_row.addWidget(self.tol_spin)
        lv.addLayout(tol_row)

        self.chk_labels = QCheckBox("Show NO BALL / LEGAL side labels")
        self.chk_labels.setChecked(self.settings.line_style.show_labels)
        self.chk_labels.toggled.connect(self._on_style_slider_changed)
        lv.addWidget(self.chk_labels)

        self.chk_tint = QCheckBox("Show subtle side tint")
        self.chk_tint.setChecked(self.settings.line_style.show_side_tint)
        self.chk_tint.toggled.connect(self._on_style_slider_changed)
        lv.addWidget(self.chk_tint)
        v.addWidget(line_box)

        # 4. Export & Shortcuts card
        exp_box = QGroupBox("EXPORT && SHORTCUTS")
        ev = QVBoxLayout(exp_box)
        ev.setSpacing(6)

        self.btn_snap = QPushButton("Save Snapshot (B)")
        self.btn_snap.clicked.connect(self._save_manual_snapshot)
        ev.addWidget(self.btn_snap)

        self.btn_export = QPushButton("Export Active Trimmed MP4 (S)")
        self.btn_export.clicked.connect(self._export_trimmed_clip)
        ev.addWidget(self.btn_export)

        self.chk_burn_line = QCheckBox("Burn line & banner into MP4")
        self.chk_burn_line.setChecked(True)
        ev.addWidget(self.chk_burn_line)

        open_exp_btn = QPushButton("Open Exports Folder")
        open_exp_btn.clicked.connect(self._open_exports_folder)
        ev.addWidget(open_exp_btn)

        shortcuts_lbl = QLabel(
            "1/2/4    (top) Grid layout\n"
            "D / Q    2-Cam / 4-Cam view\n"
            "Tab      Cycle 1 → 2 → 4\n"
            "F1–F4    Select CAM 1–4\n"
            "SPACE    Rec Start/Stop · Play selected\n"
            "← / →    Step selected ±1f (Shift ±5)\n"
            "L / N    LEGAL / NO BALL\n"
            "I / O    Trim In / Out\n"
            "1–5      Speed (1x → 0.05x)\n"
            "Wheel    Zoom · R reset\n"
            "C / F    Calibrate / Flip line\n"
            "M/R-clk  Mark ball tap spot\n"
            "B / S    Snapshot / Export MP4\n"
            "Esc      Cancel Rec / Live"
        )
        shortcuts_lbl.setStyleSheet(
            'color:#8b9bb0; font-family:"Consolas",monospace; font-size:10.5px; line-height:1.35;'
        )
        ev.addWidget(shortcuts_lbl)
        v.addWidget(exp_box)

        v.addStretch()
        scroll.setWidget(container)
        return scroll

    def _setup_shortcuts(self) -> None:
        def bind(key: str, fn) -> None:
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(fn)

        bind("Space", self._on_space_pressed)
        bind("Q", lambda: self._set_view_mode("quad"))
        bind("D", lambda: self._set_view_mode("dual"))
        bind("Tab", self._cycle_view_mode)
        for i in range(MAX_CAMERA_SLOTS):
            bind(f"F{i + 1}", lambda sid=i: self._focus_slot(sid))
        bind("Left", lambda: self._step_frame(-1))
        bind("Right", lambda: self._step_frame(1))
        bind("Shift+Left", lambda: self._step_frame(-5))
        bind("Shift+Right", lambda: self._step_frame(5))
        bind("L", lambda: self._make_decision("LEGAL"))
        bind("N", lambda: self._make_decision("NO BALL"))
        bind("I", self._set_trim_in)
        bind("O", self._set_trim_out)
        bind("C", self._toggle_calibrate_mode)
        bind("F", self._flip_line_sides)
        bind("M", self._toggle_mark_bounce_mode)
        bind("R", lambda: self._active_canvas().reset_view())
        bind("P", self._toggle_loop)
        bind("B", self._save_manual_snapshot)
        bind("S", self._export_trimmed_clip)
        bind("Escape", self._on_escape_pressed)
        for idx, spd in enumerate(PLAYBACK_SPEEDS, start=1):
            bind(str(idx), lambda s=spd: self._set_speed(s))

    # ------------------------------------------------------------------ Grid & View Mode

    def _rebuild_grid_layout(self) -> None:
        # Detach all widgets first
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setVisible(False)

        for r in range(2):
            self.grid_layout.setRowStretch(r, 0)
        for c in range(2):
            self.grid_layout.setColumnStretch(c, 0)

        visible = self._visible_slot_ids()
        if not visible:
            visible = [0]

        if len(visible) == 1:
            cv_w = self.canvases[visible[0]]
            self.grid_layout.addWidget(cv_w, 0, 0)
            self.grid_layout.setRowStretch(0, 1)
            self.grid_layout.setColumnStretch(0, 1)
            cv_w.setVisible(True)
        elif len(visible) == 2:
            for col, sid in enumerate(visible):
                cv_w = self.canvases[sid]
                self.grid_layout.addWidget(cv_w, 0, col)
                self.grid_layout.setColumnStretch(col, 1)
                cv_w.setVisible(True)
            self.grid_layout.setRowStretch(0, 1)
        else:
            positions = [(0, 0), (0, 1), (1, 0), (1, 1)]
            for pos, sid in zip(positions, visible[:4]):
                cv_w = self.canvases[sid]
                self.grid_layout.addWidget(cv_w, pos[0], pos[1])
                cv_w.setVisible(True)
            self.grid_layout.setRowStretch(0, 1)
            self.grid_layout.setRowStretch(1, 1)
            self.grid_layout.setColumnStretch(0, 1)
            self.grid_layout.setColumnStretch(1, 1)

        self._update_slot_visual_states()

    def _update_slot_visual_states(self) -> None:
        visible = self._visible_slot_ids()
        show_border = self.view_mode in ("quad", "dual") and len(visible) > 1
        self.view_single_btn.setChecked(self.view_mode == "focus")
        self.view_dual_btn.setChecked(self.view_mode == "dual")
        self.quad_btn.setChecked(self.view_mode == "quad")
        self.dual_picker_widget.setVisible(self.view_mode == "dual")
        for i in range(MAX_CAMERA_SLOTS):
            slot = self.settings.get_slot(i)
            is_active = i == self.active_slot
            is_shown = i in visible
            self.cam_tab_btns[i].setChecked(
                (self.view_mode == "focus" and is_active)
                or (self.view_mode == "dual" and is_shown)
            )
            self.cam_tab_btns[i].setEnabled(slot.enabled or i in self.active_clips or i == self.active_slot or self.view_mode == "dual")
            self.cam_tab_btns[i].setToolTip(f"Show / select {slot.short_title()} (F{i + 1})")

            state = self.slot_states.get(i, "idle")
            if self.is_recording and i in self.workers:
                dot = QColor("#ef4444")
            elif self.mode == "review" and i in self.active_clips:
                dot = QColor("#facc15")
            elif state == "connected":
                dot = QColor("#4ade80")
            elif state in ("connecting", "reconnecting"):
                dot = QColor("#fb923c")
            else:
                dot = QColor("#64748b")
            self.canvases[i].set_slot_badge(slot.short_title(), dot)
            self.canvases[i].set_selected(is_active, show_border=show_border)

    def _set_view_mode(self, view_mode: str) -> None:
        if view_mode not in ("focus", "dual", "quad"):
            view_mode = "quad"
        self.view_mode = view_mode
        if view_mode == "dual":
            # Ensure active slot is visible in dual pair
            if self.active_slot not in self.dual_slots:
                self.dual_slots[0] = self.active_slot
                if self.dual_slots[1] == self.dual_slots[0]:
                    self.dual_slots[1] = (self.dual_slots[0] + 1) % MAX_CAMERA_SLOTS
            self._sync_dual_combos()
        self.settings.layout_mode = self.view_mode
        self.settings.dual_slots = list(self.dual_slots)
        save_settings(self.settings)
        self._rebuild_grid_layout()
        self._sync_active_slot_ui()

    def _cycle_view_mode(self) -> None:
        order = ("focus", "dual", "quad")
        idx = order.index(self.view_mode) if self.view_mode in order else 0
        self._set_view_mode(order[(idx + 1) % len(order)])

    def _on_cam_tab_clicked(self, slot_id: int) -> None:
        if self.is_playing:
            self._pause_playback()
        if self.view_mode == "dual":
            # If clicked cam isn't currently shown in dual split, replace active side
            if slot_id not in self.dual_slots:
                pos = 1 if self.active_slot == self.dual_slots[1] else 0
                self.dual_slots[pos] = slot_id
                self._sync_dual_combos()
                self.settings.dual_slots = list(self.dual_slots)
                save_settings(self.settings)
            self.active_slot = slot_id
            self._rebuild_grid_layout()
            self._sync_active_slot_ui()
        else:
            self._focus_slot(slot_id)

    def _set_dual_slot(self, side_idx: int, slot_id: int) -> None:
        slot_id = max(0, min(MAX_CAMERA_SLOTS - 1, int(slot_id)))
        other = 1 - side_idx
        if self.dual_slots[other] == slot_id:
            # Swap cleanly instead of duplicating the same camera twice
            self.dual_slots[other] = self.dual_slots[side_idx]
        self.dual_slots[side_idx] = slot_id
        self.active_slot = slot_id
        self._sync_dual_combos()
        self.settings.dual_slots = list(self.dual_slots)
        save_settings(self.settings)
        if self.view_mode == "dual":
            self._rebuild_grid_layout()
            self._sync_active_slot_ui()

    def _sync_dual_combos(self) -> None:
        self.dual_left_combo.blockSignals(True)
        self.dual_right_combo.blockSignals(True)
        self.dual_left_combo.setCurrentIndex(self.dual_slots[0])
        self.dual_right_combo.setCurrentIndex(self.dual_slots[1])
        self.dual_left_combo.blockSignals(False)
        self.dual_right_combo.blockSignals(False)

    def _focus_slot(self, slot_id: int) -> None:
        if self.is_playing:
            self._pause_playback()
        self.active_slot = max(0, min(MAX_CAMERA_SLOTS - 1, int(slot_id)))
        self.view_mode = "focus"
        self.settings.layout_mode = "focus"
        save_settings(self.settings)
        self._rebuild_grid_layout()
        self._sync_active_slot_ui()

    def _select_slot(self, slot_id: int) -> None:
        if slot_id == self.active_slot:
            return
        if self.is_playing:
            self._pause_playback()
        self.active_slot = max(0, min(MAX_CAMERA_SLOTS - 1, int(slot_id)))
        self._update_slot_visual_states()
        self._sync_active_slot_ui()

    def _on_slot_double_clicked(self, slot_id: int) -> None:
        if self.view_mode in ("quad", "dual"):
            self._focus_slot(slot_id)
        else:
            cv_w = self.canvases[slot_id]
            if cv_w.zoom_factor() > 1.05:
                cv_w.reset_view()
            else:
                self._set_view_mode("quad")

    def _sync_active_slot_ui(self) -> None:
        slot = self.settings.get_slot(self.active_slot)
        self.active_cam_label.setText(f"{slot.short_title()}  ({slot.source.label()})")
        self.sync_val_lbl.setText(f"{slot.sync_offset_frames:+d}f" if slot.sync_offset_frames else "0f")
        self.zoom_btn.setText(f"{self._active_canvas().zoom_factor() * 100:.0f}% (R)")
        self._sync_line_buttons()
        self._update_bounce_readout()
        if self.mode == "review":
            clip = self.active_clips.get(self.active_slot)
            if clip is not None:
                self.trim_in = max(0, min(clip.frame_count - 1, self.slot_trim_in.get(self.active_slot, 0)))
                self.trim_out = max(
                    self.trim_in,
                    min(clip.frame_count - 1, self.slot_trim_out.get(self.active_slot, clip.frame_count - 1)),
                )
                self.timeline.set_clip_provider(
                    clip,
                    line=self.lines.get(self.active_slot),
                    line_color_hex=self.settings.line_style.color_hex,
                )
                self.current_frame_idx = max(
                    0, min(clip.frame_count - 1, self.slot_frame_indices.get(self.active_slot, 0))
                )
                self.timeline.set_range(clip.frame_count, self.trim_in, self.trim_out)
                self.timeline.set_current_frame(self.current_frame_idx)
                self.timeline.set_marked_bounce_frame(self.marked_bounce_frames.get(self.active_slot))
            else:
                self.timeline.set_clip_provider(None)
        self._update_slot_visual_states()

    # ------------------------------------------------------------------ Source / Capture

    def _open_source_dialog(self) -> None:
        dlg = SourceDialog(
            slots=self.settings.ensure_slots(),
            recent_urls=self.settings.recent_urls,
            parent=self,
        )
        if dlg.exec() != SourceDialog.DialogCode.Accepted:
            return
        new_slots = dlg.selected_slots()
        for slot in new_slots:
            if slot.source.mode == "url" and slot.source.stream_url:
                self.settings.add_recent_url(slot.source.stream_url)
        self.settings.slots = new_slots
        save_settings(self.settings)

        self._load_all_lines()
        enabled_ids = [s.slot_id for s in new_slots if s.enabled]
        if enabled_ids and self.active_slot not in enabled_ids:
            self.active_slot = enabled_ids[0]
        if len(enabled_ids) <= 1:
            self.view_mode = "focus"
        elif len(enabled_ids) == 2:
            self.dual_slots = [enabled_ids[0], enabled_ids[1]]
            self._sync_dual_combos()
            self.view_mode = "dual"
        self._start_all_enabled_captures()
        self._rebuild_grid_layout()
        self._sync_active_slot_ui()

    def _quick_open_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Open Video into CAM {self.active_slot + 1}",
            "",
            "Video Files (*.mp4 *.mov *.avi *.mkv *.wmv *.m4v);;All Files (*.*)",
        )
        if not path:
            return
        slot = self.settings.get_slot(self.active_slot)
        slot.enabled = True
        slot.source.mode = "file"
        slot.source.file_path = path
        self.lines[self.active_slot] = self._read_line_for_source(slot.source)
        self.canvases[self.active_slot].set_line(self.lines[self.active_slot])
        self._load_video_file_review(self.active_slot, path)

    def _stop_all_captures(self) -> None:
        for sid, worker in list(self.workers.items()):
            worker.stop()
            worker.wait(2000)
            worker.deleteLater()
            self.slot_states[sid] = "stopped"
        self.workers.clear()
        self.is_recording = False

    def _start_all_enabled_captures(self) -> None:
        self._stop_all_captures()
        self.mode = "live"
        self.is_playing = False
        self.play_timer.stop()
        self._clear_decision()
        self._sync_ui_mode()

        enabled_slots = [s for s in self.settings.ensure_slots() if s.enabled]
        if not enabled_slots:
            self._set_status_pill("pillInfo", "IDLE")
            self.statusBar().showMessage("No cameras enabled — click 'Sources' to enable at least one.")
            return

        started = 0
        for slot in enabled_slots:
            sid = slot.slot_id
            if slot.source.mode == "url" and not slot.source.stream_url.strip():
                self.canvases[sid].set_placeholder(slot.short_title(), "No stream URL set.")
                continue
            if slot.source.mode == "file" and not slot.source.file_path.strip():
                self.canvases[sid].set_placeholder(slot.short_title(), "No video file selected.")
                continue

            buf = self.buffers[sid]
            buf.clear()
            buf.configure(
                duration_seconds=slot.source.buffer_seconds,
                max_bytes=slot.source.max_buffer_mb * 1024 * 1024,
                mode=slot.source.buffer_mode,
                jpeg_quality=slot.source.jpeg_quality,
            )
            self.slot_states[sid] = "connecting"
            self.canvases[sid].set_placeholder("Connecting…", slot.source.label())
            worker = CaptureWorker(source=slot.source, buffer=buf, parent=self)
            worker.frame_ready.connect(lambda frame, fps, s=sid: self._on_live_frame(s, frame, fps))
            worker.status_changed.connect(lambda st, msg, s=sid: self._on_capture_status(s, st, msg))
            worker.buffer_stats.connect(lambda c, sp, b, s=sid: self._on_buffer_stats(s, c, sp, b))
            self.workers[sid] = worker
            worker.start()
            started += 1

        self._sync_record_button(False)
        self._update_slot_visual_states()
        if started > 0:
            self.statusBar().showMessage(f"Connecting {started} camera(s)…")

    def _on_live_frame(self, slot_id: int, frame: np.ndarray, measured_fps: float) -> None:
        self.last_live_frames[slot_id] = frame
        self.live_fps[slot_id] = measured_fps
        if self.mode == "live":
            h, w = frame.shape[:2]
            cv_w = self.canvases[slot_id]
            cv_w.set_frame(frame)
            prefix = "● REC  " if (self.is_recording and slot_id in self.workers) else ""
            cv_w.set_hud(left=f"{prefix}{w}x{h} · {measured_fps:.0f} FPS", right="")
            if not self.is_recording:
                connected_count = sum(1 for st in self.slot_states.values() if st == "connected")
                self._set_status_pill("pillLive", f"LIVE ({connected_count} CAM)")

    def _on_capture_status(self, slot_id: int, state: str, message: str) -> None:
        self.slot_states[slot_id] = state
        self._update_slot_visual_states()
        if state == "error" and slot_id not in self.last_live_frames:
            self.canvases[slot_id].set_placeholder("Disconnected", message)
        if state == "connected":
            self.live_info_label.setText(
                f"{sum(1 for s in self.slot_states.values() if s == 'connected')} camera(s) live. "
                "Press SPACE to start recording, SPACE again to stop & review."
            )
        self.statusBar().showMessage(f"CAM {slot_id + 1}: {message}")

    def _on_buffer_stats(self, slot_id: int, count: int, span: float, total_bytes: int) -> None:
        self.buffer_stats_map[slot_id] = (count, span, total_bytes)
        total_mb = sum(b for _c, _s, b in self.buffer_stats_map.values()) / (1024 * 1024)
        active_n = len(self.workers)
        self.buffer_pill.setText(f"BUF {active_n}C · {total_mb:.0f} MB")
        if self.is_recording and slot_id == self.active_slot:
            elapsed = max(0.0, time.monotonic() - self.recording_start_ts)
            self._set_status_pill("pillRec", f"● REC {elapsed:.1f}s ({active_n}C)")
            self.live_info_label.setText(
                f"Recording {active_n} camera(s): {elapsed:.1f}s — press SPACE again to stop & review."
            )

    def _load_video_file_review(self, slot_id: int, path: str) -> None:
        if self.file_worker is not None and self.file_worker.isRunning():
            return
        self.statusBar().showMessage(f"Loading frames for CAM {slot_id + 1}: {Path(path).name}…")
        self._set_status_pill("pillReview", "LOADING…")
        worker = FileLoadWorker(slot_id, path, max_frames=1200, parent=self)
        worker.progress.connect(
            lambda c, t: self.statusBar().showMessage(f"Loading {Path(path).name}: {c}/{t or '?'} frames…")
        )
        worker.finished_clip.connect(self._on_file_clip_loaded)
        worker.failed.connect(self._on_file_clip_failed)
        self.file_worker = worker
        worker.start()

    def _on_file_clip_loaded(self, slot_id: int, clip: ReplayClip) -> None:
        clips = dict(self.active_clips)
        clips[slot_id] = clip
        self.active_slot = slot_id
        self._enter_review_with_clips(clips, start_at_end=False)
        self.statusBar().showMessage(
            f"Loaded {clip.frame_count} exact frames into CAM {slot_id + 1} ({clip.fps:.1f} FPS)."
        )

    def _on_file_clip_failed(self, msg: str) -> None:
        self._set_status_pill("pillWarn", "LOAD ERROR")
        QMessageBox.warning(self, "Could Not Load Video", msg)

    # ------------------------------------------------------------------ Live <-> Review & Recording

    def _on_space_pressed(self) -> None:
        if self.mode == "live":
            self._toggle_recording()
        else:
            self._toggle_play_pause()

    def _toggle_recording(self) -> None:
        if not self.workers:
            self.statusBar().showMessage("Connect at least one camera first ('Sources').")
            return
        if self.is_recording:
            self._stop_recording_and_review()
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        if not self.workers:
            return
        for worker in self.workers.values():
            worker.start_recording()
        self.is_recording = True
        self.recording_start_ts = time.monotonic()
        self._sync_record_button(True)
        self._set_status_pill("pillRec", f"● REC 0.0s ({len(self.workers)}C)")
        self.live_info_label.setText(
            f"Recording {len(self.workers)} camera(s) — press SPACE again to stop & open synced review."
        )
        self._update_slot_visual_states()

    def _stop_recording_and_review(self) -> None:
        clips: dict[int, ReplayClip] = {}
        for sid, worker in self.workers.items():
            slot = self.settings.get_slot(sid)
            clip = worker.stop_recording(
                source_label=f"{slot.short_title()} ({slot.source.label()})",
                nominal_fps=self.live_fps.get(sid) or float(slot.source.requested_fps or 30.0),
            )
            if clip.frame_count > 0:
                clips[sid] = clip
        self.is_recording = False
        self._sync_record_button(False)
        if not clips:
            self._set_status_pill("pillLive", "LIVE")
            self.statusBar().showMessage("No frames recorded yet — wait a second and try again.")
            self._update_slot_visual_states()
            return
        self._enter_review_with_clips(clips, start_at_end=False)
        self.statusBar().showMessage(
            f"Recorded {len(clips)} camera(s). Hover scrubber for thumbnails, ←/→ to step, F1–F4 to zoom."
        )

    def _sync_record_button(self, recording: bool) -> None:
        target_name = "btnRecordStop" if recording else "btnRecord"
        if self.record_btn.objectName() != target_name:
            self.record_btn.setObjectName(target_name)
            self.record_btn.style().unpolish(self.record_btn)
            self.record_btn.style().polish(self.record_btn)
        self.record_btn.setText("■ STOP & REVIEW  (SPACE)" if recording else "● START REC  (SPACE)")

    def _on_escape_pressed(self) -> None:
        cv_w = self._active_canvas()
        if cv_w._tool_mode != "view":
            cv_w.set_tool_mode("view")
            self.calibrate_top_btn.setChecked(False)
            self.cal_side_btn.setChecked(False)
            self.mark_bounce_btn.setChecked(False)
            self.statusBar().showMessage("Tool cancelled.")
            return
        if self.mode == "live" and self.is_recording:
            for worker in self.workers.values():
                worker.cancel_recording()
            self.is_recording = False
            self._sync_record_button(False)
            self._set_status_pill("pillLive", f"LIVE ({len(self.workers)} CAM)")
            self.live_info_label.setText("Recording cancelled. Press SPACE to start again.")
            self._update_slot_visual_states()
            return
        if self.mode == "review":
            self._return_to_live()

    def _freeze_live_to_review(self) -> None:
        if self.is_recording:
            for worker in self.workers.values():
                worker.cancel_recording()
            self.is_recording = False
            self._sync_record_button(False)
        clips: dict[int, ReplayClip] = {}
        for sid in self._enabled_slot_ids():
            slot = self.settings.get_slot(sid)
            clip = self.buffers[sid].snapshot(
                source_label=f"{slot.short_title()} ({slot.source.label()})",
                nominal_fps=self.live_fps.get(sid) or float(slot.source.requested_fps or 30.0),
            )
            if clip.frame_count > 0:
                clips[sid] = clip
        if not clips:
            self.statusBar().showMessage("Buffers are empty — connect cameras first or open a video file.")
            return
        self._enter_review_with_clips(clips, start_at_end=True)
        self.statusBar().showMessage(f"Froze {len(clips)} camera buffer(s) into synced review.")

    def _enter_review_with_clips(self, clips: dict[int, ReplayClip], start_at_end: bool = True) -> None:
        self.is_playing = False
        self.play_timer.stop()
        for worker in self.workers.values():
            worker.set_emit_preview(False)

        self.mode = "review"
        self.active_clips = clips
        if self.active_slot not in clips:
            self.active_slot = sorted(clips.keys())[0]
        if len(clips) > 1 and self.view_mode not in ("focus", "dual"):
            self.view_mode = "quad"

        self.marked_bounce_points = {i: None for i in range(MAX_CAMERA_SLOTS)}
        self.marked_bounce_frames = {i: None for i in range(MAX_CAMERA_SLOTS)}
        self.slot_frame_indices = {i: 0 for i in range(MAX_CAMERA_SLOTS)}
        self.slot_trim_in = {i: 0 for i in range(MAX_CAMERA_SLOTS)}
        self.slot_trim_out = {i: 0 for i in range(MAX_CAMERA_SLOTS)}
        for i in range(MAX_CAMERA_SLOTS):
            self.canvases[i].set_bounce_point(None)

        # Initialize each camera independently at its start (or end) frame
        for sid, clip in clips.items():
            init_idx = max(0, clip.frame_count - 1) if start_at_end else 0
            self.slot_frame_indices[sid] = init_idx
            self.slot_trim_in[sid] = 0
            self.slot_trim_out[sid] = max(0, clip.frame_count - 1)
            self._render_slot_frame(sid, init_idx)

        master = self._master_clip()
        if master is not None:
            self.trim_in = self.slot_trim_in[self.active_slot]
            self.trim_out = self.slot_trim_out[self.active_slot]
            self.current_frame_idx = self.slot_frame_indices[self.active_slot]
            self.timeline.set_clip_provider(
                master,
                line=self.lines.get(self.active_slot),
                line_color_hex=self.settings.line_style.color_hex,
            )
            self.timeline.set_range(master.frame_count, self.trim_in, self.trim_out)
            self.timeline.set_marked_bounce_frame(None)

        self._clear_decision()
        self._rebuild_grid_layout()
        self._sync_ui_mode()
        self._sync_active_slot_ui()
        self._show_active_slot_frame(self.current_frame_idx)

    def _return_to_live(self) -> None:
        self.is_playing = False
        self.play_timer.stop()
        for worker in self.workers.values():
            worker.set_emit_preview(True)
        self.mode = "live"
        self.timeline.set_clip_provider(None)
        for i in range(MAX_CAMERA_SLOTS):
            self.canvases[i].set_bounce_point(None)
            if i in self.last_live_frames:
                fr = self.last_live_frames[i]
                h, w = fr.shape[:2]
                self.canvases[i].set_frame(fr)
                self.canvases[i].set_hud(left=f"{w}x{h} · {self.live_fps.get(i, 0.0):.0f} FPS")
        self._clear_decision()
        self._sync_record_button(self.is_recording)
        self._rebuild_grid_layout()
        self._sync_ui_mode()
        if self.workers:
            self._set_status_pill("pillLive", f"LIVE ({len(self.workers)} CAM)")
            self.statusBar().showMessage("Returned to live view — rolling buffers stayed active.")
        else:
            self._set_status_pill("pillInfo", "IDLE")

    def _sync_ui_mode(self) -> None:
        is_review = self.mode == "review"
        self.live_strip.setVisible(not is_review)
        self.review_strip.setVisible(is_review)
        self.btn_export.setEnabled(is_review and bool(self.active_clips))
        if is_review:
            self._set_status_pill("pillReview", f"REVIEW ({len(self.active_clips)} CAM)")
            self.btn_play.setText("Pause (SPACE)" if self.is_playing else "Play (SPACE)")

    # ------------------------------------------------------------------ Independent Per-Camera Playback & Trim

    def _render_slot_frame(self, sid: int, idx: int) -> int:
        clip = self.active_clips.get(sid)
        if clip is None or clip.frame_count == 0:
            return 0
        safe_idx = max(0, min(clip.frame_count - 1, int(idx)))
        self.slot_frame_indices[sid] = safe_idx
        frame = clip.get_frame(safe_idx)
        if frame is not None:
            self.canvases[sid].set_frame(frame, frame_index=safe_idx)
        ts = clip.timestamp_of(safe_idx)
        self.canvases[sid].set_hud(
            left=f"F{safe_idx + 1}/{clip.frame_count}  {ts:.3f}s",
            right=f"{self.playback_speed:g}x · {clip.fps:.0f}fps",
        )
        return safe_idx

    def _show_active_slot_frame(self, idx: int) -> None:
        """Update ONLY the currently selected camera's frame; other cameras stay paused."""
        sid = self.active_slot
        if sid not in self.active_clips:
            return
        safe_idx = self._render_slot_frame(sid, idx)
        self.current_frame_idx = safe_idx
        self.timeline.set_current_frame(safe_idx)

    def _show_synced_frame(self, master_idx: int) -> None:
        """Keep legacy helper scoped to active camera + offset preview when nudging sync."""
        self._show_active_slot_frame(master_idx)

    def _nudge_sync_offset(self, delta: int) -> None:
        slot = self.settings.get_slot(self.active_slot)
        self._set_sync_offset(slot.sync_offset_frames + delta)

    def _set_sync_offset(self, value: int) -> None:
        slot = self.settings.get_slot(self.active_slot)
        slot.sync_offset_frames = max(-60, min(60, int(value)))
        save_settings(self.settings)
        self.sync_val_lbl.setText(f"{slot.sync_offset_frames:+d}f" if slot.sync_offset_frames else "0f")
        if self.mode == "review" and self.active_slot in self.active_clips:
            self._show_active_slot_frame(self.current_frame_idx)

    def _seek_frame(self, idx: int, pause: bool = False) -> None:
        if self.mode != "review" or self.active_slot not in self.active_clips:
            return
        if pause and self.is_playing:
            self._pause_playback()
        self._show_active_slot_frame(idx)

    def _step_frame(self, delta: int) -> None:
        if self.mode != "review" or self.active_slot not in self.active_clips:
            return
        if self.is_playing:
            self._pause_playback()
        self._show_active_slot_frame(self.current_frame_idx + delta)

    def _on_timeline_scrubbed(self, idx: int) -> None:
        if self.is_playing:
            self._pause_playback()
        self._show_active_slot_frame(idx)

    def _toggle_play_pause(self) -> None:
        if self.mode != "review" or self.active_slot not in self.active_clips:
            return
        if self.is_playing:
            self._pause_playback()
        else:
            self._start_playback()

    def _start_playback(self) -> None:
        clip = self.active_clips.get(self.active_slot)
        if clip is None or clip.frame_count < 2:
            return
        if self.current_frame_idx >= self.trim_out or self.current_frame_idx < self.trim_in:
            self.current_frame_idx = self.trim_in
        self.is_playing = True
        self.playback_anchor_wall = time.monotonic()
        self.playback_anchor_frame_ts = clip.timestamp_of(self.current_frame_idx)
        self.play_timer.start()
        self.btn_play.setText("Pause (SPACE)")
        self._set_status_pill("pillReview", f"PLAYING C{self.active_slot + 1} · {self.playback_speed:g}x")

    def _pause_playback(self) -> None:
        self.is_playing = False
        self.play_timer.stop()
        self.btn_play.setText("Play (SPACE)")
        if self.mode == "review":
            self._set_status_pill("pillReview", f"REVIEW ({len(self.active_clips)} CAM)")

    def _on_playback_tick(self) -> None:
        clip = self.active_clips.get(self.active_slot)
        if not self.is_playing or clip is None:
            self._pause_playback()
            return
        elapsed_media = (time.monotonic() - self.playback_anchor_wall) * self.playback_speed
        target_ts = self.playback_anchor_frame_ts + elapsed_media
        out_ts = clip.timestamp_of(self.trim_out)

        if target_ts >= out_ts:
            if self.settings.loop_playback:
                self.current_frame_idx = self.trim_in
                self.playback_anchor_wall = time.monotonic()
                self.playback_anchor_frame_ts = clip.timestamp_of(self.trim_in)
                self._show_active_slot_frame(self.trim_in)
            else:
                self._show_active_slot_frame(self.trim_out)
                self._pause_playback()
            return

        idx = self.current_frame_idx
        while idx < self.trim_out and clip.timestamp_of(idx + 1) <= target_ts:
            idx += 1
        if idx != self.current_frame_idx:
            self._show_active_slot_frame(idx)

    def _set_speed(self, speed: float) -> None:
        self.playback_speed = float(speed)
        for s, btn in self.speed_buttons.items():
            btn.setChecked(abs(s - self.playback_speed) < 1e-6)
        clip = self.active_clips.get(self.active_slot)
        if self.is_playing and clip is not None:
            self.playback_anchor_wall = time.monotonic()
            self.playback_anchor_frame_ts = clip.timestamp_of(self.current_frame_idx)
            self._set_status_pill("pillReview", f"PLAYING C{self.active_slot + 1} · {self.playback_speed:g}x")
        if self.mode == "review" and clip is not None:
            self._show_active_slot_frame(self.current_frame_idx)

    def _toggle_loop(self) -> None:
        self.settings.loop_playback = not self.settings.loop_playback
        self.loop_btn.setChecked(self.settings.loop_playback)
        save_settings(self.settings)

    def _set_trim_in(self) -> None:
        clip = self.active_clips.get(self.active_slot)
        if self.mode != "review" or clip is None:
            return
        self.trim_in = self.current_frame_idx
        if self.trim_out < self.trim_in:
            self.trim_out = clip.frame_count - 1
        self.slot_trim_in[self.active_slot] = self.trim_in
        self.slot_trim_out[self.active_slot] = self.trim_out
        self.timeline.set_trim(self.trim_in, self.trim_out)
        self.statusBar().showMessage(f"CAM {self.active_slot + 1} Trim In set to frame {self.trim_in + 1}.")

    def _set_trim_out(self) -> None:
        clip = self.active_clips.get(self.active_slot)
        if self.mode != "review" or clip is None:
            return
        self.trim_out = self.current_frame_idx
        if self.trim_in > self.trim_out:
            self.trim_in = 0
        self.slot_trim_in[self.active_slot] = self.trim_in
        self.slot_trim_out[self.active_slot] = self.trim_out
        self.timeline.set_trim(self.trim_in, self.trim_out)
        self.statusBar().showMessage(f"CAM {self.active_slot + 1} Trim Out set to frame {self.trim_out + 1}.")

    def _cut_to_trim(self) -> None:
        sid = self.active_slot
        clip = self.active_clips.get(sid)
        if self.mode != "review" or clip is None:
            return
        if self.trim_in == 0 and self.trim_out == clip.frame_count - 1:
            self.statusBar().showMessage("Set In (I) and Out (O) markers first.")
            return
        sliced = clip.slice_clip(self.trim_in, self.trim_out)
        self.active_clips[sid] = sliced
        self.slot_trim_in[sid] = 0
        self.slot_trim_out[sid] = max(0, sliced.frame_count - 1)
        self.slot_frame_indices[sid] = 0
        self._sync_active_slot_ui()
        self._show_active_slot_frame(0)
        self.statusBar().showMessage(f"Cut CAM {sid + 1} to {sliced.frame_count} frames.")

    def _reset_trim(self) -> None:
        clip = self.active_clips.get(self.active_slot)
        if self.mode != "review" or clip is None:
            return
        self.trim_in = 0
        self.trim_out = max(0, clip.frame_count - 1)
        self.slot_trim_in[self.active_slot] = self.trim_in
        self.slot_trim_out[self.active_slot] = self.trim_out
        self.timeline.set_trim(self.trim_in, self.trim_out)

    # ------------------------------------------------------------------ Per-Camera Line Calibration

    def _read_line_for_source(self, source: SourceConfig) -> LineCalibration | None:
        data = self.settings.get_calibration(source.key())
        return LineCalibration.from_data(data) if data else None

    def _load_all_lines(self) -> None:
        for i in range(MAX_CAMERA_SLOTS):
            slot = self.settings.get_slot(i)
            line = self._read_line_for_source(slot.source)
            self.lines[i] = line
            self.canvases[i].set_line(line)
        self._sync_line_buttons()

    def _sync_line_buttons(self) -> None:
        line = self.lines.get(self.active_slot)
        has_line = line is not None and line.is_valid()
        self.remove_line_top_btn.setEnabled(has_line)
        self.clear_line_btn.setEnabled(has_line)
        self.flip_top_btn.setEnabled(has_line)
        self.flip_side_btn.setEnabled(has_line)

    def _toggle_calibrate_mode(self) -> None:
        cv_w = self._active_canvas()
        active = cv_w._tool_mode != "calibrate"
        for i, c in enumerate(self.canvases):
            c.set_tool_mode("calibrate" if (active and i == self.active_slot) else "view")
        self.calibrate_top_btn.setChecked(active)
        self.cal_side_btn.setChecked(active)
        self.mark_bounce_btn.setChecked(False)

    def _on_line_calibrated(self, slot_id: int, line: LineCalibration) -> None:
        self.active_slot = slot_id
        self.lines[slot_id] = line
        self.calibrate_top_btn.setChecked(False)
        self.cal_side_btn.setChecked(False)
        slot = self.settings.get_slot(slot_id)
        self.settings.set_calibration(slot.source.key(), line.to_data())
        save_settings(self.settings)
        if slot_id == self.active_slot:
            self.timeline.set_line_overlay(line, self.settings.line_style.color_hex)
        self._sync_line_buttons()
        self._update_bounce_readout()
        self._update_slot_visual_states()

    def _flip_line_sides(self) -> None:
        line = self.lines.get(self.active_slot)
        if line is None or not line.is_valid():
            self.statusBar().showMessage("Calibrate a no-ball line on this camera first (press C).")
            return
        line.flip_sides()
        self.canvases[self.active_slot].set_line(line)
        slot = self.settings.get_slot(self.active_slot)
        self.settings.set_calibration(slot.source.key(), line.to_data())
        save_settings(self.settings)
        self._update_bounce_readout()
        self.statusBar().showMessage(f"Swapped NO BALL and LEGAL sides on CAM {self.active_slot + 1}.")

    def _clear_line(self) -> None:
        sid = self.active_slot
        self.lines[sid] = None
        self.canvases[sid].set_line(None)
        self.timeline.set_line_overlay(None, self.settings.line_style.color_hex)
        slot = self.settings.get_slot(sid)
        self.settings.set_calibration(slot.source.key(), None)
        save_settings(self.settings)
        self._sync_line_buttons()
        self._update_bounce_readout()
        self.statusBar().showMessage(f"Removed no-ball line from CAM {sid + 1}.")

    def _toggle_mark_bounce_mode(self) -> None:
        cv_w = self._active_canvas()
        active = cv_w._tool_mode != "mark_bounce"
        for i, c in enumerate(self.canvases):
            c.set_tool_mode("mark_bounce" if (active and i == self.active_slot) else "view")
        self.mark_bounce_btn.setChecked(active)
        self.calibrate_top_btn.setChecked(False)
        self.cal_side_btn.setChecked(False)

    def _on_bounce_marked(self, slot_id: int, pt: Point2D) -> None:
        self.active_slot = slot_id
        self.marked_bounce_points[slot_id] = pt
        self.marked_bounce_frames[slot_id] = self.slot_frame_indices.get(slot_id) if self.mode == "review" else None
        self.timeline.set_marked_bounce_frame(self.marked_bounce_frames.get(slot_id))
        self._update_slot_visual_states()
        self._update_bounce_readout()

    def _clear_bounce_marker(self) -> None:
        sid = self.active_slot
        self.marked_bounce_points[sid] = None
        self.marked_bounce_frames[sid] = None
        self.canvases[sid].set_bounce_point(None)
        self.timeline.set_marked_bounce_frame(None)
        self.mark_readout.setText("Right-click camera to measure ball tap vs line.")

    def _update_bounce_readout(self) -> None:
        sid = self.active_slot
        pt = self.marked_bounce_points.get(sid)
        if pt is None:
            self.mark_readout.setText("Right-click camera to measure ball tap vs line.")
            return
        w, h = self.canvases[sid]._frame_size
        line = self.lines.get(sid)
        if line is not None and line.is_valid() and w > 0 and h > 0:
            cls = line.classify_point(pt.x, pt.y, w, h, self.settings.line_style.tolerance_px)
            self.mark_readout.setText(
                f"CAM {sid + 1} tap: {cls.verdict}  ({abs(cls.signed_distance_px):.1f} px)"
            )
        else:
            self.mark_readout.setText(f"CAM {sid + 1} tap marked at ({pt.x:.0f}, {pt.y:.0f}).")

    def _pick_line_color(self) -> None:
        initial = QColor(self.settings.line_style.color_hex)
        chosen = QColorDialog.getColor(initial, self, "Choose No-Ball Line Color")
        if chosen.isValid():
            self.settings.line_style.color_hex = chosen.name().upper()
            self._apply_line_style()
            save_settings(self.settings)

    def _on_style_slider_changed(self) -> None:
        st = self.settings.line_style
        st.thickness = int(self.thickness_slider.value())
        st.opacity = self.opacity_slider.value() / 100.0
        st.tolerance_px = float(self.tol_spin.value())
        st.show_labels = self.chk_labels.isChecked()
        st.show_side_tint = self.chk_tint.isChecked()
        self._apply_line_style()
        self._update_bounce_readout()
        save_settings(self.settings)

    def _apply_line_style(self) -> None:
        for c in self.canvases:
            c.set_line_style(self.settings.line_style)
        self.timeline.set_line_overlay(
            self.lines.get(self.active_slot),
            self.settings.line_style.color_hex,
        )
        swatch = QPixmap(14, 14)
        swatch.fill(QColor(self.settings.line_style.color_hex))
        self.color_btn.setIcon(QIcon(swatch))
        self.color_btn.setStyleSheet("")

    def _on_zoom_changed(self, slot_id: int, factor: float) -> None:
        if slot_id == self.active_slot:
            self.zoom_btn.setText(f"{factor * 100:.0f}% (R)")

    # ------------------------------------------------------------------ Decisions & Exports

    def _frame_for_slot(self, sid: int) -> np.ndarray | None:
        if self.mode == "review" and sid in self.active_clips:
            return self.active_clips[sid].get_frame(self.slot_frame_indices.get(sid, 0))
        return self.last_live_frames.get(sid)

    def _make_decision(self, verdict: str) -> None:
        sid = self.active_slot
        frame = self._frame_for_slot(sid)
        if frame is None:
            self.statusBar().showMessage("No frame available on active camera.")
            return
        label = "NO BALL" if "NO" in verdict.upper() else "LEGAL BALL"
        self.current_decision = label
        self.canvases[sid].set_decision_banner(label)

        if self.settings.sound_enabled:
            play_decision_sound(label)

        signed_dist = None
        line_check = ""
        h, w = frame.shape[:2]
        pt = self.marked_bounce_points.get(sid)
        line = self.lines.get(sid)
        if pt and line and line.is_valid():
            cls = line.classify_point(pt.x, pt.y, w, h, self.settings.line_style.tolerance_px)
            signed_dist = cls.signed_distance_px
            line_check = cls.verdict

        saved_snaps: list[str] = []
        if self.settings.auto_save_snapshot_on_decision:
            targets = sorted(self.active_clips.keys() if self.mode == "review" else self.last_live_frames.keys()) if self.settings.auto_save_all_cameras_on_decision else [sid]
            for tid in targets:
                tf = self._frame_for_slot(tid)
                if tf is None:
                    continue
                t_slot = self.settings.get_slot(tid)
                t_idx = self.slot_frame_indices.get(tid, -1)
                t_clip = self.active_clips.get(tid)
                flabel = f"{t_slot.short_title()}  F{t_idx + 1}/{t_clip.frame_count}" if (self.mode == "review" and t_clip) else f"{t_slot.short_title()}  LIVE"
                try:
                    p = save_snapshot_png(
                        export_dir=self.settings.export_dir,
                        frame_bgr=tf,
                        decision=f"{label}" if tid == sid else f"{t_slot.short_title()} {label}",
                        line=self.lines.get(tid),
                        style=self.settings.line_style,
                        bounce_point=self.marked_bounce_points.get(tid),
                        frame_label=flabel,
                    )
                    saved_snaps.append(str(p))
                except Exception as exc:
                    self.statusBar().showMessage(f"Snapshot failed on CAM {tid + 1}: {exc}")

        if self.settings.auto_save_clip_on_decision and self.mode == "review" and sid in self.active_clips:
            self._export_trimmed_clip(decision=label)

        slot = self.settings.get_slot(sid)
        clip = self.active_clips.get(sid)
        append_match_log(
            export_dir=self.settings.export_dir,
            decision=label,
            source=f"{slot.short_title()} ({slot.source.label()})",
            frame_index=self.slot_frame_indices.get(sid, -1) if self.mode == "review" else -1,
            total_frames=clip.frame_count if clip else 0,
            clip_time_s=clip.timestamp_of(self.slot_frame_indices.get(sid, 0)) if clip else 0.0,
            bounce_point=pt,
            signed_distance_px=signed_dist,
            line_check=line_check,
            snapshot_path=saved_snaps[0] if saved_snaps else None,
        )

        msg = f"{label} ({slot.short_title()})"
        if saved_snaps:
            msg += f" · Saved {len(saved_snaps)} PNG"
        self.decision_readout.setText(msg)
        self.statusBar().showMessage(msg)

    def _clear_decision(self) -> None:
        self.current_decision = None
        for c in self.canvases:
            c.set_decision_banner(None)
        self.decision_readout.setText("No call yet")

    def _save_manual_snapshot(self) -> None:
        sid = self.active_slot
        frame = self._frame_for_slot(sid)
        if frame is None:
            return
        slot = self.settings.get_slot(sid)
        clip = self.active_clips.get(sid)
        flabel = f"{slot.short_title()}  F{self.slot_frame_indices.get(sid, 0) + 1}/{clip.frame_count}" if (self.mode == "review" and clip) else slot.short_title()
        try:
            out = save_snapshot_png(
                export_dir=self.settings.export_dir,
                frame_bgr=frame,
                decision=self.current_decision,
                line=self.lines.get(sid),
                style=self.settings.line_style,
                bounce_point=self.marked_bounce_points.get(sid),
                frame_label=flabel,
            )
            self.statusBar().showMessage(f"Saved snapshot: {out}")
        except Exception as exc:
            QMessageBox.warning(self, "Snapshot Error", str(exc))

    def _export_trimmed_clip(self, decision: str | None = None) -> None:
        clip = self.active_clips.get(self.active_slot) or self._master_clip()
        if self.mode != "review" or clip is None:
            self.statusBar().showMessage("Record or freeze a clip before exporting MP4.")
            return
        if self.export_worker is not None and self.export_worker.isRunning():
            return
        sid = self.active_slot if self.active_slot in self.active_clips else (self._master_slot_id() or 0)
        dec = decision if isinstance(decision, str) else self.current_decision
        s_idx = min(self.trim_in, clip.frame_count - 1)
        e_idx = min(max(s_idx, self.trim_out), clip.frame_count - 1)
        self.btn_export.setEnabled(False)
        self.statusBar().showMessage(f"Exporting MP4 from CAM {sid + 1}…")
        worker = ExportClipWorker(
            export_dir=self.settings.export_dir,
            clip=clip,
            start_idx=s_idx,
            end_idx=e_idx,
            line=self.lines.get(sid),
            style=self.settings.line_style,
            burn_line=self.chk_burn_line.isChecked(),
            decision=dec,
            slowmo_factor=min(1.0, self.playback_speed),
            parent=self,
        )
        worker.progress.connect(lambda c, t: self.statusBar().showMessage(f"Exporting MP4: {c}/{t} frames…"))
        worker.finished_path.connect(self._on_export_finished)
        worker.failed.connect(self._on_export_failed)
        self.export_worker = worker
        worker.start()

    def _on_export_finished(self, out_path: str) -> None:
        self.btn_export.setEnabled(self.mode == "review" and bool(self.active_clips))
        self.statusBar().showMessage(f"Exported MP4: {out_path}")

    def _on_export_failed(self, msg: str) -> None:
        self.btn_export.setEnabled(self.mode == "review" and bool(self.active_clips))
        QMessageBox.warning(self, "Export Error", msg)

    def _open_exports_folder(self) -> None:
        path = Path(self.settings.export_dir).resolve()
        path.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])

    def _on_pref_changed(self) -> None:
        self.settings.auto_save_snapshot_on_decision = self.chk_auto_snap.isChecked()
        self.settings.auto_save_all_cameras_on_decision = self.chk_auto_all.isChecked()
        self.settings.auto_save_clip_on_decision = self.chk_auto_clip.isChecked()
        self.settings.sound_enabled = self.chk_sound.isChecked()
        save_settings(self.settings)

    def _set_status_pill(self, obj_name: str, text: str) -> None:
        if self.status_pill.objectName() != obj_name:
            self.status_pill.setObjectName(obj_name)
            self.status_pill.style().unpolish(self.status_pill)
            self.status_pill.style().polish(self.status_pill)
        self.status_pill.setText(text)

    # ------------------------------------------------------------------ Lifecycle

    def closeEvent(self, event) -> None:  # noqa: N802
        self.play_timer.stop()
        self._stop_all_captures()
        save_settings(self.settings)
        super().closeEvent(event)
