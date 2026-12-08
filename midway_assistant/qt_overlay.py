"""Non-activating Qt windows drawn over the physical game client."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from functools import cache

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .screen import ClientArea, NormalizedRect, _set_thread_dpi, _signature, _user32


INK = QColor("#110e19")
_OUTLINES = {
    "eldritch_only": ("#e05263", "邪异"),
    "eldritch_with_affix": ("#eb8946", "邪+词"),
    "eldritch_with_watched": ("#df73f5", "邪+★"),
    "unwanted_affix": ("#88a4c4", "杂词"),
    "pure": ("#46e6b8", "纯净"),
    "watched_clean": ("#ffd95a", "★优"),
    "missing": ("#52daca", "缺件"),
    "watched_affix": ("#ee72ce", "★词"),
    "limited_watched": ("#ffd95a", "★特惠"),
}
_PRIORITY = {style: rank for rank, style in enumerate(_OUTLINES)}

_WINDOW_EXSTYLE = -20
_EX_LAYERED = 0x00080000
_EX_TRANSPARENT = 0x00000020
_EX_NOACTIVATE = 0x08000000
_EX_TOOLWINDOW = 0x00000080
_EX_APPWINDOW = 0x00040000
_TOPMOST = -1
_NOACTIVATE = 0x0010
_NOOWNERZORDER = 0x0200


@cache
def _window_api():
    user32 = _user32()
    suffix = "LongPtrW" if ctypes.sizeof(ctypes.c_void_p) == 8 else "LongW"
    return (
        _signature(user32, f"GetWindow{suffix}", ctypes.c_ssize_t, wintypes.HWND, ctypes.c_int),
        _signature(user32, f"SetWindow{suffix}", ctypes.c_ssize_t, wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t),
        _signature(user32, "SetWindowPos", wintypes.BOOL, wintypes.HWND, wintypes.HWND, ctypes.c_int,
                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT),
        _signature(user32, "GetWindowRect", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT)),
        _signature(user32, "GetWindow", wintypes.HWND, wintypes.HWND, wintypes.UINT),
    )


def _is_window_above(candidate_hwnd: int, target_hwnd: int) -> bool:
    """Return True when candidate_hwnd sits strictly above target_hwnd in Z-order."""
    if os.name != "nt" or not candidate_hwnd or not target_hwnd or candidate_hwnd == target_hwnd:
        return False
    get_window = _window_api()[4]
    gw_hwndprev = 3
    current = get_window(target_hwnd, gw_hwndprev)
    steps = 0
    while current and steps < 512:
        if current == candidate_hwnd:
            return True
        current = get_window(current, gw_hwndprev)
        steps += 1
    return False


@cache
def _get_dpi_for_window():
    try:
        return _signature(_user32(), "GetDpiForWindow", wintypes.UINT, wintypes.HWND)
    except AttributeError:
        return None


def _physical_window_rect(hwnd):
    bounds = wintypes.RECT()
    if not _window_api()[3](hwnd, ctypes.byref(bounds)):
        return None
    return bounds.left, bounds.top, bounds.right, bounds.bottom


def blocked_rect(window: QWidget, area: ClientArea) -> NormalizedRect | None:
    """Return the region of the Dota client obscured by a visible panel."""
    if not window.isVisible() or window.isMinimized():
        return None
    if os.name == "nt":
        _set_thread_dpi()
        hwnd = int(window.winId())
        if not _is_window_above(hwnd, area.hwnd):
            return None
        bounds = _physical_window_rect(hwnd)
        if bounds is None:
            return None
        left, top, right, bottom = bounds
    else:
        bounds = window.frameGeometry()
        left, top = bounds.x(), bounds.y()
        right, bottom = left + bounds.width(), top + bounds.height()
    x0 = max(left, area.left)
    y0 = max(top, area.top)
    x1 = min(right, area.left + area.width)
    y1 = min(bottom, area.top + area.height)
    if x1 <= x0 or y1 <= y0:
        return None
    return NormalizedRect((x0 - area.left) / area.width, (y0 - area.top) / area.height,
                          (x1 - x0) / area.width, (y1 - y0) / area.height)


class _ClickThroughWindow(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _show_at(self, x, y, width, height, *, above_hwnd: int | None = None):
        if os.name != "nt":
            bounds = QRect(x, y, width, height)
            if self.geometry() != bounds:
                self.setGeometry(bounds)
            if not self.isVisible():
                self.show()
            return

        _set_thread_dpi()
        hwnd = int(self.winId())
        read_style, write_style, set_position, _, _ = _window_api()
        style = read_style(hwnd, _WINDOW_EXSTYLE)
        desired = (style | _EX_LAYERED | _EX_TRANSPARENT | _EX_NOACTIVATE | _EX_TOOLWINDOW) & ~_EX_APPWINDOW
        if style != desired:
            # Qt supplies the layered bitmap. SetLayeredWindowAttributes would prevent Qt from updating it.
            ctypes.set_last_error(0)
            if not write_style(hwnd, _WINDOW_EXSTYLE, desired) and ctypes.get_last_error():
                raise ctypes.WinError(ctypes.get_last_error())
        expected = x, y, x + width, y + height
        visible = self.isVisible()
        needs_raise = above_hwnd is not None and not _is_window_above(hwnd, above_hwnd)
        if not visible or needs_raise or _physical_window_rect(hwnd) != expected:
            if not set_position(hwnd, _TOPMOST, x, y, width, height, _NOACTIVATE | _NOOWNERZORDER):
                self.hide()
                raise ctypes.WinError(ctypes.get_last_error())
        if not visible:
            self.show()
            if _physical_window_rect(hwnd) != expected or (above_hwnd is not None and not _is_window_above(hwnd, above_hwnd)):
                if not set_position(hwnd, _TOPMOST, x, y, width, height, _NOACTIVATE | _NOOWNERZORDER):
                    self.hide()
                    raise ctypes.WinError(ctypes.get_last_error())


def _draw_outline(painter, box, style, area):
    left, top, right, bottom = box
    color_hex, caption = _OUTLINES[style]
    color = QColor(color_hex)
    edge = QRectF(left, top, right-left, bottom-top)
    radius = min(5, edge.width()/4, edge.height()/4)
    stroke = 2.4 if style == "watched_clean" else 1.8
    pen_style = Qt.PenStyle.DashLine if style == "eldritch_only" else Qt.PenStyle.SolidLine
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(INK, stroke+1))
    painter.drawRoundedRect(edge, radius, radius)
    painter.setPen(QPen(color, stroke, pen_style))
    painter.drawRoundedRect(edge, radius, radius)
    if style == "watched_clean":
        painter.setPen(QPen(QColor(255, 248, 197, 135), 0.7))
        painter.drawRoundedRect(edge.adjusted(0.8, 0.8, -0.8, -0.8), radius, radius)

    font = painter.font()
    font.setPixelSize(11)
    painter.setFont(font)
    metrics = QFontMetricsF(font)
    w, h = metrics.horizontalAdvance(caption) + 6, metrics.height() + 1
    x = max(0., min(right-w, area.width-w))
    y = top-h if top >= h else top
    badge = QRectF(x, max(0., min(y, area.height-h)), w, h)
    painter.setPen(QPen(color, 1))
    painter.setBrush(INK)
    painter.drawRoundedRect(badge, h/2, h/2)
    painter.setPen(color)
    painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, caption)


class QtClickThroughOverlay(_ClickThroughWindow):
    """Draw antialiased outlines outside matched shop icons."""

    def __init__(self):
        super().__init__()
        self._rendered = None

    def show_for(self, area, gold_boxes=(), cyan_boxes=(), affix_boxes=(), *, styled_boxes=()):
        boxes = [(box, style) for style, group in (("missing", cyan_boxes),
                 ("watched_affix", affix_boxes), ("limited_watched", gold_boxes)) for box in group]
        boxes.extend(styled_boxes)
        if not boxes:
            self.hide()
            return
        rendered = area, tuple(sorted(boxes, key=lambda entry: _PRIORITY[entry[1]]))
        changed = rendered != self._rendered
        if changed:
            self._rendered = rendered
        was_visible = self.isVisible()
        self._show_at(area.left, area.top, area.width, area.height, above_hwnd=area.hwnd)
        if changed or not was_visible:
            self.update()

    def paintEvent(self, event):
        if self._rendered is None:
            return
        area, boxes = self._rendered
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / area.width, self.height() / area.height)
        for rect, style in boxes:
            _draw_outline(painter, rect.pixel_bounds(area.width, area.height), style, area)


class QtCompactHud(_ClickThroughWindow):
    """Compact stage, souvenir, shopping and watched-affix readout."""

    def __init__(self):
        super().__init__()
        self._rendered = None
        self.setStyleSheet("""
            QLabel {
                font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
                font-size: 12px;
                color: #fff4ed;
            }
            QLabel#hudStage { font-size: 15px; font-weight: 700; color: #ffbd80; }
            QLabel#hudHit { font-weight: 700; color: #a2e5b4; }
            QLabel#hudAffixes { color: #d2b9fd; }
        """)
        body = QVBoxLayout(self)
        body.setContentsMargins(12, 9, 12, 10)
        body.setSpacing(5)
        self.stage = self._label(body, "hudStage")
        self.relic_icons = QHBoxLayout()
        self.relic_icons.setSpacing(4)
        self.relic_icons.addStretch()
        body.addLayout(self.relic_icons)
        self.equipment = self._label(body, "hudEquipment")
        self.hit = self._label(body, "hudHit")
        self.affixes = self._label(body, "hudAffixes")

    @staticmethod
    def _label(layout, name):
        label = QLabel()
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    def show_for(self, area, stage, relic_icons, equipment_lines, hit_text, affix_lines):
        icons = tuple(icon for icon in relic_icons if not icon.isNull())
        signature = stage, tuple(icon.cacheKey() for icon in icons), tuple(equipment_lines), hit_text, tuple(affix_lines)
        if signature != self._rendered:
            self._rendered = signature
            self.stage.setText(stage)
            for label, lines in ((self.equipment, signature[2]), (self.hit, (hit_text,)),
                                 (self.affixes, signature[4])):
                label.setText("\n".join(lines))
                label.setVisible(bool(label.text()))
            while self.relic_icons.count() > 1:
                self.relic_icons.takeAt(0).widget().deleteLater()
            for index, icon in enumerate(icons):
                label = QLabel()
                label.setPixmap(icon)
                self.relic_icons.insertWidget(index, label)

        density = 1.0
        if os.name == "nt":
            dpi = _get_dpi_for_window()
            density = (dpi(area.hwnd) or 96) / 96 if dpi else self.devicePixelRatioF()
        inset = min(round(15 * density), max(0, (area.width - 1) // 4))
        width = min(round(350 * density), area.width - 2 * inset)
        logical_width = max(1, round(width / density))
        height_hint = max(self.layout().totalHeightForWidth(logical_width), self.layout().minimumSize().height())
        height = min(round(height_hint * density), area.height)
        preferred_y = area.top + round(52 * density)
        y = max(area.top, min(preferred_y, area.top + area.height - height))
        self._show_at(area.left + area.width - width - inset, y, width, height, above_hwnd=area.hwnd)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#926449"), 1))
        painter.setBrush(QColor(24, 17, 34, 242))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
