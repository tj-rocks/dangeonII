from dataclasses import FrozenInstanceError

import pytest

from system.combat import EnemyTurn, TurnManager, TurnPhase, TurnSide, TurnState
from system.dungeon import Dungeon, Enemy, Player, Tile


def make_enemies(*positions):
    dungeon = Dungeon(6, 5)
    for position in positions:
        dungeon.place(Enemy('スライム'), *position)
    return dungeon, TurnManager(TurnState(2, TurnSide.ENEMIES))


@pytest.mark.parametrize('order', [(1, 2, 3), (3, 2, 1)])
def test_conflict_is_resolved_by_id_without_retry(order):
    dungeon, turns = make_enemies((1, 2), (3, 2), (2, 1))
    turn = EnemyTurn(dungeon, turns, 2)
    results = turn.resolve({number: (2, 2) for number in order})
    assert [result.reason for result in results] == ['moved', 'destination_conflict', 'destination_conflict']
    assert [dungeon.position_of(enemy) for enemy in dungeon.enemies.values()] == [(2, 2), (3, 2), (2, 1)]
    assert turns.state == TurnState(2, TurnSide.ENEMIES, TurnPhase.ENDING_TURN)
    with pytest.raises(ValueError):
        turns.begin_action(TurnSide.PLAYER, 2)
    turns.advance_turn(TurnSide.ENEMIES, 2)
    assert turns.state == TurnState(3, TurnSide.PLAYER)
    before = dungeon.actors
    with pytest.raises(ValueError):
        turn.resolve({1: (2, 2), 2: None, 3: None})
    assert dungeon.actors == before


def test_priority_is_numeric_and_ids_are_stable_after_movement_and_spawn():
    dungeon = Dungeon(12, 6)
    for number in range(1, 11):
        position = (2, 2) if number == 2 else (4, 2) if number == 10 else (number, 4)
        dungeon.place(Enemy(), *position)
    original = dungeon.enemies
    turns = TurnManager(TurnState(2, TurnSide.ENEMIES))
    turn = EnemyTurn(dungeon, turns, 2)
    intents = {number: None for number in original}
    intents.update({10: (3, 2), 2: (3, 2)})
    results = turn.resolve(intents)
    assert next(result for result in results if result.enemy_id == 2).moved
    assert not next(result for result in results if result.enemy_id == 10).moved
    assert dungeon.enemies == original
    dungeon.place(Enemy(), 0, 0)
    assert set(dungeon.enemies) == set(range(1, 12))
    original.clear()
    assert len(dungeon.enemies) == 11


@pytest.mark.parametrize('intents', [{1: (2, 1), 2: (3, 1)}, {1: (2, 1), 2: (1, 1)}])
def test_start_occupancy_blocks_following_and_swapping(intents):
    dungeon, turns = make_enemies((1, 1), (2, 1))
    turn = EnemyTurn(dungeon, turns, 2)
    results = turn.resolve(intents)
    assert results[0].reason == 'blocked'
    assert dungeon.position_of(dungeon.enemies[1]) == (1, 1)
    assert results[1].moved == (intents[2] == (3, 1))


def test_waiting_player_walls_void_cliffs_and_stair_sides_block_moves():
    dungeon, turns = make_enemies((1, 1), (3, 1), (1, 3), (3, 3))
    dungeon.place(Player(), 0, 1)
    dungeon.set_tile(4, 1, Tile.WALL)
    dungeon.set_tile(0, 3, Tile.VOID)
    dungeon.set_elevation(4, 3, 2)
    turn = EnemyTurn(dungeon, turns, 2)
    results = turn.resolve({1: (0, 1), 2: (4, 1), 3: (0, 3), 4: (4, 3)})
    assert all(result.reason == 'blocked' for result in results)
    dungeon, turns = make_enemies((1, 1), (4, 1))
    dungeon.set_stair_block(1, 2, 0, (1, 0))
    turn = EnemyTurn(dungeon, turns, 2)
    results = turn.resolve({1: (1, 2), 2: None})
    assert [result.reason for result in results] == ['blocked', 'waiting']


def test_plan_uses_immutable_start_snapshot_and_rejects_live_changes():
    dungeon, turns = make_enemies((1, 1), (3, 1))
    turn = EnemyTurn(dungeon, turns, 2)
    assert turn.snapshot.enemies[0].position == (1, 1)
    with pytest.raises(FrozenInstanceError):
        turn.snapshot.player_position = (0, 0)
    with pytest.raises(ValueError):
        EnemyTurn(dungeon, turns, 2)
    dungeon.move_actor(dungeon.enemies[2], 1, 0)
    before = dungeon.actors
    with pytest.raises(ValueError, match='変化'):
        turn.resolve({1: (2, 1), 2: None})
    assert dungeon.actors == before
    assert turns.state.phase == TurnPhase.RESOLVING_ACTION


@pytest.mark.parametrize('intents', [{1: None}, {1: None, 2: None, 3: None},
                                   {1: (2.0, 1), 2: None}, {True: None, 2: None}])
def test_invalid_or_incomplete_reservations_do_not_change_board(intents):
    dungeon, turns = make_enemies((1, 1), (3, 1))
    turn = EnemyTurn(dungeon, turns, 2)
    before = dungeon.actors
    with pytest.raises(ValueError):
        turn.resolve(intents)
    assert dungeon.actors == before
    assert turns.state.phase == TurnPhase.RESOLVING_ACTION
    turn.resolve({1: None, 2: None})


def test_empty_enemy_turn_finishes_and_batch_validation_is_atomic():
    dungeon, turns = make_enemies()
    turn = EnemyTurn(dungeon, turns, 2)
    assert turn.resolve({}) == ()
    turns.advance_turn(TurnSide.ENEMIES, 2)
    assert turns.state.active_side == TurnSide.PLAYER
    dungeon, turns = make_enemies((1, 1), (3, 1))
    before = dungeon.actors
    with pytest.raises(ValueError):
        dungeon.apply_enemy_moves({1: (2, 1), 2: (2, 1)})
    assert dungeon.actors == before
    with pytest.raises(ValueError):
        dungeon.apply_enemy_moves({1: (2, 1), 2: (9, 1)})
    assert dungeon.actors == before


def test_independent_moves_are_committed_together_and_stairs_follow_existing_rules():
    dungeon, turns = make_enemies((1, 1), (3, 1))
    dungeon.set_stair_block(2, 1, 0, (1, 0))
    turn = EnemyTurn(dungeon, turns, 2)
    before = dungeon.actors
    assert turn.snapshot.actors == tuple(tuple(row) for row in before)
    results = turn.resolve({2: (3, 2), 1: (2, 1)})
    assert all(result.moved for result in results)
    assert dungeon.position_of(dungeon.enemies[1]) == (2, 1)
    assert dungeon.position_of(dungeon.enemies[2]) == (3, 2)
    assert dungeon.actors[1][1] is None
    assert dungeon.actors[1][3] is None
    assert turn.snapshot.enemies[0].position == (1, 1)
