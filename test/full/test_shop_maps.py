from pathlib import Path

from game.system.character_appearance import CharacterAppearance
from game.system.configuration import load_settings
from game.system.gameplay.dungeon.fixed_map import load_fixed_map, save_fixed_map
from game.system.gameplay.npc import NpcSequence


def test_shops_are_independent_and_have_distinct_npcs(tmp_path):
    maps = Path(__file__).resolve().parents[2] / 'game/value/maps'
    for name in ('inn.yml', 'item_shop.yml'):
        (tmp_path / name).write_text((maps / name).read_text(encoding='utf-8'), encoding='utf-8')
    inn = load_fixed_map(tmp_path / 'inn.yml')
    shop = load_fixed_map(tmp_path / 'item_shop.yml')
    assert inn['terrain'] == shop['terrain']
    assert set(inn['npcs']) == {'inn_attendant'}
    assert set(shop['npcs']) == {'item_shopkeeper'}
    inn['elevations'][1][1] = 1
    save_fixed_map(inn, tmp_path / 'inn.yml')
    assert load_fixed_map(tmp_path / 'inn.yml')['elevations'][1][1] == 1
    assert load_fixed_map(tmp_path / 'item_shop.yml')['elevations'][1][1] == 0


def test_shop_npc_appearances_and_sequences_are_valid():
    appearance = CharacterAppearance(load_settings('renderer.yml')['player_sprite']['parts'])
    profiles = load_settings('npcs.yml')['npcs']
    for npc_id in ('inn_attendant', 'item_shopkeeper'):
        profile = profiles[npc_id]
        assert appearance.resolve(profile['appearance']) == {**appearance.resolve(profile['appearance']), **profile['appearance']}
        NpcSequence({'open_guild_menu'}).start(profile['name'], profile['sequence'])
