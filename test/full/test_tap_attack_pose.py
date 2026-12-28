"""A tap must not flash the charge pose; holding still shows charge normally."""
import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.combat.battle import BattleSession
from game.system.renderer import DungeonRenderer


@pytest.fixture
def preview(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        renderer = DungeonRenderer(pygame.display.set_mode((640, 480)))
        renderer._battle_player_pose(None, 320, 240, 0)
        sprite = renderer._battle_player_sprite
        frames = []
        monkeypatch.setattr(sprite.weapon_action, 'draw',
                            lambda *args, **kwargs: frames.append((args[3], args[5], kwargs['weak'])))
        battle = BattleSession('practice')
        yield sprite, battle, frames
    finally:
        pygame.quit()


def test_tap_keeps_idle_until_weak_strike(preview):
    sprite, battle, frames = preview
    tap = load_settings('operate.yml')['battle']['attack_tap_ms']
    assert battle.press_attack()
    started = battle.player.action.started_ms
    for age in (0, tap // 2, tap - 1):
        battle.time_ms = started + age
        sprite.draw(sprite.surface, (200, 200), battle)
        assert frames[-1][:2] == (-1, 255)
    assert battle.release_attack(tap)
    action = battle.player.action
    assert action.spec is battle.player.attacks['weak']
    for age in (0, action.spec.phases_ms[0]):
        battle.time_ms = action.started_ms + age
        sprite.draw(sprite.surface, (200, 200), battle)
        assert frames[-1] == (-1, 255, True)
    battle.time_ms = action.active_at
    sprite.draw(sprite.surface, (200, 200), battle)
    assert frames[-1] == (2, 255, True)


def test_hold_shows_charge_after_tap_window(preview):
    sprite, battle, frames = preview
    assert battle.press_attack()
    action = battle.player.action
    battle.time_ms = action.started_ms + max(sprite._attack_tap_ms, action.spec.phases_ms[0])
    sprite.draw(sprite.surface, (200, 200), battle)
    assert frames[-1][0] == 1
    battle.time_ms += sprite.config['player_sprite']['charge_blink']['interval_ms']
    sprite.draw(sprite.surface, (200, 200), battle)
    assert frames[-1][:2] == (1, sprite.config['player_sprite']['charge_blink']['dim_alpha'])


def test_weak_recovery_uses_idle_pose_without_changing_combat_phase(preview):
    sprite, battle, frames = preview
    assert battle.attack(battle.player, 'weak')
    action = battle.player.action
    battle.time_ms = action.recovery_at
    sprite.draw(sprite.surface, (200, 200), battle)
    assert battle.phase(battle.player) == 3
    assert frames[-1] == (-1, 255, True)
