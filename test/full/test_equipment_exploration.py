"""装備の感知範囲・自然回復を探索に反映する。"""
from copy import deepcopy
from unittest.mock import patch

import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, Player
from game.system.gameplay.dungeon.spawn import build_encounter
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.exploration import Exploration
from game.system.gameplay.player_state import PlayerState


def encounter():
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    enemies = resolve_enemies(load_settings('enemies.yml'))
    result = deepcopy(build_encounter(load_settings('enemy_common.yml'), defaults['spawn'], defaults['enemies'], enemies))
    result['respawn'] = None
    return result


@pytest.mark.parametrize('bonus,distance,noticed', [(-2, 5, False), (-2, 4, True), (2, 8, True), (-20, 1, False)])
def test_equipment_detection_changes_first_notice_only(bonus, distance, noticed):
    world = Dungeon(30, 5)
    world.place(Player(), 10, 2)
    world.place(Enemy('フグー', 'fuguu'), 10 + distance, 2)
    state = PlayerState.create()
    state.equipment_bonuses['detection'] = bonus
    battle = Exploration(world, 140, encounter=encounter(), player_state=state).battle
    enemy = battle.enemies[0]
    with patch('game.system.gameplay.combat.battle.choose_enemy_action', return_value=None):
        battle._enemy_decisions()
        assert enemy.player_detected is noticed
        enemy.player_detected = True
        battle._enemy_decisions()
        assert enemy.player_detected  # 追跡後の見失い距離は変わらない


def test_regeneration_is_time_based_and_does_not_revive_or_overheal():
    world = Dungeon(3, 3)
    world.place(Player(), 1, 1)
    state = PlayerState.create()
    exploration = Exploration(world, 140, player_state=state)
    interval = load_settings('regeneration.yml')['milliseconds_per_hp']
    state.hp = 90
    exploration.step(interval)
    assert state.hp == 90  # 補正0
    state.equipment_bonuses['regen'] = 2
    exploration.step(interval / 4)
    assert state.hp == 90
    exploration.step(interval / 4)
    assert state.hp == 91
    exploration.step(interval * 100)
    assert state.hp == state.max_hp
    state.hp = 0
    exploration.step(interval * 100)
    assert state.hp == 0


def test_regeneration_negative_bonus_never_damages_player():
    world = Dungeon(3, 3)
    world.place(Player(), 1, 1)
    state = PlayerState.create()
    state.hp = 50
    state.equipment_bonuses['regen'] = -5
    exploration = Exploration(world, 140, player_state=state)
    exploration.step(load_settings('regeneration.yml')['milliseconds_per_hp'])
    assert state.hp == 50
