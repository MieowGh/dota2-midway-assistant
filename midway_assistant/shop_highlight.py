"""Match shop icons and draw their calibrated outlines on a click-through overlay."""

from __future__ import annotations

import ctypes
import os
import tkinter as tk
from collections.abc import Iterable, Mapping
from ctypes import wintypes
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image

from .screen import ClientArea, NormalizedRect, _signature, _user32


ICON_SIZE = (24, 16)
TRANSPARENT_COLOR = "#010203"
GOLD = "#ffc847"
CYAN = "#48e8f2"


@dataclass(frozen=True, slots=True, eq=False)
class IconTemplate:
    name: str
    pixels: np.ndarray
    visible: np.ndarray
    centered: np.ndarray
    magnitude: float

    @classmethod
    def from_image(cls, name: str, image: Image.Image) -> IconTemplate:
        sample = np.asarray(image.convert("RGBA").resize(ICON_SIZE, Image.Resampling.LANCZOS))
        visible = sample[:, :, 3] >= 128
        if not visible.any():
            raise ValueError(f"Icon template {name!r} has no visible pixels.")
        pixels = sample[:, :, :3][visible].astype(np.float32) / 255.0
        centered = pixels - pixels.mean(axis=0)
        return cls(name, pixels, visible, centered, float(np.linalg.norm(centered)))

    @classmethod
    def load(cls, name: str, path: str | Path) -> IconTemplate:
        with Image.open(path) as image:
            return cls.from_image(name, image)

    def score(self, pixels: np.ndarray) -> float:
        sample = pixels[self.visible]
        centered = sample - sample.mean(axis=0)
        magnitude = self.magnitude * np.linalg.norm(centered)
        if magnitude < 1e-6:
            return 0.0
        correlation = float(np.sum(self.centered * centered) / magnitude)
        color_match = 1.0 - float(np.abs(self.pixels - sample).mean())
        return min(1.0, 0.72 * max(0.0, correlation) + 0.28 * color_match)


@dataclass(frozen=True, slots=True)
class IconMatch:
    name: str
    score: float


class ShopHighlighter:
    def __init__(self, templates: Iterable[IconTemplate]) -> None:
        self.templates = tuple(templates)

    def find_matches(
        self,
        image: Image.Image,
        slots: Mapping[str, NormalizedRect],
        threshold: float = 0.82,
    ) -> dict[str, IconMatch]:
        if not 0 <= threshold <= 1:
            raise ValueError("Icon match threshold must be between zero and one.")
        if not self.templates:
            return {}

        matches: dict[str, IconMatch] = {}
        for name, region in slots.items():
            sample = region.crop(image).convert("RGB").resize(ICON_SIZE, Image.Resampling.LANCZOS)
            pixels = np.asarray(sample, dtype=np.float32) / 255.0
            best = max((IconMatch(item.name, item.score(pixels)) for item in self.templates), key=lambda match: match.score)
            if best.score >= threshold:
                matches[name] = best
        return matches


@cache
def _native_style_functions():
    user32 = _user32()
    pointer_suffix = "LongPtrW" if ctypes.sizeof(ctypes.c_void_p) == 8 else "LongW"
    return (
        _signature(user32, "GetAncestor", wintypes.HWND, wintypes.HWND, wintypes.UINT),
        _signature(user32, f"GetWindow{pointer_suffix}", ctypes.c_ssize_t, wintypes.HWND, ctypes.c_int),
        _signature(user32, f"SetWindow{pointer_suffix}", ctypes.c_ssize_t, wintypes.HWND, ctypes.c_int,
                   ctypes.c_ssize_t),
        _signature(user32, "SetLayeredWindowAttributes", wintypes.BOOL, wintypes.HWND, wintypes.DWORD,
                   wintypes.BYTE, wintypes.DWORD),
        _signature(user32, "SetWindowPos", wintypes.BOOL, wintypes.HWND, wintypes.HWND, ctypes.c_int,
                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT),
    )


def make_click_through(window: tk.Tk | tk.Toplevel, transparent_color: str | None = None) -> int | None:
    """Apply non-activating click-through styles to a Windows Tk toplevel."""
    if os.name != "nt":
        return None
    if transparent_color is not None:
        window.attributes("-transparentcolor", transparent_color)
    window.update_idletasks()
    client = window.winfo_id()
    get_ancestor, get_style, set_style, set_layered, _ = _native_style_functions()
    hwnd = get_ancestor(client, 2) or client
    ex_style = -20
    layered, transparent, no_activate, tool_window, app_window = 0x80000, 0x20, 0x08000000, 0x80, 0x40000
    style = get_style(hwnd, ex_style)
    desired = (style | layered | transparent | no_activate | tool_window) & ~app_window
    ctypes.set_last_error(0)
    if not set_style(hwnd, ex_style, desired) and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())
    if transparent_color is None and not style & layered:
        if not set_layered(hwnd, 0, 255, 0x02):  # LWA_ALPHA
            raise ctypes.WinError(ctypes.get_last_error())
    return hwnd


class ClickThroughOverlay:
    """Keep a color-key canvas above the active game client without capturing clicks."""

    def __init__(self, root: tk.Tk) -> None:
        self._window = tk.Toplevel(root, background=TRANSPARENT_COLOR)
        self._window.withdraw()
        self._window.overrideredirect(True)
        self._window.attributes("-topmost", True)
        self._canvas = tk.Canvas(self._window, background=TRANSPARENT_COLOR, highlightthickness=0, borderwidth=0)
        self._canvas.pack(fill="both", expand=True)
        self._visible = False
        self._rendered: tuple | None = None

    def show(
        self,
        area: ClientArea,
        gold_boxes: Iterable[NormalizedRect] = (),
        cyan_boxes: Iterable[NormalizedRect] = (),
    ) -> None:
        gold, cyan = tuple(gold_boxes), tuple(cyan_boxes)
        if os.name != "nt" or not (gold or cyan):
            self.hide()
            return
        rendered = area, gold, cyan
        if rendered == self._rendered:
            return

        if not self._visible:
            self._window.geometry(f"{area.width}x{area.height}+0+0")
            make_click_through(self._window, TRANSPARENT_COLOR)
            # Tk's normal state maps the wrapper without transferring focus.
            self._window.state("normal")
        hwnd = make_click_through(self._window, TRANSPARENT_COLOR)
        set_position = _native_style_functions()[-1]
        no_activate_show = 0x0010 | 0x0040
        if not set_position(hwnd, -1, area.left, area.top, area.width, area.height, no_activate_show):
            self.hide()
            raise ctypes.WinError(ctypes.get_last_error())

        self._canvas.delete("all")
        for boxes, color in ((gold, GOLD), (cyan, CYAN)):
            for region in boxes:
                left, top, right, bottom = region.pixel_bounds(area.width, area.height)
                self._canvas.create_rectangle(left, top, right - 1, bottom - 1, outline=color, width=2)
        self._visible = True
        self._rendered = rendered

    def hide(self) -> None:
        self._window.withdraw()
        self._visible = False
        self._rendered = None

    def close(self) -> None:
        self._window.destroy()
