import copy
from unittest.mock import patch

import pygame
import pytest

from game.system.configuration import load_settings
from game.system.operate import AllowedKeysPolicy, BattleReactionOperate, KeyInputGate, Operate, OperateSettings


@pytest.fixture(autouse=True)
def pygame_runtime(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    try:
        yield
    finally:
        pygame.quit()


def test_key_gate_combines_independent_state_restrictions():
    gate = KeyInputGate()
    assert gate.allows(pygame.K_LEFT)
    gate.restrict('menu', AllowedKeysPolicy(frozenset({pygame.K_SPACE, pygame.K_ESCAPE})))
    gate.restrict('combat_action')
    assert not gate.allows(pygame.K_SPACE)
    gate.restrict('combat_action', AllowedKeysPolicy(frozenset({pygame.K_SPACE})))
    assert gate.allows(pygame.K_SPACE)
    assert not gate.allows(pygame.K_ESCAPE)
    assert not gate.allows(pygame.K_LEFT)
    gate.release('combat_action')
    assert gate.allows(pygame.K_ESCAPE)
    assert not gate.allows(pygame.K_LEFT)
    gate.release('menu')
    assert gate.allows(pygame.K_LEFT)


@pytest.mark.parametrize('combat', [False, True])
@pytest.mark.parametrize('shift', [pygame.K_LSHIFT, pygame.K_RSHIFT])
def test_magic_inputs_do_not_trigger_attack_release(combat, shift):
    controls = BattleReactionOperate(combat=combat)
    event = lambda kind, key, **kwargs: pygame.event.Event(kind, key=key, **kwargs)
    assert controls.track(event(pygame.KEYDOWN, pygame.K_c)) == 'magic_next'
    assert controls.track(event(pygame.KEYDOWN, pygame.K_c, repeat=True)) is None
    controls.track(event(pygame.KEYUP, pygame.K_c))
    controls.track(event(pygame.KEYDOWN, shift))
    assert controls.track(event(pygame.KEYDOWN, pygame.K_SPACE)) == 'magic_cast'
    assert controls.track(event(pygame.KEYDOWN, pygame.K_SPACE, repeat=True)) is None
    assert controls.track(event(pygame.KEYUP, pygame.K_SPACE)) is None
    controls.track(event(pygame.KEYUP, shift))
    assert controls.track(event(pygame.KEYDOWN, pygame.K_SPACE)) == 'react'
    assert controls.track(event(pygame.KEYUP, pygame.K_SPACE)) == 'attack_release'


def test_magic_controls_respect_menu_lock_and_reset_focus():
    controls = BattleReactionOperate(combat=True)
    controls.restrict_keys('menu', (controls.menu_key,))
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c)) is None
    controls.release_keys('menu')
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c)) == 'magic_next'
    controls.track(pygame.event.Event(pygame.WINDOWFOCUSLOST))
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c)) == 'magic_next'


def test_blocked_key_logs_its_name_and_restricting_state():
    controls = BattleReactionOperate()
    controls.restrict_keys('combat_action', (controls.reaction_key,))
    with patch('game.system.operate.logger.warn1') as warn:
        key = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m)
        assert controls.track(key) is None
        repeated = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m, repeat=True)
        assert controls.track(repeated) is None
        controls.release_keys('combat_action')
        controls.track(key)
    warn.assert_called_once_with('キー入力を拒否: %s (制限: %s)', 'm', 'combat_action')


def test_action_blocks_keys_by_default_without_a_space_exception():
    controls = BattleReactionOperate()
    controls.update_input_lock(10, action_pending=True)
    assert not controls.allows_key(controls.reaction_key)
    assert not controls.allows_key(controls.movement.settings.move_up)
    controls.update_input_lock(11, action_pending=False)
    assert controls.allows_key(controls.reaction_key)


def test_rebinding_moves_and_quits_with_configured_keys():
    data = load_settings("operate.yml")
    data["bindings"].update(move_right="d", quit="q")
    settings = OperateSettings.from_dict(data)
    operate = Operate(settings)
    operate.track_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT))
    assert operate.held_direction is None
    operate.track_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d))
    assert operate.held_direction == (1, 0)
    assert operate.is_quit_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q))
    assert not operate.is_quit_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
    assert operate.is_quit_event(pygame.event.Event(pygame.QUIT))


@pytest.mark.parametrize("case", ["missing", "unknown", "duplicate"])
def test_invalid_configuration_is_rejected(case):
    data = copy.deepcopy(load_settings("operate.yml"))
    if case == "missing":
        del data["bindings"]["quit"]
    elif case == "unknown":
        data["bindings"]["move_up"] = "not_a_key"
    elif case == "duplicate":
        data["bindings"]["move_up"] = data["bindings"]["move_down"]
    with pytest.raises(ValueError, match="operate.yml"):
        OperateSettings.from_dict(data)


def test_loading_does_not_depend_on_working_directory(tmp_path, monkeypatch):
    expected = load_settings("operate.yml")
    monkeypatch.chdir(tmp_path)
    assert load_settings("operate.yml") == expected


def test_held_key_continues_without_repeat_events_and_stops_on_release():
    operate = Operate()
    operate.track_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT))
    assert operate.held_direction == (1, 0)
    assert operate.held_direction == (1, 0)
    operate.track_event(pygame.event.Event(pygame.KEYUP, key=pygame.K_RIGHT))
    assert operate.held_direction is None
    operate.track_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT))
    operate.track_event(pygame.event.Event(pygame.WINDOWFOCUSLOST))
    assert operate.held_direction is None
