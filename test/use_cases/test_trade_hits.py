from unittest.mock import patch


def test_hit_during_charge_stops_enemy_attack(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    enemy.profile['charge_range_ms'] = [1200, 1200]
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    encounter.step(action.spec.phases_ms[0])
    assert battle.phase(enemy) == 1
    player_hp, enemy_hp = battle.player.hp, enemy.hp
    assert battle.press_attack() and battle.release_attack(180)
    player_action = battle.player.action
    with patch('game.system.gameplay.combat.battle.randrange', return_value=0):
        encounter.step(player_action.impact_at - battle.time_ms)
    assert enemy.hp < enemy_hp and enemy.action is action and action.interrupted
    encounter.step(1200)
    assert battle.player.hp == player_hp


def test_attacks_hitting_simultaneously_apply_both_results(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    assert battle.attack(battle.player, 'weak')
    enemy_action, player_action = enemy.action, battle.player.action
    battle.time_ms = max(enemy_action.impact_at, player_action.impact_at)
    enemy_action.started_ms += battle.time_ms - enemy_action.impact_at
    player_action.started_ms += battle.time_ms - player_action.impact_at
    player_hp, enemy_hp = battle.player.hp, enemy.hp
    with patch('game.system.gameplay.combat.battle.randrange', return_value=0):
        battle._resolve_hits()
    assert battle.player.hp < player_hp and enemy.hp < enemy_hp
    assert {(event['attacker'], event['target']) for event in battle.events} == {
        (battle.player.actor_id, enemy.actor_id), (enemy.actor_id, battle.player.actor_id)
    }
