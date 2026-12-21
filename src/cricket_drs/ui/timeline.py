"""Custom frame-accurate replay timeline scrubber with hover thumbnail preview."""

from __future__ import annotations

from collections import OrderedDict

import cv2
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..buffer import ReplayClip
from ..geometry import LineCalibration


def _bgr_to_thumbnail_pixmap(
    frame_bgr,
    max_w: int = 224,
    max_h: int = 126,
    line: LineCalibration | None = None,
    line_color_hex: str = "#FFEA00",
) -> QPixmap:
    h, w = frame_bgr.shape[:2]
    if w <= 0 or h <= 0:
        return QPixmap()
    scale = min(max_w / w, max_h / h)
    tw = max(16, int(round(w * scale)))
    th = max(16, int(round(h * scale)))
    small = cv2.resize(frame_bgr, (tw, th), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    img = QImage(rgb.data, tw, th, tw * 3, QImage.Format.Format_RGB888).copy()
    pix = QPixmap.fromImage(img)

    if line is not None and line.is_valid():
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        a, b = line.extended_segment_px(tw, th)
        painter.setPen(QPen(QColor(0, 0, 0, 170), 3))
        painter.drawLine(QPointF(a.x, a.y), QPointF(b.x, b.y))
        painter.setPen(QPen(QColor(line_color_hex), 1.5))
        painter.drawLine(QPointF(a.x, a.y), QPointF(b.x, b.y))
        painter.end()

    return pix


class _TimelineThumbnailPopup(QWidget):
    """Floating dark card showing frame thumbnail and timestamp above hovered scrubber."""

    def __init__(self, parent=None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            """
            QWidget#thumbCard {
                background-color: #141921;
                border: 1px solid #475569;
                border-radius: 7px;
            }
            QLabel#thumbCaption {
                color: #f8fafc;
                font-family: "Consolas", "Cascadia Mono", monospace;
                font-size: 10.5px;
                font-weight: 700;
                background: transparent;
                padding: 2px 4px;
            }
            """
        )
        self.setObjectName("thumbCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 4)
        layout.setSpacing(3)

        self.img_label = QLabel()
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label.setStyleSheet("background-color: #07090d; border-radius: 4px;")
        layout.addWidget(self.img_label)

        self.caption_label = QLabel("")
        self.caption_label.setObjectName("thumbCaption")
        self.caption_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.caption_label)

    def show_thumbnail(self, pixmap: QPixmap, caption: str, anchor_global: QPoint) -> None:
        self.img_label.setPixmap(pixmap)
        self.img_label.setFixedSize(pixmap.size())
        self.caption_label.setText(caption)
        self.adjustSize()

        x = anchor_global.x() - self.width() // 2
        y = anchor_global.y() - self.height() - 10

        # Clamp within active parent window / screen bounds
        screen = self.screen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = max(geo.left() + 6, min(geo.right() - self.width() - 6, x))
            if y < geo.top() + 6:
                y = anchor_global.y() + 44

        self.move(x, y)
        if not self.isVisible():
            self.show()


class ReviewTimeline(QWidget):
    """Exact frame scrubber displaying trim In/Out region, bounce markers, and hover thumbnails."""

    frame_scrubbed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(38)
        self.setMinimumWidth(260)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

        self._total_frames: int = 0
        self._current_frame: int = 0
        self._trim_in: int = 0
        self._trim_out: int = 0
        self._marked_bounce_frame: int | None = None
        self._dragging: bool = False
        self._hover_frame: int | None = None

        # Hover thumbnail state
        self._clip: ReplayClip | None = None
        self._line: LineCalibration | None = None
        self._line_color_hex: str = "#FFEA00"
        self._thumb_cache: OrderedDict[int, QPixmap] = OrderedDict()
        self._thumb_cache_max: int = 120
        self._popup = _TimelineThumbnailPopup(self)

    def set_clip_provider(
        self,
        clip: ReplayClip | None,
        line: LineCalibration | None = None,
        line_color_hex: str = "#FFEA00",
    ) -> None:
        """Bind active ReplayClip and optional calibrated line for hover thumbnail previews."""
        self._clip = clip
        self._line = line
        self._line_color_hex = line_color_hex or "#FFEA00"
        self._thumb_cache.clear()
        if clip is None:
            self._hover_frame = None
            self._popup.hide()

    def set_line_overlay(self, line: LineCalibration | None, line_color_hex: str = "#FFEA00") -> None:
        """Refresh the line drawn inside hover thumbnails without changing the bound clip."""
        self._line = line
        self._line_color_hex = line_color_hex or "#FFEA00"
        self._thumb_cache.clear()

    def get_thumbnail_pixmap(self, idx: int) -> QPixmap | None:
        """Return cached scaled QPixmap thumbnail for frame ``idx`` (used by hover popup & tests)."""
        clip = self._clip
        if clip is None or clip.frame_count <= 0:
            return None
        safe_idx = max(0, min(clip.frame_count - 1, int(idx)))
        cached = self._thumb_cache.get(safe_idx)
        if cached is not None:
            self._thumb_cache.move_to_end(safe_idx)
            return cached
        frame = clip.get_frame(safe_idx)
        if frame is None:
            return None
        pix = _bgr_to_thumbnail_pixmap(
            frame,
            line=self._line,
            line_color_hex=self._line_color_hex,
        )
        if not pix.isNull():
            self._thumb_cache[safe_idx] = pix
            self._thumb_cache.move_to_end(safe_idx)
            while len(self._thumb_cache) > self._thumb_cache_max:
                self._thumb_cache.popitem(last=False)
        return pix

    def set_range(self, total_frames: int, trim_in: int = 0, trim_out: int | None = None) -> None:
        self._total_frames = max(0, int(total_frames))
        if self._total_frames == 0:
            self._current_frame = 0
            self._trim_in = 0
            self._trim_out = 0
            self._hover_frame = None
            self._popup.hide()
        else:
            self._trim_in = max(0, min(self._total_frames - 1, int(trim_in)))
            out_val = self._total_frames - 1 if trim_out is None else int(trim_out)
            self._trim_out = max(self._trim_in, min(self._total_frames - 1, out_val))
            self._current_frame = max(0, min(self._total_frames - 1, self._current_frame))
        self.update()

    def set_current_frame(self, idx: int) -> None:
        if self._total_frames <= 0:
            self._current_frame = 0
        else:
            self._current_frame = max(0, min(self._total_frames - 1, int(idx)))
        self.update()

    def set_trim(self, trim_in: int, trim_out: int) -> None:
        if self._total_frames <= 0:
            return
        self._trim_in = max(0, min(self._total_frames - 1, int(trim_in)))
        self._trim_out = max(self._trim_in, min(self._total_frames - 1, int(trim_out)))
        self.update()

    def set_marked_bounce_frame(self, marked_bounce_frame: int | None = None) -> None:
        self._marked_bounce_frame = marked_bounce_frame
        self.update()

    def _track_rect(self) -> QRectF:
        return QRectF(12.0, 14.0, max(10.0, self.width() - 24.0), 10.0)

    def _frame_to_x(self, idx: int, track: QRectF) -> float:
        if self._total_frames <= 1:
            return track.left()
        frac = max(0.0, min(1.0, idx / (self._total_frames - 1)))
        return track.left() + frac * track.width()

    def _x_to_frame(self, x: float) -> int:
        track = self._track_rect()
        if self._total_frames <= 1 or track.width() <= 0:
            return 0
        frac = max(0.0, min(1.0, (x - track.left()) / track.width()))
        return int(round(frac * (self._total_frames - 1)))

    def _update_hover_preview(self, local_x: float) -> None:
        if self._total_frames <= 0 or self._clip is None:
            self._hover_frame = None
            self._popup.hide()
            return
        idx = self._x_to_frame(local_x)
        self._hover_frame = idx
        pix = self.get_thumbnail_pixmap(idx)
        if pix is not None and not pix.isNull():
            ts = self._clip.timestamp_of(idx)
            caption = f"Frame {idx + 1} / {self._total_frames}  ·  {ts:.3f}s"
            track = self._track_rect()
            clamped_x = max(track.left(), min(track.right(), local_x))
            anchor_global = self.mapToGlobal(QPoint(int(round(clamped_x)), 0))
            self._popup.show_thumbnail(pix, caption, anchor_global)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._total_frames > 0:
            self._dragging = True
            idx = self._x_to_frame(event.position().x())
            self._current_frame = idx
            self.frame_scrubbed.emit(idx)
            self._update_hover_preview(event.position().x())
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        local_x = event.position().x()
        if self._dragging and self._total_frames > 0:
            idx = self._x_to_frame(local_x)
            if idx != self._current_frame:
                self._current_frame = idx
                self.frame_scrubbed.emit(idx)
        self._update_hover_preview(local_x)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover_frame = None
        self._popup.hide()
        self.update()
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._hover_frame = None
        self._popup.hide()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        track = self._track_rect()

        # Base groove
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#232c3a"))
        p.drawRoundedRect(track, 5, 5)

        if self._total_frames <= 0:
            return

        # Highlight trimmed In -> Out span
        x_in = self._frame_to_x(self._trim_in, track)
        x_out = self._frame_to_x(self._trim_out, track)
        trim_rect = QRectF(x_in, track.top(), max(4.0, x_out - x_in), track.height())
        p.setBrush(QColor(59, 130, 246, 120))
        p.drawRoundedRect(trim_rect, 4, 4)

        # In/Out bracket markers
        p.setPen(QPen(QColor("#60a5fa"), 2))
        p.drawLine(QPointF(x_in, track.top() - 4), QPointF(x_in, track.bottom() + 4))
        p.drawLine(QPointF(x_out, track.top() - 4), QPointF(x_out, track.bottom() + 4))

        # Manual bounce marker tick
        if self._marked_bounce_frame is not None and 0 <= self._marked_bounce_frame < self._total_frames:
            mx = self._frame_to_x(self._marked_bounce_frame, track)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#f43f5e"))
            p.drawEllipse(QPointF(mx, track.bottom() + 6.0), 4.0, 4.0)

        # Subtle frame ticks when clip is short enough
        if 2 <= self._total_frames <= 120:
            p.setPen(QPen(QColor(255, 255, 255, 28), 1))
            for i in range(self._total_frames):
                tx = self._frame_to_x(i, track)
                p.drawLine(QPointF(tx, track.top() + 2), QPointF(tx, track.bottom() - 2))

        # Hover guide line
        if self._hover_frame is not None and 0 <= self._hover_frame < self._total_frames:
            hx = self._frame_to_x(self._hover_frame, track)
            p.setPen(QPen(QColor(255, 255, 255, 145), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(hx, track.top() - 5), QPointF(hx, track.bottom() + 5))

        # Playhead
        px = self._frame_to_x(self._current_frame, track)
        p.setPen(QPen(QColor("#f8fafc"), 2.5))
        p.drawLine(QPointF(px, track.top() - 6), QPointF(px, track.bottom() + 6))
        p.setBrush(QColor("#f59e0b"))
        p.setPen(QPen(QColor("#0b0e13"), 1.5))
        p.drawEllipse(QPointF(px, track.center().y()), 6.5, 6.5)

        # Subtle mini hint at bottom ends
        p.setFont(QFont("Consolas", 8))
        p.setPen(QColor("#64748b"))
        p.drawText(QRectF(12, 26, 120, 12), Qt.AlignmentFlag.AlignLeft, f"IN {self._trim_in + 1}")
        p.drawText(
            QRectF(self.width() - 132, 26, 120, 12),
            Qt.AlignmentFlag.AlignRight,
            f"OUT {self._trim_out + 1}",
        )
