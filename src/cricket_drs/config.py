"""Configuration and persistent settings management (supports up to 4 camera slots)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path("settings.json")
DEFAULT_EXPORT_DIR = Path("exports")
MAX_CAMERA_SLOTS = 4

DEFAULT_SLOT_LABELS: tuple[str, ...] = (
    "No-Ball Line",
    "Bowler Crease",
    "Front / Umpire",
    "Wicket / Run-Out",
)

# Ordered playback speeds (bound to keys 1..5)
PLAYBACK_SPEEDS: tuple[float, ...] = (1.0, 0.5, 0.25, 0.1, 0.05)


@dataclass
class SourceConfig:
    """Video capture source definition for one camera slot."""

    mode: str = "camera"  # "camera" | "url" | "file"
    camera_index: int = 0
    camera_name: str = ""  # Exact OS friendly name (e.g. "Iriun Webcam #2")
    camera_backend: str = "auto"  # "auto" | "dshow" | "msmf"
    stream_url: str = ""
    file_path: str = ""
    requested_width: int = 1280
    requested_height: int = 720
    requested_fps: int = 30
    buffer_seconds: float = 6.0
    max_buffer_mb: int = 256
    buffer_mode: str = "jpeg"  # "jpeg" | "raw"
    jpeg_quality: int = 88
    auto_reconnect: bool = True

    def label(self) -> str:
        if self.mode == "camera":
            if self.camera_name:
                return self.camera_name
            return f"Camera #{self.camera_index}"
        if self.mode == "url":
            return self.stream_url or "Network Stream"
        if self.mode == "file":
            return Path(self.file_path).name if self.file_path else "Video File"
        return "Unknown Source"

    def key(self) -> str:
        """Stable key used to persist per-camera line calibrations."""
        if self.mode == "camera":
            if self.camera_name.strip():
                return f"camera_name:{self.camera_name.strip().lower()}"
            return f"camera:{self.camera_index}"
        if self.mode == "url":
            return f"url:{self.stream_url.strip()}"
        if self.mode == "file":
            return f"file:{Path(self.file_path).name}"
        return "default"


@dataclass
class CameraSlotConfig:
    """Configuration for one of the 4 camera slots (CAM 1..CAM 4)."""

    slot_id: int = 0
    enabled: bool = False
    display_name: str = "No-Ball Line"
    sync_offset_frames: int = 0
    source: SourceConfig = field(default_factory=SourceConfig)

    def short_title(self) -> str:
        label = self.display_name.strip()
        if label:
            return f"CAM {self.slot_id + 1} · {label}"
        return f"CAM {self.slot_id + 1}"


def default_slots() -> list[CameraSlotConfig]:
    """Build 4 default slots with slot 0 enabled."""
    slots: list[CameraSlotConfig] = []
    for i in range(MAX_CAMERA_SLOTS):
        slots.append(
            CameraSlotConfig(
                slot_id=i,
                enabled=(i == 0),
                display_name=DEFAULT_SLOT_LABELS[i],
                sync_offset_frames=0,
                source=SourceConfig(camera_index=i),
            )
        )
    return slots


@dataclass
class LineStyleConfig:
    """Visual styling for the calibrated no-ball line overlay."""

    color_hex: str = "#FFEA00"
    thickness: int = 3
    opacity: float = 0.92
    show_labels: bool = True
    show_side_tint: bool = False
    show_grid_ticks: bool = True
    tolerance_px: float = 2.0


@dataclass
class LineCalibrationData:
    """Normalized [0..1] endpoints of the no-ball line so it survives resolution changes."""

    x1: float
    y1: float
    x2: float
    y2: float
    no_ball_side: int = -1  # sign of cross product ((p2-p1) x (pt-p1)) considered NO BALL


@dataclass
class AppSettings:
    """Top-level persistent application settings."""

    source: SourceConfig = field(default_factory=SourceConfig)  # kept for legacy callers
    slots: list[CameraSlotConfig] = field(default_factory=default_slots)
    line_style: LineStyleConfig = field(default_factory=LineStyleConfig)
    calibrations: dict[str, dict[str, Any]] = field(default_factory=dict)
    export_dir: str = str(DEFAULT_EXPORT_DIR)
    auto_save_snapshot_on_decision: bool = True
    auto_save_all_cameras_on_decision: bool = False
    auto_save_clip_on_decision: bool = False
    sound_enabled: bool = True
    loop_playback: bool = True
    layout_mode: str = "quad"  # "focus" (1) | "dual" (2) | "quad" (4)
    dual_slots: list[int] = field(default_factory=lambda: [0, 1])
    recent_urls: list[str] = field(default_factory=list)

    def ensure_slots(self) -> list[CameraSlotConfig]:
        """Guarantee exactly MAX_CAMERA_SLOTS ordered slots."""
        by_id = {s.slot_id: s for s in self.slots if 0 <= s.slot_id < MAX_CAMERA_SLOTS}
        result: list[CameraSlotConfig] = []
        for i in range(MAX_CAMERA_SLOTS):
            if i in by_id:
                result.append(by_id[i])
            else:
                result.append(
                    CameraSlotConfig(
                        slot_id=i,
                        enabled=(i == 0 and not by_id),
                        display_name=DEFAULT_SLOT_LABELS[i],
                        sync_offset_frames=0,
                        source=SourceConfig(camera_index=i),
                    )
                )
        self.slots = result
        return self.slots

    def get_slot(self, slot_id: int) -> CameraSlotConfig:
        slots = self.ensure_slots()
        return slots[max(0, min(MAX_CAMERA_SLOTS - 1, int(slot_id)))]

    def get_calibration(self, source_key: str) -> LineCalibrationData | None:
        raw = self.calibrations.get(source_key)
        if not raw:
            return None
        try:
            return LineCalibrationData(
                x1=float(raw["x1"]),
                y1=float(raw["y1"]),
                x2=float(raw["x2"]),
                y2=float(raw["y2"]),
                no_ball_side=int(raw.get("no_ball_side", -1)),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def set_calibration(self, source_key: str, cal: LineCalibrationData | None) -> None:
        if cal is None:
            self.calibrations.pop(source_key, None)
            if self.calibrations.get("default") is not None and source_key == "default":
                self.calibrations.pop("default", None)
            return
        self.calibrations[source_key] = asdict(cal)

    def add_recent_url(self, url: str) -> None:
        cleaned = url.strip()
        if not cleaned:
            return
        items = [u for u in self.recent_urls if u != cleaned]
        items.insert(0, cleaned)
        self.recent_urls = items[:8]


def _merge_dataclass(cls: type, data: dict[str, Any] | None):
    if not isinstance(data, dict):
        return cls()
    valid_fields = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
    filtered = {k: v for k, v in data.items() if k in valid_fields}
    return cls(**filtered)


def _load_slots(raw_slots: Any, legacy_source: SourceConfig) -> list[CameraSlotConfig]:
    if isinstance(raw_slots, list) and raw_slots:
        parsed: list[CameraSlotConfig] = []
        for idx, item in enumerate(raw_slots[:MAX_CAMERA_SLOTS]):
            if not isinstance(item, dict):
                continue
            slot_id = int(item.get("slot_id", idx))
            if not (0 <= slot_id < MAX_CAMERA_SLOTS):
                continue
            src = _merge_dataclass(SourceConfig, item.get("source"))
            parsed.append(
                CameraSlotConfig(
                    slot_id=slot_id,
                    enabled=bool(item.get("enabled", slot_id == 0)),
                    display_name=str(item.get("display_name", DEFAULT_SLOT_LABELS[slot_id])),
                    sync_offset_frames=int(item.get("sync_offset_frames", 0)),
                    source=src,
                )
            )
        if parsed:
            return parsed
    slots = default_slots()
    slots[0].source = legacy_source
    slots[0].enabled = True
    return slots


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> AppSettings:
    """Load settings from JSON, falling back cleanly to defaults."""
    if not path.exists():
        return AppSettings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppSettings()
        legacy_source = _merge_dataclass(SourceConfig, raw.get("source"))
        slots = _load_slots(raw.get("slots"), legacy_source)
        raw_layout = str(raw.get("layout_mode", "quad"))
        if raw_layout not in ("focus", "dual", "quad"):
            raw_layout = "quad"
        raw_dual = raw.get("dual_slots", [0, 1])
        dual_slots = [int(x) for x in raw_dual if isinstance(x, (int, float)) and 0 <= int(x) < MAX_CAMERA_SLOTS][:2]
        if len(dual_slots) < 2:
            dual_slots = [0, 1]
        settings = AppSettings(
            source=legacy_source,
            slots=slots,
            line_style=_merge_dataclass(LineStyleConfig, raw.get("line_style")),
            calibrations=dict(raw.get("calibrations", {})),
            export_dir=str(raw.get("export_dir", DEFAULT_EXPORT_DIR)),
            auto_save_snapshot_on_decision=bool(raw.get("auto_save_snapshot_on_decision", True)),
            auto_save_all_cameras_on_decision=bool(raw.get("auto_save_all_cameras_on_decision", False)),
            auto_save_clip_on_decision=bool(raw.get("auto_save_clip_on_decision", False)),
            sound_enabled=bool(raw.get("sound_enabled", True)),
            loop_playback=bool(raw.get("loop_playback", True)),
            layout_mode=raw_layout,
            dual_slots=dual_slots,
            recent_urls=[str(u) for u in raw.get("recent_urls", []) if str(u).strip()][:8],
        )
        settings.ensure_slots()
        return settings
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return AppSettings()


def save_settings(settings: AppSettings, path: Path = DEFAULT_CONFIG_PATH) -> bool:
    """Atomically write settings JSON to disk."""
    try:
        settings.ensure_slots()
        settings.source = settings.slots[0].source
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False
