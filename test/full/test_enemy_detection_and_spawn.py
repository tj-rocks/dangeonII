from game.system.gameplay.dungeon.spawn import build_encounter
from game.system.gameplay.enemy.catalog import resolve_enemies
from copy import deepcopy
from unittest.mock import patch

import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, Player
from game.system.gameplay.dungeon.journey import DungeonJourney, resolve_floor_range
from game.system.gameplay.dungeon.spawn import validate_spawn_settings
from game.system.gameplay.enemy.ai import choose_enemy_action
from game.system.gameplay.exploration import Exploration


def test_enemy_detection_has_separate_notice_and_lose_distances():
    world = Dungeon(30, 5)
    world.place(Player(), 10, 2)
    world.place(Enemy('フグー', 'fuguu'), 17, 2)
    settings = deepcopy(configured_encounter())
    settings['respawn'] = None
    battle = Exploration(world, 140, encounter=settings).battle
    enemy = battle.enemies[0]

    def move_enemy(x):
        world.remove_actor(enemy.entity)
        world.place(enemy.entity, x, 2)
        battle.time_ms += enemy.profile['observe_ms']
        battle._enemy_decisions()

    with patch('game.system.gameplay.combat.battle.choose_enemy_action', return_value=None):
        battle._enemy_decisions()  # 距離7: まだ気づかない
        assert not enemy.player_detected
        move_enemy(16)  # 距離6: 気づく
        assert enemy.player_detected
        move_enemy(19)  # 距離9: 感知距離を超えても追跡中
        assert enemy.player_detected
        move_enemy(20)  # 距離10: 見失う境界では維持
        assert enemy.player_detected
        move_enemy(21)  # 距離11: 見失う
        assert not enemy.player_detected
        move_enemy(19)  # 距離9: 一度見失うと再発見しない
        assert not enemy.player_detected
        move_enemy(16)
        assert enemy.player_detected


def test_alert_enemy_can_find_path_outside_initial_notice_range():
    world = Dungeon(30, 5)
    world.place(Player(), 10, 2)
    world.place(Enemy('フグー', 'fuguu'), 19, 2)
    settings = deepcopy(configured_encounter())
    settings['respawn'] = None
    battle = Exploration(world, 140, encounter=settings).battle
    enemy = battle.enemies[0]
    enemy.player_detected = True
    assert choose_enemy_action(battle, enemy) == (-1, 0)


def test_detection_state_is_independent_for_each_enemy():
    world = Dungeon(30, 5)
    world.place(Player(), 10, 2)
    world.place(Enemy('近い', 'fuguu'), 15, 2)
    world.place(Enemy('遠い', 'fuguu'), 19, 2)
    settings = deepcopy(configured_encounter())
    settings['respawn'] = None
    battle = Exploration(world, 140, encounter=settings).battle
    with patch('game.system.gameplay.combat.battle.choose_enemy_action', return_value=None):
        battle._enemy_decisions()
    near, far = battle.enemies
    assert near.player_detected and not far.player_detected


def test_lose_sight_distance_must_not_exceed_despawn_distance(monkeypatch):
    from game.system.gameplay import exploration as exploration_module

    real_load = exploration_module.load_settings
    enemy_data = deepcopy(real_load('enemies.yml'))
    enemy_data['enemies']['fuguu']['lose_sight_range_tiles'] = 21
    monkeypatch.setattr(exploration_module, 'load_settings',
                        lambda path: deepcopy(enemy_data) if path == 'enemies.yml' else real_load(path))
    world = Dungeon(30, 5)
    world.place(Player(), 10, 2)
    world.place(Enemy('フグー', 'fuguu'), 17, 2)
    with pytest.raises(ValueError, match='lose_sight_range_tiles'):
        Exploration(world, 140, encounter=configured_encounter())


def test_disabled_enemy_does_not_constrain_despawn_distance(monkeypatch):
    from game.system.gameplay import exploration as exploration_module

    real_load = exploration_module.load_settings
    data = deepcopy(real_load('enemies.yml'))
    data['enemies']['rare'] = {**data['enemies']['fuguu'], 'lose_sight_range_tiles': 99}
    encounter = configured_encounter()
    encounter['respawn']['enemy_ids'] = ['fuguu', 'rare']
    encounter['respawn']['enemy_weights'] = [1, 0]
    monkeypatch.setattr(exploration_module, 'load_settings',
                        lambda path: deepcopy(data) if path == 'enemies.yml' else real_load(path))
    world = Dungeon(30, 5)
    world.place(Player(), 10, 2)
    world.place(Enemy('フグー', 'fuguu'), 17, 2)
    assert Exploration(world, 140, encounter=encounter).battle is not None


def test_spawn_configuration_controls_initial_enemies_and_respawn(monkeypatch):
    from game.system.gameplay.dungeon import journey as journey_module

    real_load = journey_module.load_settings
    data = deepcopy(real_load('dungeons/dungeon_1.yml'))
    data['defaults']['spawn'].update(initial_count=3, max_alive=3, respawn=False,
                                     weights={'fuguu': 0, 'rare': 5})
    data['defaults']['enemies'] = ['fuguu', 'rare']
    enemy_data = deepcopy(real_load('enemies.yml'))
    enemy_data['enemies']['rare'] = {**enemy_data['enemies']['fuguu'], 'name': 'レア'}

    def settings(path):
        if path == 'dungeons/dungeon_1.yml':
            return deepcopy(data)
        return deepcopy(enemy_data) if path == 'enemies.yml' else real_load(path)

    monkeypatch.setattr(journey_module, 'load_settings', settings)
    journey = DungeonJourney('dungeon_1', {}, 'Player', 7)
    floor = journey.floor(1)
    enemies = [actor for row in floor.dungeon.actors for actor in row if isinstance(actor, Enemy)]
    assert len(enemies) == 3 and all(enemy.enemy_id == 'rare' for enemy in enemies)
    assert floor.encounter['respawn'] is None


def test_spawn_weight_validation_and_partial_floor_override():
    journey = DungeonJourney('dungeon_1', {}, 'Player', 7)
    entry = journey._ranges[0]
    assert validate_spawn_settings(entry['spawn'], ['fuguu']) == [1]
    invalid = {**entry['spawn'], 'initial_count': 6, 'max_alive': 5}
    with pytest.raises(ValueError, match='initial_count'):
        validate_spawn_settings(invalid, ['fuguu'])
    invalid = {**entry['spawn'], 'weights': {'fuguu': 0}}
    with pytest.raises(ValueError, match='重み'):
        validate_spawn_settings(invalid, ['fuguu'])
    merged = resolve_floor_range({'spawn': {**entry['spawn'], 'weights': {'fuguu': 3, 'rare': 2}}},
                                 {'floors': [1, 1], 'spawn': {'weights': {'rare': 0}}})
    assert merged['spawn']['weights'] == {'fuguu': 3, 'rare': 0}


def test_respawn_uses_selected_enemy_weights(monkeypatch):
    world = Dungeon(30, 5)
    world.place(Player(), 15, 2)
    world.place(Enemy('フグー', 'fuguu'), 28, 2)
    settings = deepcopy(configured_encounter())
    settings['respawn']['enemy_weights'] = [7]
    exploration = Exploration(world, 140, encounter=settings)
    exploration._respawn_at = 0
    monkeypatch.setattr('game.system.gameplay.exploration.reinforcement_cell', lambda *args, **kwargs: (4, 2))
    with patch('game.system.gameplay.exploration.choices', return_value=['fuguu']) as draw:
        exploration._try_respawn(exploration.battle)
    draw.assert_called_once_with(['fuguu'], weights=[7], k=1)
    assert len(exploration.battle.enemies) == 2


def test_respawn_excludes_active_barrier(monkeypatch):
    world = Dungeon(30, 5)
    world.place(Player(), 15, 2)
    world.place(Enemy('フグー', 'fuguu'), 28, 2)
    exploration = Exploration(world, 140, encounter=deepcopy(configured_encounter()))
    exploration.magic.select_next()
    assert exploration.magic.cast((1, 0), exploration.battle)
    exploration.magic.step(sum(exploration.magic.phases_ms.values()))  # 詠唱が終わると障壁が張られる
    exploration._respawn_at = 0
    captured = []
    monkeypatch.setattr('game.system.gameplay.exploration.reinforcement_cell',
                        lambda *args, **kwargs: captured.append(kwargs['reserved']) or None)
    exploration._try_respawn(exploration.battle)
    assert (16, 2) in captured[0]
    exploration.magic.step(exploration.magic.effects['barrier']['duration_ms'])
    exploration._respawn_at = 0
    exploration._try_respawn(exploration.battle)
    assert (16, 2) not in captured[1]


def test_zero_initial_enemies_can_respawn(monkeypatch):
    from game.system.gameplay.dungeon import journey as journey_module

    real_load = journey_module.load_settings
    data = deepcopy(real_load('dungeons/dungeon_1.yml'))
    data['defaults']['spawn']['initial_count'] = 0
    monkeypatch.setattr(journey_module, 'load_settings',
                        lambda path: deepcopy(data) if path == 'dungeons/dungeon_1.yml' else real_load(path))
    journey = DungeonJourney('dungeon_1', {}, 'Player', 7)
    floor = journey.enter().dungeon
    exploration = Exploration(floor, 140, encounter=journey.floor(1).encounter)
    assert exploration.battle is not None and not exploration.battle.enemies
    free = next((x, y) for y, row in enumerate(floor.terrain) for x, tile in enumerate(row)
                if tile == 0 and floor.actors[y][x] is None and floor.stair_blocks[y][x] is None
                and floor.level_stairs[y][x] is None)
    monkeypatch.setattr('game.system.gameplay.exploration.reinforcement_cell', lambda *args, **kwargs: free)
    exploration._respawn_at = 0
    exploration.step(1)
    assert len(exploration.battle.enemies) == 1


def configured_encounter():
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    catalog = resolve_enemies(load_settings('enemies.yml'))
    return build_encounter(load_settings('enemy_common.yml'), defaults['spawn'], defaults['enemies'], catalog)


def test_common_distances_and_floor_spawn_are_assembled_without_changing_enemy_profile():
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    catalog = resolve_enemies(load_settings('enemies.yml'))
    common = {**load_settings('enemy_common.yml'), 'spawn_min_distance_tiles': 8,
              'spawn_radius_tiles': 12, 'despawn_distance_tiles': 18}
    spawn = {**defaults['spawn'], 'interval_ms': 4200, 'weights': {'fuguu': 3}}
    result = build_encounter(common, spawn, ['fuguu'], catalog)
    assert (result['spawn_min_distance_tiles'], result['spawn_radius_tiles'],
            result['despawn_distance_tiles']) == (8, 12, 18)
    assert result['respawn']['delay_ms'] == 4200
    assert result['respawn']['enemy_weights'] == [3]
    assert catalog['fuguu']['detection_range_tiles'] == 6
    with pytest.raises(ValueError, match='despawn_distance_tiles'):
        build_encounter({**common, 'despawn_distance_tiles': 11}, spawn, ['fuguu'], catalog)
