"""装備の所持・破棄・保存失敗時の復元を検証する。"""

from random import Random

import pytest

from game.system.configuration import load_settings
from game.system.gameplay.player_state import PlayerState
from game.system.gameplay.weapon_generation import generate_weapon


@pytest.mark.parametrize('slot', ['weapon', 'shield', 'armor', 'staff'])
def test_discard_and_restore_static_equipment(slot):
    player = PlayerState.create()
    item = player.owned_equipment[slot][0]
    if getattr(player, f'{slot}_id') == item:
        with pytest.raises(ValueError):
            player.discard_equipment(slot, item)
        player.equip(slot, None)
    before = list(player.owned_equipment[slot])
    record = player.discard_equipment(slot, item)
    assert item not in player.owned_equipment[slot]
    with pytest.raises(ValueError):
        player.equip(slot, item)
    player.restore_discarded_equipment(record)
    assert player.owned_equipment[slot] == before
    player.equip(slot, item)
    assert getattr(player, f'{slot}_id') == item


def test_generated_weapon_discard_restores_same_individual_and_position():
    player = PlayerState.create()
    first = generate_weapon('F', 'thief', 'sword', Random(2))
    second = generate_weapon('F', 'warrior', 'axe', Random(3))
    player.add_generated_weapon(first)
    player.add_generated_weapon(second)
    before = list(player.owned_equipment['weapon'])
    record = player.discard_equipment('weapon', first['id'])
    assert first['id'] not in player.weapon_instances
    assert first['id'] not in player.owned_equipment['weapon']
    player.restore_discarded_equipment(record)
    assert player.owned_equipment['weapon'] == before
    assert player.weapon_instances[first['id']] == first


def test_legacy_ownership_includes_former_choices_equipped_and_instances():
    player = PlayerState.create()
    weapon = generate_weapon('F', 'thief', 'sword', Random(4))
    player.add_generated_weapon(weapon)
    player.initialize_legacy_equipment({'weapon': 'training_spear', 'shield': None, 'staff': None, 'armor': None})
    assert {'training_sword', 'training_spear', weapon['id']} <= set(player.owned_equipment['weapon'])
    assert set(player.owned_equipment['shield']) == set(load_settings('shields.yml'))
    assert set(player.owned_equipment['armor']) == set(load_settings('armors.yml'))
    player.equip('weapon', 'training_spear')


def test_owned_data_validates_duplicates_unowned_instances_and_slot():
    player = PlayerState.create()
    weapon = generate_weapon('F', 'thief', 'sword', Random(5))
    player.add_generated_weapon(weapon)
    owned = {slot: list(items) for slot, items in player.owned_equipment.items()}
    owned['weapon'].remove(weapon['id'])
    with pytest.raises(ValueError):
        player.set_owned_equipment(owned)
    owned['weapon'].append(weapon['id'])
    owned['shield'].append(owned['shield'][0])
    with pytest.raises(ValueError):
        player.set_owned_equipment(owned)
