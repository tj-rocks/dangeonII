"""複数敵・マス移動・フェーズ・回避権・カウンターの仕様検証。"""
import copy
from dataclasses import replace
import pytest

from system.combat.battle import BattleAction, BattleSession
from system.configuration import load_settings
from system.dungeon import Tile


def make(scene='practice', **options):
    session = BattleSession(scene, **options)
    for enemy in session.enemies:
        enemy.think_at = 100000
    return session


def place(session, actor, position):
    session.world.remove_actor(actor.entity)
    session.world.place(actor.entity, *position)


def aim(session, enemy, position=(6, 5), direction=(-1, 0)):
    place(session, enemy, position)
    enemy.direction = direction
    assert session.attack(enemy)


def active(session, actor, age=0, key='weak'):
    actor.action = BattleAction(actor.attacks[key], session.time_ms - sum(actor.attacks[key].phases_ms[:2]) - age, 1)
    actor.cycle = 1


def test_rear_enemy_waits_for_next_observation_when_an_ally_blocks_the_player():
    session = make('duo', reaction_only=True)
    front, rear = session.enemies
    place(session, front, (6, 5))
    place(session, rear, (7, 5))
    rear.think_at = 0
    session.step(0)
    assert rear.action is None
    assert session.position(rear) == (7, 5)
    assert rear.approach_left == 0
    next_thought = rear.profile['observe_ms']
    assert rear.think_at == next_thought

    place(session, front, (6, 6))
    session.step(next_thought - 1)
    assert rear.action is None
    session.step(1)
    assert rear.action is not None


def test_enemy_attack_already_started_cannot_hit_through_an_ally():
    session = make('duo', reaction_only=True)
    front, rear = session.enemies
    aim(session, rear, (7, 5))
    assert session.position(session.player) in session.attack_cells(rear)
    place(session, front, (6, 5))
    assert session.position(session.player) not in session.attack_cells(rear)
    hp = session.player.hp
    session.step(sum(rear.action.spec.phases_ms))
    assert session.player.hp == hp


def test_multiple_enemies_have_independent_timing_and_attack_sequences():
    session = make('duo')
    first, second = session.enemies
    assert session.attack(first, 'weak')
    session.step(125)
    assert session.attack(second, 'strong')
    assert first.action.started_ms == 0
    assert second.action.started_ms == 125
    session.step(800)
    assert session.phase(first) == 1
    assert session.phase(second) == 0
    assert first.action is not second.action


def test_arrow_move_is_cardinal_and_immediate_without_threat():
    session = make()
    assert session.move_player((0, -1))
    assert session.position(session.player) == (5, 4)
    assert session.player.dodge_until == 0
    assert all(type(n) is int for n in session.position(session.player))
    with pytest.raises(ValueError):
        session.move_player((1, 1))


def test_arrow_auto_evades_threat_from_behind_without_spending_frontal_right():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, (4, 5), (1, 0))
    assert session.select_evade_target() is None
    assert session.move_player((0, 1))
    assert session.position(session.player) == (5, 6)
    assert session.player.dodge_until == session.settings['evasion']['duration_ms']
    assert session.used_evades == set()
    assert session.player.invulnerable_until == 0


def test_technical_evade_is_frontal_only():
    session = make()
    aim(session, session.enemies[0], (4, 5), (1, 0))
    assert not session.evade('back')
    assert not session.evade('side')
    assert not session.evade('diagonal')
    assert session.position(session.player) == (5, 5)


def test_each_enemy_cycle_has_independent_shared_technical_evade_right():
    session = make('duo')
    first, second = session.enemies
    aim(session, first)
    aim(session, second, (4, 7), (0, -1))
    assert session.evade('back')
    assert session.position(session.player) == (4, 5)
    session.step(120)
    assert session.select_evade_target(frontal=True, unused=False) is first
    assert not session.evade('side')  # 同じ攻撃に回避種を変えても再使用できない
    session.face((0, 1))
    assert session.evade('side')
    assert session.used_evades == {(first.actor_id, first.cycle), (second.actor_id, second.cycle)}


def test_evade_right_is_released_after_recovery_and_new_cycle():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    cycle = enemy.cycle
    assert session.evade('back')
    session.step(sum(enemy.attacks['weak'].phases_ms))
    assert (enemy.actor_id, cycle) not in session.used_evades
    assert enemy.action is None
    assert session.attack(enemy)
    assert enemy.cycle == cycle + 1
    assert session.evade('back')


def test_blocked_evade_does_not_consume_right():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    session.world.set_tile(4, 5, Tile.WALL)
    assert not session.evade('back')
    assert session.used_evades == set()
    assert session.position(session.player) == (5, 5)


def test_diagonal_evade_moves_one_cell_without_changing_facing():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, (7, 5))
    assert session.evade('diagonal')
    assert session.position(session.player) == (6, 6)
    assert session.player.direction == (1, 0)
    assert not session.attack(session.player)
    session.step(120)
    assert session.attack(session.player)


def test_diagonal_cannot_cut_wall_corner_or_pass_an_occupied_corner():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, (7, 5))
    session.world.set_tile(6, 5, Tile.WALL)
    assert not session.evade('diagonal')
    assert session.used_evades == set()
    session.world.set_tile(6, 5, Tile.FLOOR)
    place(session, enemy, (6, 5))
    assert not session.evade('diagonal')


def test_weak_hit_during_charge_counters_and_forces_full_recovery():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.started_ms = -enemy.action.spec.phases_ms[0]
    cycle = enemy.cycle
    session.used_evades.add((enemy.actor_id, cycle))
    assert session.attack(session.player, 'weak')
    session.step(360)
    assert session.counter_count == 1
    assert enemy.action.interrupted and enemy.action.suppressed
    assert session.phase(enemy) == 3
    assert (enemy.actor_id, cycle) in session.used_evades
    assert session.player.hp == session.player.max_hp
    session.step(enemy.action.spec.phases_ms[3])
    assert session.player.hp == session.player.max_hp
    assert enemy.action is None
    assert (enemy.actor_id, cycle) not in session.used_evades


def test_counter_window_is_hit_time_not_button_time():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    # 入力時は溜め中だが、弱攻撃の発動と同時に敵も攻撃へ移る。
    enemy.action.started_ms = 360 - sum(enemy.action.spec.phases_ms[:2])
    assert session.phase(enemy) == 1
    assert session.attack(session.player)
    session.step(360)
    assert session.counter_count == 0
    assert not enemy.action.interrupted


def test_charged_hit_does_not_counter_charge():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    assert session.attack(session.player, 'charged')
    session.step(1200)
    assert session.phase(enemy) == 1
    assert session.counter_count == 0
    assert not enemy.action.interrupted
    assert enemy.hp == enemy.max_hp - (session.player.attacks['charged'].damage - enemy.defense)


@pytest.mark.parametrize('direction,expected', [((0, -1), 5), ((-1, 0), 4), ((1, 0), 4)])
def test_side_and_recovery_bonuses_stack_and_rear_stays_normal(direction, expected):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, direction=direction)
    enemy.action.started_ms = -sum(enemy.action.spec.phases_ms[:3])
    assert session.attack(session.player)
    session.step(360)
    assert enemy.hp == enemy.max_hp - expected
    assert session.recovery_count == 1
    assert session.counter_count == 0


def test_enemy_can_also_punish_player_recovery():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    active(session, enemy)
    assert session.attack(session.player)
    session.player.action.started_ms = -sum(session.player.action.spec.phases_ms[:3])
    session.step(enemy.action.spec.impact_delay_ms)
    assert session.player.hp == session.player.max_hp - enemy.attacks['weak'].damage - enemy.attacks['weak'].recovery_bonus
    assert session.enemy_punishes == 1


@pytest.mark.parametrize('player_age,enemy_age,player_hit,enemy_hit', [(100, 0, False, True), (0, 100, True, False), (0, 0, True, True)])
def test_frontal_clash_priority_uses_attack_phase_start(player_age, enemy_age, player_hit, enemy_hit):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    active(session, session.player, player_age)
    active(session, enemy, enemy_age)
    session.step(enemy.action.spec.impact_delay_ms)
    assert (session.player.hp < session.player.max_hp) is player_hit
    assert (enemy.hp < enemy.max_hp) is enemy_hit


def test_enemy_moves_reserve_destination_in_id_order():
    session = make('duo')
    first, second = session.enemies
    place(session, first, (6, 4))
    place(session, second, (7, 5))
    first.target, second.target = (6, 8), (3, 5)
    first.approach_left = second.approach_left = 2
    first.think_at = second.think_at = 0
    session.step(0)
    assert session.position(first) == (6, 5)
    assert session.position(second) == (7, 5)


def test_tracking_enemy_only_tracks_during_configured_phase():
    session = make('mixed')
    enemy = session.enemies[2]
    aim(session, enemy, (7, 5))
    place(session, session.player, (7, 7))
    session.step(100)
    assert enemy.direction == (0, 1)
    session.step(enemy.action.spec.phases_ms[0])
    assert session.phase(enemy) == 1
    place(session, session.player, (5, 5))
    session.step(100)
    assert enemy.direction == (0, 1)


def test_death_clears_occupancy_and_evasion_history():
    session = make('duo')
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.hp = 1
    session.used_evades.add((enemy.actor_id, enemy.cycle))
    active(session, session.player)
    session.step(0)
    assert enemy.hp == 0
    assert session.world.actors[5][6] is None
    assert (enemy.actor_id, enemy.cycle) not in session.used_evades
    assert session.position(enemy) == (6, 5)


def test_frame_partition_does_not_change_hits_or_enemy_decisions():
    a, b = BattleSession('duo'), BattleSession('duo')
    a.step(7000)
    for _ in range(700):
        b.step(10)
    assert [actor.hp for actor in a.actors] == [actor.hp for actor in b.actors]
    assert [a.position(actor) for actor in a.actors] == [b.position(actor) for actor in b.actors]
    assert a.events == b.events


def test_bad_or_missing_battle_settings_are_rejected():
    settings = copy.deepcopy(load_settings('combat.yml')['battle'])
    del settings['player']['attacks']['weak']['phases_ms']['charge']
    with pytest.raises(ValueError, match='phases_ms'):
        BattleSession(settings=settings)
    with pytest.raises(ValueError):
        BattleSession('unknown')


def test_blocked_after_evading_a_can_counter_b_and_escape_its_attack():
    session = make('duo')
    first, second = session.enemies
    aim(session, first, (7, 5))
    aim(session, second, (6, 6))
    second.action.started_ms = -second.action.spec.phases_ms[0]
    assert session.evade('side')
    session.step(120)
    assert session.position(session.player) == (5, 6)
    session.world.set_tile(4, 6, Tile.WALL)
    session.world.set_tile(5, 7, Tile.WALL)
    assert not session.evade('back')
    assert not session.evade('side')
    assert not session.evade('diagonal')
    assert session.attack(session.player, 'weak')
    session.step(360)
    assert session.counter_count == 1
    assert second.action.interrupted
    session.step(1500)
    assert session.player.hp == session.player.max_hp


def test_basic_movement_and_weak_attack_can_win_without_counters():
    from collections import deque
    session = BattleSession('practice')
    enemy = session.enemies[0]
    for _ in range(2000):
        if session.finished:
            break
        player = session.player
        if session.can_act(player) and session.time_ms >= player.ready_at:
            position, enemy_position = session.position(player), session.position(enemy)
            if session.phase(enemy) in (0, 1, 2) and position in session.attack_cells(enemy):
                for direction in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                    destination = position[0] + direction[0], position[1] + direction[1]
                    if destination not in session.attack_cells(enemy) and session.world.can_step(*position, *destination):
                        if session.move_player(direction):
                            break
            elif session.phase(enemy) == 3:
                distance = abs(position[0] - enemy_position[0]) + abs(position[1] - enemy_position[1])
                if distance == 1:
                    session.face((enemy_position[0] - position[0], enemy_position[1] - position[1]))
                    session.attack(player)
                else:
                    queue = deque([(position, [])])
                    seen = {position}
                    while queue:
                        current, path = queue.popleft()
                        if abs(current[0] - enemy_position[0]) + abs(current[1] - enemy_position[1]) == 1:
                            session.move_player(path[0])
                            break
                        for direction in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                            destination = current[0] + direction[0], current[1] + direction[1]
                            if destination not in seen and session.world.can_step(*current, *destination) and session.world.actors[destination[1]][destination[0]] is None:
                                seen.add(destination)
                                queue.append((destination, path + [direction]))
        session.step(40)
    assert enemy.hp == 0
    assert session.player.hp == session.player.max_hp
    assert session.counter_count == 0


@pytest.mark.parametrize('phase', [0, 1, 2])
def test_shift_stationary_evade_can_be_armed_from_prepare_charge_or_before_impact(phase):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.started_ms = -sum(enemy.action.spec.phases_ms[:phase])
    before = session.position(session.player)
    assert session.evade('stationary')
    assert session.position(session.player) == before
    assert session.player.move_serial == 0
    assert session.player.invulnerable_until == 0
    session.step(sum(enemy.action.spec.phases_ms[:3]) + enemy.action.started_ms - session.time_ms)
    assert session.player.hp == session.player.max_hp
    assert session.evade_count == 1
    assert session.counter_count == 0
    assert not enemy.action.interrupted
    assert session.phase(enemy) == 3


def test_stationary_evade_does_not_protect_against_other_enemy():
    session = make('duo')
    first, second = session.enemies
    aim(session, first)
    aim(session, second, (5, 6), (0, -1))
    first.action.started_ms = -first.action.spec.phases_ms[0]
    second.action.started_ms = -second.action.spec.phases_ms[0]
    assert session.evade('stationary')
    session.step(sum(first.action.spec.phases_ms[:2]))
    assert session.evade_count == 1
    assert session.player.hp == session.player.max_hp - second.attacks['weak'].damage
    assert [event['attacker'] for event in session.events] == [second.actor_id]


def test_stationary_evade_shares_cycle_right_and_releases_after_recovery():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    cycle = enemy.cycle
    enemy.action.started_ms = -enemy.action.spec.phases_ms[0]
    assert session.evade('stationary')
    session.step(120)
    assert not session.evade('stationary')
    assert not session.evade('back')
    session.step(sum(enemy.attacks['weak'].phases_ms))
    assert not session.guarded_attacks
    assert not session.avoided_attacks
    assert (enemy.actor_id, cycle) not in session.used_evades
    assert session.attack(enemy)
    session.step(enemy.action.spec.phases_ms[0])
    assert session.evade('stationary')


def test_stationary_evade_works_with_blocked_surroundings_but_not_during_own_attack():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    session.world.set_tile(4, 5, Tile.WALL)
    session.world.set_tile(5, 6, Tile.WALL)
    enemy.action.started_ms = -enemy.action.spec.phases_ms[0]
    assert session.evade('stationary')
    assert session.position(session.player) == (5, 5)
    session.step(120)
    assert session.attack(session.player)
    assert not session.evade('stationary')


def test_stationary_evade_cannot_undo_damage_after_impact():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    active(session, enemy)
    session.step(enemy.action.spec.impact_delay_ms)
    hp = session.player.hp
    assert hp < session.player.max_hp
    assert not session.evade('stationary')
    assert session.player.hp == hp
    assert not session.guarded_attacks


def test_both_shift_keys_trigger_stationary_evade(monkeypatch):
    import pygame
    from system.operate import BattleOperate
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        controls = BattleOperate()
        for key in (pygame.K_LSHIFT, pygame.K_RSHIFT):
            assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=key), 0) is None
            assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=key, repeat=True), 10) is None
            assert controls.track(pygame.event.Event(pygame.KEYUP, key=key), 60) == 'stationary'
    finally:
        pygame.quit()


@pytest.mark.parametrize('position,direction,expected', [((6, 5), (-1, 0), 1), ((4, 5), (1, 0), 2), ((5, 6), (0, -1), 2)])
def test_held_guard_halves_only_frontal_damage(position, direction, expected):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, position, direction)
    active(session, enemy)
    session.set_guard(True)
    assert session.guarding
    session.step(enemy.action.spec.impact_delay_ms)
    assert session.player.hp == session.player.max_hp - expected
    assert session.guard_count == int(position == (6, 5))
    assert session.used_evades == set()
    assert not session.guarded_attacks


def test_charged_attack_stops_guard_until_attack_finishes():
    session = make()
    session.set_guard(True)
    assert session.guarding
    assert session.attack(session.player, 'charged')
    assert not session.guarding
    session.step(sum(session.player.attacks['charged'].phases_ms))
    assert session.guarding
    session.set_guard(False)
    assert not session.guarding


def test_shift_tap_hold_and_space_input_do_not_overlap(monkeypatch):
    import pygame
    from system.operate import BattleOperate
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        controls = BattleOperate()
        shift, space = controls.keys['stationary'], controls.keys['weak']
        def event(kind, key, now):
            return controls.track(pygame.event.Event(kind, key=key), now)
        assert event(pygame.KEYDOWN, shift, 0) is None
        assert not controls.guard_requested(controls.tap_ms - 1)
        assert event(pygame.KEYUP, shift, 60) == 'stationary'
        assert event(pygame.KEYDOWN, shift, 1000) is None
        assert controls.guard_requested(1000 + controls.tap_ms)
        assert event(pygame.KEYUP, shift, 1400) is None  # 防御の解放は回避しない
        assert not controls.guard_requested(1400)
        event(pygame.KEYDOWN, shift, 2000)
        assert event(pygame.KEYDOWN, space, 2030) == 'attack_press'
        assert event(pygame.KEYUP, shift, 2060) is None  # 強攻撃後も回避しない
        assert event(pygame.KEYUP, space, 2090) == 'attack_release'
        assert event(pygame.KEYDOWN, space, 2100) == 'attack_press'
        assert event(pygame.KEYUP, space, 2150) == 'attack_release'
        event(pygame.KEYDOWN, shift, 3000)
        assert controls.guard_requested(3300)
        controls.track(pygame.event.Event(pygame.WINDOWFOCUSLOST), 3300)
        assert not controls.guard_requested(3300)
        assert event(pygame.KEYUP, shift, 3320) is None
        event(pygame.KEYDOWN, pygame.K_LSHIFT, 4000)
        event(pygame.KEYDOWN, pygame.K_RSHIFT, 4020)
        assert event(pygame.KEYUP, pygame.K_LSHIFT, 4040) is None
        assert event(pygame.KEYUP, pygame.K_RSHIFT, 4060) == 'stationary'
    finally:
        pygame.quit()


@pytest.mark.parametrize('guard_delay,expected', [(100, 1), (101, 2)])
def test_guard_start_boundary_is_resolved_before_same_time_hit(guard_delay, expected):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.started_ms = 100 - sum(enemy.action.spec.phases_ms[:2]) - enemy.action.spec.impact_delay_ms
    session.set_guard(True, guard_delay)
    assert not session.guarding
    session.step(100)
    assert session.player.hp == session.player.max_hp - expected


def test_stationary_evade_accepts_prepare_and_consumes_cycle_right():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    assert session.phase(enemy) == 0
    assert session.evade('stationary')
    assert (enemy.actor_id, enemy.cycle) in session.used_evades
    session.step(enemy.action.spec.phases_ms[0])
    assert not session.evade('stationary')


def test_attack_phase_has_a_pre_impact_evade_window_and_exact_hit_time():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    active(session, enemy)
    delay = enemy.action.spec.impact_delay_ms
    session.step(delay - 1)
    assert session.phase(enemy) == 2
    assert session.player.hp == session.player.max_hp
    assert session.evade('stationary')
    session.step(1)
    assert session.player.hp == session.player.max_hp
    assert session.evade_count == 1
    assert session.counter_count == 0
    assert not enemy.action.interrupted
    other = make()
    aim(other, other.enemies[0])
    active(other, other.enemies[0])
    other.step(delay - 1)
    assert other.player.hp == other.player.max_hp
    other.step(1)
    assert other.player.hp == other.player.max_hp - enemy.attacks['weak'].damage


def test_impact_delay_must_be_defined_inside_attack_phase():
    settings = copy.deepcopy(load_settings('combat.yml')['battle'])
    attack = settings['player']['attacks']['weak']
    attack['impact_delay_ms'] = attack['phases_ms']['attack']
    with pytest.raises(ValueError, match='impact_delay_ms'):
        BattleSession(settings=settings)
    del attack['impact_delay_ms']
    with pytest.raises(ValueError):
        BattleSession(settings=settings)


def test_space_hold_fires_once_at_configured_time_without_releasing():
    session = make()
    enemy = session.enemies[0]
    place(session, enemy, (6, 5))
    hold = session.settings['charge_input']['hold_ms']
    assert session.press_attack()
    assert not session.move_player((0, -1))
    session.step(hold - 1)
    assert enemy.hp == enemy.max_hp
    assert session.phase(session.player) == 1
    session.step(1)
    assert session.phase(session.player) == 2
    assert enemy.hp == enemy.max_hp - (session.player.attacks['charged'].damage - enemy.defense)
    session.step(sum(session.player.attacks['charged'].phases_ms[2:]))
    assert not session.press_attack()  # 押しっぱなしでは再発動しない
    assert len(session.events) == 1
    session.release_attack(180)
    assert session.press_attack()


def test_short_space_release_attacks_and_can_counter_charge():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.started_ms = -enemy.action.spec.phases_ms[0]
    assert session.press_attack()
    session.step(60)
    assert session.release_attack(180)
    assert session.player.action.spec is session.player.attacks['weak']
    session.step(sum(session.player.attacks['weak'].phases_ms[:2]))
    assert session.counter_count == 1
    assert enemy.action.interrupted


def test_release_during_charge_after_tap_window_starts_weak_attack():
    session = make()
    enemy = session.enemies[0]
    place(session, enemy, (6, 5))
    assert session.press_attack()
    session.step(500)
    assert session.release_attack(180)
    weak = session.player.attacks['weak']
    assert session.player.action.spec is weak
    assert session.held_attack_cycle is None
    session.step(sum(weak.phases_ms[:2]))
    assert enemy.hp == enemy.max_hp - (weak.damage - enemy.defense)
    assert len(session.events) == 1


def test_release_after_auto_fire_does_not_cancel_or_add_weak_attack():
    session = make()
    enemy = session.enemies[0]
    place(session, enemy, (6, 5))
    assert session.press_attack()
    session.step(session.settings['charge_input']['hold_ms'])
    cycle = session.player.cycle
    assert session.release_attack(180)
    assert session.player.cycle == cycle
    assert session.player.action.spec is session.player.attacks['charged']
    session.step(sum(session.player.attacks['charged'].phases_ms[2:]))
    assert len(session.events) == 1


def test_focus_loss_cancels_pending_charge_without_a_ghost_hit():
    session = make()
    enemy = session.enemies[0]
    place(session, enemy, (6, 5))
    assert session.press_attack()
    session.step(300)
    session.cancel_attack_input()
    assert session.player.action is None
    session.step(2000)
    assert session.events == []
    assert session.held_attack_cycle is None
    assert session.press_attack()


def test_hold_duration_can_be_changed_in_yaml_without_changing_each_phase():
    settings = copy.deepcopy(load_settings('combat.yml')['battle'])
    settings['charge_input']['hold_ms'] = 2000
    session = BattleSession('practice', settings)
    assert sum(session.player.attacks['charged'].phases_ms[:2]) == 2000
    settings['charge_input']['hold_ms'] = 100
    with pytest.raises(ValueError, match='hold_ms'):
        BattleSession('practice', settings)


@pytest.mark.parametrize('direction,expected', [((-1, 0), (4, 5)), ((0, -1), (5, 4)), ((0, 1), (5, 6))])
@pytest.mark.parametrize('phase', [0, 1, 2])
def test_arrow_back_and_side_step_keep_facing_enemy_from_prepare(direction, expected, phase):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.started_ms = -sum(enemy.action.spec.phases_ms[:phase])
    assert session.move_player(direction)
    assert session.position(session.player) == expected
    assert session.player.direction == (1, 0)
    session.step(60)
    assert session.player.direction == (1, 0)
    assert session.used_evades == set()


def test_arrow_forward_is_normal_movement_not_a_dodge():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, (7, 5))
    assert session.move_player((1, 0))
    assert session.position(session.player) == (6, 5)
    assert session.player.dodge_until == 0


def test_arrow_side_step_turns_to_enemy_even_when_it_was_behind():
    session = make()
    aim(session, session.enemies[0], (4, 5), (1, 0))
    assert session.move_player((0, 1))
    assert session.player.direction == (-1, 0)


@pytest.mark.parametrize(('phase', 'reaction'), [(0, 'retaliate'), (1, 'counter'), (2, 'evade')])
def test_space_reaction_is_consumed_once_and_resolved_at_impact(phase, reaction):
    session = make(reaction_only=True)
    enemy = session.enemies[0]
    aim(session, enemy)
    action = enemy.action
    session.step(sum(action.spec.phases_ms[:phase]))
    assert session.reaction_phase(enemy) == phase
    player_hp, enemy_hp = session.player.hp, enemy.hp
    assert session.press_space()
    assert action.reaction == reaction
    assert not session.react()
    if phase == 1:
        assert enemy.hp < enemy_hp
        assert action.interrupted and session.counter_count == 1
        assert session.evade_count == 0
    else:
        assert session.player.hp == player_hp
        if phase == 0:
            assert session.player.action.interrupted
            assert action.active_at == session.time_ms + session.retreat_ms
        session.step(action.impact_at - session.time_ms)
        if phase == 2:
            assert session.player.hp == player_hp and session.evade_count == 1
        else:
            assert session.player.hp < player_hp and enemy.hp == enemy_hp
            assert len(session.events) == 1


def test_space_is_closed_during_slash_after_impact():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    session.step(enemy.action.impact_at)
    assert session.phase(enemy) == 2 and session.reaction_phase(enemy) == -1
    assert not session.press_space()
    assert enemy.action.reaction is None
    assert not session.events[-1]['guarded']


def test_space_requires_release_across_enemy_cycles(monkeypatch):
    import pygame
    from system.operate import BattleReactionOperate

    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.display.init()
    try:
        session = make()
        enemy = session.enemies[0]
        controls = BattleReactionOperate(session.world)
        press = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
        release = pygame.event.Event(pygame.KEYUP, key=controls.reaction_key)
        aim(session, enemy)
        assert controls.track(press) == 'react'
        session.step(sum(enemy.action.spec.phases_ms) + enemy.profile['wait_ms'])
        assert enemy.action and enemy.action.reaction is None
        assert controls.track(press) is None
        assert controls.track(release) == 'attack_release'
        assert controls.track(press) == 'react' and session.react()
    finally:
        pygame.display.quit()


@pytest.mark.parametrize(('position', 'direction', 'wall', 'accepted'), [
    ((7, 5), (-1, 0), None, True),
    ((8, 5), (-1, 0), None, False),
    ((7, 5), (-1, 0), (6, 5), False),
    ((6, 5), (1, 0), None, False),
    ((4, 5), (1, 0), None, False),
    ((5, 4), (0, 1), None, False),
])
def test_space_targets_only_enemies_in_front_whose_attacks_reach_player(
        position, direction, wall, accepted):
    session = make()
    enemy = session.enemies[0]
    if wall:
        session.world.set_tile(*wall, Tile.WALL)
    aim(session, enemy, position, direction)
    assert session.reaction_target() is (enemy if accepted else None)
    assert session.react() is accepted
    assert enemy.action.reaction == ('retaliate' if accepted else None)


def test_enemy_with_longer_reach_can_be_evaded_without_moving():
    session = make(reaction_only=True)
    enemy = session.enemies[0]
    aim(session, enemy, position=(7, 5))
    session.step(enemy.action.active_at)
    assert session.press_space()
    assert enemy.action.reaction == 'evade'
    player_hp = session.player.hp
    session.step(enemy.action.impact_at - session.time_ms)
    assert session.player.hp == player_hp and session.evade_count == 1
    assert session.position(session.player) == (5, 5)


@pytest.mark.parametrize('obstacle', [None, 'enemy', 'wall', 'step'])
def test_counter_steps_exactly_one_tile_only_through_an_open_cell(obstacle):
    session = make('duo', reaction_only=True)
    enemy, blocker = session.enemies
    place(session, session.player, (5, 5))
    if obstacle == 'enemy':
        place(session, blocker, (6, 5))
    elif obstacle == 'wall':
        session.world.set_tile(6, 5, Tile.WALL)
    elif obstacle == 'step':
        session.world.set_elevation(6, 5, 2)
    aim(session, enemy, position=(7, 5))
    session.step(enemy.action.spec.phases_ms[0])
    before = session.world.actors
    accepted = session.press_space()
    assert accepted is (obstacle in (None, 'wall', 'enemy'))
    if obstacle in ('wall', 'enemy'):
        # 壁や手前の敵で奥の敵の攻撃が遮られ、Spaceは通常攻撃になる。
        assert session.release_attack(180)
        assert session.player.action.spec is session.player.attacks['weak']
    if obstacle is None:
        assert session.position(session.player) == (6, 5)
        assert session.world.actors[5][5] is None
        assert session.world.actors[5][6] is session.player.entity
        assert enemy.action.interrupted and session.counter_count == 1
    else:
        assert session.world.actors == before
        assert enemy.action.reaction is None and enemy.hp == enemy.max_hp


@pytest.mark.parametrize(('impact_delay', 'attackers'), [
    (5, [1]), (10, [0, 1]), (20, [0]),
])
def test_overlapping_attacks_prioritize_actual_hit_and_ties_trade(impact_delay, attackers):
    session = make(reaction_only=True)
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.spec = replace(enemy.action.spec, phases_ms=(10, 10, 200, 500),
                                impact_delay_ms=impact_delay)
    assert session.attack(session.player, 'weak')
    session.step(500)
    assert [event['attacker'] for event in session.events] == attackers


def test_enemy_can_hit_first_when_player_attacks_at_end_of_recovery():
    session = make(reaction_only=True)
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.started_ms = -sum(enemy.action.spec.phases_ms) + 10
    enemy.profile['wait_ms'] = 10
    enemy.attacks['weak'] = replace(enemy.action.spec, phases_ms=(100, 100, 100, 500),
                                    impact_delay_ms=10)
    assert session.phase(enemy) == 3 and session.press_space()
    session.step(500)
    assert [event['attacker'] for event in session.events] == [enemy.actor_id]
    assert session.player.action.interrupted


def test_space_normal_attack_hits_an_idle_enemy():
    session = BattleSession('practice', reaction_only=True)
    enemy = session.enemies[0]
    place(session, enemy, (6, 5))
    enemy.think_at = 100000
    assert session.press_space()
    assert session.release_attack(180)
    attack = session.player.action
    assert attack.spec is session.player.attacks['weak']
    assert not session.press_space()
    session.step(attack.impact_at)
    assert enemy.hp < enemy.max_hp
    assert session.counter_count == 0


def test_space_does_not_fall_back_to_attack_during_a_committed_enemy_cycle():
    session = BattleSession('practice', reaction_only=True)
    enemy = session.enemies[0]
    aim(session, enemy)
    session.step(enemy.action.active_at)
    assert session.press_space()
    assert enemy.action.reaction == 'evade'
    assert not session.press_space()
    session.step(enemy.action.spec.phases_ms[2])
    assert session.phase(enemy) == 3
    assert session.press_space() and session.release_attack(180)
    assert session.player.action.spec is session.player.attacks['weak']
