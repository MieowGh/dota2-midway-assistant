"""Parse Dota round labels and read calibrated crops with RapidOCR or Windows OCR."""

from __future__ import annotations

import base64
import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

try:
    import numpy as np
except ImportError:
    np = None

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
DEFAULT_HEADER_SUBTITLE_FALLBACKS = (
    NormalizedRect(0.450, 0.0665, 0.100, 0.0155),
    NormalizedRect(0.445, 0.0610, 0.110, 0.0190),
    NormalizedRect(0.440, 0.0680, 0.120, 0.0190),
)
SHOP_OCR_REGION = NormalizedRect(0.08, 0.11, 0.89, 0.72)


@dataclass(frozen=True, slots=True)
class OcrLine:
    text: str
    rect: NormalizedRect


def _strip_ocr(text: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", _normalize_text(text))


def _fuzzy_contains(haystack: str, needle: str) -> bool:
    if not needle:
        return False
    if needle in haystack:
        return True
    # Allow slight single-character OCR misreads on CJK names (e.g. 共鳴脲冲 vs 共鸣脉冲).
    if len(needle) >= 3 and len(haystack) >= len(needle):
        n_len = len(needle)
        needed = n_len - 1 if n_len <= 4 else max(3, int(n_len * 0.72))
        for start in range(0, len(haystack) - n_len + 1):
            window = haystack[start : start + n_len]
            if sum(a == b for a, b in zip(window, needle)) >= needed:
                return True
        if sum(ch in haystack for ch in set(needle)) >= needed and len(set(needle)) >= 3:
            return True
    return False


def _is_dimmed_lines(image: Image.Image, lines: Iterable[OcrLine], threshold: float = 135.0) -> bool:
    """Detect darkened/already-owned cards by sampling luminance strictly inside text boxes."""
    if np is None:
        return False
    width, height = image.size
    if width < 8 or height < 8:
        return False
    peak = 0.0
    sampled = False
    for line in lines:
        left, top, right, bottom = line.rect.pixel_bounds(width, height)
        if right <= left or bottom <= top:
            continue
        crop = np.asarray(image.crop((left, top, right, bottom)).convert("L"), dtype=np.float32)
        if crop.size == 0:
            continue
        sampled = True
        p95 = float(np.percentile(crop, 95))
        if p95 > peak:
            peak = p95
    return sampled and peak < threshold


def match_watched_affixes(
    lines: Iterable[OcrLine],
    watched_records: Iterable[Mapping],
    blocked: NormalizedRect | None = None,
    *,
    image: Image.Image | None = None,
) -> list[tuple[str, NormalizedRect]]:
    """Locate buyable shop augment cards matching any watched affix via OCR line clusters."""
    watched = list(watched_records)
    if not watched:
        return []

    def _overlaps(a: NormalizedRect, b: NormalizedRect | None) -> bool:
        return b is not None and (
            a.x < b.x + b.width and b.x < a.x + a.width
            and a.y < b.y + b.height and b.y < a.y + a.height
        )

    clean = [
        (line, _strip_ocr(line.text))
        for line in lines
        if line.text.strip() and not _overlaps(line.rect, blocked)
    ]
    if not clean:
        return []

    # Group OCR lines into vertical card clusters (same column, small vertical gap).
    clean.sort(key=lambda item: (item[0].rect.y, item[0].rect.x))
    clusters: list[list[tuple[OcrLine, str]]] = []
    for entry in clean:
        line, _ = entry
        placed = False
        for cluster in clusters:
            anchor = cluster[-1][0].rect
            same_col = abs(line.rect.x - anchor.x) < 0.055 or (
                line.rect.x < anchor.x + anchor.width + 0.04 and anchor.x < line.rect.x + line.rect.width + 0.04
            )
            near_y = 0.0 <= line.rect.y - (anchor.y + anchor.height) <= 0.042
            if same_col and near_y and (line.rect.y - cluster[0][0].rect.y) < 0.12:
                cluster.append(entry)
                placed = True
                break
        if not placed:
            clusters.append([entry])

    matches: list[tuple[str, NormalizedRect]] = []
    for cluster in clusters:
        joined = "".join(token for _, token in cluster)
        if len(joined) < 2:
            continue
        if any(marker in joined for marker in ("已拥有", "已擁有", "alreadyowned", "owned")):
            continue
        for record in watched:
            target = _strip_ocr(record.get("target") or "")
            name_parts = [
                _strip_ocr(part) for part in re.split(r"[/·、\s]+", record.get("name") or "") if _strip_ocr(part)
            ]
            stat_tokens = []
            for stat in record.get("stats", ()):
                lbl = _strip_ocr(stat.get("label") or "")
                key = _strip_ocr(stat.get("key") or "")
                if lbl:
                    stat_tokens.append(lbl)
                if key:
                    if "cooldown" in key:
                        stat_tokens.extend(("cooldown", "冷却"))
                    elif "manacost" in key or "mana" in key:
                        stat_tokens.extend(("manacost", "魔耗", "魔法消耗"))
                    elif "damage" in key:
                        stat_tokens.extend(("damage", "伤害"))
                    elif "duration" in key:
                        stat_tokens.extend(("duration", "持续时间"))
                    elif "radius" in key or "aoe" in key:
                        stat_tokens.extend(("radius", "范围"))
            all_hints = [tok for tok in (*name_parts, *stat_tokens) if len(tok) >= 2]
            if target:
                if not _fuzzy_contains(joined, target):
                    continue
                if all_hints and not any(_fuzzy_contains(joined, tok) for tok in all_hints):
                    continue
            elif not (all_hints and any(_fuzzy_contains(joined, tok) for tok in all_hints)):
                continue

            # Exclude unrelated item-name/price lines above the matched augment lines.
            start_idx = 0
            for idx, (_, tok) in enumerate(cluster):
                if (target and _fuzzy_contains(tok, target)) or any(_fuzzy_contains(tok, hint) for hint in all_hints):
                    start_idx = idx
                    break
            matched_lines = [entry[0] for entry in cluster[start_idx:]]
            if image is not None and _is_dimmed_lines(image, matched_lines):
                break
            x0 = min(line.rect.x for line in matched_lines)
            y0 = min(line.rect.y for line in matched_lines)
            x1 = max(line.rect.x + line.rect.width for line in matched_lines)
            y1 = max(line.rect.y + line.rect.height for line in matched_lines)
            pad_x, pad_y = 0.005, 0.005
            left = max(0.0, x0 - pad_x)
            top = max(0.0, y0 - pad_y)
            box = NormalizedRect(
                left,
                top,
                min(1.0 - left, (x1 - x0) + 2 * pad_x),
                min(1.0 - top, (y1 - y0) + 2 * pad_y),
            )
            matches.append((record["id"], box))
            break
    return matches


def match_limited_relics(
    lines: Iterable[OcrLine],
    watched_relic_records: Iterable[tuple[str, Mapping]],
    *,
    min_x: float = 0.68,
    blocked: NormalizedRect | None = None,
    image: Image.Image | None = None,
) -> list[tuple[str, NormalizedRect]]:
    """Locate watched discounted souvenirs in the right-side limited strip via OCR names."""
    watched = []
    for key, record in watched_relic_records:
        zh = _strip_ocr(record.get("name") or "")
        en = _strip_ocr(record.get("english") or "")
        names = tuple(tok for tok in (zh, en) if len(tok) >= 2)
        if names:
            watched.append((key, names))
    if not watched:
        return []

    def _overlaps(a: NormalizedRect, b: NormalizedRect | None) -> bool:
        return b is not None and (
            a.x < b.x + b.width and b.x < a.x + a.width
            and a.y < b.y + b.height and b.y < a.y + a.height
        )

    def _matches_title(token: str, name: str) -> bool:
        if token == name:
            return True
        if abs(len(token) - len(name)) > 1:
            return False
        if len(name) >= 4 and len(token) == len(name):
            return sum(a == b for a, b in zip(token, name)) >= len(name) - 1
        return False

    matches: list[tuple[str, NormalizedRect]] = []
    seen_keys: set[str] = set()
    for line in lines:
        if line.rect.x < min_x or _overlaps(line.rect, blocked):
            continue
        token = _strip_ocr(line.text)
        if len(token) < 2 or any(marker in token for marker in ("已拥有", "已擁有", "owned")):
            continue
        for key, names in watched:
            if key in seen_keys:
                continue
            if not any(_matches_title(token, name) for name in names):
                continue
            if image is not None and _is_dimmed_lines(image, (line,)):
                break
            # Frame the souvenir icon immediately to the left of the name plus the name line itself.
            icon_pad = max(0.036, line.rect.height * 1.9)
            left = max(0.0, line.rect.x - icon_pad)
            top = max(0.0, line.rect.y - 0.008)
            right = min(1.0, line.rect.x + line.rect.width + 0.008)
            bottom = min(1.0, line.rect.y + line.rect.height + 0.014)
            matches.append((key, NormalizedRect(left, top, max(0.01, right - left), max(0.01, bottom - top))))
            seen_keys.add(key)
            break
    return matches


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
    """Reuse the OCR engine and serialize requests to either backend."""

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
        self._rapid_engine = None
        self._rapid_unavailable = False
        self._process: subprocess.Popen[str] | None = None
        self._responses: queue.Queue[str | None] = queue.Queue()

    def _rapid_recognize(self, image: Image.Image, title_options: tuple[int, int] | None = None):
        # A backend failure selects WinRT. An empty detection is a valid result.
        with self._lock:
            if self._rapid_unavailable:
                return None
            try:
                import numpy as np

                if self._rapid_engine is None:
                    from rapidocr import RapidOCR
                    self._rapid_engine = RapidOCR(params={"Global.use_cls": False})
                rgb = image.convert("RGB")
                if title_options is not None:
                    scale, border = title_options
                    factor = min(3, max(2, scale))
                    rgb = rgb.resize((rgb.width * factor, rgb.height * factor), Image.Resampling.BICUBIC)
                    rgb = ImageOps.expand(rgb, border=border, fill=rgb.getpixel((0, 0)))
                elif rgb.width > 1280:
                    height = max(1, round(rgb.height * 1280 / rgb.width))
                    rgb = rgb.resize((1280, height), Image.Resampling.LANCZOS)
                output = self._rapid_engine(np.asarray(rgb))
                if output.txts is None or not len(output.txts):
                    return [], [], rgb.size
                texts = list(output.txts)
                if title_options is not None:
                    return texts, [], rgb.size
                boxes = np.asarray(output.boxes, dtype=float)
                if boxes.shape != (len(texts), 4, 2) or not np.isfinite(boxes).all():
                    raise ValueError("Invalid RapidOCR line boxes")
                return texts, boxes, rgb.size
            except Exception:
                self._rapid_engine = None
                self._rapid_unavailable = True
                return None

    def recognize(self, image: Image.Image, *, scale: int = 4, border: int = 16) -> str:
        """Return raw OCR text from a calibrated round label image."""
        result = self._rapid_recognize(image, (scale, border))
        if result is not None:
            texts, _, _ = result
            return "\n".join(texts)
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

    def recognize_lines(
        self,
        image: Image.Image,
        region: NormalizedRect | None = None,
    ) -> list[OcrLine]:
        """Return OCR text lines with client-normalized bounding boxes."""
        width, height = image.size
        if region is not None:
            left, top, right, bottom = region.pixel_bounds(width, height)
            crop = image.crop((left, top, right, bottom))
        else:
            left, top, right, bottom = 0, 0, width, height
            crop = image
        crop_w, crop_h = crop.size
        if crop_w < 16 or crop_h < 16:
            return []
        result = self._rapid_recognize(crop)
        if result is not None:
            texts, boxes, (processed_w, processed_h) = result
            lines = []
            for text, box in zip(texts, boxes):
                if not text.strip():
                    continue
                x0, y0 = box.min(axis=0)
                x1, y1 = box.max(axis=0)
                x0 = left + max(0.0, min(float(x0), processed_w)) * crop_w / processed_w
                x1 = left + max(0.0, min(float(x1), processed_w)) * crop_w / processed_w
                y0 = top + max(0.0, min(float(y0), processed_h)) * crop_h / processed_h
                y1 = top + max(0.0, min(float(y1), processed_h)) * crop_h / processed_h
                if x1 > x0 and y1 > y0:
                    rect = NormalizedRect(x0 / width, y0 / height, (x1 - x0) / width, (y1 - y0) / height)
                    lines.append(OcrLine(text, rect))
            return lines
        prepared = ImageOps.invert(crop.convert("L")).convert("RGBA")
        png = io.BytesIO()
        prepared.save(png, format="PNG")
        request = json.dumps({"png": base64.b64encode(png.getvalue()).decode("ascii"), "lines": True})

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
            if response.get("status") != "ok":
                raise OcrUnavailable(str(response.get("error", "Windows OCR returned no result.")))
            raw_lines = response.get("lines") or []
        results: list[OcrLine] = []
        for entry in raw_lines:
            text = entry.get("text", "")
            if not text:
                continue
            rx = max(0.0, (left + float(entry["x"])) / width)
            ry = max(0.0, (top + float(entry["y"])) / height)
            rw = min(1.0 - rx, max(1.0, float(entry["w"])) / width)
            rh = min(1.0 - ry, max(1.0, float(entry["h"])) / height)
            if rw > 0 and rh > 0:
                results.append(OcrLine(text, NormalizedRect(rx, ry, rw, rh)))
        return results

    def read_candidates(
        self,
        image: Image.Image,
        foreground_region: NormalizedRect | None,
        background_region: NormalizedRect | None,
    ) -> tuple[int | None, int | None]:
        return self._read_region(image, foreground_region), self._read_region(image, background_region)

    def read_default_header(self, image: Image.Image) -> tuple[int | None, str]:
        """Read the built-in Midway header across 16:10 / 16:9 / ultrawide screens."""
        width, height = image.size
        ratio = width / height if height > 0 else 0.0
        if not (1.45 <= ratio <= 2.50):
            return None, "unknown"
        title_text = self.recognize(DEFAULT_HEADER_TITLE.crop(image))
        if _is_backstage(title_text):
            for region in (DEFAULT_HEADER_SUBTITLE, *DEFAULT_HEADER_SUBTITLE_FALLBACKS):
                subtitle_text = self.recognize(region.crop(image), scale=5, border=20)
                completed, phase = parse_header_texts(title_text, subtitle_text, self._stage_names)
                if completed is not None:
                    return completed, phase
            return None, "backstage"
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
            self._rapid_engine = None
            self._rapid_unavailable = False
            self._close_locked()

    def _start_if_needed(self) -> subprocess.Popen[str]:
        if self._process is not None and self._process.poll() is None:
            return self._process
        self._close_locked()
        if os.name != "nt":
            raise OcrUnavailable("Windows OCR requires Windows.")

        # The WinRT AsTask bridge in System.Runtime.WindowsRuntime requires .NET Framework.
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        script = base / "scripts" / "round_ocr.ps1"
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
