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
    pure_img = Image.new("RGB", (960, 540), (28, 28, 30))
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
    affix_img = Image.new("RGB", (960, 540), (28, 28, 30))
    draw = ImageDraw.Draw(affix_img)
    draw.rectangle((104, 138, 175, 150), fill=(40, 165, 70))
    draw.line((95, 168, 227, 168), fill=(190, 165, 115), width=1)

    (enriched_affix,) = enrich_part_cards(affix_img, (part,))
    assert enriched_affix.has_eldritch is False
    assert enriched_affix.has_positive_affix is True
    assert enriched_affix.card_rect is not None
    assert (enriched_affix.card_rect.y + enriched_affix.card_rect.height) * 540 == pytest.approx(168, abs=1)


def test_enrich_part_cards_clamps_at_dark_purple_wood_gap():
    part = DetectedShopIcon(
        item="item_voodoo_mask",
        rect=NormalizedRect(100 / 960, 100 / 540, 31 / 960, 22 / 540),
        score=0.92,
        slot="part_2_item_voodoo_mask_0",
        kind="part",
    )

    # Dark-slate card (no gold border) with a green positive augment (y=134..148),
    # separated from a lower red eldritch card (y=168..184) by dark purple wood rows (y=154..160).
    img = Image.new("RGB", (960, 540), (26, 30, 36))
    draw = ImageDraw.Draw(img)
    draw.rectangle((104, 134, 180, 148), fill=(36, 155, 68))
    draw.rectangle((95, 154, 227, 160), fill=(22, 16, 26))
    draw.rectangle((104, 168, 180, 184), fill=(125, 32, 34))

    (enriched,) = enrich_part_cards(img, (part,))
    assert enriched.has_positive_affix is True
    assert enriched.has_eldritch is False
    assert enriched.card_rect is not None
    assert (enriched.card_rect.y + enriched.card_rect.height) * 540 == pytest.approx(154, abs=1)


def test_scan_shop_requires_two_products_and_rejects_flat_dark_text_patches():
    rng = np.random.default_rng(77)
    prod_a = icon_art(71)
    prod_b = icon_art(72)
    # Build a dark low-variance icon template similar to gloves/boots.
    dark_arr = rng.integers(18, 65, (6, 6, 3), dtype=np.uint8)
    dark_arr[1:5, 1:5, 1] = np.clip(dark_arr[1:5, 1:5, 1] + 45, 0, 255)
    dark_part = Image.fromarray(dark_arr).resize((48, 48), Image.Resampling.BICUBIC)
    matcher = ShopHighlighter(
        IconTemplate.from_image(name, art)
        for name, art in (("prod_a", prod_a), ("prod_b", prod_b), ("dark_part", dark_part))
    )

    # Only 1 top product visible in auto mode (e.g., stray gameplay match) must NOT open shop mode.
    single_shot = Image.new("RGB", (960, 540), (15, 12, 20))
    single_shot.paste(prod_a.resize((36, 26), Image.Resampling.BILINEAR), (235, 93))
    assert matcher.scan_shop(
        single_shot,
        product_candidates=("prod_a", "prod_b"),
        items_catalog={},
        limited_candidates=(),
        wanted_components=("dark_part",),
    ) is None

    # With 2 real top products, a flat dark-green text box in the part strip must NOT match dark_part,
    # while the real dark_part icon below it still matches cleanly.
    shop_shot = Image.new("RGB", (960, 540), (15, 12, 20))
    shop_shot.paste(prod_a.resize((36, 26), Image.Resampling.BILINEAR), (235, 93))
    shop_shot.paste(prod_b.resize((36, 26), Image.Resampling.BILINEAR), (386, 93))
    draw = ImageDraw.Draw(shop_shot)
    draw.rectangle((188, 160, 240, 186), fill=(32, 52, 34))
    shop_shot.paste(dark_part.resize((31, 22), Image.Resampling.BILINEAR), (192, 215))

    result = matcher.scan_shop(
        shop_shot,
        product_candidates=("prod_a", "prod_b"),
        items_catalog={},
        limited_candidates=(),
        wanted_components=("dark_part",),
        slot_count=3,
    )
    assert result is not None
    parts = [icon for icon in result.icons if icon.kind == "part"]
    assert len(parts) == 1
    assert parts[0].item == "dark_part"
    assert parts[0].rect.y * 540 == pytest.approx(215, abs=2)


def test_souvenir_scan_detects_cooldown_digits_and_radial_shadow():
    arts = {name: icon_art(idx) for idx, name in enumerate(("shield", "nova", "decoy"), 31)}
    matcher = ShopHighlighter((), relic_templates=[IconTemplate.from_image(name, art) for name, art in arts.items()])
    screenshot = Image.new("RGB", (960, 540), (16, 17, 24))

    for offset, (name, text, shade_frac, shade_gain) in enumerate((
        ("shield", "4", 0.35, 0.45),
        ("nova", "21", 1.0, 0.30),
    )):
        tile = arts[name].resize((26, 26), Image.Resampling.BILINEAR)
        pixels = np.asarray(tile, dtype=np.float32)
        pixels[:, : round(26 * shade_frac), :] *= shade_gain
        shaded = Image.fromarray(pixels.astype(np.uint8))
        ImageDraw.Draw(shaded).text((9 if len(text) == 1 else 6, 8), text, fill=(248, 248, 248))
        paste_souvenir(screenshot, shaded, 695 + offset * 38, 495, 26)

    hits = matcher.scan_souvenirs(screenshot, ("shield", "nova"))
    assert [hit.item for hit in hits] == ["shield", "nova"]


def test_souvenir_cooldown_scan_ignores_identical_templates_and_empty_hud():
    shared = icon_art(77)
    matcher = ShopHighlighter((), relic_templates=[
        IconTemplate.from_image("first", shared),
        IconTemplate.from_image("second", shared),
    ])
    screenshot = Image.new("RGB", (960, 540), (16, 17, 24))
    tile = shared.resize((26, 26), Image.Resampling.BILINEAR)
    pixels = np.asarray(tile, dtype=np.float32)
    pixels[:, :13, :] *= 0.45
    shaded = Image.fromarray(pixels.astype(np.uint8))
    ImageDraw.Draw(shaded).text((9, 8), "4", fill=(248, 248, 248))
    paste_souvenir(screenshot, shaded, 720, 495, 26)

    assert matcher.scan_souvenirs(screenshot, ("first",)) == []
    assert matcher.scan_souvenirs(Image.new("RGB", (960, 540), (16, 17, 24)), ("first",)) == []


def test_shop_scan_detects_bottom_extra_recipes_and_lit_column_scroll():
    from midway_assistant.shop_highlight import LAYOUT_3_SLOTS

    names = ("prod_a", "prod_b", "prod_c", "extra_lens", "extra_staff", "decoy", "recipe_scroll")
    arts = {name: icon_art(idx) for idx, name in enumerate(names, 91)}
    matcher = ShopHighlighter([IconTemplate.from_image(name, art) for name, art in arts.items()])
    screenshot = Image.new("RGB", (960, 540), (24, 18, 34))

    # Paste 3 top products along LAYOUT_3_SLOTS.
    for (cx, cy, rw, rh), name in zip(LAYOUT_3_SLOTS, ("prod_a", "prod_b", "prod_c")):
        w, h = round(rw * 960), round(rh * 540)
        x, y = round(cx * 960 - w / 2), round(cy * 540 - h / 2)
        screenshot.paste(arts[name].resize((w, h), Image.Resampling.BILINEAR), (x, y))

    # Paste two craftable items in the horizontal bottom "Craft from Inventory" strip (~y=407).
    screenshot.paste(arts["extra_lens"].resize((28, 20), Image.Resampling.BILINEAR), (340, 405))
    screenshot.paste(arts["extra_staff"].resize((28, 20), Image.Resampling.BILINEAR), (440, 405))

    # Paste a lit (buyable) recipe scroll centered in column 1 (prod_a) and a dimmed (unbuyable) scroll in column 2 (prod_b).
    col1_x = round(LAYOUT_3_SLOTS[0][0] * 960 - 17 - 14)
    col2_x = round(LAYOUT_3_SLOTS[1][0] * 960 - 17 - 14)
    screenshot.paste(arts["recipe_scroll"].resize((28, 20), Image.Resampling.BILINEAR), (col1_x, 290))
    dim_scroll = Image.fromarray(
        (np.asarray(arts["recipe_scroll"].resize((28, 20), Image.Resampling.BILINEAR), dtype=np.float32) * 0.17).astype(np.uint8)
    )
    screenshot.paste(dim_scroll, (col2_x, 290))

    catalog = {
        "prod_a": {"recipes": [{"scrollCost": 600, "components": [{"id": "decoy", "quantity": 1}]}]},
        "prod_b": {"recipes": [{"scrollCost": 500, "components": [{"id": "decoy", "quantity": 1}]}]},
        "prod_c": {"recipes": []},
        "extra_lens": {"recipes": [{"scrollCost": 600, "components": [{"id": "decoy", "quantity": 1}]}]},
        "extra_staff": {"recipes": [{"scrollCost": 450, "components": [{"id": "decoy", "quantity": 1}]}]},
        "decoy": {"recipes": []},
    }
    res = matcher.scan_shop(
        screenshot,
        product_candidates=("prod_a", "prod_b", "prod_c", "extra_lens", "extra_staff", "decoy"),
        items_catalog=catalog,
        limited_candidates=(),
        wanted_components=("prod_a", "prod_b", "extra_lens", "extra_staff", "recipe_scroll"),
    )
    assert res is not None and res.slot_count == 3
    recipes = [(ic.slot, ic.item) for ic in res.icons if ic.kind == "recipe"]
    assert ("recipe_extra_extra_lens", "extra_lens") in recipes
    assert ("recipe_extra_extra_staff", "extra_staff") in recipes
    assert ("recipe_col_1", "prod_a") in recipes
    # Dimmed (unbuyable) column 2 scroll must not be detected.
    assert all(slot != "recipe_col_2" for slot, _ in recipes)


def test_duplicate_souvenir_art_requires_unique_hero_pool():
    art = icon_art(5)
    matcher = ShopHighlighter((), relic_templates=[
        IconTemplate.from_image(name, art) for name in ("first", "second")
    ])
    frame = Image.new("RGB", (960, 540), (16, 17, 24))
    paste_souvenir(frame, art, 740, 494, 24)
    assert not matcher.scan_souvenirs(frame, hero_pool={"first", "second"})
    assert [hit.item for hit in matcher.scan_souvenirs(frame, hero_pool={"second"})] == ["second"]
