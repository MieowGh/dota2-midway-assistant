"""Non-activating Qt windows drawn over the physical game client."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from functools import cache

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .screen import ClientArea, NormalizedRect, _set_thread_dpi, _signature, _user32


INK = QColor("#0d0a14")
# Dark-Carnival 6-tier visual hierarchy (worst -> best) plus limited offers & standalone affixes:
# (start_hex, end_hex, label, stroke_width, dashed, glow_alpha, badge_pos)
_OUTLINES = {
    "pollute_part":         ("#c4ad75", "#7c6b43", "慎买",  1.6, True,  0,  "br"),
    "eldritch_only":        ("#ee6072", "#a82a3e", "邪异",  1.8, True,  0,  "br"),
    "eldritch_with_affix":  ("#f5a05e", "#c7592c", "邪·词", 1.9, False, 0,  "br"),
    "eldritch_with_watched":("#f28fff", "#e34660", "邪·★",  2.2, False, 40, "br"),
    "unwanted_affix":       ("#9db4ce", "#647b96", "杂词",  1.6, False, 0,  "br"),
    "pure":                 ("#88ffe3", "#26cc9e", "纯净",  2.1, False, 30, "br"),
    "watched_clean":        ("#fff5b8", "#e8a524", "★优",   2.6, False, 64, "br"),
    "missing":              ("#7cf7e5", "#29baa8", "缺件",  2.0, False, 22, "br"),
    "recipe_ready":         ("#ffe78a", "#e6a42b", "图纸",  2.4, False, 52, "br"),
    "watched_affix":        ("#f9b5ff", "#c758e3", "★词",   2.0, False, 38, "tr"),
    "collection":           ("#fff8a1", "#ff8d20", "未收集", 3.2, False, 85, "br"),
    "limited_watched":      ("#fff5b8", "#e8a524", "★特惠", 2.6, False, 64, "br"),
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


def _draw_outline(painter, box, style, area, caption=None):
    left, top, right, bottom = box
    start_hex, end_hex, default_caption, base_stroke, dashed, glow_alpha, badge_pos = _OUTLINES[style]
    if caption is None:
        caption = default_caption
    c_start, c_end = QColor(start_hex), QColor(end_hex)
    scale = max(0.9, min(1.8, area.height / 1080.0))
    pad = 2.5 * scale
    edge = QRectF(left - pad, top - pad, (right - left) + 2 * pad, (bottom - top) + 2 * pad)
    radius = min(4.5 * scale, edge.width() / 5.0, edge.height() / 5.0)
    stroke = base_stroke * scale

    # 1. Soft dark drop-halo + optional gentle colored ambient glow for high-value tiers.
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if glow_alpha > 0:
        for spread, factor in ((4.2 * scale, 0.35), (2.0 * scale, 0.72)):
            glow = QColor(c_start)
            glow.setAlpha(int(glow_alpha * factor))
            painter.setPen(QPen(glow, stroke + spread))
            painter.drawRoundedRect(edge, radius + 1, radius + 1)

    shadow = QColor(8, 6, 14, 195)
    painter.setPen(QPen(shadow, stroke + 2.4 * scale))
    painter.drawRoundedRect(edge, radius, radius)

    # 2. Primary beveled gradient border.
    grad = QLinearGradient(edge.topLeft(), edge.bottomRight())
    grad.setColorAt(0.0, c_start)
    grad.setColorAt(1.0, c_end)
    pen = QPen(grad, stroke, Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if dashed:
        pen.setDashPattern([4.5, 3.2])
    painter.setPen(pen)
    painter.drawRoundedRect(edge, radius, radius)

    # 3. Delicate inner top-edge sheen + subtle gold filigree glints on top-tier frames.
    if style in ("watched_clean", "limited_watched", "pure"):
        inset = stroke * 0.6
        sheen = QColor(255, 255, 255, 130 if style != "pure" else 75)
        painter.setPen(QPen(sheen, max(0.8, 0.85 * scale)))
        painter.drawLine(
            QPointF(edge.left() + radius, edge.top() + inset),
            QPointF(edge.right() - radius, edge.top() + inset),
        )
    if style in ("watched_clean", "limited_watched"):
        glint = 5.5 * scale
        painter.setPen(QPen(QColor("#fffbe0"), max(1.2, 1.4 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(edge.left() + 1, edge.top() + glint), QPointF(edge.left() + 1, edge.top() + 1))
        painter.drawLine(QPointF(edge.left() + 1, edge.top() + 1), QPointF(edge.left() + glint, edge.top() + 1))

    # 4. Crisp frosted micro-ribbon cleanly anchored without colliding with neighboring cards.
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(max(10, round(11.5 * scale)))
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    metrics = QFontMetricsF(font)
    accent_w = 2.6 * scale
    pad_x = 5.0 * scale
    bw = accent_w + metrics.horizontalAdvance(caption) + 2 * pad_x
    bh = metrics.height() + 3.5 * scale
    if badge_pos == "tr":
        bx = edge.right() - bw - 2.0 * scale
        by = edge.top() + 2.0 * scale
    else:
        bx = edge.right() - bw + 2.0 * scale
        by = edge.bottom() - bh * 0.62
    bx = max(0.0, min(bx, area.width - bw))
    by = max(0.0, min(by, area.height - bh))
    badge = QRectF(bx, by, bw, bh)
    br = 3.2 * scale

    bg = QColor(14, 10, 22, 232)
    border_col = QColor(c_start)
    border_col.setAlpha(205)
    painter.setPen(QPen(border_col, max(0.8, 0.9 * scale)))
    painter.setBrush(bg)
    painter.drawRoundedRect(badge, br, br)

    # Left colored micro-bar inside the frosted ribbon.
    bar_path = QPainterPath()
    bar_path.addRoundedRect(QRectF(bx + 0.5, by + 0.5, accent_w, bh - 1.0), br * 0.5, br * 0.5)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(c_start)
    painter.drawPath(bar_path)

    text_rect = QRectF(bx + accent_w + 1.0, by, bw - accent_w - 1.0, bh)
    text_col = QColor("#fff7d6") if style in ("watched_clean", "limited_watched") else c_start
    painter.setPen(text_col)
    painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, caption)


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
        for rect, style, *caption in boxes:
            _draw_outline(painter, rect.pixel_bounds(area.width, area.height), style, area, *caption)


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
