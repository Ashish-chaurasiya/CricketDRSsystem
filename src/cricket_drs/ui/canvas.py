"""Interactive video canvas with smooth cursor-anchored zoom/pan and DRS overlays."""

from __future__ import annotations

import math

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..config import LineStyleConfig
from ..geometry import LineCalibration, Point2D


def bgr_to_qimage(frame_bgr: np.ndarray) -> QImage:
    """Convert an OpenCV BGR ndarray into a Qt QImage sharing memory safely via copy."""
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    return QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()


class VideoCanvas(QWidget):
    """High-responsiveness video surface supporting zoom, pan, calibration, and markers."""

    zoom_changed = Signal(float)
    line_calibrated = Signal(object)  # LineCalibration
    bounce_marked = Signal(object)  # Point2D in native image coords
    calibration_progress = Signal(str)
    slot_clicked = Signal(int)
    slot_double_clicked = Signal(int)

    def __init__(self, slot_id: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.slot_id = int(slot_id)
        self.setMinimumSize(220, 140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setStyleSheet("background-color: #07090d;")

        self._qimage: QImage | None = None
        self._frame_size: tuple[int, int] = (0, 0)

        # Zoom/pan state (pan is offset in widget pixels relative to centered fit image)
        self._zoom: float = 1.0
        self._min_zoom: float = 1.0
        self._max_zoom: float = 14.0
        self._pan: QPointF = QPointF(0.0, 0.0)
        self._is_panning: bool = False
        self._last_mouse_pos: QPointF = QPointF()

        # Overlays
        self._line: LineCalibration | None = None
        self._line_style: LineStyleConfig = LineStyleConfig()
        self._bounce_point: Point2D | None = None
        self._decision_banner: str | None = None
        self._hud_left: str = ""
        self._hud_right: str = ""
        self._slot_badge: str = ""
        self._slot_dot_color: QColor | None = None
        self._selected: bool = False
        self._show_selection_border: bool = False
        self._placeholder_title: str = "No Camera Connected"
        self._placeholder_hint: str = (
            "Click 'Source' to connect your Android phone via USB webcam app (Iriun / DroidCam), "
            "Wi-Fi / Hotspot URL (IP Webcam / RTSP), or open a video file."
        )

        # Interactive tool modes: "view" | "calibrate" | "mark_bounce"
        self._tool_mode: str = "view"
        self._calib_pt1: Point2D | None = None
        self._hover_img_pt: Point2D | None = None
        self._current_frame_index: int = -1

    # --- Public state API ---

    def set_frame(self, frame_bgr: np.ndarray | None, frame_index: int = -1) -> None:
        self._current_frame_index = frame_index
        if frame_bgr is None:
            self._qimage = None
            self._frame_size = (0, 0)
        else:
            self._qimage = bgr_to_qimage(frame_bgr)
            self._frame_size = (self._qimage.width(), self._qimage.height())
        self.update()

    def set_line(self, line: LineCalibration | None) -> None:
        self._line = line
        self.update()

    def set_line_style(self, style: LineStyleConfig) -> None:
        self._line_style = style
        self.update()

    def set_bounce_point(self, pt: Point2D | None) -> None:
        self._bounce_point = pt
        self.update()

    def set_decision_banner(self, text: str | None) -> None:
        self._decision_banner = text
        self.update()

    def set_hud(self, left: str = "", right: str = "") -> None:
        self._hud_left = left
        self._hud_right = right
        self.update()

    def set_slot_badge(self, text: str, dot_color: QColor | None = None) -> None:
        self._slot_badge = text
        self._slot_dot_color = dot_color
        self.update()

    def set_selected(self, selected: bool, show_border: bool = True) -> None:
        self._selected = bool(selected)
        self._show_selection_border = bool(show_border)
        self.update()

    def set_placeholder(self, title: str, hint: str) -> None:
        self._placeholder_title = title
        self._placeholder_hint = hint
        self.update()

    def set_tool_mode(self, mode: str) -> None:
        self._tool_mode = mode if mode in ("view", "calibrate", "mark_bounce") else "view"
        if self._tool_mode != "calibrate":
            self._calib_pt1 = None
        if self._tool_mode in ("calibrate", "mark_bounce"):
            self.setCursor(Qt.CursorShape.CrossCursor)
            if self._tool_mode == "calibrate":
                self.calibration_progress.emit("Click Point 1 on the pitch no-ball line.")
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor if self._zoom <= 1.01 else Qt.CursorShape.OpenHandCursor)
        self.update()

    def zoom_factor(self) -> float:
        return self._zoom

    def reset_view(self) -> None:
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self.zoom_changed.emit(self._zoom)
        if self._tool_mode == "view":
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def zoom_to_point(self, img_pt: Point2D, factor: float = 3.0) -> None:
        self._zoom = max(self._min_zoom, min(self._max_zoom, factor))
        fit_rect = self._fit_rect()
        if fit_rect.width() > 0 and fit_rect.height() > 0 and self._frame_size[0] > 0:
            iw, ih = self._frame_size
            nx = img_pt.x / iw - 0.5
            ny = img_pt.y / ih - 0.5
            self._pan = QPointF(-nx * fit_rect.width() * self._zoom, -ny * fit_rect.height() * self._zoom)
            self._clamp_pan(fit_rect)
        self.zoom_changed.emit(self._zoom)
        self.update()

    # --- Coordinate transforms ---

    def _fit_rect(self) -> QRectF:
        iw, ih = self._frame_size
        ww, wh = float(self.width()), float(self.height())
        if iw <= 0 or ih <= 0 or ww <= 0 or wh <= 0:
            return QRectF()
        scale = min(ww / iw, wh / ih)
        rw = iw * scale
        rh = ih * scale
        rx = (ww - rw) * 0.5
        ry = (wh - rh) * 0.5
        return QRectF(rx, ry, rw, rh)

    def _display_rect(self) -> QRectF:
        fit = self._fit_rect()
        if fit.isEmpty():
            return fit
        cx = self.width() * 0.5 + self._pan.x()
        cy = self.height() * 0.5 + self._pan.y()
        dw = fit.width() * self._zoom
        dh = fit.height() * self._zoom
        return QRectF(cx - dw * 0.5, cy - dh * 0.5, dw, dh)

    def _clamp_pan(self, fit: QRectF | None = None) -> None:
        fit = self._fit_rect() if fit is None else fit
        if fit.isEmpty():
            self._pan = QPointF(0.0, 0.0)
            return
        max_dx = max(0.0, (fit.width() * self._zoom - self.width() * 0.25) * 0.5)
        max_dy = max(0.0, (fit.height() * self._zoom - self.height() * 0.25) * 0.5)
        if self._zoom <= 1.001:
            self._pan = QPointF(0.0, 0.0)
        else:
            px = max(-max_dx, min(max_dx, self._pan.x()))
            py = max(-max_dy, min(max_dy, self._pan.y()))
            self._pan = QPointF(px, py)

    def _img_to_widget(self, pt: Point2D, disp: QRectF | None = None) -> QPointF:
        disp = self._display_rect() if disp is None else disp
        iw, ih = self._frame_size
        if disp.isEmpty() or iw <= 0 or ih <= 0:
            return QPointF()
        return QPointF(
            disp.left() + (pt.x / iw) * disp.width(),
            disp.top() + (pt.y / ih) * disp.height(),
        )

    def _widget_to_img(self, wpt: QPointF) -> Point2D | None:
        disp = self._display_rect()
        iw, ih = self._frame_size
        if disp.isEmpty() or iw <= 0 or ih <= 0:
            return None
        ix = ((wpt.x() - disp.left()) / disp.width()) * iw
        iy = ((wpt.y() - disp.top()) / disp.height()) * ih
        return Point2D(ix, iy)

    # --- Mouse events ---

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._qimage is None:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        pos = event.position()
        before_img = self._widget_to_img(pos)
        step = 1.18 if delta > 0 else 1.0 / 1.18
        new_zoom = max(self._min_zoom, min(self._max_zoom, self._zoom * step))
        if abs(new_zoom - self._zoom) < 1e-4:
            return
        self._zoom = new_zoom
        if self._zoom <= 1.01:
            self._zoom = 1.0
            self._pan = QPointF(0.0, 0.0)
        elif before_img is not None:
            # Keep the image pixel under the cursor anchored smoothly during zoom
            fit = self._fit_rect()
            iw, ih = self._frame_size
            dw = fit.width() * self._zoom
            dh = fit.height() * self._zoom
            desired_left = pos.x() - (before_img.x / iw) * dw
            desired_top = pos.y() - (before_img.y / ih) * dh
            cx = desired_left + dw * 0.5
            cy = desired_top + dh * 0.5
            self._pan = QPointF(cx - self.width() * 0.5, cy - self.height() * 0.5)
            self._clamp_pan(fit)
        self.zoom_changed.emit(self._zoom)
        if self._tool_mode == "view":
            self.setCursor(Qt.CursorShape.ArrowCursor if self._zoom <= 1.01 else Qt.CursorShape.OpenHandCursor)
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._tool_mode == "view":
            self.slot_double_clicked.emit(self.slot_id)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.slot_clicked.emit(self.slot_id)
        if self._qimage is None:
            return
        pos = event.position()

        # Middle button always pans
        if event.button() == Qt.MouseButton.MiddleButton:
            self._is_panning = True
            self._last_mouse_pos = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        # Right-click places/updates bounce marker directly for ultra-fast review
        if event.button() == Qt.MouseButton.RightButton:
            img_pt = self._widget_to_img(pos)
            if img_pt is not None:
                self._bounce_point = img_pt
                self.bounce_marked.emit(img_pt)
                self.update()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._tool_mode == "calibrate":
                img_pt = self._widget_to_img(pos)
                if img_pt is None:
                    return
                if self._calib_pt1 is None:
                    self._calib_pt1 = img_pt
                    self.calibration_progress.emit("Click Point 2 further along the no-ball line.")
                    self.update()
                else:
                    dist = math.hypot(img_pt.x - self._calib_pt1.x, img_pt.y - self._calib_pt1.y)
                    if dist < 5.0:
                        self.calibration_progress.emit("Points too close — click farther along the line.")
                        return
                    iw, ih = self._frame_size
                    side = self._line.no_ball_side if self._line else -1
                    new_line = LineCalibration.from_pixels(
                        self._calib_pt1.x,
                        self._calib_pt1.y,
                        img_pt.x,
                        img_pt.y,
                        iw,
                        ih,
                        no_ball_side=side,
                    )
                    self._calib_pt1 = None
                    self._line = new_line
                    self.set_tool_mode("view")
                    self.line_calibrated.emit(new_line)
                    self.calibration_progress.emit("No-ball line locked. Use 'Flip Sides' if needed.")
                    self.update()
                return

            if self._tool_mode == "mark_bounce":
                img_pt = self._widget_to_img(pos)
                if img_pt is not None:
                    self._bounce_point = img_pt
                    self.bounce_marked.emit(img_pt)
                    self.update()
                return

            # In view mode, left-drag pans when zoomed in
            if self._zoom > 1.01:
                self._is_panning = True
                self._last_mouse_pos = pos
                self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._is_panning:
            delta = pos - self._last_mouse_pos
            self._last_mouse_pos = pos
            self._pan += delta
            self._clamp_pan()
            self.update()
            return
        if self._tool_mode == "calibrate" and self._calib_pt1 is not None:
            self._hover_img_pt = self._widget_to_img(pos)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._is_panning:
            self._is_panning = False
            if self._tool_mode == "view":
                self.setCursor(Qt.CursorShape.ArrowCursor if self._zoom <= 1.01 else Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.CrossCursor)

    # --- Painting ---

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self._zoom < 3.5)

        painter.fillRect(self.rect(), QColor("#07090d"))

        if self._qimage is None:
            self._draw_placeholder(painter)
            self._draw_slot_badge(painter)
            self._draw_selection_border(painter)
            return

        disp = self._display_rect()
        painter.drawImage(disp, self._qimage)

        iw, ih = self._frame_size
        if iw > 0 and ih > 0:
            painter.save()
            painter.setClipRect(disp)
            self._draw_calibrated_line(painter, disp, iw, ih)
            self._draw_calibration_preview(painter, disp)
            if self._bounce_point is not None:
                self._draw_bounce_marker(painter, disp, iw, ih)
            painter.restore()

        self._draw_slot_badge(painter)
        self._draw_hud(painter)
        if self._decision_banner:
            self._draw_decision_banner(painter, self._decision_banner)
        self._draw_selection_border(painter)

    def _draw_slot_badge(self, painter: QPainter) -> None:
        if not self._slot_badge:
            return
        font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(self._slot_badge)
        dot_pad = 14 if self._slot_dot_color is not None else 0
        rect = QRectF(10, 10, tw + 16 + dot_pad, 24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(10, 14, 20, 205))
        painter.drawRoundedRect(rect, 5, 5)
        text_left = rect.left() + 8
        if self._slot_dot_color is not None:
            painter.setBrush(self._slot_dot_color)
            painter.drawEllipse(QPointF(rect.left() + 12, rect.center().y()), 4.0, 4.0)
            text_left += dot_pad
        painter.setPen(QColor("#f1f5f9"))
        painter.drawText(
            QRectF(text_left, rect.top(), tw + 4, rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._slot_badge,
        )

    def _draw_selection_border(self, painter: QPainter) -> None:
        if not self._show_selection_border:
            return
        if self._selected:
            painter.setPen(QPen(QColor("#38bdf8"), 2.5))
        else:
            painter.setPen(QPen(QColor("#1f2937"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.rect().adjusted(1, 1, -2, -2))

    def _draw_placeholder(self, painter: QPainter) -> None:
        rect = self.rect().adjusted(40, 40, -40, -40)
        painter.setPen(QPen(QColor("#243041"), 2, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(rect, 14, 14)

        title_font = QFont("Segoe UI", 16, QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor("#e2e8f0"))
        painter.drawText(
            rect.adjusted(20, -30, -20, -30),
            Qt.AlignmentFlag.AlignCenter,
            self._placeholder_title,
        )

        hint_font = QFont("Segoe UI", 11)
        painter.setFont(hint_font)
        painter.setPen(QColor("#8b9bb0"))
        painter.drawText(
            rect.adjusted(50, 42, -50, 0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            self._placeholder_hint,
        )

    def _draw_calibrated_line(self, painter: QPainter, disp: QRectF, iw: int, ih: int) -> None:
        line = self._line
        if line is None or not line.is_valid():
            return
        style = self._line_style
        a_img, b_img = line.extended_segment_px(iw, ih)
        a_w = self._img_to_widget(a_img, disp)
        b_w = self._img_to_widget(b_img, disp)

        # Optional translucent side tint
        if style.show_side_tint:
            nb_n = line.unit_normal_px(iw, ih, line.no_ball_side)
            lg_n = line.unit_normal_px(iw, ih, -line.no_ball_side)
            far = max(iw, ih) * 1.5
            nb_poly = QPolygonF(
                [
                    a_w,
                    b_w,
                    self._img_to_widget(Point2D(b_img.x + nb_n.x * far, b_img.y + nb_n.y * far), disp),
                    self._img_to_widget(Point2D(a_img.x + nb_n.x * far, a_img.y + nb_n.y * far), disp),
                ]
            )
            lg_poly = QPolygonF(
                [
                    a_w,
                    b_w,
                    self._img_to_widget(Point2D(b_img.x + lg_n.x * far, b_img.y + lg_n.y * far), disp),
                    self._img_to_widget(Point2D(a_img.x + lg_n.x * far, a_img.y + lg_n.y * far), disp),
                ]
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(239, 68, 68, 28))
            painter.drawPolygon(nb_poly)
            painter.setBrush(QColor(34, 197, 94, 24))
            painter.drawPolygon(lg_poly)

        # Subtle dark backing stroke for contrast on white/painted pitch lines
        opacity = max(0.15, min(1.0, float(style.opacity)))
        back_color = QColor(0, 0, 0, int(140 * opacity))
        pen_back = QPen(back_color, style.thickness + 2)
        painter.setPen(pen_back)
        painter.drawLine(a_w, b_w)

        line_color = QColor(style.color_hex)
        line_color.setAlpha(int(255 * opacity))
        pen_line = QPen(line_color, max(1, style.thickness))
        painter.setPen(pen_line)
        painter.drawLine(a_w, b_w)

        # Perpendicular tolerance / alignment ticks
        p1, p2 = line.pixel_endpoints(iw, ih)
        p1_w = self._img_to_widget(p1, disp)
        p2_w = self._img_to_widget(p2, disp)
        if style.show_grid_ticks:
            nb_n = line.unit_normal_px(iw, ih, line.no_ball_side)
            tick_pen = QPen(line_color, 1, Qt.PenStyle.DashLine)
            painter.setPen(tick_pen)
            for t in (0.0, 0.5, 1.0):
                base = Point2D(p1.x + (p2.x - p1.x) * t, p1.y + (p2.y - p1.y) * t)
                t_a = self._img_to_widget(Point2D(base.x - nb_n.x * 16, base.y - nb_n.y * 16), disp)
                t_b = self._img_to_widget(Point2D(base.x + nb_n.x * 16, base.y + nb_n.y * 16), disp)
                painter.drawLine(t_a, t_b)

        # Anchor handles
        painter.setBrush(line_color)
        painter.setPen(QPen(QColor("#000000"), 1.5))
        painter.drawEllipse(p1_w, 4.5, 4.5)
        painter.drawEllipse(p2_w, 4.5, 4.5)

        if style.show_labels:
            mid = Point2D((p1.x + p2.x) * 0.5, (p1.y + p2.y) * 0.5)
            nb_n = line.unit_normal_px(iw, ih, line.no_ball_side)
            lg_n = line.unit_normal_px(iw, ih, -line.no_ball_side)
            offset_px = max(46.0, min(iw, ih) * 0.08)
            nb_pos = self._img_to_widget(Point2D(mid.x + nb_n.x * offset_px, mid.y + nb_n.y * offset_px), disp)
            lg_pos = self._img_to_widget(Point2D(mid.x + lg_n.x * offset_px, mid.y + lg_n.y * offset_px), disp)
            self._draw_side_badge(painter, nb_pos, "NO BALL", QColor(185, 28, 28, 210))
            self._draw_side_badge(painter, lg_pos, "LEGAL", QColor(21, 128, 61, 210))

    def _draw_side_badge(self, painter: QPainter, center: QPointF, text: str, bg: QColor) -> None:
        font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        th = fm.height()
        rect = QRectF(center.x() - tw * 0.5 - 8, center.y() - th * 0.5 - 3, tw + 16, th + 6)
        # Keep inside canvas and clear of top decision banner
        min_top = 80.0 if self._decision_banner else 44.0
        rect.moveLeft(max(8.0, min(self.width() - rect.width() - 8.0, rect.left())))
        rect.moveTop(max(min_top, min(self.height() - rect.height() - 42.0, rect.top())))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_calibration_preview(self, painter: QPainter, disp: QRectF) -> None:
        if self._tool_mode != "calibrate" or self._calib_pt1 is None:
            return
        p1_w = self._img_to_widget(self._calib_pt1, disp)
        painter.setBrush(QColor("#38bdf8"))
        painter.setPen(QPen(QColor("#0b0e13"), 1.5))
        painter.drawEllipse(p1_w, 6, 6)
        if self._hover_img_pt is not None:
            p2_w = self._img_to_widget(self._hover_img_pt, disp)
            painter.setPen(QPen(QColor("#38bdf8"), 2, Qt.PenStyle.DashLine))
            painter.drawLine(p1_w, p2_w)
            painter.drawEllipse(p2_w, 4, 4)

    def _draw_bounce_marker(self, painter: QPainter, disp: QRectF, iw: int, ih: int) -> None:
        pt = self._bounce_point
        if pt is None:
            return
        bp = self._img_to_widget(pt, disp)

        verdict_text = ""
        marker_color = QColor("#facc15")
        if self._line is not None and self._line.is_valid():
            cls = self._line.classify_point(pt.x, pt.y, iw, ih, self._line_style.tolerance_px)
            closest_w = self._img_to_widget(cls.closest_point, disp)
            if cls.verdict == "NO BALL":
                marker_color = QColor("#ef4444")
            elif cls.verdict == "LEGAL":
                marker_color = QColor("#22c55e")
            else:
                marker_color = QColor("#facc15")
            painter.setPen(QPen(marker_color, 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(bp, closest_w)
            verdict_text = f"{cls.verdict}  ({abs(cls.signed_distance_px):.1f} px)"

        # Crisp crosshair
        painter.setPen(QPen(QColor("#000000"), 4))
        painter.drawEllipse(bp, 13, 13)
        painter.setPen(QPen(marker_color, 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(bp, 13, 13)
        painter.drawLine(bp + QPointF(-20, 0), bp + QPointF(-6, 0))
        painter.drawLine(bp + QPointF(6, 0), bp + QPointF(20, 0))
        painter.drawLine(bp + QPointF(0, -20), bp + QPointF(0, -6))
        painter.drawLine(bp + QPointF(0, 6), bp + QPointF(0, 20))
        painter.setBrush(marker_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(bp, 2.5, 2.5)

        if verdict_text:
            font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            painter.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(verdict_text)
            tag_rect = QRectF(bp.x() + 18, bp.y() - 12, tw + 14, fm.height() + 6)
            if tag_rect.right() > self.width() - 8:
                tag_rect.moveRight(bp.x() - 18)
            painter.setBrush(QColor(15, 20, 28, 225))
            painter.setPen(QPen(marker_color, 1.2))
            painter.drawRoundedRect(tag_rect, 4, 4)
            painter.setPen(marker_color)
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, verdict_text)

    def _draw_hud(self, painter: QPainter) -> None:
        font = QFont("Consolas", 10, QFont.Weight.Bold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        if self._hud_left:
            tw = fm.horizontalAdvance(self._hud_left)
            rect = QRectF(12, self.height() - 34, tw + 16, 24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(10, 14, 20, 195))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QColor("#e2e8f0"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._hud_left)
        if self._hud_right:
            tw = fm.horizontalAdvance(self._hud_right)
            rect = QRectF(self.width() - tw - 28, self.height() - 34, tw + 16, 24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(10, 14, 20, 195))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QColor("#93c5fd"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._hud_right)

    def _draw_decision_banner(self, painter: QPainter, text: str) -> None:
        is_no_ball = "NO" in text.upper()
        bg = QColor(185, 28, 28, 232) if is_no_ball else QColor(21, 128, 61, 232)
        border = QColor("#fca5a5") if is_no_ball else QColor("#86efac")
        compact = self.width() < 640 or self.height() < 380
        banner_w = min(440.0 if not compact else 280.0, self.width() * 0.58)
        banner_h = 50.0 if not compact else 36.0
        top_y = 14.0 if not compact else 38.0
        rect = QRectF((self.width() - banner_w) * 0.5, top_y, banner_w, banner_h)
        painter.setPen(QPen(border, 2))
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 9, 9)
        font = QFont("Segoe UI", 20 if not compact else 14, QFont.Weight.Black)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text.upper())
