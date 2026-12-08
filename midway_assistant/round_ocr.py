"""Parse Dota round labels and read calibrated crops with Windows OCR."""

from __future__ import annotations

import base64
import io
import json
import os
import queue
import re
import subprocess
import threading
import unicodedata
from collections.abc import Mapping
from pathlib import Path

from PIL import Image, ImageOps

from .screen import NormalizedRect


_ROUND_PATTERNS = (
    re.compile(r"\bround\s*[:#]?\s*([0-9oli|]{1,3})(?![a-z0-9|]|\s*[-.]\s*\d)"),
    re.compile(r"第\s*([0-9oli|]{1,3})\s*(?:回合|轮|輪)"),
    re.compile(r"(?:回合|轮次|輪次)\s*[:#]?\s*([0-9oli|]{1,3})(?![a-z0-9|]|\s*[-.]\s*\d)"),
)
_OCR_DIGITS = str.maketrans({"o": "0", "l": "1", "i": "1", "|": "1"})
_ROUND_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—−·．", "-"))
_ROUND_VARIANTS = str.maketrans({"關": "关", "後": "后", "臺": "台", "場": "场", "終": "终", "雜": "杂"})
_MIDWAY_STAGE_INDEX = {
    "1-1": 1, "1-2": 2, "1-3": 3,
    "2-1": 6, "2-2": 7, "2-3": 8,
    "3-1": 11, "3-2": 12, "3-3": 13,
}
_MIDWAY_STAGE_ALIASES = {
    "第一幕终章": 4, "第1关终章": 4, "第1关:终章": 4, "舞台1终章": 4, "stage1finale": 4,
    "杂耍1": 5, "杂耍表演1": 5, "sideshow1": 5, "side1": 5,
    "第二幕终章": 9, "第2关终章": 9, "第2关:终章": 9, "舞台2终章": 9, "stage2finale": 9,
    "杂耍2": 10, "杂耍表演2": 10, "sideshow2": 10, "side2": 10,
    "盛大终场": 14, "grandfinale": 14,
}


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip().casefold().translate(_ROUND_DASHES).translate(_ROUND_VARIANTS)


def _compact_label(text: str) -> str:
    return re.sub(r"[\s:：,，.]+", "", _normalize_text(text))


def _match_midway_stage(text: str) -> int | None:
    compact = _compact_label(text)
    if not compact:
        return None
    for alias, index in _MIDWAY_STAGE_ALIASES.items():
        if _compact_label(alias) in compact:
            return index
    finale = re.search(r"第([12一二])关.{0,3}章", compact)
    if finale:
        return 4 if finale.group(1) in {"1", "一"} else 9
    matches = set()
    for match in re.finditer(r"(?:(?:关卡|stage))?([123])[-一]([123])(?![0-9])", compact):
        key = f"{match.group(1)}-{match.group(2)}"
        if key in _MIDWAY_STAGE_INDEX:
            matches.add(_MIDWAY_STAGE_INDEX[key])
    if len(matches) == 1:
        return matches.pop()
    return None


def parse_round_text(text: str, stage_names: Mapping[int, str] | None = None) -> int | None:
    normalized = _normalize_text(text)
    if stage_names:
        label = _compact_label(text)
        stage_numbers = {
            number for number, name in stage_names.items() if label == _compact_label(name)
        }
        if len(stage_numbers) == 1:
            return stage_numbers.pop()
    midway_stage = _match_midway_stage(text)
    if midway_stage is not None:
        return midway_stage
    if re.fullmatch(r"[0-9]{1,3}", normalized):
        return int(normalized) or None

    candidates = set()
    for pattern in _ROUND_PATTERNS:
        for match in pattern.finditer(normalized):
            token = match.group(1)
            if any(digit.isdigit() for digit in token) or token in {"l", "i", "|"}:
                candidates.add(int(token.translate(_OCR_DIGITS)))
    if len(candidates) != 1:
        return None
    return candidates.pop() or None


DEFAULT_HEADER_TITLE = NormalizedRect(0.452, 0.003, 0.096, 0.049)
DEFAULT_HEADER_SUBTITLE = NormalizedRect(0.455, 0.0656, 0.093, 0.0109)


def _is_backstage(text: str) -> bool:
    compact = _compact_label(text)
    return "后台" in compact or "backstage" in compact


def parse_header_texts(
    title_text: str,
    subtitle_text: str,
    stage_names: Mapping[int, str] | None = None,
) -> tuple[int | None, str]:
    """Return (completed_stage_index, phase) from the Midway top header."""
    if _is_backstage(title_text):
        upcoming = parse_round_text(subtitle_text, stage_names)
        if upcoming is not None and upcoming > 1:
            return upcoming - 1, "backstage"
        return None, "backstage"
    active = parse_round_text(title_text, stage_names)
    if active is not None:
        return (active - 1 if active > 1 else None), "combat"
    return None, "unknown"


class OcrUnavailable(RuntimeError):
    pass


def _prepare_ocr_image(image: Image.Image, scale: int, border: int) -> Image.Image:
    grayscale = ImageOps.invert(ImageOps.autocontrast(image.convert("L")))
    resize_factor = min(scale, 2500 / max(grayscale.size))
    if resize_factor != 1:
        size = tuple(max(1, round(dimension * resize_factor)) for dimension in grayscale.size)
        grayscale = grayscale.resize(size, Image.Resampling.BICUBIC)
    return ImageOps.expand(grayscale, border=border, fill=255).convert("RGBA")


class RoundOcr:
    """Keep one WinRT OCR worker and serialize recognition requests to it."""

    def __init__(
        self,
        language: str | None = None,
        timeout: float = 8.0,
        stage_names: Mapping[int, str] | None = None,
    ) -> None:
        self._language = language
        self._timeout = timeout
        self._stage_names = dict(stage_names or {})
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._responses: queue.Queue[str | None] = queue.Queue()

    def recognize(self, image: Image.Image, *, scale: int = 4, border: int = 16) -> str:
        """Return raw OCR text from a calibrated round label image."""
        png = io.BytesIO()
        _prepare_ocr_image(image, scale, border).save(png, format="PNG")
        request = json.dumps({"png": base64.b64encode(png.getvalue()).decode("ascii")})

        with self._lock:
            process = self._start_if_needed()
            try:
                assert process.stdin is not None
                process.stdin.write(request + "\n")
                process.stdin.flush()
                response = self._read_response()
            except (OSError, OcrUnavailable) as error:
                self._close_locked()
                raise OcrUnavailable(f"Windows OCR stopped responding: {error}") from error
            if response.get("status") != "ok" or not isinstance(response.get("text"), str):
                raise OcrUnavailable(str(response.get("error", "Windows OCR returned no result.")))
            return response["text"]

    def read_candidates(
        self,
        image: Image.Image,
        foreground_region: NormalizedRect | None,
        background_region: NormalizedRect | None,
    ) -> tuple[int | None, int | None]:
        return self._read_region(image, foreground_region), self._read_region(image, background_region)

    def read_default_header(self, image: Image.Image) -> tuple[int | None, str]:
        """Read the built-in 16:9 Midway header without manual calibration."""
        width, height = image.size
        if height <= 0 or abs(width / height - 16.0 / 9.0) > 0.08:
            return None, "unknown"
        title_text = self.recognize(DEFAULT_HEADER_TITLE.crop(image))
        if _is_backstage(title_text):
            subtitle_text = self.recognize(DEFAULT_HEADER_SUBTITLE.crop(image), scale=5, border=20)
            return parse_header_texts(title_text, subtitle_text, self._stage_names)
        return parse_header_texts(title_text, "", self._stage_names)

    def read_round(
        self,
        image: Image.Image,
        foreground_region: NormalizedRect | None,
        background_region: NormalizedRect | None,
    ) -> int | None:
        return self._read_region(image, foreground_region) or self._read_region(image, background_region)

    def _read_region(self, image: Image.Image, region: NormalizedRect | None) -> int | None:
        return parse_round_text(self.recognize(region.crop(image)), self._stage_names) if region else None

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def _start_if_needed(self) -> subprocess.Popen[str]:
        if self._process is not None and self._process.poll() is None:
            return self._process
        self._close_locked()
        if os.name != "nt":
            raise OcrUnavailable("Windows OCR requires Windows.")

        # The WinRT AsTask bridge in System.Runtime.WindowsRuntime requires .NET Framework.
        script = Path(__file__).resolve().parents[1] / "scripts" / "round_ocr.ps1"
        powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0"
        environment = os.environ.copy()
        environment["MIDWAY_OCR_LANGUAGE"] = self._language or ""
        try:
            encoded_script = base64.b64encode(script.read_text(encoding="utf-8").encode("utf-16-le"))
            process = subprocess.Popen(
                [str(powershell / "powershell.exe"), "-NoLogo", "-NoProfile", "-NonInteractive",
                 "-EncodedCommand", encoded_script.decode("ascii")],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                encoding="utf-8",
                errors="replace",
                env=environment,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError as error:
            raise OcrUnavailable(f"Could not start Windows OCR: {error}") from error
        self._process = process
        self._responses = queue.Queue()
        threading.Thread(
            target=self._queue_stdout, args=(process, self._responses), name="midway-ocr-output", daemon=True,
        ).start()
        try:
            response = self._read_response()
            if response.get("status") != "ready":
                raise OcrUnavailable(str(response.get("error", "Windows OCR failed to initialize.")))
        except OcrUnavailable:
            self._close_locked()
            raise
        return process

    @staticmethod
    def _queue_stdout(process: subprocess.Popen[str], responses: queue.Queue[str | None]) -> None:
        try:
            assert process.stdout is not None
            with process.stdout:
                for line in process.stdout:
                    responses.put(line)
        finally:
            responses.put(None)

    def _read_response(self) -> dict:
        try:
            line = self._responses.get(timeout=self._timeout)
        except queue.Empty as error:
            raise OcrUnavailable("Timed out waiting for the OCR worker.") from error
        if line is None:
            raise OcrUnavailable("The OCR worker exited.")
        try:
            response = json.loads(line)
        except ValueError as error:
            raise OcrUnavailable("The OCR worker returned an invalid response.") from error
        if not isinstance(response, dict):
            raise OcrUnavailable("The OCR worker returned an invalid response.")
        return response

    def _close_locked(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        if process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
