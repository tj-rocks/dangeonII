"""Feints use the normal recovery phase, including its evasion and end timing."""
from copy import deepcopy

import pytest

from game.system.configuration import load_settings
from game.system.gameplay.combat.battle import BattleSession


def make(probability=1, recovery_ms=600):
    config = deepcopy(load_settings('combat.yml')['battle'])
    config['enemy_profiles']['brute']['feint'] = {
        'probability': probability, 'recovery_ms': recovery_ms}
    battle = BattleSession('practice', settings=config)
    enemy = battle.enemies[0]
    enemy.think_at = 100000
    battle.world.remove_actor(enemy.entity)
    px, py = battle.position(battle.player)
    battle.world.place(enemy.entity, px + 1, py)
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    return battle, enemy


def enter_recovery(battle, enemy):
    assert battle.attack(enemy)
    action = enemy.action
    original = action.spec
    battle.step(original.phases_ms[0])
    return action, original


def test_feint_enters_existing_recovery_without_attack_or_new_state():
    battle, enemy = make(recovery_ms=450)
    action, original = enter_recovery(battle, enemy)
    assert enemy.action is action
    assert battle.phase(enemy) == 3
    assert action.reaction == 'feint'
    assert action.spec.phases_ms[3] == 450
    assert action.recovery_at == battle.time_ms
    assert enemy.attacks['weak'] is original
    assert not battle.can_act(enemy)
    assert not battle.events
    assert not battle.take_sound_events()
    battle.step(449)
    assert battle.phase(enemy) == 3
    battle.step(1)
    assert enemy.action is None
    assert enemy.think_at == battle.time_ms + enemy.profile['wait_ms']
    assert not battle.events


def test_attack_during_feint_uses_normal_recovery_evasion(monkeypatch):
    # 残心の回避側を検証するため、カウンターの抽選を固定する。
    monkeypatch.setattr('game.system.gameplay.combat.battle.randrange', lambda _: 0)
    battle, enemy = make()
    enter_recovery(battle, enemy)
    assert battle.attack(battle.player, 'weak')
    action = battle.player.action
    battle.step(sum(action.spec.phases_ms[:2]))
    assert enemy.hp == enemy.max_hp
    assert enemy.last_evade_at == battle.time_ms
    assert enemy.actor_id in action.hit_ids
    assert battle.phase(enemy) == 3
    assert not battle.events


def test_feint_recovery_expiry_allows_normal_hit():
    battle, enemy = make(recovery_ms=100)
    enter_recovery(battle, enemy)
    battle.step(100)
    assert enemy.action is None
    assert battle.attack(battle.player, 'weak')
    battle.step(sum(battle.player.action.spec.phases_ms[:2]))
    assert enemy.hp < enemy.max_hp


def test_probability_zero_keeps_the_original_charge_and_recovery():
    battle, enemy = make(probability=0)
    action, original = enter_recovery(battle, enemy)
    assert battle.phase(enemy) == 1
    assert action.spec is original
    assert action.reaction is None


@pytest.mark.parametrize(('probability', 'duration'),
                         [(True, 600), (float('nan'), 600), (1.1, 600), (0.1, 0), (0.1, True)])
def test_invalid_feint_configuration_is_rejected(probability, duration):
    with pytest.raises(ValueError):
        make(probability, duration)
