"""装備と最大値に依存する状態を一緒に保存する。"""
from random import Random

import pytest

from game.save.save_logic import SaveData
from game.system.gameplay.player_state import PlayerState
from game.system.gameplay.weapon_generation import generate_weapon


def test_equipment_switch_saves_clamped_hp_and_magic_for_restart(tmp_path):
    save = SaveData(tmp_path / 'save.yml')
    player = PlayerState.create()
    weapon = generate_weapon('F', 'warrior', 'sword', Random(4))
    weapon['bonuses']['hp'] = 20
    weapon['bonuses']['mp'] = 2
    player.equip('weapon', player.add_generated_weapon(weapon))
    player.hp = player.max_hp
    player.magic_uses = {name: player.magic_capacity(name) for name in player.magic_uses}
    save.path.write_text('other: retained\n', encoding='utf-8')
    save.save_player_state(player, 'village', (4, 5))
    save.save_magic(player)

    player.equip('weapon', None)
    save.save_equipment(player)
    restored = PlayerState.create()
    restored.weapon_instances.update(save.load_generated_weapons())
    for slot, item_id in save.load_equipment().items():
        restored.equip(slot, item_id)
    stored = save.load_player_state()
    assert stored['hp'] == player.hp == restored.max_hp
    assert stored['map'] == 'village' and stored['position'] == [4, 5]
    assert save.load_magic(restored)['uses'] == player.magic_uses
    assert save.load()['other'] == 'retained'


def test_equipment_save_on_empty_data_does_not_create_partial_player_state(tmp_path):
    save = SaveData(tmp_path / 'save.yml')
    player = PlayerState.create()
    save.save_equipment(player)
    assert save.load_player_state() is None
    assert save.load_magic(player)['uses'] == player.magic_uses


def test_equipment_save_failure_preserves_previous_data(tmp_path, monkeypatch):
    save = SaveData(tmp_path / 'save.yml')
    player = PlayerState.create()
    save.save_player_state(player, 'village', (1, 2))
    before = save.path.read_bytes()
    player.equip('shield', 'training_shield')
    monkeypatch.setattr('game.save.save_logic.os.replace',
                        lambda *_: (_ for _ in ()).throw(OSError('write failed')))
    with pytest.raises(OSError, match='write failed'):
        save.save_equipment(player)
    assert save.path.read_bytes() == before
    assert list(tmp_path.glob('.savedata-*.tmp')) == []
