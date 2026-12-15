"""Recognize Midway shop items and the souvenir HUD."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .screen import NormalizedRect


ICON_SIZE = (24, 16)
SOUVENIR_SIZE = 24
SOUVENIR_ROI = NormalizedRect(0.68, 0.89, 0.185, 0.105)
_RELIC_PREFIX = "item_dark_carnival_relic_"
_SOUVENIR_GRID = np.arange(SOUVENIR_SIZE) - (SOUVENIR_SIZE - 1) / 2
_SOUVENIR_R2 = _SOUVENIR_GRID[:, None] ** 2 + _SOUVENIR_GRID[None, :] ** 2
_SOUVENIR_MASK = _SOUVENIR_R2 <= 9 ** 2
_COOLDOWN_FULL_MASK = _SOUVENIR_R2 <= 9.5 ** 2
_COOLDOWN_CENTER_MASK = (_SOUVENIR_GRID[None, :] / 10.0) ** 2 + (_SOUVENIR_GRID[:, None] / 8.0) ** 2 <= 1.0
_COOLDOWN_SHADE = 0.32
_MASK_Y, _MASK_X = np.nonzero(_SOUVENIR_MASK)
_SAMPLE_Y, _SAMPLE_X = np.nonzero(_SOUVENIR_MASK & (np.arange(SOUVENIR_SIZE)[:, None] % 3 == 1)
                                  & (np.arange(SOUVENIR_SIZE)[None, :] % 3 == 1))

# Measured on 16:9 Midway shop captures (normalized to 960x540 base coordinates).
LAYOUT_3_SLOTS = tuple((x / 960.0, 106.0 / 540.0, 36.0 / 960.0, 26.0 / 540.0) for x in (253.0, 404.0, 555.0))
LAYOUT_4_SLOTS = tuple((x / 960.0, 106.0 / 540.0, 36.0 / 960.0, 26.0 / 540.0) for x in (177.0, 328.0, 479.0, 630.0))


def _icon_background(rgba: Image.Image) -> Image.Image:
    bg = Image.new("RGBA", rgba.size, (15, 12, 20, 255))
    bg.alpha_composite(rgba)
    return bg.convert("RGB")


def _thumbnail_rgb(image: Image.Image, size: tuple[int, int]) -> np.ndarray:
    resized = image.resize(size, Image.Resampling.BILINEAR)
    return np.asarray(resized, dtype=np.float32) / 255.0


def _souvenir_thumbnail_rgb(image: Image.Image) -> np.ndarray:
    fitted = ImageOps.fit(image, (SOUVENIR_SIZE, SOUVENIR_SIZE), method=Image.Resampling.BILINEAR)
    return np.asarray(fitted, dtype=np.float32) / 255.0


@dataclass(frozen=True, slots=True, eq=False)
class IconTemplate:
    name: str
    pixels: np.ndarray
    visible: np.ndarray
    centered: np.ndarray
    magnitude: float
    rgb: np.ndarray
    souvenir_rgb: np.ndarray | None = None

    @classmethod
    def from_image(cls, name: str, image: Image.Image) -> IconTemplate:
        rgba = image.convert("RGBA")
        sample = np.asarray(rgba.resize(ICON_SIZE, Image.Resampling.LANCZOS))
        visible = sample[:, :, 3] >= 128
        if not visible.any():
            raise ValueError(f"Icon template {name!r} has no visible pixels.")
        pixels = sample[:, :, :3][visible].astype(np.float32) / 255.0
        centered = pixels - pixels.mean(axis=0)
        rgb = _icon_background(rgba)
        return cls(
            name, pixels, visible, centered, float(np.linalg.norm(centered)),
            _thumbnail_rgb(rgb, ICON_SIZE), _souvenir_thumbnail_rgb(rgb),
        )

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


@dataclass(frozen=True, slots=True)
class DetectedShopIcon:
    slot: str
    item: str
    rect: NormalizedRect
    score: float
    kind: str  # product, part, limited, limited_relic, or souvenir
    card_rect: NormalizedRect | None = None
    has_eldritch: bool = False
    has_positive_affix: bool = False


@dataclass(frozen=True, slots=True)
class ShopScanResult:
    slot_count: int
    icons: tuple[DetectedShopIcon, ...]

    @property
    def products(self) -> tuple[DetectedShopIcon, ...]:
        return tuple(icon for icon in self.icons if icon.kind == "product")


def _overlaps(a: NormalizedRect, b: NormalizedRect | None) -> bool:
    if b is None:
        return False
    return (
        a.x < b.x + b.width
        and a.x + a.width > b.x
        and a.y < b.y + b.height
        and a.y + a.height > b.y
    )


def _has_colored_strip(mask: np.ndarray, *, min_width: int = 38, min_rows: int = 4) -> bool:
    # Require broad color on consecutive rows, allowing gaps in badge lettering.
    if mask.shape[0] < min_rows or mask.shape[1] < min_width:
        return False
    runs = np.lib.stride_tricks.sliding_window_view(mask, min_width, axis=1)
    dense = runs.sum(axis=-1) >= int(min_width * 0.72)
    matched = dense[: mask.shape[0] - min_rows + 1].copy()
    for offset in range(1, min_rows):
        matched &= dense[offset : mask.shape[0] - min_rows + 1 + offset]
    return bool(matched.any())


def _has_red_eye(red: np.ndarray) -> bool:
    if red.shape[0] < 5 or red.shape[1] < 9:
        return False
    eye = np.lib.stride_tricks.sliding_window_view(red, (5, 9))
    upper = eye[..., 0, 2:7].sum(axis=-1) >= 4
    lower = eye[..., 4, 2:7].sum(axis=-1) >= 4
    sides = eye[..., 2, :2].any(axis=-1) & eye[..., 2, -2:].any(axis=-1)
    slit = eye[..., 2, 2:7].sum(axis=-1) <= 2
    return bool((upper & lower & sides & slit).any())


def _part_affixes(image, bounds, unit, blocked):
    left, top, right, bottom = bounds
    if right <= left or bottom <= top + round(8 * unit):
        return False, False
    crop = image.crop(bounds).convert("RGB")
    if blocked is not None:
        x0, y0, x1, y1 = blocked.pixel_bounds(*image.size)
        x0, y0, x1, y1 = max(left, x0), max(top, y0), min(right, x1), min(bottom, y1)
        if x1 > x0 and y1 > y0:
            crop.paste((0, 0, 0), (x0-left, y0-top, x1-left, y1-top))
    size = max(1, round(crop.width / unit)), max(1, round(crop.height / unit))
    rgb = np.asarray(crop.resize(size, Image.Resampling.BILINEAR), dtype=np.int16)
    r, g, b = rgb.transpose(2, 0, 1)
    red = (r >= 48) & (r >= 1.65*g) & (r >= 1.35*b) & (g < 90) & (b < 105)
    green = (g >= 58) & (g - r >= 18) & (g - b >= 14) & (b < 160)
    blue = (b >= 68) & (b - r >= 25) & (b - g >= 10)
    purple = (b >= 68) & (r - g >= 18) & (b - g >= 24) & (r >= 0.62*b)
    amber = (r >= 130) & (g >= 55) & (r - g >= 28) & (r - b >= 75) & (b < 80)
    red &= ~amber
    has_eldritch = _has_colored_strip(red, min_width=36, min_rows=4) or _has_red_eye(red)
    has_positive = any(_has_colored_strip(mask, min_width=38, min_rows=4) for mask in (green, blue, purple, amber))
    return has_eldritch, has_positive


def _normalized_correlation(ref: np.ndarray, patch: np.ndarray, mask: np.ndarray | None = None) -> float:
    a = (ref[mask] if mask is not None else ref).ravel()
    b = (patch[mask] if mask is not None else patch).ravel()
    a = a - a.mean()
    b = b - b.mean()
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-6:
        return 0.0
    return float(np.dot(a, b) / denom)


def _find_card_bottom(
    image: Image.Image,
    left: int,
    icon_bottom: int,
    right: int,
    max_bottom: int,
    unit: float,
    blocked: NormalizedRect | None,
) -> int | None:
    left += round(8 * unit)
    right -= round(4 * unit)
    y_start = icon_bottom + max(1, round(2 * unit))
    width = right - left
    if width <= 0 or y_start >= max_bottom:
        return None

    crop = image.crop((left, y_start, right, max_bottom)).convert("RGB")
    r, g, b = np.asarray(crop, dtype=np.int16).transpose(2, 0, 1)
    gold = (r > 120) & (g > 95) & (r - b > 28) & (g - b > 15)
    # Non-gold cards are separated from the next card by dark purple wood-grain shop background.
    wood = (r < 48) & (g < 36) & (b < 58) & (b - g >= 3) & (r - g >= 1)
    visible_width = np.full(gold.shape[0], width)
    if blocked is not None:
        x0, y0, x1, y1 = blocked.pixel_bounds(*image.size)
        x0, y0 = max(left, x0), max(y_start, y0)
        x1, y1 = min(right, x1), min(max_bottom, y1)
        if x1 > x0 and y1 > y0:
            rows = slice(y0 - y_start, y1 - y_start)
            gold[rows, x0 - left : x1 - left] = False
            wood[rows, x0 - left : x1 - left] = False
            visible_width[rows] -= x1 - x0

    # Require at least half the card's scan width to remain visible.
    enough_visible = 2 * visible_width >= width
    enough_gold = enough_visible & (100 * gold.sum(axis=1) >= 55 * visible_width)
    enough_wood = enough_visible & (100 * wood.sum(axis=1) >= 65 * visible_width)

    gold_borders = np.flatnonzero(enough_gold)
    gold_hit = y_start + int(gold_borders[0]) if gold_borders.size else None

    min_wood_rows = max(2, round(1.5 * unit))
    wood_hit = None
    if len(enough_wood) >= min_wood_rows:
        # Only treat wood rows as an inter-card gap after seeing card interior rows first.
        non_wood = np.flatnonzero(~enough_wood)
        if non_wood.size:
            first_card_row = int(non_wood[0])
            tail = enough_wood[first_card_row:]
            if len(tail) >= min_wood_rows:
                run = np.convolve(tail.astype(np.int16), np.ones(min_wood_rows, dtype=np.int16), mode="valid")
                wood_borders = np.flatnonzero(run == min_wood_rows)
                if wood_borders.size:
                    wood_hit = y_start + first_card_row + int(wood_borders[0])

    if gold_hit is not None and wood_hit is not None:
        return min(gold_hit, wood_hit)
    return gold_hit if gold_hit is not None else wood_hit


def enrich_part_cards(image: Image.Image, icons: Iterable[DetectedShopIcon],
                      blocked: NormalizedRect | None = None) -> tuple[DetectedShopIcon, ...]:
    result = list(icons)
    width, height = image.size
    unit = height / 540.0
    parts = [(idx, icon.rect.pixel_bounds(width, height)) for idx, icon in enumerate(result)
             if icon.kind == "part"]
    for idx, (x, y, _, icon_bottom) in parts:
        left, top = max(0, round(x - 5*unit)), max(0, round(y - 4*unit))
        right = min(width, left + max(1, round(132*unit)))
        bottom = min(height, top + max(1, round(112*unit)))
        for _, (nx, ny, _, _) in parts:
            if abs(nx-x) <= 18*unit and ny >= icon_bottom:
                bottom = min(bottom, max(top+1, round(ny-6*unit)))
        border_y = _find_card_bottom(image, left, icon_bottom, right, bottom, unit, blocked)
        if border_y is not None:
            bottom = min(bottom, border_y)
        bounds = (left+round(2*unit), icon_bottom+round(6*unit), right-round(3*unit), bottom-round(unit))
        eldritch, positive = _part_affixes(image, bounds, unit, blocked)
        card_bottom = bottom
        if border_y is None and not (eldritch or positive):
            card_bottom = min(bottom, icon_bottom + round(10*unit))
        card = NormalizedRect(left/width, top/height, (right-left)/width, max(1, card_bottom-top)/height)
        result[idx] = replace(result[idx], card_rect=card, has_eldritch=eldritch, has_positive_affix=positive)
    return tuple(result)


def _mean_squared_errors(samples: np.ndarray, templates: np.ndarray) -> np.ndarray:
    sample_energy = np.einsum("ij,ij->i", samples, samples)
    template_energy = np.einsum("ij,ij->i", templates, templates)
    errors = samples @ templates.T
    errors *= -2
    errors += sample_energy[:, None]
    errors += template_energy
    return np.maximum(errors / samples.shape[1], 0.0)


def _find_cooldown_digit_centers(roi_rgb: np.ndarray, unit: float) -> list[tuple[float, float]]:
    """Locate compact pure-white cooldown number clusters inside the souvenir HUD."""
    pmin = roi_rgb.min(axis=2)
    pmax = roi_rgb.max(axis=2)
    white = (pmin >= 0.78) & ((pmax - pmin) <= 0.16)
    ys, xs = np.nonzero(white)
    min_px = max(4, round(4 * unit * unit))
    if ys.size < min_px:
        return []

    merge_r = 10.0 * unit
    clusters: list[list[tuple[int, int]]] = []
    boxes: list[list[int]] = []  # [min_y, max_y, min_x, max_x]
    for y, x in zip(ys.tolist(), xs.tolist()):
        matches = [
            idx for idx, (y0, y1, x0, x1) in enumerate(boxes)
            if y0 - merge_r <= y <= y1 + merge_r and x0 - merge_r <= x <= x1 + merge_r
        ]
        if not matches:
            clusters.append([(y, x)])
            boxes.append([y, y, x, x])
        else:
            primary = matches[0]
            clusters[primary].append((y, x))
            b = boxes[primary]
            if y < b[0]:
                b[0] = y
            if y > b[1]:
                b[1] = y
            if x < b[2]:
                b[2] = x
            if x > b[3]:
                b[3] = x
            for extra in reversed(matches[1:]):
                clusters[primary].extend(clusters.pop(extra))
                eb = boxes.pop(extra)
                b[0] = min(b[0], eb[0])
                b[1] = max(b[1], eb[1])
                b[2] = min(b[2], eb[2])
                b[3] = max(b[3], eb[3])

    max_px = round(140 * unit * unit)
    max_w = 18.0 * unit
    max_h = 14.0 * unit
    centers: list[tuple[float, float]] = []
    for pts, (y0, y1, x0, x1) in zip(clusters, boxes):
        if not (min_px <= len(pts) <= max_px):
            continue
        if (x1 - x0) > max_w or (y1 - y0) > max_h:
            continue
        centers.append(((x0 + x1) / 2.0, (y0 + y1) / 2.0))
    return centers


def _souvenir_refine_positions(
    errors: np.ndarray, grid_shape: tuple[int, int], preferred: list[int], pixels_shape: tuple[int, int],
) -> np.ndarray:
    """Keep spatially distinct coarse hits and refine around their two-pixel grid positions."""
    best = errors.min(axis=1)
    if preferred:
        rank = np.minimum(best, errors[:, preferred].min(axis=1) - 0.004)
    else:
        rank = best

    viable = np.flatnonzero(best <= 0.21 ** 2)
    available = np.ones(grid_shape, dtype=bool)
    refine = np.zeros(pixels_shape, dtype=bool)
    remaining = 24
    for index in viable[np.argsort(rank[viable])]:
        y, x = divmod(int(index), grid_shape[1])
        if not available[y, x]:
            continue
        available[max(0, y - 2):y + 3, max(0, x - 2):x + 3] = False
        refine[max(0, 2 * y - 1):2 * y + 2, max(0, 2 * x - 1):2 * x + 2] = True
        remaining -= 1
        if remaining == 0:
            break
    return np.argwhere(refine)


class ShopHighlighter:
    def __init__(
        self, templates: Iterable[IconTemplate], *, relic_templates: Iterable[IconTemplate] | None = None,
    ) -> None:
        original = tuple(templates)
        supplied_relics = tuple(relic_templates) if relic_templates is not None else ()
        self.templates = (*original, *supplied_relics)
        relics = {tpl.name: tpl for tpl in original if tpl.name.startswith(_RELIC_PREFIX)}
        self._by_name = {tpl.name: tpl for tpl in original if tpl.name not in relics}
        if relic_templates is not None:
            relics.update((tpl.name, tpl) for tpl in supplied_relics)
        elif not relics:
            relics = self._by_name
        self._atlas_cache: dict[tuple[str, ...], tuple[tuple[str, ...], np.ndarray]] = {}
        self._souvenir_keys = tuple(key for key, tpl in relics.items() if tpl.souvenir_rgb is not None)
        self._souvenir_atlas = None
        self._souvenir_stack = None
        self._identical_icons = []
        if self._souvenir_keys:
            stack = np.stack([relics[key].souvenir_rgb for key in self._souvenir_keys])
            self._souvenir_stack = np.ascontiguousarray(stack)
            groups = {}
            for idx, pixels in enumerate(stack):
                groups.setdefault(pixels.tobytes(), []).append(idx)
            self._identical_icons = [group for group in groups.values() if len(group) > 1]
            self._souvenir_atlas = (
                np.ascontiguousarray(stack[:, _SAMPLE_Y, _SAMPLE_X].reshape(len(stack), -1)),
                np.ascontiguousarray(stack[:, _MASK_Y, _MASK_X].reshape(len(stack), -1)),
            )

    def _atlas(self, candidate_names: Iterable[str] | None = None) -> tuple[tuple[str, ...], np.ndarray | None]:
        if candidate_names is None:
            keys = tuple(sorted(self._by_name))
        else:
            keys = tuple(sorted(set(candidate_names) & self._by_name.keys()))
        if not keys:
            return (), None
        cached = self._atlas_cache.get(keys)
        if cached is None:
            if len(self._atlas_cache) > 12:
                self._atlas_cache.clear()
            stack = np.stack([self._by_name[k].rgb for k in keys]).astype(np.float32)
            cached = (keys, stack)
            self._atlas_cache[keys] = cached
        return cached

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

    def scan_souvenirs(
        self,
        image: Image.Image,
        candidate_relics: Iterable[str] | None = None,
        blocked: NormalizedRect | None = None,
        *, hero_pool: frozenset[str] = frozenset(),
    ) -> list[DetectedShopIcon]:
        """Find souvenirs across the bottom-right HUD, including a second row."""
        width, height = image.size
        ratio = width / height if height > 0 else 0.0
        if self._souvenir_atlas is None or not (1.45 <= ratio <= 2.50):
            return []

        preferred_names = set(candidate_relics or ())
        preferred = [idx for idx, name in enumerate(self._souvenir_keys) if name in preferred_names]
        coarse_atlas, dense_atlas = self._souvenir_atlas
        left, top, right, bottom = SOUVENIR_ROI.pixel_bounds(width, height)
        # Both minimap layouts reserve the outer HUD strip for other controls.
        right = min(right, math.floor(0.865 * width), math.floor(width - 0.265 * height))
        if right <= left or bottom <= top:
            return []
        roi = image.crop((left, top, right, bottom)).convert("RGB")
        # Real souvenir HUD sits on a near-black bottom bar; skip bright menus/overlays.
        roi_luma = np.asarray(roi.convert("L"), dtype=np.float32)
        if roi_luma.size == 0 or float(np.median(roi_luma)) > 48.0:
            return []
        unit = height / 540.0
        scales = []
        coarse = []
        for diameter in range(18, 32):
            scale = SOUVENIR_SIZE / diameter
            scaled_w = round((right - left) * scale / unit)
            scaled_h = round((bottom - top) * scale / unit)
            if min(scaled_w, scaled_h) < SOUVENIR_SIZE:
                continue
            pixels = _thumbnail_rgb(roi, (scaled_w, scaled_h))
            ys = np.arange(0, scaled_h - SOUVENIR_SIZE + 1, 2)
            xs = np.arange(0, scaled_w - SOUVENIR_SIZE + 1, 2)
            samples = pixels[ys[:, None, None] + _SAMPLE_Y, xs[None, :, None] + _SAMPLE_X]
            coarse.append(samples.reshape(len(ys) * len(xs), -1))
            scales.append((pixels, (len(ys), len(xs))))

        if not coarse:
            return []
        locations: list[NormalizedRect] = []
        dense = []
        coarse_errors = _mean_squared_errors(np.concatenate(coarse), coarse_atlas)
        offset = 0
        for coarse_samples, (pixels, grid_shape) in zip(coarse, scales):
            next_offset = offset + len(coarse_samples)
            scaled_h, scaled_w = pixels.shape[:2]
            positions = _souvenir_refine_positions(
                coarse_errors[offset:next_offset], grid_shape, preferred,
                (scaled_h - SOUVENIR_SIZE + 1, scaled_w - SOUVENIR_SIZE + 1),
            )
            offset = next_offset
            dx, dy = (right - left) / scaled_w, (bottom - top) / scaled_h
            for y, x in positions:
                rect = NormalizedRect(
                    (left + x * dx) / width, (top + y * dy) / height,
                    SOUVENIR_SIZE * dx / width, SOUVENIR_SIZE * dy / height,
                )
                if not _overlaps(rect, blocked):
                    locations.append(rect)
                    dense.append(pixels[y + _MASK_Y, x + _MASK_X].ravel())

        if dense:
            errors = _mean_squared_errors(np.stack(dense), dense_atlas)
            # Only an independently identified hero can resolve exact duplicate art.
            # Keep all near matches in the confidence-gap check.
            for group in self._identical_icons:
                eligible = [idx for idx in group if self._souvenir_keys[idx] in hero_pool]
                if len(eligible) == 1:
                    errors[:, [idx for idx in group if idx != eligible[0]]] = np.inf
            first = errors.argmin(axis=1)
            samples = np.arange(len(locations))
            best_error = np.sqrt(errors[samples, first])
            errors[samples, first] = np.inf
            gap = np.sqrt(errors.min(axis=1)) - best_error
        else:
            first = np.empty(0, dtype=np.intp)
            best_error = np.empty(0, dtype=np.float32)
            gap = np.empty(0, dtype=np.float32)

        # Suppress duplicate windows across sizes using both center coordinates.
        accepted: list[tuple[int, float, NormalizedRect]] = []
        centers: list[tuple[float, float, float]] = []
        for idx in np.argsort(best_error):
            if best_error[idx] > 0.115:
                break
            if gap[idx] < 0.025:
                continue
            rect = locations[idx]
            cx = (rect.x + rect.width / 2) * width
            cy = (rect.y + rect.height / 2) * height
            radius = rect.width * width / 2
            if any(math.hypot(cx - x, cy - y) < max(radius, r) for x, y, r in centers):
                continue
            centers.append((cx, cy, radius))
            accepted.append((int(first[idx]), float(best_error[idx]), rect))

        self._scan_cooldown_souvenirs(roi, left, top, width, height, unit, blocked, centers, accepted)

        accepted.sort(key=lambda match: (match[2].y, match[2].x))
        return [
            DetectedShopIcon(f"souvenir_{idx}", self._souvenir_keys[key], rect, 1.0 - error, "souvenir")
            for idx, (key, error, rect) in enumerate(accepted, 1)
        ]

    def _scan_cooldown_souvenirs(
        self,
        roi: Image.Image,
        left: int,
        top: int,
        width: int,
        height: int,
        unit: float,
        blocked: NormalizedRect | None,
        centers: list[tuple[float, float, float]],
        accepted: list[tuple[int, float, NormalizedRect]],
    ) -> None:
        """Fallback recognizer for souvenirs currently showing a cooldown number and radial shadow."""
        stack = self._souvenir_stack
        if stack is None or len(stack) == 0:
            return
        roi_rgb = np.asarray(roi, dtype=np.float32) / 255.0
        digit_centers = _find_cooldown_digit_centers(roi_rgb, unit)
        if not digit_centers:
            return

        def evaluate_box(x0: int, y0: int, x1: int, y1: int) -> tuple[int, float, NormalizedRect] | None:
            if x0 < 0 or y0 < 0 or x1 > roi.width or y1 > roi.height or x1 - x0 < 12 or y1 - y0 < 12:
                return None
            rect = NormalizedRect((left + x0) / width, (top + y0) / height, (x1 - x0) / width, (y1 - y0) / height)
            if _overlaps(rect, blocked):
                return None
            patch = _thumbnail_rgb(roi.crop((x0, y0, x1, y1)), (SOUVENIR_SIZE, SOUVENIR_SIZE))
            pmin = patch.min(axis=2)
            pmax = patch.max(axis=2)
            raw_digit = _COOLDOWN_CENTER_MASK & (pmax > 0.42) & ((pmax - pmin) < 0.28)
            is_digit = raw_digit.copy()
            is_digit[1:, :] |= raw_digit[:-1, :]
            is_digit[:-1, :] |= raw_digit[1:, :]
            is_digit[:, 1:] |= raw_digit[:, :-1]
            is_digit[:, :-1] |= raw_digit[:, 1:]
            valid = _COOLDOWN_FULL_MASK & ~is_digit
            if int(valid.sum()) < 130:
                return None
            p_v = patch[valid]
            if float(p_v.std()) < 0.045 or float(np.percentile(p_v, 90)) < 0.14:
                return None
            t_v = stack[:, valid, :]
            err_u = np.mean((t_v - p_v[None, :, :]) ** 2, axis=2)
            err_s = np.mean((t_v * _COOLDOWN_SHADE - p_v[None, :, :]) ** 2, axis=2)
            use_s = err_s < err_u
            rmse = np.sqrt(np.where(use_s, err_s, err_u).mean(axis=1))
            i0 = int(rmse.argmin())
            e0 = float(rmse[i0])
            if e0 > 0.105:
                return None
            if len(rmse) > 1:
                rmse[i0] = np.inf
                if float(rmse.min()) - e0 < 0.020:
                    return None
            scaled_t = np.where(use_s[i0, :, None], t_v[i0] * _COOLDOWN_SHADE, t_v[i0]).ravel()
            pv_r = p_v.ravel()
            a = scaled_t - scaled_t.mean()
            b = pv_r - pv_r.mean()
            denom = float(np.linalg.norm(a) * np.linalg.norm(b))
            if denom < 1e-6 or float(np.dot(a, b) / denom) < 0.80:
                return None
            return i0, e0, rect

        step = max(1.0, 1.0 * unit)
        for rcx, rcy in digit_centers:
            gx, gy = left + rcx, top + rcy
            if any(math.hypot(gx - x, gy - y) < max(12.0 * unit, r) for x, y, r in centers):
                continue
            best_hit: tuple[int, float, NormalizedRect] | None = None
            best_diam = 0
            best_offset = (0.0, 0.0)
            for diam in range(18, 32, 2):
                half = diam * unit / 2.0
                for dy in (-step, 0.0, step):
                    for dx in (-step, 0.0, step):
                        hit = evaluate_box(
                            round(rcx + dx - half), round(rcy + dy - half),
                            round(rcx + dx + half), round(rcy + dy + half),
                        )
                        if hit is not None and (best_hit is None or hit[1] < best_hit[1]):
                            best_hit = hit
                            best_diam = diam
                            best_offset = (dx, dy)
            if best_hit is not None:
                dx0, dy0 = best_offset
                for diam in (best_diam - 1, best_diam + 1):
                    if not (18 <= diam <= 31):
                        continue
                    half = diam * unit / 2.0
                    hit = evaluate_box(
                        round(rcx + dx0 - half), round(rcy + dy0 - half),
                        round(rcx + dx0 + half), round(rcy + dy0 + half),
                    )
                    if hit is not None and hit[1] < best_hit[1]:
                        best_hit = hit
                key, err, rect = best_hit
                cx = (rect.x + rect.width / 2) * width
                cy = (rect.y + rect.height / 2) * height
                radius = rect.width * width / 2
                if not any(math.hypot(cx - x, cy - y) < max(radius, r) for x, y, r in centers):
                    centers.append((cx, cy, radius))
                    accepted.append((key, err, rect))

    def _match_top_slot(
        self,
        image: Image.Image,
        cx: float,
        cy: float,
        rw: float,
        rh: float,
        keys: tuple[str, ...],
        atlas: np.ndarray,
        max_error: float = 0.135,
        min_gap: float = 0.018,
    ) -> tuple[str, float, NormalizedRect] | None:
        width, height = image.size
        x, y, w, h = cx * width, cy * height, rw * width, rh * height
        patches: list[tuple[np.ndarray, tuple[int, int, int, int]]] = []
        for scale in (0.94, 1.0, 1.06):
            hw, hh = w * scale / 2.0, h * scale / 2.0
            for dx, dy in (
                (0.0, 0.0), (-0.09, 0.0), (0.09, 0.0), (-0.18, 0.0), (0.18, 0.0),
                (0.0, -0.09), (0.0, 0.09), (-0.12, 0.09), (0.12, 0.09),
            ):
                px, py = x + dx * w, y + dy * h
                left = max(0, round(px - hw))
                top = max(0, round(py - hh))
                right = min(width, round(px + hw))
                bottom = min(height, round(py + hh))
                if right - left < 8 or bottom - top < 8:
                    continue
                crop = image.crop((left, top, right, bottom)).convert("RGB").resize(ICON_SIZE, Image.Resampling.BILINEAR)
                patches.append((np.asarray(crop, dtype=np.float32) / 255.0, (left, top, right, bottom)))
        if not patches:
            return None

        best_per_item = np.full(len(keys), np.inf, dtype=np.float32)
        best_box_per_item = [patches[0][1]] * len(keys)
        best_patch_per_item = [patches[0][0]] * len(keys)
        for patch, box in patches:
            errors = np.sqrt(np.mean((atlas - patch) ** 2, axis=(1, 2, 3)))
            improved = errors < best_per_item
            if np.any(improved):
                best_per_item = np.where(improved, errors, best_per_item)
                for idx in np.flatnonzero(improved):
                    best_box_per_item[int(idx)] = box
                    best_patch_per_item[int(idx)] = patch

        order = np.argsort(best_per_item)
        first = int(order[0])
        second = int(order[1]) if len(order) > 1 else first
        best_err = float(best_per_item[first])
        runner_err = float(best_per_item[second]) if second != first else 1.0
        if best_err > max_error or (runner_err - best_err) < min_gap:
            return None
        if _normalized_correlation(atlas[first], best_patch_per_item[first]) < 0.72:
            return None
        left, top, right, bottom = best_box_per_item[first]
        rect = NormalizedRect(left / width, top / height, (right - left) / width, (bottom - top) / height)
        return keys[first], max(0.0, 1.0 - best_err), rect

    def _scan_vertical_strip(
        self,
        image: Image.Image,
        strip_cx: float,
        y_start: float,
        y_end: float,
        candidate_items: Iterable[str],
        all_keys: tuple[str, ...],
        all_atlas: np.ndarray,
        slot_prefix: str,
        kind: str,
        blocked: NormalizedRect | None = None,
        max_per_item: int = 3,
    ) -> list[DetectedShopIcon]:
        """Slide vertically along a shop column to find component or limited-time icons."""
        wanted = sorted(set(candidate_items) & self._by_name.keys())
        if not wanted:
            return []
        width, height = image.size
        unit = height / 540.0
        if unit < 0.5:
            return []
        strip_w = 42
        x0 = max(0, round(strip_cx * width - 21.0 * unit))
        x1 = min(width, x0 + round(strip_w * unit))
        y0 = max(0, round(y_start * height))
        y1 = min(height, round(y_end * height))
        if x1 - x0 < 16 or y1 - y0 < 24 * unit:
            return []

        strip_h = max(24, round((y1 - y0) / unit))
        strip = image.crop((x0, y0, x1, y1)).convert("RGB").resize((strip_w, strip_h), Image.Resampling.BILINEAR)
        pixels = np.asarray(strip, dtype=np.float32) / 255.0

        # Limited-time and recipe icons are smaller than the regular component icons.
        icon_w, icon_h = (28, 20) if kind in ("limited", "recipe") else (31, 22)
        if strip_h <= icon_h + 1:
            return []
        sy = ((np.arange(1, 16, 3) + 0.5) * icon_h / 16.0).astype(int)
        sx = ((np.arange(1, 24, 3) + 0.5) * icon_w / 24.0).astype(int)
        ys = np.arange(strip_h - icon_h)[:, None] + sy
        x_offsets = np.arange(1, strip_w - icon_w)
        windows = pixels[ys[:, :, None], sx[None, None, :] + x_offsets[:, None, None, None]]

        # Mask out the bottom-left 3-hexagon enchant socket badge on limited equipment icons.
        limited_mask = None
        if kind == "limited":
            limited_mask = np.ones((ICON_SIZE[1], ICON_SIZE[0]), dtype=bool)
            limited_mask[8:, :10] = False

        candidates: list[tuple[float, float, DetectedShopIcon]] = []
        for item_key in wanted:
            ref = self._by_name[item_key].rgb
            diff = windows - ref[1::3, 1::3]
            coarse_mse = np.mean(diff * diff, axis=(2, 3, 4))
            for hit_idx in range(max_per_item):
                ox, yy = np.unravel_index(int(coarse_mse.argmin()), coarse_mse.shape)
                if float(coarse_mse[ox, yy]) > (0.185 ** 2 if limited_mask is not None else 0.165 ** 2):
                    break
                coarse_mse[:, max(0, yy - 20) : yy + 21] = np.inf
                best_refine = None
                base_left = int(x_offsets[ox])
                for left in range(max(0, base_left - 1), min(strip_w - icon_w, base_left + 2) + 1):
                    for top in range(max(0, yy - 2), min(strip_h - icon_h, yy + 2) + 1):
                        patch_img = strip.crop((left, top, left + icon_w, top + icon_h)).resize(
                            ICON_SIZE, Image.Resampling.BILINEAR
                        )
                        patch = np.asarray(patch_img, dtype=np.float32) / 255.0
                        if limited_mask is not None:
                            mse = float(np.mean((ref[limited_mask] - patch[limited_mask]) ** 2))
                        else:
                            mse = float(np.mean((ref - patch) ** 2))
                        if best_refine is None or mse < best_refine[0]:
                            best_refine = (mse, left, top, patch)
                if best_refine is None:
                    continue
                mse, left, top, patch = best_refine
                if mse > 0.138 ** 2:
                    continue
                # Require structural correlation so dark/flat text regions never match low-variance icons.
                corr = _normalized_correlation(ref, patch, limited_mask)
                if corr < 0.73:
                    continue
                # Verify against the full item atlas so unrelated icons don't false-trigger.
                if limited_mask is not None:
                    errs = np.sqrt(np.mean((all_atlas[:, limited_mask] - patch[limited_mask]) ** 2, axis=(1, 2)))
                else:
                    errs = np.sqrt(np.mean((all_atlas - patch) ** 2, axis=(1, 2, 3)))
                order = np.argsort(errs)
                first = int(order[0])
                second = int(order[1]) if len(order) > 1 else first
                if all_keys[first] != item_key:
                    continue
                gap = float(errs[second] - errs[first]) if second != first else 1.0
                if gap < 0.016:
                    continue
                nx = max(0.0, (x0 + left * unit) / width)
                ny = max(0.0, (y0 + top * unit) / height)
                nw = min(1.0 - nx, (icon_w * unit) / width)
                nh = min(1.0 - ny, (icon_h * unit) / height)
                rect = NormalizedRect(nx, ny, nw, nh)
                if _overlaps(rect, blocked):
                    continue
                candidates.append(
                    (
                        float(errs[first]),
                        corr,
                        DetectedShopIcon(
                            slot=f"{slot_prefix}_{item_key}_{hit_idx}",
                            item=item_key,
                            rect=rect,
                            score=max(0.0, 1.0 - float(errs[first])),
                            kind=kind,
                        ),
                    )
                )

        # Suppress vertically overlapping weaker matches across different items in the same strip.
        min_dy = 0.85 * (icon_h * unit) / height
        found: list[DetectedShopIcon] = []
        accepted_cy: list[float] = []
        for _err, _corr, icon in sorted(candidates, key=lambda item: (item[0], -item[1])):
            cy = icon.rect.y + icon.rect.height / 2.0
            if any(abs(cy - prev_cy) < min_dy for prev_cy in accepted_cy):
                continue
            accepted_cy.append(cy)
            found.append(icon)
        found.sort(key=lambda icon: icon.rect.y)
        return found

    def _scan_extra_recipes(
        self,
        image: Image.Image,
        x_start: float,
        x_end: float,
        y_start: float,
        y_end: float,
        candidate_items: Iterable[str],
        all_keys: tuple[str, ...],
        all_atlas: np.ndarray,
        blocked: NormalizedRect | None = None,
    ) -> list[DetectedShopIcon]:
        """Scan the horizontal bottom 'Craft from Inventory' strip for craftable wanted items."""
        wanted = sorted(set(candidate_items) & self._by_name.keys())
        if not wanted:
            return []
        width, height = image.size
        unit = height / 540.0
        if unit < 0.5:
            return []
        x0 = max(0, round(x_start * width))
        x1 = min(width, round(x_end * width))
        y0 = max(0, round(y_start * height))
        y1 = min(height, round(y_end * height))
        icon_w, icon_h = 28, 20
        strip_w = round((x1 - x0) / unit)
        strip_h = round((y1 - y0) / unit)
        if strip_w <= icon_w + 2 or strip_h <= icon_h + 2:
            return []

        strip = image.crop((x0, y0, x1, y1)).convert("RGB").resize((strip_w, strip_h), Image.Resampling.BILINEAR)
        pixels = np.asarray(strip, dtype=np.float32) / 255.0

        sy = ((np.arange(1, 16, 3) + 0.5) * icon_h / 16.0).astype(int)
        sx = ((np.arange(1, 24, 3) + 0.5) * icon_w / 24.0).astype(int)
        ys = np.arange(0, strip_h - icon_h, 2)
        xs = np.arange(0, strip_w - icon_w, 2)
        if not len(ys) or not len(xs):
            return []
        windows = pixels[
            ys[:, None, None, None] + sy[None, None, :, None],
            xs[None, :, None, None] + sx[None, None, None, :],
        ]

        candidates: list[tuple[float, float, DetectedShopIcon]] = []
        for item_key in wanted:
            ref = self._by_name[item_key].rgb
            diff = windows - ref[1::3, 1::3]
            coarse_mse = np.mean(diff * diff, axis=(2, 3, 4))
            yi, xi = np.unravel_index(int(coarse_mse.argmin()), coarse_mse.shape)
            if float(coarse_mse[yi, xi]) > 0.175 ** 2:
                continue
            base_top = int(ys[yi])
            base_left = int(xs[xi])
            best_refine = None
            for left in range(max(0, base_left - 2), min(strip_w - icon_w, base_left + 2) + 1):
                for top in range(max(0, base_top - 2), min(strip_h - icon_h, base_top + 2) + 1):
                    patch_img = strip.crop((left, top, left + icon_w, top + icon_h)).resize(
                        ICON_SIZE, Image.Resampling.BILINEAR
                    )
                    patch = np.asarray(patch_img, dtype=np.float32) / 255.0
                    mse = float(np.mean((ref - patch) ** 2))
                    if best_refine is None or mse < best_refine[0]:
                        best_refine = (mse, left, top, patch)
            if best_refine is None:
                continue
            mse, left, top, patch = best_refine
            if mse > 0.135 ** 2:
                continue
            corr = _normalized_correlation(ref, patch)
            if corr < 0.78:
                continue
            errs = np.sqrt(np.mean((all_atlas - patch) ** 2, axis=(1, 2, 3)))
            order = np.argsort(errs)
            first = int(order[0])
            second = int(order[1]) if len(order) > 1 else first
            if all_keys[first] != item_key:
                continue
            gap = float(errs[second] - errs[first]) if second != first else 1.0
            if gap < 0.020:
                continue
            nx = max(0.0, (x0 + left * unit) / width)
            ny = max(0.0, (y0 + top * unit) / height)
            nw = min(1.0 - nx, (icon_w * unit) / width)
            nh = min(1.0 - ny, (icon_h * unit) / height)
            rect = NormalizedRect(nx, ny, nw, nh)
            if _overlaps(rect, blocked):
                continue
            candidates.append(
                (
                    float(errs[first]),
                    corr,
                    DetectedShopIcon(
                        slot=f"recipe_extra_{item_key}",
                        item=item_key,
                        rect=rect,
                        score=max(0.0, 1.0 - float(errs[first])),
                        kind="recipe",
                    ),
                )
            )

        found: list[DetectedShopIcon] = []
        for _err, _corr, icon in sorted(candidates, key=lambda item: (item[0], -item[1])):
            if any(_overlaps(icon.rect, prev.rect) for prev in found):
                continue
            found.append(icon)
        found.sort(key=lambda icon: (round(icon.rect.y * 540 / 16), icon.rect.x))
        return found

    def scan_shop(
        self,
        image: Image.Image,
        *,
        product_candidates: Iterable[str],
        items_catalog: Mapping[str, Mapping],
        limited_candidates: Iterable[str],
        wanted_components: Iterable[str] = (),
        watched_relics: Iterable[str] = (),
        blocked: NormalizedRect | None = None,
        slot_count: int | None = None,
    ) -> ShopScanResult | None:
        """Read a Midway shop across 16:10 / 16:9 / ultrawide screens."""
        width, height = image.size
        ratio = width / height if height > 0 else 0.0
        if not (1.45 <= ratio <= 2.50):
            return None
        prod_keys, prod_atlas = self._atlas(product_candidates)
        all_keys, all_atlas = self._atlas()
        if prod_atlas is None or all_atlas is None or len(prod_keys) < 2:
            return None

        unit = height / 540.0
        def _mapped(layout):
            return tuple(
                (
                    0.5 + (cx * 960.0 - 480.0) * unit / width,
                    cy,
                    rw * 960.0 * unit / width,
                    rh,
                )
                for cx, cy, rw, rh in layout
            )

        best_layout: tuple[int, tuple, list[tuple[int, float, float, str, float, NormalizedRect]]] | None = None
        for count, raw_layout in ((4, LAYOUT_4_SLOTS), (3, LAYOUT_3_SLOTS)):
            if slot_count is not None and count != slot_count:
                continue
            layout = _mapped(raw_layout)
            hits: list[tuple[int, float, float, str, float, NormalizedRect]] = []
            unblocked_slots = 0
            for idx, (cx, cy, rw, rh) in enumerate(layout):
                px = max(0.0, min(1.0 - rw, cx - rw / 2))
                py = max(0.0, min(1.0 - rh, cy - rh / 2))
                probe = NormalizedRect(px, py, rw, rh)
                if _overlaps(probe, blocked):
                    continue
                unblocked_slots += 1
                matched = self._match_top_slot(image, cx, cy, rw, rh, prod_keys, prod_atlas)
                if matched is not None:
                    item_key, score, rect = matched
                    hits.append((idx, cx, cy, item_key, score, rect))
            # Require at least two matched top product slots in auto mode so normal gameplay
            # never triggers shop mode; allow a single very high-confidence hit only when
            # slot count is explicitly forced or fewer than two slots are unobstructed.
            min_hits = 2 if (slot_count is None and unblocked_slots >= 2) else 1
            if len(hits) < min_hits or (len(hits) == 1 and hits[0][4] < 0.92):
                continue
            avg_score = sum(hit[4] for hit in hits) / len(hits)
            if best_layout is None or (len(hits), avg_score) > (
                len(best_layout[2]),
                sum(hit[4] for hit in best_layout[2]) / len(best_layout[2]),
            ):
                best_layout = (count, layout, hits)

        if best_layout is None:
            return None

        slot_count, layout, prod_hits = best_layout
        detected: list[DetectedShopIcon] = []
        wanted_set = set(wanted_components)

        matched_cx: dict[int, float] = {}
        matched_prod: dict[int, str] = {}
        prod_cys: list[float] = []
        for idx, _cx, _cy, item_key, score, rect in prod_hits:
            detected.append(DetectedShopIcon(f"product_{idx + 1}", item_key, rect, score, "product"))
            matched_cx[idx] = rect.x + rect.width / 2.0
            matched_prod[idx] = item_key
            prod_cys.append(rect.y + rect.height / 2.0)

        first_cx = matched_cx.get(0, layout[0][0])
        last_cx = matched_cx.get(len(layout) - 1, layout[-1][0])
        avg_prod_cy = sum(prod_cys) / len(prod_cys) if prod_cys else 106.0 / 540.0

        extra_recipe_hits: list[DetectedShopIcon] = []
        if wanted_set:
            craftable_wanted = {
                key for key in wanted_set
                if key in self._by_name and items_catalog.get(key, {}).get("recipes")
            }
            if craftable_wanted:
                extra_recipe_hits = self._scan_extra_recipes(
                    image,
                    x_start=max(0.0, first_cx - 72.0 * unit / width),
                    x_end=min(1.0, last_cx + 72.0 * unit / width),
                    y_start=min(0.95, avg_prod_cy + 265.0 * unit / height),
                    y_end=min(1.0, avg_prod_cy + 332.0 * unit / height),
                    candidate_items=craftable_wanted,
                    all_keys=all_keys,
                    all_atlas=all_atlas,
                    blocked=blocked,
                )
                detected.extend(extra_recipe_hits)

        # Wanted base parts can appear under products with different immediate recipe parts.
        part_hits: list[DetectedShopIcon] = []
        if wanted_set:
            for idx, (cx, _cy, _rw, _rh) in enumerate(layout):
                col_cx = matched_cx.get(idx, cx)
                col_parts = self._scan_vertical_strip(
                    image,
                    strip_cx=col_cx - 46.0 * unit / width,
                    y_start=140.0 / 540.0,
                    y_end=455.0 / 540.0,
                    candidate_items=wanted_set,
                    all_keys=all_keys,
                    all_atlas=all_atlas,
                    slot_prefix=f"part_{idx + 1}",
                    kind="part",
                    blocked=blocked,
                )
                for hit in col_parts:
                    if not any(_overlaps(hit.rect, rec.rect) for rec in extra_recipe_hits):
                        part_hits.append(hit)
            detected.extend(part_hits)

            # Lit (buyable) centered recipe scroll inside a matched column whose product is wanted.
            if "recipe_scroll" in self._by_name:
                occupied = [*(hit.rect for hit in extra_recipe_hits), *(hit.rect for hit in part_hits)]
                for idx, prod_item in matched_prod.items():
                    if prod_item not in wanted_set:
                        continue
                    col_cx = matched_cx[idx]
                    scroll_hits = self._scan_vertical_strip(
                        image,
                        strip_cx=col_cx - 17.0 * unit / width,
                        y_start=175.0 / 540.0,
                        y_end=440.0 / 540.0,
                        candidate_items=("recipe_scroll",),
                        all_keys=all_keys,
                        all_atlas=all_atlas,
                        slot_prefix=f"recipe_col_{idx + 1}",
                        kind="recipe",
                        blocked=blocked,
                        max_per_item=1,
                    )
                    for hit in scroll_hits:
                        if not any(_overlaps(hit.rect, prev) for prev in occupied):
                            detected.append(
                                DetectedShopIcon(
                                    slot=f"recipe_col_{idx + 1}",
                                    item=prod_item,
                                    rect=hit.rect,
                                    score=hit.score,
                                    kind="recipe",
                                )
                            )
                            occupied.append(hit.rect)

        limited_cx = last_cx + 107.5 * unit / width
        limited_hits = self._scan_vertical_strip(
            image,
            strip_cx=limited_cx,
            y_start=152.0 / 540.0,
            y_end=350.0 / 540.0,
            candidate_items=set(limited_candidates) | {"item_aghanims_shard"},
            all_keys=all_keys,
            all_atlas=all_atlas,
            slot_prefix="limited",
            kind="limited",
            blocked=blocked,
            max_per_item=1,
        )
        detected.extend(limited_hits)
        # Watched discounted souvenirs in the limited strip are matched by RapidOCR name
        # in app._read_stage() to avoid circular-template false positives on equipment icons.
        return ShopScanResult(slot_count=slot_count, icons=enrich_part_cards(image, detected, blocked))

    def _scan_souvenir_region(
        self,
        image: Image.Image,
        roi_rect: NormalizedRect,
        filter_relics: set[str] | None,
        blocked: NormalizedRect | None = None,
        *,
        kind: str = "souvenir",
    ) -> list[DetectedShopIcon]:
        if self._souvenir_atlas is None:
            return []
        width, height = image.size
        preferred = [idx for idx, name in enumerate(self._souvenir_keys) if filter_relics is None or name in filter_relics]
        if not preferred:
            return []
        coarse_atlas, dense_atlas = self._souvenir_atlas
        left, top, right, bottom = roi_rect.pixel_bounds(width, height)
        if right - left < 16 or bottom - top < 16:
            return []
        roi = image.crop((left, top, right, bottom)).convert("RGB")
        # Real souvenir HUD sits on a near-black bottom bar; skip bright menus/overlays.
        roi_luma = np.asarray(roi.convert("L"), dtype=np.float32)
        if roi_luma.size == 0 or float(np.median(roi_luma)) > 48.0:
            return []
        unit = height / 540.0
        base_w = max(24.0, (right - left) / max(0.5, unit))
        base_h = max(24.0, (bottom - top) / max(0.5, unit))
        scales = []
        coarse = []
        for diameter in range(18, 28):
            scale = SOUVENIR_SIZE / diameter
            scaled_w = max(SOUVENIR_SIZE, round(base_w * scale))
            scaled_h = max(SOUVENIR_SIZE, round(base_h * scale))
            pixels = _thumbnail_rgb(roi, (scaled_w, scaled_h))
            ys = np.arange(0, scaled_h - SOUVENIR_SIZE + 1, 2)
            xs = np.arange(0, scaled_w - SOUVENIR_SIZE + 1, 2)
            if not len(ys) or not len(xs):
                continue
            samples = pixels[ys[:, None, None] + _SAMPLE_Y, xs[None, :, None] + _SAMPLE_X]
            coarse.append(samples.reshape(len(ys) * len(xs), -1))
            scales.append((pixels, (len(ys), len(xs))))
        if not coarse:
            return []
        locations: list[NormalizedRect] = []
        dense = []
        coarse_errors = _mean_squared_errors(np.concatenate(coarse), coarse_atlas)
        offset = 0
        for coarse_samples, (pixels, grid_shape) in zip(coarse, scales):
            next_offset = offset + len(coarse_samples)
            scaled_h, scaled_w = pixels.shape[:2]
            positions = _souvenir_refine_positions(
                coarse_errors[offset:next_offset], grid_shape, preferred,
                (scaled_h - SOUVENIR_SIZE + 1, scaled_w - SOUVENIR_SIZE + 1),
            )
            offset = next_offset
            dx, dy = (right - left) / scaled_w, (bottom - top) / scaled_h
            for y, x in positions:
                rect = NormalizedRect(
                    (left + x * dx) / width, (top + y * dy) / height,
                    SOUVENIR_SIZE * dx / width, SOUVENIR_SIZE * dy / height,
                )
                if not _overlaps(rect, blocked):
                    locations.append(rect)
                    dense.append(pixels[y + _MASK_Y, x + _MASK_X].ravel())
        if not dense:
            return []
        errors = _mean_squared_errors(np.stack(dense), dense_atlas)
        first = errors.argmin(axis=1)
        samples = np.arange(len(locations))
        best_error = np.sqrt(errors[samples, first])
        errors[samples, first] = np.inf
        gap = np.sqrt(errors.min(axis=1)) - best_error
        accepted: list[tuple[int, float, NormalizedRect]] = []
        centers: list[tuple[float, float, float]] = []
        for idx in np.argsort(best_error):
            if best_error[idx] > 0.115:
                break
            if gap[idx] < 0.025:
                continue
            key_idx = int(first[idx])
            if filter_relics is not None and self._souvenir_keys[key_idx] not in filter_relics:
                continue
            rect = locations[idx]
            cx = (rect.x + rect.width / 2) * width
            cy = (rect.y + rect.height / 2) * height
            radius = rect.width * width / 2
            if any(math.hypot(cx - x, cy - y) < max(radius, r) for x, y, r in centers):
                continue
            centers.append((cx, cy, radius))
            accepted.append((key_idx, float(best_error[idx]), rect))
        accepted.sort(key=lambda match: (match[2].y, match[2].x))
        return [
            DetectedShopIcon(f"{kind}_{idx}", self._souvenir_keys[key], rect, 1.0 - error, kind)
            for idx, (key, error, rect) in enumerate(accepted, 1)
        ]
