import numpy as np
import pytest
from PIL import Image, ImageDraw

from midway_assistant.screen import NormalizedRect
from midway_assistant.shop_highlight import DetectedShopIcon, IconTemplate, ShopHighlighter, enrich_part_cards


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


def test_souvenir_scan_center_crops_rectangular_relic_art_like_dota_hud():
    from PIL import ImageOps

    wide_colors = np.random.default_rng(42).integers(20, 235, (6, 9, 3), dtype=np.uint8)
    wide_art = Image.fromarray(wide_colors).resize((88, 64), Image.Resampling.BICUBIC)
    other_art = icon_art(99)
    matcher = ShopHighlighter((), relic_templates=[
        IconTemplate.from_image("wide_relic", wide_art),
        IconTemplate.from_image("square_relic", other_art),
    ])
    screenshot = Image.new("RGB", (960, 540), (16, 17, 24))
    # Dota renders rectangular relic icons cover-fitted (center-cropped) inside circular HUD slots.
    cropped = ImageOps.fit(wide_art, (30, 30), method=Image.Resampling.BILINEAR)
    paste_souvenir(screenshot, cropped, 730, 492, 30)

    hits = matcher.scan_souvenirs(screenshot, ("wide_relic",))
    assert [hit.item for hit in hits] == ["wide_relic"]


def test_limited_relic_scan_never_overlaps_detected_limited_equipment():
    arts = {name: icon_art(idx) for idx, name in enumerate(("product", "alternate", "offer", "other_relic"), 20)}
    # Make a watched souvenir reuse the exact same art as the limited equipment offer to prove overlap suppression.
    matcher = ShopHighlighter(
        (IconTemplate.from_image(name, arts[name]) for name in ("product", "alternate", "offer")),
        relic_templates=[
            IconTemplate.from_image("item_dark_carnival_relic_fake", arts["offer"]),
            IconTemplate.from_image("item_dark_carnival_relic_other", arts["other_relic"]),
        ],
    )
    screenshot = Image.new("RGB", (960, 540), (15, 12, 20))
    screenshot.paste(arts["product"].resize((36, 26), Image.Resampling.BILINEAR), (235, 93))
    screenshot.paste(arts["alternate"].resize((36, 26), Image.Resampling.BILINEAR), (310, 93))
    screenshot.paste(arts["offer"].resize((28, 20), Image.Resampling.BILINEAR), (649, 180))

    result = matcher.scan_shop(
        screenshot,
        product_candidates=("product", "alternate"),
        items_catalog={"product": {"recipes": []}},
        limited_candidates=("offer",),
        watched_relics=("item_dark_carnival_relic_fake",),
        slot_count=3,
    )
    assert result is not None
    assert [(icon.item, icon.kind) for icon in result.icons] == [
        ("product", "product"), ("offer", "limited"),
    ]


def test_enrich_part_cards_clamps_at_gold_card_bottom_border():
    part = DetectedShopIcon(
        item="staff_of_wizardry",
        rect=NormalizedRect(100 / 960, 100 / 540, 31 / 960, 22 / 540),
        score=0.95,
        slot=0,
        kind="part",
    )

    # Pure top card ending at a warm-gold border (y=128), with a lower un-watched card's
    # green positive-affix strip drawn underneath (y=148..160).
    pure_img = Image.new("RGB", (960, 540), (18, 16, 22))
    draw = ImageDraw.Draw(pure_img)
    draw.line((95, 128, 227, 128), fill=(190, 165, 115), width=1)
    draw.rectangle((104, 148, 175, 160), fill=(40, 165, 70))

    (enriched_pure,) = enrich_part_cards(pure_img, (part,))
    assert enriched_pure.has_eldritch is False
    assert enriched_pure.has_positive_affix is False
    assert enriched_pure.card_rect is not None
    assert (enriched_pure.card_rect.y + enriched_pure.card_rect.height) * 540 == pytest.approx(128, abs=1)

    # Even when an overlay blocks <50% of the gold border width, clamping still works.
    partial_block = NormalizedRect(100 / 960, 124 / 540, 40 / 960, 10 / 540)
    (enriched_blocked,) = enrich_part_cards(pure_img, (part,), blocked=partial_block)
    assert enriched_blocked.has_positive_affix is False
    assert enriched_blocked.card_rect is not None
    assert (enriched_blocked.card_rect.y + enriched_blocked.card_rect.height) * 540 == pytest.approx(128, abs=1)

    # When the green strip sits above the card's own gold bottom border (y=168), it IS detected.
    affix_img = Image.new("RGB", (960, 540), (18, 16, 22))
    draw = ImageDraw.Draw(affix_img)
    draw.rectangle((104, 138, 175, 150), fill=(40, 165, 70))
    draw.line((95, 168, 227, 168), fill=(190, 165, 115), width=1)

    (enriched_affix,) = enrich_part_cards(affix_img, (part,))
    assert enriched_affix.has_eldritch is False
    assert enriched_affix.has_positive_affix is True
    assert enriched_affix.card_rect is not None
    assert (enriched_affix.card_rect.y + enriched_affix.card_rect.height) * 540 == pytest.approx(168, abs=1)
