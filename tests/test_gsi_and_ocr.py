import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from midway_assistant.gsi import (
    GSI_HOST,
    GSI_PATH,
    GSIServer,
    GSIState,
    install_gsi_config,
    parse_gsi_payload,
    read_installed_gsi_token,
)
from midway_assistant.round_ocr import RoundOcr, _prepare_ocr_image, parse_header_texts, parse_round_text


def test_gsi_reads_the_local_player_items_and_relics():
    relic_a = "item_dark_carnival_relic_gatling_core"
    relic_b = "item_dark_carnival_relic_flux_repulsor"
    state = parse_gsi_payload(
        {
            "hero": {
                "name": "npc_dota_hero_arc_warden",
                "aghanims_shard": True,
                "aghanims_scepter": False,
            },
            "player": {"gold": 1730, "gold_reliable": 300, "gold_unreliable": 600},
            "items": {
                "slot8": {"name": relic_a},
                "slot0": {"name": "item_blink"},
                "slot1": {"name": "empty"},
                "stash1": {"name": "item_ultimate_scepter"},
                "stash0": {"name": relic_b},
                "stash2": {"name": relic_a},
                "teleport0": {"name": "item_tpscroll"},
            },
        }
    )

    assert state.hero_id == "arc_warden"
    assert state.gold == 1730
    assert state.inventory == ("item_blink", relic_a, "item_tpscroll")
    assert state.stash == (relic_b, "item_ultimate_scepter", relic_a)
    assert state.has_shard and state.shard_available
    assert not state.has_scepter and state.scepter_available
    assert state.relics == (relic_a, relic_b)
    assert state.items_available


def test_gsi_falls_back_to_inventory_and_gold_components():
    state = parse_gsi_payload(
        {
            "player": {"gold_reliable": 0, "gold_unreliable": "950"},
            "items": {
                "slot0": {"name": "item_aghanims_shard"},
                "slot1": {"name": "item_ultimate_scepter_2"},
            },
        }
    )

    assert state.hero_id is None
    assert state.gold == 950
    assert state.has_shard and state.shard_available
    assert state.has_scepter and state.scepter_available


def test_gsi_ignores_observer_teams_and_delta_history():
    payload = {
        "hero": {"team2": {"player0": {"name": "npc_dota_hero_axe"}}},
        "player": {"team2": {"player0": {"gold": 1000}}},
        "items": {"team2": {"player0": {"slot0": {"name": "item_blink"}}}},
        "previously": {"hero": {"name": "npc_dota_hero_pudge"}},
    }
    assert parse_gsi_payload(payload) == GSIState()


def test_gsi_distinguishes_zero_gold_and_empty_slots():
    state = parse_gsi_payload(
        {
            "player": {"gold": 0},
            "hero": {"name": "npc_dota_hero_base"},
            "items": {"slot0": {"name": "empty"}},
        }
    )

    assert state.hero_id is None
    assert state.gold == 0
    assert not state.inventory
    assert state.items_available
    assert not state.shard_available
    assert not state.scepter_available


def test_gsi_config_round_trip_and_server_reports_auth_mismatch(tmp_path):
    cfg_dir = tmp_path / "game" / "dota" / "cfg"
    cfg_dir.mkdir(parents=True)
    token = "valid_Test-Token_123"
    install_gsi_config(token, dota_install=tmp_path)
    assert read_installed_gsi_token(dota_install=tmp_path) == token

    states = []
    auth_errors = []
    server = GSIServer(
        token,
        states.append,
        port=0,
        on_auth_error=lambda: auth_errors.append(True),
    )
    server.start()
    try:
        url = f"http://{GSI_HOST}:{server.port}{GSI_PATH}"
        bad_body = json.dumps({"auth": {"token": "wrong"}, "player": {"gold": 50}}).encode("utf-8")
        with pytest.raises(HTTPError) as exc_info:
            urlopen(Request(url, data=bad_body, method="POST"), timeout=3)
        assert exc_info.value.code == 403
        assert len(auth_errors) == 1
        assert states == []

        good_body = json.dumps({"auth": {"token": token}, "player": {"gold": 120}}).encode("utf-8")
        with urlopen(Request(url, data=good_body, method="POST"), timeout=3) as resp:
            assert resp.status == 204
        assert len(states) == 1
        assert states[0].gold == 120
    finally:
        server.stop()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ROUND 12", 12),
        ("Round: 8\n", 8),
        ("第 １６ 回合", 16),
        ("第3轮", 3),
        (" ９ ", 9),
        ("Round 6\nRound 7", None),
        ("ROUND 0", None),
        ("ROUND 1000", None),
        ("HP 300", None),
        ("", None),
        ("关卡 1-1", 1),
        ("Stage 2-3", 8),
        ("第 1 关：终章", 4),
        ("第一幕终章", 4),
        ("Sideshow 1", 5),
        ("杂耍表演 2", 10),
        ("Stage 2 Finale", 9),
        ("盛大终场", 14),
        ("Grand Finale", 14),
    ],
)
def test_parse_round_text(text, expected):
    assert parse_round_text(text) == expected


@pytest.mark.parametrize(
    ("title", "subtitle", "expected"),
    [
        ("後臺", "下一关 2−1", (5, "backstage")),
        ("Backstage", "Sideshow 2", (9, "backstage")),
        ("后台", "没有关卡编号", (None, "backstage")),
        ("关卡 3-2", "", (11, "combat")),
        ("Stage 1-1", "", (None, "combat")),
        ("", "Stage 2-1", (None, "unknown")),
    ],
)
def test_parse_default_midway_header(title, subtitle, expected):
    assert parse_header_texts(title, subtitle) == expected


def test_default_header_crops_and_prepares_the_tight_backstage_subtitle(monkeypatch):
    screenshot = Image.new("RGB", (960, 540), (38, 38, 38))
    screenshot.paste((185, 185, 185), (480, 35, 526, 41))
    calls = []

    def recognize(image, *, scale=4, border=16):
        calls.append(_prepare_ocr_image(image, scale, border))
        return "后台" if len(calls) == 1 else "关卡 1-3"

    ocr = RoundOcr()
    monkeypatch.setattr(ocr, "recognize", recognize)

    assert ocr.read_default_header(screenshot) == (2, "backstage")
    title, subtitle = calls
    assert title.size == (400, 136)
    assert subtitle.size == (485, 70)
    assert subtitle.mode == "RGBA"
    assert subtitle.getpixel((19, 21)) == (255, 255, 255, 255)
    assert subtitle.getpixel((475, 22)) == (255, 255, 255, 255)
    assert subtitle.getpixel((30, 35)) == (255, 255, 255, 255)
    pixel = subtitle.getpixel((420, 35))
    assert pixel[3] == 255 and max(pixel[:3]) <= 4


def test_match_watched_affixes_clusters_shop_lines_and_handles_ocr_noise():
    from midway_assistant.round_ocr import OcrLine, match_watched_affixes
    from midway_assistant.screen import NormalizedRect

    lines = [
        OcrLine("共 鳴 脉 冲", NormalizedRect(0.26, 0.24, 0.04, 0.012)),
        OcrLine("COOLDOWN: -8 %", NormalizedRect(0.26, 0.26, 0.06, 0.012)),
        OcrLine("炘 之 烈 焰", NormalizedRect(0.76, 0.14, 0.05, 0.012)),
        OcrLine("冲 刺 伤 害 ： + 150", NormalizedRect(0.76, 0.16, 0.07, 0.012)),
    ]
    watched = [
        {
            "id": "affix_pulse_cd",
            "name": "冷却缩减 / 魔耗降低",
            "target": "共鸣脉冲",
            "stats": [{"key": "AbilityCooldown", "label": "冷却缩减"}],
        },
        {
            "id": "affix_fire_dash",
            "name": "冲刺伤害",
            "target": "炘之烈焰",
            "stats": [{"key": "dash_damage", "label": "冲刺伤害"}],
        },
    ]
    hits = match_watched_affixes(lines, watched)
    assert [aid for aid, _ in hits] == ["affix_fire_dash", "affix_pulse_cd"]


def test_match_watched_affixes_skips_owned_or_dimmed_cards_and_trims_item_header():
    from midway_assistant.round_ocr import OcrLine, match_watched_affixes
    from midway_assistant.screen import NormalizedRect

    watched = [
        {
            "id": "affix_gladiator",
            "name": "额外攻击力",
            "target": "格斗士，团结起来！",
            "stats": [{"key": "bonus_damage", "label": "额外攻击力"}],
        },
    ]
    # Owned text marker in cluster is skipped.
    owned_lines = [
        OcrLine("吸血面具", NormalizedRect(0.20, 0.20, 0.06, 0.015)),
        OcrLine("已拥有", NormalizedRect(0.20, 0.22, 0.05, 0.015)),
        OcrLine("格斗士，团结起来！", NormalizedRect(0.18, 0.25, 0.09, 0.015)),
        OcrLine("每个队长阵亡额外攻击力：+3", NormalizedRect(0.18, 0.27, 0.12, 0.015)),
    ]
    assert match_watched_affixes(owned_lines, watched) == []

    # Dimmed card (low text luminance) is skipped even without '已拥有' OCR line.
    card_lines = [
        OcrLine("吸血面具", NormalizedRect(0.20, 0.20, 0.06, 0.015)),
        OcrLine("格斗士，团结起来！", NormalizedRect(0.18, 0.24, 0.09, 0.015)),
        OcrLine("每个队长阵亡额外攻击力：+3", NormalizedRect(0.18, 0.26, 0.12, 0.015)),
    ]
    dim_img = Image.new("RGB", (400, 400), (85, 85, 85))
    assert match_watched_affixes(card_lines, watched, image=dim_img) == []

    # Bright buyable card matches, and the box trims off the unrelated item header above (y=0.20).
    bright_img = Image.new("RGB", (400, 400), (210, 210, 210))
    hits = match_watched_affixes(card_lines, watched, image=bright_img)
    assert len(hits) == 1
    aid, box = hits[0]
    assert aid == "affix_gladiator"
    assert box.y >= 0.23
    assert box.y + box.height <= 0.29


def test_match_limited_relics_uses_ocr_names_and_ignores_equipment():
    from midway_assistant.round_ocr import OcrLine, match_limited_relics
    from midway_assistant.screen import NormalizedRect

    watched = [
        ("item_dark_carnival_relic_gorgons_gem", {"name": "蛇发女妖宝石", "english": "Gorgon's Gem"}),
        ("item_dark_carnival_relic_shopkeepers_favor", {"name": "神秘商人的恩惠", "english": "Shopkeeper's Favor"}),
        ("item_dark_carnival_relic_sanctified_shroud", {"name": "神圣法衣", "english": "Sanctified Shroud"}),
    ]
    lines = [
        OcrLine("EUL的神圣法杖", NormalizedRect(0.79, 0.35, 0.09, 0.02)),
        OcrLine("猎鹰战刃", NormalizedRect(0.79, 0.45, 0.06, 0.02)),
        OcrLine("蛇发女妖宝石", NormalizedRect(0.79, 0.55, 0.08, 0.02)),
        # Left regular shop column must be ignored even if a name appears there.
        OcrLine("神秘商人的恩惠", NormalizedRect(0.30, 0.55, 0.08, 0.02)),
    ]
    hits = match_limited_relics(lines, watched, min_x=0.70)
    assert [key for key, _ in hits] == ["item_dark_carnival_relic_gorgons_gem"]
    _, rect = hits[0]
    assert rect.x < 0.79 and rect.x + rect.width > 0.87
