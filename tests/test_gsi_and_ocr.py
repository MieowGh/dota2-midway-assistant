import pytest

from midway_assistant.gsi import GSIState, parse_gsi_payload
from midway_assistant.round_ocr import parse_round_text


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
