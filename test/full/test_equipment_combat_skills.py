"""装備スキルの抽選・重ね掛けと戦闘への反映。"""
import pytest

from game.system.gameplay.combat.battle import BattleSession
from game.system.gameplay.dungeon import Enemy


def battle():
    session = BattleSession('practice')
    enemy = session.enemies[0]
    for actor, position in ((session.player, (5, 5)), (enemy, (6, 5))):
        session.world.remove_actor(actor.entity)
        session.world.place(actor.entity, *position)
    session.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    return session, enemy


def test_stun_actually_rolls_and_expires(monkeypatch):
    session, enemy = battle()
    session.player.state.equipment_skills = {'stun': {'count': 1, 'chance': 0.2, 'duration_ms': 300}}
    rolls = iter([0.0, 0.2])  # 会心だがスタンは発動率20%に届かない
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: next(rolls))
    session._apply_hit(session.player, enemy, 2, False, False, False)
    assert enemy.stunned_until == 0
    rolls = iter([0.0, 0.15])  # +1でも半減せず発動する
    session._apply_hit(session.player, enemy, 2, False, False, False)
    assert enemy.stunned_until == 300
    assert not session.can_act(enemy)
    session.step(300)
    assert session.can_act(enemy)


@pytest.mark.parametrize('count,expected', [(1, False), (2, True), (3, True)])
def test_side_backstab_requires_two_stacks(monkeypatch, count, expected):
    session, enemy = battle()
    enemy.direction = (0, 1)  # プレイヤーは側面
    session.player.state.equipment_skills = {'backstab': {'count': count, 'chance': 0.5}}
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: 0.3)
    session._apply_hit(session.player, enemy, 10, True, False, False)
    assert session.events[-1]['damage'] == (15 if expected else 10)


def test_knockback_obeys_occupied_tile(monkeypatch):
    session, enemy = battle()
    session.player.state.equipment_skills = {'knockback': {'count': 2, 'chance': 1, 'distance': 3}}
    blocker = Enemy('障害物')
    session.world.place(blocker, 8, 5)
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: 0)
    session._apply_hit(session.player, enemy, 2, False, False, False)
    assert session.position(enemy) == (7, 5)
    assert session.world.position_of(blocker) == (8, 5)


def test_lifesteal_and_counter_scale_with_stacks(monkeypatch):
    session, enemy = battle()
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: 0)
    session.player.hp = 50
    session.player.state.equipment_skills = {'lifesteal': {'count': 1, 'chance': 1, 'power': 0.4}}
    session._apply_hit(session.player, enemy, 10, False, False, False)
    assert session.player.hp == 53  # 会心15 × 吸収40% × 半分
    session.player.state.equipment_skills = {'counter': {'count': 2, 'chance': 1, 'power': 0.5}}
    previous = enemy.hp
    session._apply_hit(enemy, session.player, 1, False, False, False)
    assert enemy.hp == previous - int(session.player.attack_power * 0.5)


def test_magic_damage_does_not_trigger_weapon_skills(monkeypatch):
    session, enemy = battle()
    session.player.state.equipment_skills = {
        'stun': {'count': 2, 'chance': 1, 'duration_ms': 300},
        'knockback': {'count': 2, 'chance': 1, 'distance': 1},
    }
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: 0)
    session._apply_hits([(session.player, enemy, 2, False, False, False)], weapon_skills=False)
    assert enemy.stunned_until == 0
    assert session.position(enemy) == (6, 5)
    assert session.events[-1]['damage'] == 2


def test_knockback_stops_at_wall(monkeypatch):
    from game.system.gameplay.dungeon import Tile
    session, enemy = battle()
    session.world.set_tile(7, 5, Tile.WALL)
    session.player.state.equipment_skills = {'knockback': {'count': 2, 'chance': 1, 'distance': 3}}
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: 0)
    session._apply_hit(session.player, enemy, 1, False, False, False)
    assert session.position(enemy) == (6, 5)


def test_single_counter_has_half_chance_and_power(monkeypatch):
    session, enemy = battle()
    session.player.state.equipment_skills = {'counter': {'count': 1, 'chance': 0.4, 'power': 0.8}}
    previous = enemy.hp
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: 0.3)
    session._apply_hit(enemy, session.player, 1, False, False, False)
    assert enemy.hp == previous
    monkeypatch.setattr('game.system.gameplay.combat.battle.random', lambda: 0.1)
    session._apply_hit(enemy, session.player, 1, False, False, False)
    assert enemy.hp == previous - int(session.player.attack_power * 0.8 * 0.5)
