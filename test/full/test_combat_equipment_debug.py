"""戦闘試遊の装備画面は、一時装備を戦闘と描画に反映する。"""

import pygame

from game.system.configuration import load_settings
from game.system.gameplay.combat.battle import BattleSession
from game.system.gameplay.combat.equipment_debug import BattleEquipmentDebug
from game.system.gameplay.magic import MagicSystem
from game.system.gameplay.player_state import PlayerState
from game.system.renderer import BattleRenderer


def test_generated_equipment_changes_battle_without_saving(monkeypatch):
    from game.save import SaveData

    monkeypatch.setattr(SaveData, '_save', lambda *args: (_ for _ in ()).throw(AssertionError('試遊で保存しない')))
    pygame.init()
    screen = pygame.display.set_mode((1280, 800))
    state = PlayerState.create()
    battle = BattleSession(load_settings('setting.yml')['battle_playtest']['scene'], player_state=state, training=True)
    magic = MagicSystem(battle.world, state)
    renderer = BattleRenderer(screen, state)
    debug = BattleEquipmentDebug(state, renderer, battle, magic)

    debug.type_index = debug.weapon_types.index('dagger')
    debug.rank_index = debug.ranks.index('B')
    debug.archetype_index = debug.archetypes.index('warrior')
    debug.generate()
    first_id = state.weapon_id
    assert state.weapon_instances[first_id]['weapon_type'] == 'dagger'
    assert battle.player.attacks['weak'].reach == 1
    assert renderer._player_sprite.weapon_action is not None

    debug.generate()
    assert state.weapon_id != first_id
    assert len(state.weapon_instances) == 2
    debug._change('weapon', -1)
    assert state.weapon_id == first_id
    debug._change('shield', 1)
    debug._change('armor', 1)
    assert state.shield_id is not None and state.armor_id is not None
    state.equip('shield', 'debug_shield_stun')
    state.equip('armor', 'debug_armor_stun')
    debug.refresh()
    assert state.equipment_skills['stun']['count'] == 3
    state.equip('armor', 'debug_armor_counter')
    debug.refresh()
    assert state.equipment_skills['stun']['count'] == 2
    assert state.equipment_skills['counter']['count'] == 1
    debug._change('training', 1)
    assert battle.training is False
    debug.draw(screen)
    pygame.quit()


def test_every_equipment_choice_can_be_equipped_in_battle():
    pygame.init()
    screen = pygame.display.set_mode((1280, 800))
    state = PlayerState.create()
    battle = BattleSession(load_settings('setting.yml')['battle_playtest']['scene'], player_state=state, training=True)
    debug = BattleEquipmentDebug(state, BattleRenderer(screen, state), battle, MagicSystem(battle.world, state))
    for row in ('weapon', 'shield', 'armor'):
        for _ in debug._options(row):
            debug._change(row, 1)
    pygame.quit()
