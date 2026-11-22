"""自動tick試遊の時間・拘束・命中の検証。"""
from system.combat.demo import CombatDemo
from system.configuration import load_settings


def make_game():
    return CombatDemo(load_settings('setting.yml')['combat_demo'])


def test_enemy_acts_without_player_input():
    game = make_game()
    for _ in range(60):
        game.step()
    assert game.tick > 0
    assert game.player.hp < game.config['player_hp']


def test_attack_locks_actions_and_hits_once():
    game = make_game()
    game.enemy.position = (4, 3)
    game.enemy.cooldown = 100
    assert game.attack(game.player)
    assert not game.attack(game.player)
    assert not game.move(game.player, game.enemy, (0, 1))
    game.step(sum(game.config['player_attack']) * game.config['tick_ms'])
    assert game.player.elapsed == -1
    assert game.enemy.hp == game.config['enemy_hp'] - game.config['damage']


def test_enemy_direction_locks_and_attack_can_be_evaded():
    game = make_game()
    game.enemy.position = (5, 3)
    game.enemy.cooldown = 0
    assert game.attack(game.enemy)
    game.step(game.config['enemy_attack'][0] * game.config['tick_ms'])
    locked = game.enemy.direction
    assert game.move(game.player, game.enemy, (0, 1))
    game.step(sum(game.config['enemy_attack'][1:]) * game.config['tick_ms'])
    assert game.enemy.direction == locked
    assert game.player.hp == game.config['player_hp']


def test_dodge_invulnerability_recovery_and_attack_lock():
    game = make_game()
    game.enemy.position = (5, 3)
    game.enemy.direction = (-1, 0)
    game.enemy.elapsed = sum(game.config['enemy_attack'][:2])
    assert game.dodge((1, 0))  # 攻撃範囲内へ入っても回避冒頭は被弾しない
    assert not game.attack(game.player)
    assert not game.dodge((0, 1))
    assert not game.move(game.player, game.enemy, (0, 1))
    game.step()
    assert game.player.hp == game.config['player_hp']
    for _ in range(game.config['dodge_ticks'] - 1):
        game.step()
    assert game.attack(game.player)
    assert not game.dodge((0, 1))


def test_dodge_cannot_enter_enemy_or_leave_arena():
    game = make_game()
    game.player.position = (0, 0)
    game.enemy.position = (1, 0)
    assert not game.dodge((-1, 0))
    assert not game.dodge((1, 0))
    assert game.player.position == (0, 0)
    assert game.player.dodge_remaining == 0


def test_actions_start_between_shared_time_boundaries():
    game = make_game()
    game.enemy.cooldown = 100
    unit = game.config['tick_ms']
    game.step(unit * 0.25)
    assert game.attack(game.player)
    assert game.player.elapsed == 0
    game.step(unit * 0.5)
    assert game.player.elapsed == 0.5
    assert game.tick == 0.75
    # 敵の攻撃は、先に始まったプレイヤーの所作とは異なる時刻から進む。
    game.enemy.cooldown = 0
    assert game.attack(game.enemy)
    game.step(unit * 0.25)
    assert game.player.elapsed == 0.75
    assert game.enemy.elapsed == 0.25


def test_movement_does_not_wait_for_shared_tick():
    game = make_game()
    game.enemy.cooldown = 100
    game.step(game.config['tick_ms'] * 0.3)
    assert game.move(game.player, game.enemy, (0, 1))
    assert game.player.position == (3, 4)


def test_long_frame_does_not_skip_attack_phase():
    game = make_game()
    game.enemy.position = (4, 3)
    game.enemy.cooldown = 100
    game.attack(game.player)
    game.step(sum(game.config['player_attack']) * game.config['tick_ms'])
    assert game.enemy.hp == game.config['enemy_hp'] - game.config['damage']
    assert game.player.elapsed == -1


def test_enemy_commits_to_observed_position_and_attack_direction():
    game = make_game()
    game.enemy.cooldown = 0
    game.step(1)
    assert game.enemy_target == (3, 3)
    assert game.enemy.position == (6, 3)
    assert game.move(game.player, game.enemy, (0, 1))
    game.step(game.config['move_ticks'] * game.config['tick_ms'])
    assert game.enemy.position == (5, 3)  # 最新位置(3,4)へ追尾しない
    game.step(game.config['enemy_observe_ticks'] * game.config['tick_ms'])
    # 直接攻撃を開始した場合も構え中に方向を修正しない。
    game.enemy.elapsed = -1
    game.enemy.cooldown = 0
    game.enemy.direction = (-1, 0)
    assert game.attack(game.enemy)
    game.step(game.config['tick_ms'])
    assert game.enemy.direction == (-1, 0)


def test_evade_then_punish_recovery_without_taking_damage():
    game = make_game()
    game.enemy.position = (5, 3)
    game.enemy.cooldown = 0
    game.enemy.direction = (-1, 0)
    assert game.attack(game.enemy)
    assert game.dodge((0, 1))
    unit = game.config['tick_ms']
    game.step(sum(game.config['enemy_attack'][:3]) * unit)
    assert game.phase(game.enemy, 'enemy') == 3
    assert game.player.hp == game.config['player_hp']
    assert game.move(game.player, game.enemy, (1, 0))
    game.step(game.motion['duration_ms'])
    assert game.move(game.player, game.enemy, (1, 0))
    game.player.direction = (0, -1)
    # 移動の直後でも攻撃を開始できる。
    assert game.attack(game.player)
    game.step(sum(game.config['player_attack']) * unit)
    assert game.counter_count == 1
    assert game.enemy.hp == game.config['enemy_hp'] - game.config['counter_damage']
    assert game.player.hp == game.config['player_hp']
    assert all(type(n) is int for n in game.player.position)


def test_player_movement_speed_independent_of_slow_attack_clock():
    game = make_game()
    game.enemy.cooldown = 100
    assert game.move(game.player, game.enemy, (0, 1))
    game.step(game.motion['duration_ms'])
    assert game.move(game.player, game.enemy, (1, 0))


def clash_game(player_age, enemy_age):
    game = make_game()
    game.enemy.position = (4, 3)
    game.player.direction = (1, 0)
    game.enemy.direction = (-1, 0)
    game.player.elapsed = sum(game.config['player_attack'][:2]) + player_age
    game.enemy.elapsed = sum(game.config['enemy_attack'][:2]) + enemy_age
    return game


def test_clash_earlier_player_attack_wins_and_loser_cannot_hit_later():
    game = clash_game(0.2, 0.1)
    game.step(1)
    assert game.player.hp == game.config['player_hp']
    assert game.enemy.hp == game.config['enemy_hp'] - game.config['damage']
    assert game.enemy.hit
    game.step(game.config['tick_ms'])
    assert game.player.hp == game.config['player_hp']


def test_clash_earlier_enemy_attack_wins_despite_player_checked_first():
    game = clash_game(0.1, 0.2)
    game.step(1)
    assert game.enemy.hp == game.config['enemy_hp']
    assert game.player.hp == game.config['player_hp'] - game.config['damage']
    assert game.player.hit


def test_clash_same_attack_phase_start_trades_damage():
    game = clash_game(0.1, 0.1)
    game.step(1)
    assert game.enemy.hp == game.config['enemy_hp'] - game.config['damage']
    assert game.player.hp == game.config['player_hp'] - game.config['damage']


def test_non_intersecting_attacks_do_not_clash():
    game = clash_game(0.2, 0.1)
    game.player.direction = (0, 1)
    game.step(1)
    assert game.enemy.hp == game.config['enemy_hp']
    assert game.player.hp == game.config['player_hp'] - game.config['damage']


def test_enemy_also_gets_recovery_punish_damage():
    game = make_game()
    game.enemy.position = (4, 3)
    game.enemy.direction = (-1, 0)
    game.enemy.elapsed = sum(game.config['enemy_attack'][:2])
    game.player.elapsed = sum(game.config['player_attack'][:3])
    game.step(1)
    assert game.enemy_counter_count == 1
    assert game.counter_count == 0
    assert game.player.hp == game.config['player_hp'] - game.config['enemy_counter_damage']


def test_named_phase_times_are_loaded_for_selected_enemy():
    config = load_settings('setting.yml')['combat_demo']
    settings = load_settings('combat.yml')
    config['enemy_pattern'] = 'counter_hunter'
    settings['enemies']['counter_hunter']['phases_ms']['charge'] = 950
    game = CombatDemo(config, settings)
    assert game.config['enemy_behavior'] == 'bait_and_punish'
    assert game.config['enemy_attack'][1] * game.config['tick_ms'] == 950
    assert game.config['player_attack'][3] * game.config['tick_ms'] == 720


def test_counter_hunter_waits_backs_off_and_punishes_recovery():
    config = load_settings('setting.yml')['combat_demo']
    config['enemy_pattern'] = 'counter_hunter'
    game = CombatDemo(config)
    game.enemy.position = (4, 3)
    game.enemy.cooldown = 0
    game.step(100)
    assert game.enemy.elapsed == -1  # 相手が何もしなければ隙を待つ
    assert game.attack(game.player)
    game.step(400)
    assert game.enemy.position == (5, 3)  # 構えを見て射程外へ後退
    assert game.enemy.elapsed == -1
    # 残心が目の前にあれば、短い攻撃で隙を突く。
    game.enemy.position = (4, 3)
    game.enemy.cooldown = 0
    game.enemy_target = None
    game.player.elapsed = sum(game.config['player_attack'][:3])
    game.step(500)
    assert game.enemy_counter_count == 1
    assert game.player.hp == game.config['player_hp'] - game.config['enemy_counter_damage']


def test_missing_phase_or_unknown_enemy_is_rejected():
    import pytest
    config = load_settings('setting.yml')['combat_demo']
    settings = load_settings('combat.yml')
    del settings['player']['phases_ms']['charge']
    with pytest.raises(ValueError, match='phases_ms'):
        CombatDemo(config, settings)
    config['enemy_pattern'] = 'missing'
    with pytest.raises(ValueError, match='combat.yml'):
        CombatDemo(config)


def test_counter_hunter_can_evade_full_attack_and_punish_naturally():
    config = load_settings('setting.yml')['combat_demo']
    config['enemy_pattern'] = 'counter_hunter'
    game = CombatDemo(config)
    game.enemy.position = (4, 3)
    game.enemy.cooldown = 0
    assert game.attack(game.player)
    game.step(sum(game.config['player_attack']) * game.config['tick_ms'])
    assert game.enemy_counter_count == 1
    assert game.enemy.hp == game.config['enemy_hp']
    assert game.player.hp == game.config['player_hp'] - game.config['enemy_counter_damage']
