from dataclasses import FrozenInstanceError

import pytest

from system.combat import TurnManager, TurnPhase, TurnSide, TurnState
from system.savedata import SaveData


def test_action_lifecycle_and_stale_requests():
    manager = TurnManager(TurnState(1, TurnSide.PLAYER))
    initial = manager.state
    with pytest.raises(ValueError):
        manager.begin_action(TurnSide.ENEMIES, 1)
    assert manager.state == initial
    with pytest.raises(ValueError):
        manager.advance_turn(TurnSide.PLAYER, 1)
    manager.begin_action(TurnSide.PLAYER, 1)
    resolving = manager.state
    with pytest.raises(ValueError):
        manager.begin_action(TurnSide.PLAYER, 1)
    assert manager.state == resolving
    manager.finish_action(TurnSide.PLAYER, 1)
    with pytest.raises(ValueError):
        manager.finish_action(TurnSide.PLAYER, 1)
    manager.advance_turn(TurnSide.PLAYER, 1)
    assert manager.state == TurnState(2, TurnSide.ENEMIES)
    with pytest.raises(ValueError):
        manager.begin_action(TurnSide.PLAYER, 2)
    manager.begin_action(TurnSide.ENEMIES, 2)
    manager.finish_action(TurnSide.ENEMIES, 2)
    manager.advance_turn(TurnSide.ENEMIES, 2)
    assert manager.state == TurnState(3, TurnSide.PLAYER)
    with pytest.raises(ValueError):
        manager.begin_action(TurnSide.PLAYER, 1)
    with pytest.raises(ValueError):
        manager.begin_action(TurnSide.PLAYER, True)
    with pytest.raises(FrozenInstanceError):
        initial.active_side = TurnSide.ENEMIES
    with pytest.raises(AttributeError):
        manager.state = initial


@pytest.mark.parametrize('side', list(TurnSide))
@pytest.mark.parametrize('phase', list(TurnPhase))
def test_json_round_trip_and_resume(side, phase):
    state = TurnState(3, side, phase)
    restored = TurnState.from_json(state.to_json())
    assert restored == state
    manager = TurnManager(restored)
    if phase == TurnPhase.RESOLVING_ACTION:
        with pytest.raises(ValueError):
            manager.begin_action(side, 3)


@pytest.mark.parametrize('source', [
    '{}', '[]', 'null',
    '{"turn_number":true,"active_side":"player","phase":"waiting_for_action"}',
    '{"turn_number":0,"active_side":"player","phase":"waiting_for_action"}',
    '{"turn_number":1,"active_side":" ","phase":"waiting_for_action"}',
    '{"turn_number":1,"active_side":"enemy_001","phase":"waiting_for_action"}',
    '{"turn_number":1,"active_side":"player","phase":"unknown"}',
    '{"turn_number":1,"active_side":"player","phase":"waiting_for_action","extra":0}',
    '{"turn_number":1,"turn_number":2,"active_side":"player","phase":"waiting_for_action"}',
    '{"turn_number":1,"active_actor_id":"player","phase":"waiting_for_action"}',
])
def test_invalid_json_is_rejected(source):
    with pytest.raises(ValueError):
        TurnState.from_json(source)


def test_turn_save_preserves_other_game_state(tmp_path):
    save = SaveData(tmp_path / 'savedata.yml')
    assert save.load_combat_turn() is None
    save.enter_dungeon()
    state = TurnState(4, TurnSide.ENEMIES, TurnPhase.RESOLVING_ACTION)
    save.save_combat_turn(state)
    assert save.load_combat_turn() == state
    assert save.load()['dungeon'] is True
    save.enter_dungeon()
    assert save.load_combat_turn() == state
