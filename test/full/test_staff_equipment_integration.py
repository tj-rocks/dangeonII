"""杖の仮装備と武器種別の魔法時間・詠唱中断の統合確認。本物のセーブは変更しない。"""
from pathlib import Path

import pygame

from game.system.configuration import load_settings
from game.system.gameplay import magic as magic_module
from game.system.gameplay.combat.battle import BattleSession
from game.system.gameplay.magic import MagicSystem

GAME_DIR = Path(__file__).resolve().parents[2] / 'game'
PHASE_KEYS = {'prepare', 'charge', 'attack', 'recovery'}


def make_battle():
    battle = BattleSession('practice')
    magic = MagicSystem(battle.world, battle.player.state)
    battle.magic = magic
    return battle, magic


def test_staff_definition_is_consistent():
    weapon = load_settings('weapons.yml')['training_staff']
    assert weapon['weapon_type'] == 'staff'
    assert weapon['weapon_type'] in load_settings('weapon_types.yml')
    actions = load_settings('weapon_actions.yml')['staff']
    assert set(actions['magic']['phases_ms']) == PHASE_KEYS
    assert all(type(v) is int and v > 0 for v in actions['magic']['phases_ms'].values())


def test_staff_image_exists_and_grip_is_valid():
    weapon = load_settings('weapons.yml')['training_staff']
    path = GAME_DIR / weapon['image']
    assert path.is_file()
    image = pygame.image.load(str(path))
    width, height = image.get_size()
    grip_x, grip_y = weapon['grip']
    assert 0 <= grip_x < width and 0 <= grip_y < height
    # 持ち手は不透明画素の上にあり、杖の本体は持ち手より右に伸びる
    assert image.get_at((grip_x, grip_y)).a > 0
    bounds = image.get_bounding_rect()
    assert bounds.left <= grip_x < bounds.right
    assert 0 < weapon['image_blade_length'] <= width
    assert weapon['attack_power'] >= 0


def test_equipping_staff_selects_staff_magic_phases(monkeypatch):
    actions = load_settings('weapon_actions.yml')
    staff_phases = {'prepare': 11, 'charge': 22, 'attack': 33, 'recovery': 44}
    patched = {**actions, 'staff': {**actions['staff'], 'magic': {**actions['staff']['magic'], 'phases_ms': staff_phases}}}
    original = magic_module.load_settings
    monkeypatch.setattr(magic_module, 'load_settings', lambda name: patched if name == 'weapon_actions.yml' else original(name))
    battle, magic = make_battle()
    state = battle.player.state
    state.equip('staff', None)
    magic.sync_equipment()
    assert magic.phases_ms == load_settings('magic.yml')['phases_ms']
    state.equip('staff', 'training_staff')
    magic.sync_equipment()
    assert magic.phases_ms == staff_phases
    state.selected_magic = 'light'
    assert magic.cast((1, 0), battle)
    assert magic._cast['phases'] == staff_phases
    state.equip('weapon', None)
    magic.advance(0, battle)
    assert magic.busy
    assert magic.phases_ms == staff_phases


def test_staff_swap_during_cast_cancels_without_consuming_use():
    battle, magic = make_battle()
    state = battle.player.state
    state.equip('staff', 'training_staff')
    magic.sync_equipment()
    state.selected_magic = 'light'
    before = dict(state.magic_uses)
    assert magic.cast((1, 0), battle)
    magic.advance(magic.phases_ms['prepare'] // 2, battle)
    state.equip('staff', None)
    magic.advance(0, battle)
    assert not magic.busy
    assert magic.last_error == '魔法が中断されました'
    assert state.magic_uses == before
    magic.advance(2000, battle)
    assert state.magic_uses == before
    assert magic.light_until_ms == 0
    assert magic.cast((1, 0), battle)
    magic.advance(sum(magic.phases_ms.values()), battle)
    assert state.magic_uses['light'] == before['light'] - 1


def test_swap_after_effect_activated_keeps_consumption():
    battle, magic = make_battle()
    state = battle.player.state
    state.equip('staff', 'training_staff')
    magic.sync_equipment()
    state.selected_magic = 'light'
    assert magic.cast((1, 0), battle)
    magic.advance(magic.phases_ms['prepare'] + magic.phases_ms['charge'], battle)
    assert state.magic_uses['light'] == 2
    state.equip('staff', None)
    magic.advance(0, battle)
    assert not magic.busy
    assert state.magic_uses['light'] == 2
