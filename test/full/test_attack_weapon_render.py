"""武器種別の振り設定が本編描画へ渡ることを検証する。"""
from copy import deepcopy
import pygame
import pytest

from game.system.configuration import load_settings
from game.system.renderer import DungeonRenderer


@pytest.fixture
def renderer(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    pygame.display.set_mode((1, 1))
    yield DungeonRenderer(pygame.Surface((500, 500)), armed=True)
    pygame.quit()


def test_each_weapon_type_uses_its_own_attack_data(renderer, monkeypatch):
    import game.system.renderer as module
    original = module.load_settings
    actions = deepcopy(original('weapon_actions.yml'))
    actions['sword']['attack']['swing_variants'][0]['sword_offsets_degrees'][0] = 71
    actions['dagger']['attack']['swing_variants'][0]['sword_offsets_degrees'][0] = -52
    monkeypatch.setattr(module, 'load_settings', lambda name: actions if name == 'weapon_actions.yml' else original(name))
    for weapon, value in [('training_sword', 71), ('training_dagger', -52)]:
        renderer.set_equipment(weapon, None)
        renderer._battle_player_pose(None, 250, 250, 0)
        assert renderer._battle_player_sprite.weapon_action.swing_variants[0]['sword_offsets_degrees'][0] == value


def test_all_configured_weapons_have_usable_attack_profiles(renderer):
    weapons = load_settings('weapons.yml')
    actions = load_settings('weapon_actions.yml')
    for weapon_id, weapon in weapons.items():
        renderer.set_equipment(weapon_id, None)
        renderer._battle_player_pose(None, 250, 250, 0)
        configured = actions[weapon['weapon_type']]['attack']
        actual = renderer._battle_player_sprite.weapon_action
        assert actual.swing_variants == configured['swing_variants']
        assert actual.swing_selection == configured['swing_selection']


def test_selector_survives_rebuild_but_not_weapon_type_change(renderer):
    renderer.set_equipment('training_sword', None)
    renderer._battle_player_pose(None, 250, 250, 0)
    sword = renderer._swing_selector
    renderer.set_equipment('training_sword', None)
    renderer._battle_player_pose(None, 250, 250, 0)
    assert renderer._swing_selector is sword
    renderer.set_equipment('training_dagger', None)
    renderer._battle_player_pose(None, 250, 250, 0)
    assert renderer._swing_selector is not sword
    assert renderer._swing_selector.weapon_type_id == 'dagger'


def test_unarmed_uses_shared_fallback(renderer):
    renderer.set_equipment(None, None)
    renderer._battle_player_pose(None, 250, 250, 0)
    attack = renderer._battle_player_sprite.weapon_action
    base = load_settings('renderer.yml')['battle']['player_sprite']['one_handed_sword']
    assert attack.swing_variants == base['swing_variants']
    assert attack.swing_selection == base['swing_selection']
