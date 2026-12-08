"""Physical client coordinates and visible-client capture."""

from __future__ import annotations

import ctypes
import math
import ntpath
import os
from collections.abc import Sequence
from ctypes import wintypes
from dataclasses import dataclass
from functools import cache

from PIL import Image, ImageGrab


@dataclass(frozen=True, slots=True)
class NormalizedRect:
    """Left, top, width and height as fractions of the client area."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        if not all(math.isfinite(value) for value in self.as_list()):
            raise ValueError("Region coordinates must be finite.")
        if (
            self.x < 0 or self.y < 0 or self.width <= 0 or self.height <= 0
            or self.x + self.width > 1 + 1e-9 or self.y + self.height > 1 + 1e-9
        ):
            raise ValueError("Region must have positive size and fit within the client area.")

    @classmethod
    def from_value(cls, value: NormalizedRect | Sequence[float]) -> NormalizedRect:
        if isinstance(value, cls):
            return value
        if len(value) != 4:
            raise ValueError("Region requires four values: x, y, width and height.")
        return cls(*(float(component) for component in value))

    def as_list(self) -> list[float]:
        return [self.x, self.y, self.width, self.height]

    def pixel_bounds(self, width: int, height: int) -> tuple[int, int, int, int]:
        if width < 1 or height < 1:
            raise ValueError("Image dimensions must be positive.")
        left = min(width - 1, round(self.x * width))
        top = min(height - 1, round(self.y * height))
        right = max(left + 1, min(width, round((self.x + self.width) * width)))
        bottom = max(top + 1, min(height, round((self.y + self.height) * height)))
        return left, top, right, bottom

    def crop(self, image: Image.Image) -> Image.Image:
        return image.crop(self.pixel_bounds(*image.size))


@dataclass(frozen=True, slots=True)
class ClientArea:
    hwnd: int
    left: int
    top: int
    width: int
    height: int

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.left + self.width, self.top + self.height


class CaptureUnavailable(RuntimeError):
    pass


def _signature(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = arguments
    return function


@cache
def _user32():
    return ctypes.WinDLL("user32", use_last_error=True)


@cache
def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def enable_per_monitor_dpi() -> None:
    """Set Windows per-monitor DPI awareness for callers without a GUI toolkit."""
    if os.name != "nt":
        return
    try:
        _signature(_user32(), "SetProcessDpiAwarenessContext", wintypes.BOOL, wintypes.HANDLE)(-4)
    except AttributeError:
        pass
    _set_thread_dpi()


def _set_thread_dpi() -> None:
    try:
        _signature(_user32(), "SetThreadDpiAwarenessContext", wintypes.HANDLE, wintypes.HANDLE)(-4)
    except AttributeError:
        pass


@cache
def _window_functions():
    user32 = _user32()
    kernel32 = _kernel32()
    return (
        _signature(user32, "GetForegroundWindow", wintypes.HWND),
        _signature(user32, "IsIconic", wintypes.BOOL, wintypes.HWND),
        _signature(user32, "GetWindowThreadProcessId", wintypes.DWORD, wintypes.HWND, ctypes.POINTER(wintypes.DWORD)),
        _signature(kernel32, "OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD),
        _signature(kernel32, "QueryFullProcessImageNameW", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD,
                   wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)),
        _signature(kernel32, "CloseHandle", wintypes.BOOL, wintypes.HANDLE),
        _signature(user32, "GetClientRect", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT)),
        _signature(user32, "ClientToScreen", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.POINT)),
    )


def get_dota_client_area() -> ClientArea | None:
    if os.name != "nt":
        return None
    _set_thread_dpi()
    foreground, is_iconic, window_process, open_process, process_image, close, client_rect, to_screen = (
        _window_functions()
    )
    hwnd = foreground()
    if not hwnd or is_iconic(hwnd):
        return None

    process_id = wintypes.DWORD()
    if not window_process(hwnd, ctypes.byref(process_id)):
        return None
    query_limited_information = 0x1000
    process = open_process(query_limited_information, False, process_id.value)
    if not process:
        return None
    try:
        path = ctypes.create_unicode_buffer(32768)
        length = wintypes.DWORD(len(path))
        if not process_image(process, 0, path, ctypes.byref(length)):
            return None
        if ntpath.basename(path.value).casefold() != "dota2.exe":
            return None
    finally:
        close(process)

    rect = wintypes.RECT()
    origin = wintypes.POINT()
    if not client_rect(hwnd, ctypes.byref(rect)) or not to_screen(hwnd, ctypes.byref(origin)):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0 or foreground() != hwnd:
        return None
    return ClientArea(hwnd, origin.x, origin.y, width, height)


def capture_client(area: ClientArea) -> Image.Image:
    """Capture the visible foreground Dota client without retaining a screen session."""
    if get_dota_client_area() != area:
        raise CaptureUnavailable("The Dota 2 client is no longer in the foreground at the expected position.")
    try:
        image = ImageGrab.grab(bbox=area.bounds, include_layered_windows=False, all_screens=True).convert("RGB")
    except OSError as error:
        raise CaptureUnavailable(f"Could not capture the Dota 2 client: {error}") from error
    if get_dota_client_area() != area:
        raise CaptureUnavailable("The Dota 2 client moved or lost focus during capture.")
    return image
