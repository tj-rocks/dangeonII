import pygame
import pytest

from game.save.save_logic import SaveData
from game.system.gameplay.player_state import PlayerState
from game.system.gameplay.combat.battle import BattleSession
from game.system.operate import BattleReactionOperate
from game.system.renderer import DungeonRenderer, OneHandedSwordAction
from game.system.ui.menu import Menu


def test_equipment_bonuses_and_save_roundtrip(tmp_path):
    player = PlayerState.create()
    base = player.damage_reduction_percent
    player.equip('shield', 'training_shield')
    assert player.damage_reduction_percent == base + 10
    player.equip('shield', 'training_shield')
    assert player.damage_reduction_percent == base + 10
    save = SaveData(tmp_path / 'save.yml')
    save.path.write_text('other: retained\n', encoding='utf-8')
    save.save_player_state(player, 'village', (1, 2))
    equipment = save.load_player_state()['equipment']
    restored = PlayerState.create()
    for slot, item_id in equipment.items():
        restored.equip(slot, item_id)
    assert restored.shield_id == 'training_shield'
    assert restored.damage_reduction_percent == player.damage_reduction_percent
    assert save.load()['other'] == 'retained'
    restored.equip('shield', None)
    assert restored.damage_reduction_percent == base
    with pytest.raises(ValueError):
        restored.equip('shield', 'missing')


def test_high_defense_with_shield_can_start_battle():
    player = PlayerState.create({'damage_reduction_percent': 100})
    player.equip('shield', 'training_shield')
    assert player.damage_reduction_percent == 110
    battle = BattleSession('practice', player_state=player)
    assert battle.player.state is player
    player.equip('shield', None)
    assert player.damage_reduction_percent == 100


def test_equipment_save_does_not_overwrite_last_safe_location(tmp_path):
    player = PlayerState.create()
    save = SaveData(tmp_path / 'save.yml')
    save.save_player_state(player, 'village', (4, 5))
    player.equip('shield', 'training_shield')
    save.save_equipment(player)
    assert save.load_equipment()['shield'] == 'training_shield'
    assert save.load_player_state()['map'] == 'village'
    assert save.load_player_state()['position'] == [4, 5]
    assert save.load_player_state()['equipment']['shield'] is None


def test_menu_equips_shield_and_renderer_loads_weapon():
    pygame.init()
    screen = pygame.display.set_mode((960, 600))
    player = PlayerState.create()
    controls = BattleReactionOperate(exploration=False, lock_space=False)
    menu = Menu(player, controls)
    menu.open()
    menu.category_index = next(i for i, entry in enumerate(menu.entries) if entry['content'] == 'equipment')
    menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key))
    menu.equipment_slot_index = 1  # 盾
    menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key))
    menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key))
    assert menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)) == 'equipment_changed'
    assert player.shield_id == 'training_shield'
    menu.draw(screen)
    renderer = DungeonRenderer(screen)
    renderer.set_equipment(player.weapon_id, player.shield_id)
    renderer._battle_player_pose(None, 400, 300, 0)
    action = renderer._battle_player_sprite.weapon_action
    assert action._shield_image is not None
    assert action._weapon_equipped
    renderer.set_equipment(None, None)
    assert not renderer._armed
    assert renderer._battle_player_sprite is None
    renderer._battle_player_pose(None, 400, 300, 0)
    assert renderer._battle_player_sprite.weapon_action._shield_image is None
    assert not renderer._battle_player_sprite.weapon_action._weapon_equipped


def test_weapon_image_uses_configured_grip(tmp_path):
    image = pygame.Surface((10, 6), pygame.SRCALPHA)
    image.fill((255, 0, 0, 255))
    path = tmp_path / 'weapon.png'
    pygame.image.save(image, str(path))
    result = OneHandedSwordAction._load_weapon_image(
        {'image': str(path), 'grip': [2, 3], 'image_blade_length': 4}, 4)
    center = result.get_width() // 2
    assert result.get_at((center, center))[:3] == (255, 0, 0)
    assert result.get_at((center - 3, center)).a == 0


def test_shield_uses_own_directional_anchors():
    pygame.init()
    screen = pygame.display.set_mode((960, 600))
    renderer = DungeonRenderer(screen)
    renderer.shield_id = 'training_shield'
    renderer._battle_player_pose(None, 400, 300, 0)
    action = renderer._battle_player_sprite.weapon_action
    right = pygame.Surface((200, 200), pygame.SRCALPHA)
    left = pygame.Surface((200, 200), pygame.SRCALPHA)
    action._draw_shield(right, (50, 50), 'SE', 255)
    action._draw_shield(left, (50, 50), 'NW', 255)
    assert right.get_bounding_rect().centerx > left.get_bounding_rect().centerx
    assert right.get_bounding_rect().centery < left.get_bounding_rect().centery
    moved = pygame.Surface((200, 200), pygame.SRCALPHA)
    action._draw_shield(moved, (50, 50), 'SE', 255, sink=4)
    assert moved.get_bounding_rect().top == right.get_bounding_rect().top + 4


def test_staff_is_separate_from_weapon_and_persists(tmp_path):
    player = PlayerState.create()
    weapon, attack = player.weapon_id, player.attack_power
    player.equip('staff', 'training_staff')
    assert (player.weapon_id, player.attack_power) == (weapon, attack)
    save = SaveData(tmp_path / 'save.yml')
    save.save_equipment(player)
    equipment = save.load_equipment()
    assert equipment['staff'] == 'training_staff'
    restored = PlayerState.create()
    for slot, item_id in equipment.items():
        restored.equip(slot, item_id)
    assert restored.staff_id == 'training_staff'
    restored.equip('staff', None)
    assert restored.weapon_id == weapon
    with pytest.raises(ValueError):
        restored.equip('weapon', 'training_staff')


def test_legacy_staff_equipment_is_migrated_when_read(tmp_path):
    save = SaveData(tmp_path / 'save.yml')
    original = 'player_equipment:\n  weapon: training_staff\n  shield: null\n'
    save.path.write_text(original)
    assert save.load_equipment() == {'weapon': None, 'shield': None, 'staff': 'training_staff', 'armor': None}
    assert save.path.read_text() == original


def test_staff_is_listed_only_in_staff_slot():
    player = PlayerState.create()
    menu = Menu(player, BattleReactionOperate(exploration=False, lock_space=False))
    choices = menu._equipment_choices()
    assert ('staff', 'training_staff') in choices
    assert ('weapon', 'training_staff') not in choices
