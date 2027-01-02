from random import Random

import pygame
import pytest

from game.save.save_logic import SaveData
from game.system.gameplay.player_state import PlayerState
from game.system.gameplay.weapon_generation import generate_weapon
from game.system.operate import BattleReactionOperate
from game.system.ui.menu import Menu


def test_budget_penalty_and_skill_rank():
    for rank in ('F', 'E', 'D', 'C', 'B', 'A', 'S', 'SS'):
        for seed in range(30):
            weapon = generate_weapon(rank, 'thief', 'dagger', Random(seed))
            assert sum(weapon['points'].values()) == weapon['budget']
            assert (weapon['skill'] is not None) == (rank in ('B', 'A', 'S', 'SS'))
            if weapon['skill'] is not None:
                assert weapon['skill']['id'] == 'backstab'


def test_individual_id_and_saved_weapon_are_stable(tmp_path):
    first = generate_weapon('B', 'warrior', 'sword', Random(7))
    second = generate_weapon('B', 'warrior', 'sword', Random(7))
    assert first['id'] != second['id']
    assert first['bonuses'] == second['bonuses']
    player = PlayerState.create()
    player.add_generated_weapon(first)
    player.add_generated_weapon(second)
    player.equip('weapon', first['id'])
    store = SaveData(tmp_path / 'save.yml')
    store.save_equipment(player)
    assert store.load_generated_weapons()[first['id']] == first
    assert store.load_equipment()['weapon'] == first['id']
    assert player.equipment_skills['stun']['count'] == 1


def test_equipment_switch_removes_previous_bonuses():
    player = PlayerState.create()
    initial_attack, initial_hp, initial_speed = player.attack_power, player.max_hp, player.speed
    weapon = generate_weapon('F', 'brute', 'axe', Random(1))
    player.add_generated_weapon(weapon)
    player.equip('weapon', weapon['id'])
    assert player.attack_power == initial_attack + weapon['base_attack'] + weapon['bonuses']['attack']
    player.equip('weapon', 'training_sword')
    assert (player.attack_power, player.max_hp, player.speed) == (initial_attack, initial_hp, initial_speed)


def test_menu_shows_rank_and_rolled_stats_of_generated_weapon():
    pygame.init()
    screen = pygame.display.set_mode((960, 600))
    player = PlayerState.create()
    weapon = generate_weapon('B', 'warrior', 'sword', Random(3))
    player.add_generated_weapon(weapon)
    menu = Menu(player, BattleReactionOperate(exploration=False, lock_space=False))
    menu.open()
    menu.category_index = next(i for i, entry in enumerate(menu.entries) if entry['content'] == 'equipment')
    menu._enter_equipment()
    menu.equipment_slot_index = 2
    menu.mode = 'equipment_list'
    menu.item_index = menu._slot_items('weapon').index(weapon['id'])
    assert menu._selected_equipment() == ('weapon', weapon['id'])
    assert menu._equipment_definition('weapon', weapon['id'])['skill']['name'] == 'スタン'
    menu.draw(screen)
    assert menu.item_images


def test_discard_asks_first_and_keeps_equipped_weapon(tmp_path):
    pygame.init()
    screen = pygame.display.set_mode((960, 600))
    player = PlayerState.create()
    weapon = generate_weapon('F', 'thief', 'sword', Random(1))
    player.add_generated_weapon(weapon)
    controls = BattleReactionOperate(exploration=False, lock_space=False)
    menu = Menu(player, controls)
    menu.open()
    menu._enter_equipment()
    menu.equipment_slot_index = 2
    menu.mode = 'equipment_list'
    menu.item_index = menu._slot_items('weapon').index(weapon['id'])

    def press(key):
        return menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=key))

    player.equip('weapon', weapon['id'])
    press(controls.reaction_key)
    press(controls.movement.settings.move_down)
    press(controls.reaction_key)
    assert menu.mode == 'equipment_action' and weapon['id'] in player.weapon_instances
    player.equip('weapon', 'training_sword')

    press(controls.reaction_key)
    menu.draw(screen)
    press(controls.reaction_key)  # 最初は「いいえ」
    assert menu.mode == 'equipment_list' and weapon['id'] in player.weapon_instances

    press(controls.reaction_key)
    press(controls.movement.settings.move_down)
    press(controls.reaction_key)
    press(controls.movement.settings.move_left)
    assert press(controls.reaction_key) == 'weapon_discarded'
    assert ('weapon', weapon['id']) not in menu._equipment_choices()
    store = SaveData(tmp_path / 'save.yml')
    store.save_equipment(player)
    assert store.load_generated_weapons() == {}
    menu.draw(screen)

    menu.restore_discarded()
    assert player.weapon_instances[weapon['id']] == weapon


@pytest.mark.parametrize(('slot_index', 'slot', 'item_id'), [
    (0, 'armor', 'training_armor'),
    (1, 'shield', 'training_shield'),
    (2, 'weapon', 'training_sword'),
    (3, 'staff', 'training_staff'),
])
def test_equipment_categories_equip_unequip_and_discard(tmp_path, slot_index, slot, item_id):
    pygame.init()
    screen = pygame.display.set_mode((960, 600))
    player = PlayerState.create()
    controls = BattleReactionOperate(exploration=False, lock_space=False)
    menu = Menu(player, controls)
    menu.open()
    menu.category_index = next(i for i, entry in enumerate(menu.entries) if entry['content'] == 'equipment')
    menu._enter_equipment()
    menu.equipment_slot_index = slot_index
    press = lambda key: menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=key))
    press(controls.reaction_key)
    menu.item_index = menu._slot_items(slot).index(item_id)
    menu.draw(screen)
    press(controls.reaction_key)
    was_equipped = getattr(player, slot + '_id') == item_id
    assert press(controls.reaction_key) == 'equipment_changed'
    assert getattr(player, slot + '_id') == (None if was_equipped else item_id)
    if not was_equipped:
        press(controls.reaction_key)
        assert press(controls.reaction_key) == 'equipment_changed'
    press(controls.reaction_key)
    press(controls.movement.settings.move_down)
    press(controls.reaction_key)
    assert menu.mode == 'discard'
    press(controls.movement.settings.move_left)
    assert press(controls.reaction_key) == 'weapon_discarded'
    assert item_id not in menu._slot_items(slot)
    store = SaveData(tmp_path / 'save.yml')
    store.save_equipment(player)
    restored = PlayerState.create()
    restored.set_owned_equipment(store.load_owned_equipment())
    assert item_id not in restored.owned_equipment[slot]
