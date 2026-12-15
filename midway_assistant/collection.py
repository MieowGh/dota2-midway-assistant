"""Private collection checklist and recognition of large souvenir choice icons."""
from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .screen import NormalizedRect


def read_collection(path, relics):
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set(), True
    if not isinstance(raw, dict) or not isinstance(raw.get("missing"), list):
        return set(), True
    return {k for k in raw["missing"] if isinstance(k, str) and k in relics}, raw.get("enabled") is not False


def hero_targets(data, hero, missing):
    row = data["heroes"][hero]
    return missing.intersection(row["relic"] + row["flex"])


@lru_cache(maxsize=184)
def _templates(path: Path):
    with Image.open(path) as im:
        src = np.asarray(im.convert("RGB"))
    result = []
    # Match the center square, excluding decorative rims and corner badges.
    for side in (19, 22, 25, 29, 33, 38, 44, 51, 59, 68, 78):
        rgb = cv2.resize(src, (side, side), interpolation=cv2.INTER_AREA)
        pad = round(side * .17)
        core = rgb[pad:-pad, pad:-pad]
        result.append((side, pad, core, cv2.cvtColor(core, cv2.COLOR_RGB2GRAY)))
    return result


def find_choices(image, paths, blocked=None):
    """Only look for active targets away from the bottom inventory strip."""
    if not paths or image.height < 360:
        return ()
    h, w = 360, round(360 * image.width / image.height)
    if not 1.4 <= w / h <= 2.6:
        return ()
    rgb = np.asarray(image.convert("RGB").resize((w, h), Image.Resampling.BILINEAR))
    top, left = 36, round(w * .08)
    gray = cv2.cvtColor(rgb[top:288, left:w-left], cv2.COLOR_RGB2GRAY)
    hits = []
    for key, path in paths:
        try:
            candidates = _templates(path)
        except (OSError, ValueError):
            continue
        best, box = .75, None
        for side, pad, core, template in candidates:
            score_map = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(score_map)
            if score < best:
                continue
            x, y = x + left, y + top
            sample = rgb[y:y+len(core), x:x+len(core)]
            if cv2.absdiff(core, sample).mean() > (22 if score < .8 else 39):
                continue
            rect = NormalizedRect((x-pad)/w, (y-pad)/h, side/w, side/h)
            if blocked and (rect.x < blocked.x + blocked.width and blocked.x < rect.x + rect.width
                            and rect.y < blocked.y + blocked.height and blocked.y < rect.y + rect.height):
                continue
            best, box = score, rect
        if box:
            hits.append((key, box))
    return tuple(hits)
