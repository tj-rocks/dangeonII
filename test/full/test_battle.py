"""複数敵・マス移動・フェーズ・回避権・カウンターの仕様検証。"""
import copy
from dataclasses import replace
import pytest

from game.system.gameplay.combat.battle import BattleAction, BattleActorFactory, BattleSession
from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Tile


def make(scene='practice'):
    session = BattleSession(scene)
    for enemy in session.enemies:
        enemy.think_at = 100000
    return session


def place(session, actor, position):
    session.world.remove_actor(actor.entity)
    session.world.place(actor.entity, *position)


def test_weapon_type_scales_phases_range_and_distance_damage():
    session = make()
    profile = copy.deepcopy(session.player.profile)
    profile['weapon_type'] = load_settings('weapon_types.yml')['spear']
    attacks = BattleActorFactory(session.settings).build_attacks(0, profile)
    base = session.player.attacks['weak']
    assert attacks['weak'].reach == attacks['charged'].reach == 3
    assert attacks['weak'].phases_ms[0] == round(base.phases_ms[0] * 1.5)
    assert attacks['weak'].phases_ms[3] == base.phases_ms[3]
    session.player.profile['weapon_type'] = profile['weapon_type']
    enemy = session.enemies[0]
    place(session, session.player, (5, 5))
    place(session, enemy, (6, 5))
    assert session._weapon_distance_damage(session.player, enemy, 20) == 10
    place(session, enemy, (7, 5))
    assert session._weapon_distance_damage(session.player, enemy, 20) == 10
    place(session, enemy, (8, 5))
    assert session._weapon_distance_damage(session.player, enemy, 20) == 20


@pytest.mark.parametrize('distance', [1, 2, 3])
def test_equipped_spear_applies_distance_damage_to_actual_hit(monkeypatch, distance):
    session = make()
    session.player.state.owned_equipment['weapon'].append('training_spear')
    session.player.state.equip('weapon', 'training_spear')
    session.sync_weapon()
    enemy = session.enemies[0]
    place(session, session.player, (5, 5))
    place(session, enemy, (5 + distance, 5))
    session.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    monkeypatch.setattr('game.system.gameplay.combat.battle.randrange', lambda _: 0)
    assert session.attack(session.player, 'weak')
    attack = session.player.action.spec
    expected = session.damage_calculator.calculate(session.player, enemy, attack)
    if distance <= 2:
        expected = max(session.damage_calculator.minimum_damage, expected // 2)
    assert session.position(enemy) in session.attack_cells(session.player)
    hits = session._build_hit_results([(session.player, enemy)])
    assert len(hits) == 1 and hits[0][2] == expected


@pytest.mark.parametrize('distance', [1, 2, 3])
def test_equipped_sword_range_and_distance_damage(monkeypatch, distance):
    session = make()
    session.player.state.equip('weapon', 'training_sword')
    session.sync_weapon()
    enemy = session.enemies[0]
    place(session, session.player, (5, 5))
    place(session, enemy, (5 + distance, 5))
    session.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert session.attack(session.player, 'weak')
    if distance == 3:
        assert session.position(enemy) not in session.attack_cells(session.player)
        return
    monkeypatch.setattr('game.system.gameplay.combat.battle.randrange', lambda _: 0)
    attack = session.player.action.spec
    expected = session.damage_calculator.calculate(session.player, enemy, attack)
    percent = load_settings('weapon_types.yml')['sword']['distance_damage_percent'][distance - 1]
    expected = max(session.damage_calculator.minimum_damage, expected * percent // 100)  # 剣は1・2マス目とも100%
    assert session.position(enemy) in session.attack_cells(session.player)
    hits = session._build_hit_results([(session.player, enemy)])
    assert len(hits) == 1 and hits[0][2] == expected


def test_existing_session_updates_weapon_type_after_equipment_change(monkeypatch):
    session = make()
    types = load_settings('weapon_types.yml')
    original_load = load_settings
    def fake_load(name):
        if name == 'weapons.yml':
            return {'test_spear': {'weapon_type': 'spear'}}
        return original_load(name)
    monkeypatch.setattr('game.system.gameplay.combat.battle.load_settings', fake_load)
    session.player.state.weapon_id = 'test_spear'
    session.sync_weapon()
    assert session.player.attacks['weak'].reach == 3
    assert session.player.profile['weapon_type'] == types['spear']
    session.player.state.weapon_id = None
    session.sync_weapon()
    assert session.player.attacks['weak'].reach == 1
    assert 'weapon_type' not in session.player.profile


@pytest.mark.parametrize('phase', [0, 1, 2, 3])
def test_weapon_change_cancels_in_progress_attack_before_replacing_specs(monkeypatch, phase):
    session = make()
    attack = session.player.attacks['weak']
    session.player.action = BattleAction(attack, -sum(attack.phases_ms[:phase]), 1)
    session.held_attack_cycle = 1
    session.counter_motion = (session.player.action, session.player.direction)
    original_load = load_settings
    monkeypatch.setattr('game.system.gameplay.combat.battle.load_settings',
                        lambda name: {'test_spear': {'weapon_type': 'spear'}}
                        if name == 'weapons.yml' else original_load(name))
    session.player.state.weapon_id = 'test_spear'
    session.sync_weapon()
    assert session.player.action is None
    assert session.held_attack_cycle is None
    assert session.counter_motion is None
    assert session.player.attacks['weak'].reach == 3


@pytest.mark.parametrize('value', [0, -1, float('inf'), float('nan'), True])
def test_weapon_timing_multiplier_must_be_finite_and_positive(value):
    session = make()
    profile = copy.deepcopy(session.player.profile)
    profile['weapon_type']['prepare_multiplier'] = value
    with pytest.raises(ValueError, match='prepare_multiplier'):
        BattleActorFactory(session.settings).build_attacks(0, profile)


def aim(session, enemy, position=(6, 5), direction=(-1, 0)):
    place(session, enemy, position)
    enemy.direction = direction
    assert session.attack(enemy)


def active(session, actor, age=0, key='weak'):
    actor.action = BattleAction(actor.attacks[key], session.time_ms - sum(actor.attacks[key].phases_ms[:2]) - age, 1)
    actor.cycle = 1


def test_player_dexterity_controls_hit_but_counter_is_guaranteed(monkeypatch):
    session = make()
    enemy = session.enemies[0]
    place(session, enemy, (6, 5))
    session.player.direction = (1, 0)
    session.player.state.dexterity = 10
    monkeypatch.setattr('game.system.gameplay.combat.battle.randrange', lambda _: 95)
    active(session, session.player)
    session.step(0)
    assert enemy.hp == enemy.max_hp
    assert enemy.actor_id in session.player.action.hit_ids
    session.player.action = None
    assert session.attack(enemy)
    before = enemy.hp
    assert session._counter(enemy)
    assert enemy.hp < before


def test_player_speed_changes_normal_walk_duration():
    from game.system.gameplay.player_state import PlayerState, PlayerStatusRules
    from game.system.gameplay.dungeon import Dungeon, Player
    from game.system.gameplay.exploration import Exploration

    config = load_settings('player.yml')
    rules = PlayerStatusRules(config['status_rules'])
    player = PlayerState.create({'speed': 10})
    duration = rules.walk_duration_ms(player, config['walk']['duration_ms'])
    session = BattleSession('practice', player_state=player)
    assert session.move(session.player, (0, -1))
    assert session.player.move_duration == duration == config['walk']['duration_ms'] // 2
    village = Dungeon(3, 3)
    village.place(Player(), 1, 1)
    exploration = Exploration(village, duration, player_state=player)
    assert exploration.move((0, -1), 0).moved
    assert exploration.ready_at == session.player.move_duration


def test_rear_enemy_waits_for_next_observation_when_an_ally_blocks_the_player():
    session = make('duo')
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
    session = make('duo')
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
    assert session.move(session.player, (0, -1))
    assert session.position(session.player) == (5, 4)
    assert all(type(n) is int for n in session.position(session.player))
    with pytest.raises(ValueError):
        session.move(session.player, (1, 1))


def test_charged_hit_interrupts_enemy_charge_without_counting_as_counter():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    assert session.attack(session.player, 'charged')
    session.step(1200)
    assert session.phase(enemy) == 3
    assert session.counter_count == 0
    assert enemy.action.interrupted
    assert enemy.hp == enemy.max_hp - 6  # 剣の1マス目は100%


@pytest.mark.parametrize('direction,expected', [((0, -1), 10), ((-1, 0), 8), ((1, 0), 8)])
def test_side_damage_bonus_and_rear_stays_normal(direction, expected):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, direction=direction)
    enemy.action = None
    assert session.attack(session.player)
    session.step(360)
    assert enemy.hp == enemy.max_hp - expected
    assert session.counter_count == 0


def test_enemy_can_also_punish_player_recovery():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    active(session, enemy)
    assert session.attack(session.player)
    session.player.action.started_ms = -sum(session.player.action.spec.phases_ms[:3])
    session.step(enemy.action.spec.impact_delay_ms)
    assert session.player.hp == session.player.max_hp - enemy.attack_power - enemy.attacks['weak'].recovery_bonus
    assert session.enemy_punishes == 1


@pytest.mark.parametrize('direction', [(-1, 0), (0, -1), (1, 0)], ids=['front', 'side', 'back'])
def test_enemy_evades_repeated_hits_in_the_same_recovery(direction):
    session = make()
    session.enemy_reactions['recovery_evade_percent'] = 100
    enemy = session.enemies[0]
    aim(session, enemy, direction=direction)
    enemy.action.started_ms = -sum(enemy.action.spec.phases_ms[:3])
    weak = session.player.attacks['weak']
    hit_delay = sum(weak.phases_ms[:2]) + weak.impact_delay_ms
    assert session.attack(session.player)
    session.step(hit_delay)
    assert enemy.hp == enemy.max_hp
    first_evade = enemy.last_evade_at
    session.step(sum(weak.phases_ms) - hit_delay)
    assert session.attack(session.player)
    session.step(hit_delay)
    assert session.phase(enemy) == 3
    assert enemy.hp == enemy.max_hp and enemy.last_evade_at > first_evade


def test_enemy_moves_reserve_destination_in_id_order():
    session = make('duo')
    first, second = session.enemies
    place(session, first, (6, 4))
    place(session, second, (7, 5))
    first.target, second.target = (6, 8), (3, 5)
    first.approach_left = second.approach_left = 2
    first.think_at = second.think_at = 0
    session.step(0)
    assert session.position(first) == (6, 4)
    assert session.reserved_enemy_cells == {(6, 5)}
    assert not session.move(session.player, (1, 0))
    assert not session.attack(first)
    first.think_at = second.think_at = 100000
    duration = first.move_duration
    session.step(duration / 2 - 1)
    assert session.world.actors[4][6] is first.entity
    assert session.world.actors[5][6] is None
    assert session.position(first) == (6, 4)
    player_range = session.attack_cells(session.player, session.player.attacks['weak'])
    assert session.position(first) not in player_range
    session.step(1)
    assert session.enemy_draw_position(first) == (6, 4.5)
    assert session.position(first) == (6, 5)
    assert session.position(first) in player_range
    assert not session.attack(first)
    assert session.position(second) == (7, 5)
    assert session.world.actors[4][6] is None
    assert session.world.actors[5][6] is first.entity
    session.step(duration / 2)
    assert session.enemy_draw_position(first) == (6, 5)
    assert not session.reserved_enemy_cells
    assert session.attack(first)


@pytest.mark.parametrize('before_peak', [True, False], ids=['protected', 'at-half-tile'])
def test_evade_protects_from_a_different_enemy_only_until_half_tile(before_peak):
    session = make('duo')
    front, side = session.enemies
    aim(session, front)
    session.step(front.action.spec.phases_ms[0])
    assert session.press_space()
    aim(session, side, (5, 4), (0, 1))
    hit_at = session.time_ms + session.evade_peak_delay_ms - int(before_peak)
    side.action.started_ms = (hit_at - sum(side.action.spec.phases_ms[:2]) - side.action.spec.impact_delay_ms)
    session.step(hit_at - session.time_ms)
    assert (session.player.hp == session.player.max_hp) is before_peak
    hp = session.player.hp
    session.step(2)
    assert session.player.hp == hp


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


def test_death_clears_occupancy_and_retains_last_position():
    session = make('duo')
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action = None
    enemy.hp = 1
    active(session, session.player)
    session.step(0)
    assert enemy.hp == 0
    assert session.world.actors[5][6] is None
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
                        if session.move(session.player, direction):
                            break
            elif session.phase(enemy) in (-1, 3):
                distance = abs(position[0] - enemy_position[0]) + abs(position[1] - enemy_position[1])
                if distance == 1 and session.phase(enemy) == -1:
                    player.direction = (enemy_position[0] - position[0], enemy_position[1] - position[1])
                    session.attack(player)
                elif distance > 1:
                    queue = deque([(position, [])])
                    seen = {position}
                    while queue:
                        current, path = queue.popleft()
                        if abs(current[0] - enemy_position[0]) + abs(current[1] - enemy_position[1]) == 1:
                            session.move(session.player, path[0])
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


def test_attack_phase_has_a_pre_impact_counter_window_and_exact_hit_time():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    active(session, enemy)
    delay = enemy.action.spec.impact_delay_ms
    session.step(delay - 1)
    assert session.phase(enemy) == 2
    assert session.player.hp == session.player.max_hp
    assert session.press_space()
    session.step(1)
    assert session.player.hp == session.player.max_hp
    assert session.evade_count == 0
    assert session.counter_count == 1
    assert enemy.action.interrupted
    assert enemy.hp == enemy.max_hp - 12
    other = make()
    other.player.damage_reduction_percent = 20
    attacker = other.enemies[0]
    attacker.attacks['weak'] = replace(attacker.attacks['weak'], max_hp_damage_percent=5)
    aim(other, attacker)
    active(other, other.enemies[0])
    other.step(delay - 1)
    assert other.player.hp == other.player.max_hp
    other.step(1)
    assert other.player.hp == other.player.max_hp - 10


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
    assert not session.move(session.player, (0, -1))
    session.step(hold - 1)
    assert enemy.hp == enemy.max_hp
    assert session.phase(session.player) == 1
    session.step(1)
    assert session.phase(session.player) == 2
    assert enemy.hp == enemy.max_hp - 8
    session.step(sum(session.player.attacks['charged'].phases_ms[2:]))
    assert not session.press_attack()  # 押しっぱなしでは再発動しない
    assert len(session.events) == 1
    session.release_attack(180)
    assert session.press_attack()


def test_short_space_release_starts_weak_attack():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.started_ms = -enemy.action.spec.phases_ms[0]
    assert session.press_attack()
    session.step(60)
    assert session.release_attack(180)
    assert session.player.action.spec is session.player.attacks['weak']
    session.step(sum(session.player.attacks['weak'].phases_ms[:2]))
    assert enemy.hp < enemy.max_hp
    assert session.counter_count == 0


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
    assert enemy.hp == enemy.max_hp - 8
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


def test_advance_toward_enemy_uses_normal_movement():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, (7, 5))
    assert session.move(session.player, (1, 0))
    assert session.position(session.player) == (6, 5)


@pytest.mark.parametrize(('phase', 'reaction'), [(0, 'retaliate'), (1, 'evade')])
def test_space_reaction_is_consumed_once_and_resolved_at_impact(phase, reaction):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    action = enemy.action
    session.step(sum(action.spec.phases_ms[:phase]))
    assert session.reaction_phase(enemy) == phase
    player_hp, enemy_hp = session.player.hp, enemy.hp
    assert session.press_space()
    assert action.reaction == reaction
    assert not session.react()
    assert session.player.hp == player_hp
    if phase == 0:
        assert session.player.action.interrupted
        assert action.active_at == session.time_ms + session.retreat_ms
    session.release_attack(180)
    session.step(action.impact_at - session.time_ms)
    if phase == 1:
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


def test_space_requires_release_across_enemy_cycles(monkeypatch):
    import pygame
    from game.system.operate import BattleReactionOperate

    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.display.init()
    try:
        session = make()
        enemy = session.enemies[0]
        controls = BattleReactionOperate()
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


def test_exploration_attack_key_charges_while_targeted(monkeypatch):
    import pygame
    from game.system.operate import BattleReactionOperate

    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.display.init()
    try:
        session = make()
        enemy = session.enemies[0]
        aim(session, enemy)
        assert session.reaction_target() is enemy
        controls = BattleReactionOperate(exploration=True)
        assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=controls.attack_key)) == 'attack'
        assert session.press_attack()
        assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)) is None
        assert controls.track(pygame.event.Event(pygame.KEYUP, key=controls.reaction_key)) is None
        session.step(session.settings['charge_input']['hold_ms'])
        assert session.player.action.spec is session.player.attacks['charged']
        assert enemy.hp < enemy.max_hp and session.counter_count == 0
        assert controls.track(pygame.event.Event(pygame.KEYUP, key=controls.attack_key)) == 'attack_release'
        assert session.release_attack(controls.attack_tap_ms)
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
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, position=(7, 5))
    session.step(enemy.action.spec.phases_ms[0])
    assert session.press_space()
    assert enemy.action.reaction == 'evade'
    session.release_attack(180)
    player_hp = session.player.hp
    session.step(enemy.action.impact_at - session.time_ms)
    assert session.player.hp == player_hp and session.evade_count == 1
    assert session.position(session.player) == (5, 5)


@pytest.mark.parametrize('obstacle', [None, 'enemy', 'wall', 'step'])
def test_counter_steps_exactly_one_tile_only_through_an_open_cell(obstacle):
    session = make('duo')
    session.player.state.owned_equipment['weapon'].append('training_dagger')
    session.player.state.equip('weapon', 'training_dagger')
    session.sync_weapon()
    enemy, blocker = session.enemies
    place(session, session.player, (5, 5))
    if obstacle == 'enemy':
        place(session, blocker, (6, 5))
    elif obstacle == 'wall':
        session.world.set_tile(6, 5, Tile.WALL)
    elif obstacle == 'step':
        session.world.set_elevation(6, 5, 2)
    aim(session, enemy, position=(7, 5))
    session.step(enemy.action.active_at)
    before = session.world.actors
    assert session.press_space() is (obstacle != 'step')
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
        assert enemy.action.reaction is None
        assert enemy.hp == enemy.max_hp


@pytest.mark.parametrize(('impact_delay', 'attackers'), [
    (5, [1]), (10, [0, 1]), (20, [1]),
])
def test_overlapping_attacks_prioritize_actual_hit_and_ties_trade(impact_delay, attackers):
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy)
    enemy.action.spec = replace(enemy.action.spec, phases_ms=(10, 10, 200, 500),
                                impact_delay_ms=impact_delay)
    assert session.attack(session.player, 'weak')
    session.step(500)
    assert [event['attacker'] for event in session.events] == attackers


def test_enemy_can_hit_first_when_player_attacks_at_end_of_recovery():
    session = make()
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
    session = BattleSession('practice')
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
    session = BattleSession('practice')
    enemy = session.enemies[0]
    aim(session, enemy)
    session.step(enemy.action.spec.phases_ms[0])
    assert session.press_space()
    assert enemy.action.reaction == 'evade'
    assert not session.press_space()
    session.step(enemy.action.spec.phases_ms[2])
    assert session.phase(enemy) == 3
    assert session.press_space() and session.release_attack(180)
    assert session.player.action.spec is session.player.attacks['weak']


def test_player_health_persists_across_battles_and_can_be_healed():
    from game.system.gameplay.player_state import PlayerState

    state = PlayerState.create()
    session = BattleSession('practice', player_state=state)
    enemy = session.enemies[0]
    aim(session, enemy)
    active(session, enemy)
    session.step(enemy.action.spec.impact_delay_ms)
    assert state.hp == state.max_hp - enemy.attack_power

    next_session = BattleSession('practice', player_state=state)
    assert next_session.player.hp == state.hp
    state.heal(3)
    assert next_session.player.hp == state.max_hp - enemy.attack_power + 3
    state.heal(state.max_hp)
    assert next_session.player.hp == state.max_hp


@pytest.mark.parametrize("training", [False, True])
def test_chained_dodge_cancels_only_dodge_recovery(training):
    from game.system.operate import BattleReactionOperate
    import pygame

    session = BattleSession('duo', training=training)
    for enemy in session.enemies:
        enemy.think_at = 100000
    first, second = session.enemies
    aim(session, first, position=(6, 5), direction=(-1, 0))
    aim(session, second, position=(5, 6), direction=(0, -1))
    # 両方を回避可能な溜めへ揃える。2匹目は同じ瞬間に命中しないようにする。
    session.time_ms = max(first.action.started_ms + first.action.spec.phases_ms[0] + first.action.late_charge_start_ms,
                          second.action.started_ms + second.action.spec.phases_ms[0] + second.action.late_charge_start_ms)
    for enemy in (first, second):
        action = enemy.action
        action.started_ms = session.time_ms - action.spec.phases_ms[0] - action.late_charge_start_ms
    controls = BattleReactionOperate(combat=True)
    shift = controls.step_keys[0]
    keydown = pygame.event.Event(pygame.KEYDOWN, key=shift)
    keyup = pygame.event.Event(pygame.KEYUP, key=shift)
    assert controls.track(keydown, now_ms=session.time_ms) == 'guard'
    assert session.press_guard() and session.evade_count == 1
    assert controls.track(keydown, now_ms=session.time_ms) is None  # 押しっぱなしでは再回避しない
    assert controls.track(keyup, now_ms=session.time_ms) == 'guard_release'
    session.release_guard()
    controls.update_input_lock(session.time_ms, action_pending=session.space_action_pending)
    first_dodge = session.last_evade_at
    original = session.position(session.player)
    assert session.dodge_recovery_pending
    assert not session.press_attack()
    assert not session.attack(session.player, 'weak')
    assert not session.move(session.player, (0, -1))
    assert not session.step_with_fixed_facing((0, -1))
    assert session.position(session.player) == original
    session.step(session.dodge_input_interval_ms)
    assert controls.track(keydown, now_ms=session.time_ms) == 'guard'
    assert session.press_guard() and session.evade_count == 2
    assert session.last_evade_at > first_dodge
    assert controls.track(keyup, now_ms=session.time_ms) == 'guard_release'
    session.release_guard()
    assert not session.press_guard() and not session.guarding  # 回避対象がなければ硬直中は防御に移らない
    assert session.player.actor_id in first.action.hit_ids
    assert session.player.actor_id in second.action.hit_ids
    hp = session.player.hp
    session.step(session.evade_peak_delay_ms + session._evade_return_ms + 1)
    assert session.player.hp == hp and not session.dodge_recovery_pending
    assert session.move(session.player, (0, -1))


def test_counter_selects_player_front_when_side_enemy_hits_earlier():
    session = make('duo')
    front, side = session.enemies
    aim(session, front, position=(6, 5), direction=(-1, 0))
    aim(session, side, position=(5, 6), direction=(0, -1))
    session.player.direction = (1, 0)
    for enemy in (front, side):
        active(session, enemy)
        enemy.action.spec = replace(enemy.action.spec, impact_delay_ms=100)
    side.action.started_ms -= 20
    side_hp, front_hp = side.hp, front.hp
    assert session.press_attack()
    assert session.counter_count == 1
    assert front.hp < front_hp and side.hp == side_hp
    assert front.action.reaction == 'counter' and side.action.reaction is None


def test_dodge_interval_counts_each_shift_press_and_allows_guard():
    session = make()
    enemy = session.enemies[0]
    aim(session, enemy, position=(6, 5), direction=(-1, 0))
    enemy.action.spec = replace(enemy.action.spec, phases_ms=(0, 1000, 100, 200))
    enemy.action.late_charge_start_ms = 0
    enemy.action.started_ms = 0
    # 敵が攻撃を始める前のShiftも押下として数える。
    enemy.action = None
    assert session.press_guard() and session.evade_count == 0
    session.release_guard()
    aim(session, enemy, position=(6, 5), direction=(-1, 0))
    enemy.action.spec = replace(enemy.action.spec, phases_ms=(0, 1000, 100, 200))
    enemy.action.late_charge_start_ms = 0
    session.time_ms = session.dodge_input_interval_ms - 1
    assert session.press_guard() and session.guarding and session.evade_count == 0
    assert session.last_dodge_input_at == session.time_ms
    session.release_guard()
    # 間隔内の押下から数え直し、境界ちょうどで再び回避できる。
    session.time_ms += session.dodge_input_interval_ms
    assert session.press_guard() and session.evade_count == 1


def test_automatic_guard_resume_does_not_restart_dodge_interval():
    session = make()
    enemy = session.enemies[0]
    assert session.press_guard() and session.last_dodge_input_at == 0
    session.release_guard()
    session.time_ms = session.dodge_input_interval_ms / 2
    assert session.press_guard(allow_dodge=False)
    assert session.last_dodge_input_at == 0
    session.release_guard()
    aim(session, enemy, position=(6, 5), direction=(-1, 0))
    enemy.action.spec = replace(enemy.action.spec, phases_ms=(0, 1000, 100, 200))
    enemy.action.late_charge_start_ms = 0
    session.time_ms = session.dodge_input_interval_ms
    assert session.press_guard() and session.evade_count == 1


def test_dodge_interval_is_applied_even_if_staggered():
    session = make()
    session.player.last_hit_at = 0
    session.time_ms = 1
    assert not session.press_guard()
    assert session.last_dodge_input_at == 1
    session.time_ms = session.player_hit_stun_ms + 1
    assert session.press_guard()
    assert session.guarding and session.evade_count == 0


def test_dodge_interval_config_rejects_negative_values():
    settings = load_settings('combat.yml')['battle']
    settings['guard']['dodge_input_interval_ms'] = -1
    with pytest.raises(ValueError, match='dodge_input_interval_ms'):
        BattleSession('practice', settings=settings)


def test_weapon_type_damage_by_distance_keeps_the_agreed_shape():
    types = load_settings('weapon_types.yml')
    assert types['sword']['distance_damage_percent'] == [100, 100]  # 剣は1・2マス目で攻撃力が変わらない
    for name in ('mace', 'axe'):
        weapon = types[name]
        assert weapon['reach'] == {'weak': 2, 'charged': 2}
        first, second = weapon['distance_damage_percent']
        assert first > 100 and second == 50  # 1マス目はボーナス、2マス目は半減
