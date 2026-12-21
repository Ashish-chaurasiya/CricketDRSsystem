"""4-Slot camera source manager dialog supporting Iriun Webcam #1-#4, Wi-Fi URLs, and files."""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ..capture import CameraDevice, enumerate_cameras, get_local_ip_addresses
from ..config import (
    DEFAULT_SLOT_LABELS,
    MAX_CAMERA_SLOTS,
    CameraSlotConfig,
    SourceConfig,
)

URL_PRESETS: list[tuple[str, str]] = [
    ("IP Webcam (Android)", "http://192.168.43.1:8080/video"),
    ("DroidCam Wi-Fi", "http://192.168.43.1:4747/video"),
    ("RTSP Stream", "rtsp://192.168.43.1:8554/stream"),
]


class _SlotRowWidget(QFrame):
    """Compact single camera slot configuration row inside SourceDialog."""

    def __init__(
        self,
        slot: CameraSlotConfig,
        cameras: list[CameraDevice],
        recent_urls: list[str],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.slot_id = slot.slot_id
        self._cameras = cameras
        self._recent_urls = recent_urls
        self.setStyleSheet(
            "QFrame#slotRow { background-color:#151b24; border:1px solid #263142; border-radius:7px; }"
        )
        self.setObjectName("slotRow")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        # Row 1: Enable + Slot badge + Custom label + Source mode
        top = QHBoxLayout()
        top.setSpacing(8)

        self.enable_chk = QCheckBox(f"CAM {slot.slot_id + 1}")
        self.enable_chk.setStyleSheet("font-weight: 800; color: #f8fafc;")
        self.enable_chk.setChecked(slot.enabled)
        self.enable_chk.toggled.connect(self._sync_enabled)
        top.addWidget(self.enable_chk)

        self.label_edit = QLineEdit(slot.display_name)
        self.label_edit.setPlaceholderText(DEFAULT_SLOT_LABELS[slot.slot_id])
        self.label_edit.setMaximumWidth(150)
        top.addWidget(self.label_edit)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("USB / Webcam (Iriun)", "camera")
        self.mode_combo.addItem("Wi-Fi / Hotspot URL", "url")
        self.mode_combo.addItem("Video File", "file")
        m_idx = max(0, self.mode_combo.findData(slot.source.mode))
        self.mode_combo.setCurrentIndex(m_idx)
        self.mode_combo.currentIndexChanged.connect(self._sync_mode)
        top.addWidget(self.mode_combo, 1)

        outer.addLayout(top)

        # Row 2: Mode-specific selector
        bot = QHBoxLayout()
        bot.setSpacing(6)

        self.cam_combo = QComboBox()
        bot.addWidget(self.cam_combo, 1)

        self.url_edit = QLineEdit(slot.source.stream_url)
        self.url_edit.setPlaceholderText("e.g. http://192.168.43.1:8080/video  or  rtsp://...")
        bot.addWidget(self.url_edit, 1)

        self.url_preset_btn = QComboBox()
        self.url_preset_btn.setMaximumWidth(145)
        self.url_preset_btn.addItem("Preset…", "")
        for name, tpl in URL_PRESETS:
            self.url_preset_btn.addItem(name, tpl)
        for recent in recent_urls[:4]:
            self.url_preset_btn.addItem(recent, recent)
        self.url_preset_btn.currentIndexChanged.connect(self._on_preset)
        bot.addWidget(self.url_preset_btn)

        self.file_edit = QLineEdit(slot.source.file_path)
        self.file_edit.setPlaceholderText("Select MP4/MOV/AVI clip...")
        bot.addWidget(self.file_edit, 1)

        self.browse_btn = QPushButton("Browse…")
        self.browse_btn.clicked.connect(self._browse_file)
        bot.addWidget(self.browse_btn)

        outer.addLayout(bot)

        self.populate_cameras(cameras, select_index=slot.source.camera_index, select_name=slot.source.camera_name)
        self._sync_mode()
        self._sync_enabled(slot.enabled)

    def populate_cameras(
        self,
        cameras: list[CameraDevice],
        select_index: int | None = None,
        select_name: str = "",
    ) -> None:
        self._cameras = cameras
        cur_name = select_name or (self.selected_camera_name() if self.cam_combo.count() else "")
        cur_idx = self.selected_camera_index() if select_index is None else select_index
        self.cam_combo.clear()

        if cameras:
            for cam in cameras:
                self.cam_combo.addItem(f"[{cam.index}] {cam.name}", (cam.index, cam.name))
        else:
            for i in range(MAX_CAMERA_SLOTS):
                self.cam_combo.addItem(f"Camera #{i}", (i, ""))

        # Match exact friendly name first (survives USB/Iriun index shifts)
        matched = False
        if cur_name:
            target = cur_name.strip().lower()
            for i in range(self.cam_combo.count()):
                _idx, cname = self.cam_combo.itemData(i)
                if cname.strip().lower() == target:
                    self.cam_combo.setCurrentIndex(i)
                    matched = True
                    break
        if not matched:
            for i in range(self.cam_combo.count()):
                idx, _cname = self.cam_combo.itemData(i)
                if idx == cur_idx:
                    self.cam_combo.setCurrentIndex(i)
                    break

    def set_camera_choice(self, cam: CameraDevice, label: str | None = None) -> None:
        self.enable_chk.setChecked(True)
        self.mode_combo.setCurrentIndex(0)
        for i in range(self.cam_combo.count()):
            idx, cname = self.cam_combo.itemData(i)
            if idx == cam.index and cname == cam.name:
                self.cam_combo.setCurrentIndex(i)
                break
        if label:
            self.label_edit.setText(label)

    def selected_camera_index(self) -> int:
        data = self.cam_combo.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            return int(data[0])
        return self.slot_id

    def selected_camera_name(self) -> str:
        data = self.cam_combo.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            return str(data[1])
        return ""

    def _on_preset(self, idx: int) -> None:
        tpl = self.url_preset_btn.itemData(idx)
        if tpl:
            self.url_edit.setText(str(tpl))

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Select Video for CAM {self.slot_id + 1}",
            "",
            "Video Files (*.mp4 *.mov *.avi *.mkv *.wmv *.m4v);;All Files (*.*)",
        )
        if path:
            self.file_edit.setText(path)

    def _sync_mode(self) -> None:
        mode = str(self.mode_combo.currentData() or "camera")
        self.cam_combo.setVisible(mode == "camera")
        self.url_edit.setVisible(mode == "url")
        self.url_preset_btn.setVisible(mode == "url")
        self.file_edit.setVisible(mode == "file")
        self.browse_btn.setVisible(mode == "file")

    def _sync_enabled(self, checked: bool) -> None:
        for w in (
            self.label_edit,
            self.mode_combo,
            self.cam_combo,
            self.url_edit,
            self.url_preset_btn,
            self.file_edit,
            self.browse_btn,
        ):
            w.setEnabled(bool(checked))

    def to_config(
        self,
        res_w: int,
        res_h: int,
        fps: int,
        buf_sec: float,
        buf_mb: int,
        buf_mode: str,
        prev_offset: int = 0,
    ) -> CameraSlotConfig:
        mode = str(self.mode_combo.currentData() or "camera")
        return CameraSlotConfig(
            slot_id=self.slot_id,
            enabled=self.enable_chk.isChecked(),
            display_name=self.label_edit.text().strip() or DEFAULT_SLOT_LABELS[self.slot_id],
            sync_offset_frames=prev_offset,
            source=SourceConfig(
                mode=mode,
                camera_index=self.selected_camera_index(),
                camera_name=self.selected_camera_name() if mode == "camera" else "",
                camera_backend="auto",
                stream_url=self.url_edit.text().strip(),
                file_path=self.file_edit.text().strip(),
                requested_width=int(res_w),
                requested_height=int(res_h),
                requested_fps=int(fps),
                buffer_seconds=float(buf_sec),
                max_buffer_mb=int(buf_mb),
                buffer_mode=buf_mode,
                jpeg_quality=88,
                auto_reconnect=True,
            ),
        )


class SourceDialog(QDialog):
    """4-camera setup dialog with 1-click Auto-Assign for Iriun Webcam #1-#4."""

    def __init__(
        self,
        slots: list[CameraSlotConfig],
        recent_urls: list[str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connect Cameras (Up to 4 — Iriun / USB / Wi-Fi / Files)")
        self.setMinimumWidth(680)
        self._initial_slots = deepcopy(slots)
        self._recent_urls = list(recent_urls or [])
        self._cameras: list[CameraDevice] = enumerate_cameras()
        self._result_slots: list[CameraSlotConfig] = deepcopy(slots)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # Quick action header
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.detected_label = QLabel()
        self.detected_label.setObjectName("muted")
        hdr.addWidget(self.detected_label, 1)

        self.auto_iriun_btn = QPushButton("Auto-Assign Iriun Cams")
        self.auto_iriun_btn.setObjectName("btnPrimary")
        self.auto_iriun_btn.setToolTip("Automatically map all detected Iriun Webcam devices to CAM 1–4")
        self.auto_iriun_btn.clicked.connect(self._auto_assign_iriun)
        hdr.addWidget(self.auto_iriun_btn)

        scan_btn = QPushButton("Rescan")
        scan_btn.clicked.connect(self._rescan_cameras)
        hdr.addWidget(scan_btn)
        layout.addLayout(hdr)

        # 4 Slot rows
        self.slot_rows: list[_SlotRowWidget] = []
        for slot in self._initial_slots[:MAX_CAMERA_SLOTS]:
            row = _SlotRowWidget(slot, self._cameras, self._recent_urls, parent=self)
            self.slot_rows.append(row)
            layout.addWidget(row)

        # Shared stream & buffer settings
        shared_box = QGroupBox("Shared Camera && Rolling Buffer Settings")
        sh = QHBoxLayout(shared_box)
        sh.setSpacing(8)

        base_src = self._initial_slots[0].source if self._initial_slots else SourceConfig()

        sh.addWidget(QLabel("Res:"))
        self.res_combo = QComboBox()
        self.res_combo.addItem("1280 × 720 (Recommended)", (1280, 720))
        self.res_combo.addItem("1920 × 1080 (Full HD)", (1920, 1080))
        self.res_combo.addItem("640 × 480 (Fastest)", (640, 480))
        self.res_combo.addItem("Camera Default", (0, 0))
        cur_res = (base_src.requested_width, base_src.requested_height)
        for i in range(self.res_combo.count()):
            if self.res_combo.itemData(i) == cur_res:
                self.res_combo.setCurrentIndex(i)
                break
        sh.addWidget(self.res_combo)

        sh.addWidget(QLabel("FPS:"))
        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(15, 240)
        self.fps_spin.setValue(base_src.requested_fps or 30)
        sh.addWidget(self.fps_spin)

        sh.addWidget(QLabel("Buffer:"))
        self.buf_sec_spin = QDoubleSpinBox()
        self.buf_sec_spin.setRange(2.0, 20.0)
        self.buf_sec_spin.setSuffix(" s")
        self.buf_sec_spin.setValue(base_src.buffer_seconds)
        sh.addWidget(self.buf_sec_spin)

        self.buf_mb_spin = QSpinBox()
        self.buf_mb_spin.setRange(64, 1024)
        self.buf_mb_spin.setSuffix(" MB/cam")
        self.buf_mb_spin.setValue(base_src.max_buffer_mb)
        sh.addWidget(self.buf_mb_spin)

        self.buf_mode_combo = QComboBox()
        self.buf_mode_combo.addItem("JPEG", "jpeg")
        self.buf_mode_combo.addItem("Raw", "raw")
        self.buf_mode_combo.setCurrentIndex(0 if base_src.buffer_mode == "jpeg" else 1)
        sh.addWidget(self.buf_mode_combo)
        layout.addWidget(shared_box)

        ips = get_local_ip_addresses()
        ip_text = ", ".join(ips) if ips else "Not detected"
        tip = QLabel(
            f"Laptop IP (Wi-Fi / Hotspot): {ip_text}  ·  "
            "For 4× Iriun phones over Wi-Fi, set each phone app to 720p for smooth low-latency video."
        )
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        tip.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(tip)

        # Dialog buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        connect_btn = QPushButton("Connect Enabled Cameras")
        connect_btn.setObjectName("btnPrimary")
        connect_btn.setDefault(True)
        connect_btn.clicked.connect(self._on_accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(connect_btn)
        layout.addLayout(btn_row)

        self._update_detected_label()

    def _update_detected_label(self) -> None:
        iriun_count = sum(1 for c in self._cameras if "iriun" in c.name.lower())
        self.detected_label.setText(
            f"Detected {len(self._cameras)} camera(s) ({iriun_count} Iriun virtual cam(s))."
        )
        self.auto_iriun_btn.setEnabled(iriun_count > 0)

    def _rescan_cameras(self) -> None:
        self._cameras = enumerate_cameras()
        for row in self.slot_rows:
            row.populate_cameras(self._cameras)
        self._update_detected_label()

    def _auto_assign_iriun(self) -> None:
        iriun_cams = [c for c in self._cameras if "iriun" in c.name.lower()]
        if not iriun_cams:
            return
        # Ensure natural order: "Iriun Webcam", "#2", "#3", "#4"
        def _sort_key(cam: CameraDevice) -> tuple[int, str]:
            name = cam.name.lower()
            if "#" in name:
                tail = name.split("#")[-1].strip()
                if tail.isdigit():
                    return (int(tail), name)
            return (1, name)

        iriun_cams.sort(key=_sort_key)
        for i, row in enumerate(self.slot_rows):
            if i < len(iriun_cams):
                row.set_camera_choice(iriun_cams[i], label=row.label_edit.text().strip() or DEFAULT_SLOT_LABELS[i])
            else:
                row.enable_chk.setChecked(False)

    def _on_accept(self) -> None:
        res_w, res_h = self.res_combo.currentData() or (1280, 720)
        fps = int(self.fps_spin.value())
        buf_sec = float(self.buf_sec_spin.value())
        buf_mb = int(self.buf_mb_spin.value())
        buf_mode = str(self.buf_mode_combo.currentData() or "jpeg")

        out: list[CameraSlotConfig] = []
        for idx, row in enumerate(self.slot_rows):
            prev_offset = self._initial_slots[idx].sync_offset_frames if idx < len(self._initial_slots) else 0
            out.append(row.to_config(res_w, res_h, fps, buf_sec, buf_mb, buf_mode, prev_offset=prev_offset))
        self._result_slots = out
        self.accept()

    def selected_slots(self) -> list[CameraSlotConfig]:
        return self._result_slots
