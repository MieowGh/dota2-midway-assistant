import numpy as np
import pytest
from PIL import Image, ImageDraw

from midway_assistant.screen import NormalizedRect
from midway_assistant.shop_highlight import IconTemplate, ShopHighlighter


def icon_art(seed):
    colors = np.random.default_rng(seed).integers(20, 235, (6, 6, 3), dtype=np.uint8)
    return Image.fromarray(colors).resize((48, 48), Image.Resampling.BICUBIC)


def paste_souvenir(screenshot, art, left, top, size):
    mask = Image.new("L", (size, size))
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    screenshot.paste(art.resize((size, size), Image.Resampling.BILINEAR), (left, top), mask)


def test_souvenir_scan_keeps_two_rows_and_falls_back_to_the_full_atlas():
    arts = {name: icon_art(idx) for idx, name in enumerate(("top", "bottom", "blocked"), 1)}
    matcher = ShopHighlighter((), relic_templates=[IconTemplate.from_image(name, art) for name, art in arts.items()])
    screenshot = Image.new("RGB", (960, 540), (16, 17, 24))
    paste_souvenir(screenshot, arts["top"], 700, 482, 29)
    paste_souvenir(screenshot, arts["bottom"], 706, 515, 18)
    paste_souvenir(screenshot, arts["blocked"], 755, 495, 24)
    paste_souvenir(screenshot, arts["top"], 645, 500, 24)

    hits = matcher.scan_souvenirs(
        screenshot, ("top",), NormalizedRect(748 / 960, 490 / 540, 40 / 960, 38 / 540),
    )

    assert [hit.item for hit in hits] == ["top", "bottom"]
    assert all(hit.kind == "souvenir" for hit in hits)
    assert [hit.rect.width * 960 for hit in hits] == pytest.approx([29, 18], abs=2)
    assert [hit.rect.y * 540 for hit in hits] == pytest.approx([482, 515], abs=2)


def test_souvenir_scan_requires_a_gap_from_nonpreferred_templates():
    shared = icon_art(5)
    matcher = ShopHighlighter((), relic_templates=[
        IconTemplate.from_image("suggested", shared),
        IconTemplate.from_image("other", shared),
    ])
    screenshot = Image.new("RGB", (960, 540), (16, 17, 24))
    paste_souvenir(screenshot, shared, 740, 494, 24)

    assert matcher.scan_souvenirs(screenshot, ("suggested",)) == []


def test_shop_scan_uses_forced_layout_and_finds_unwatched_limited_offer():
    arts = {name: icon_art(idx) for idx, name in enumerate(("product", "alternate", "direct", "other", "offer"), 6)}
    matcher = ShopHighlighter(IconTemplate.from_image(name, art) for name, art in arts.items())
    screenshot = Image.new("RGB", (960, 540), (15, 12, 20))
    screenshot.paste(arts["product"].resize((36, 26), Image.Resampling.BILINEAR), (235, 93))
    screenshot.paste(arts["alternate"].resize((36, 26), Image.Resampling.BILINEAR), (310, 93))
    screenshot.paste(arts["direct"].resize((31, 22), Image.Resampling.BILINEAR), (192, 160))
    screenshot.paste(arts["other"].resize((31, 22), Image.Resampling.BILINEAR), (192, 190))
    screenshot.paste(arts["offer"].resize((28, 20), Image.Resampling.BILINEAR), (649, 180))

    result = matcher.scan_shop(
        screenshot,
        product_candidates=("product", "alternate"),
        items_catalog={"product": {"recipes": [{"components": [{"id": "direct", "quantity": 1}]}]}},
        limited_candidates=("offer",),
        wanted_components=("direct", "other"),
        slot_count=3,
    )

    assert result is not None
    assert result.slot_count == 3
    assert [(icon.item, icon.kind) for icon in result.icons] == [
        ("product", "product"), ("direct", "part"), ("other", "part"), ("offer", "limited"),
    ]
    assert result.icons[-1].rect.width * 960 == pytest.approx(28)
