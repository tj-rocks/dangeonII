import pygame
import pytest
from unittest.mock import patch
from dataclasses import replace
from math import ceil

from game.system.operate import BattleReactionOperate
from game.system.renderer import BattleRenderer, DungeonRenderer


def test_combat_space_attacks_and_shift_controls_guard(screen):
    controls = BattleReactionOperate(combat=True)
    space = controls.reaction_key
    shift = controls.step_keys[0]
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=space), now_ms=1) == 'react'
    assert controls.track(pygame.event.Event(pygame.KEYUP, key=space), now_ms=2) == 'attack_release'
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=shift), now_ms=3) == 'guard'
    assert controls.track(pygame.event.Event(pygame.KEYUP, key=shift), now_ms=4) == 'guard_release'


def test_shift_release_after_focus_return_clears_guard_input(screen, monkeypatch):
    controls = BattleReactionOperate(combat=True)
    shift = controls.step_keys[0]
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=shift), now_ms=1)
    controls.track(pygame.event.Event(pygame.WINDOWFOCUSLOST), now_ms=2)
    monkeypatch.setattr(pygame.key, 'get_pressed', lambda: {key: False for key in controls._attack_commands})
    controls.track(pygame.event.Event(pygame.WINDOWFOCUSGAINED), now_ms=3)
    assert controls.track(pygame.event.Event(pygame.KEYUP, key=shift), now_ms=4) == 'guard_release'
    assert not controls.guard_held and not controls._step_modifiers_held


def test_guard_held_during_action_can_resume_afterward(screen, encounter):
    controls = BattleReactionOperate(combat=True)
    battle = encounter.battle
    assert battle.press_attack()
    controls.update_input_lock(0, action_pending=True)
    shift = controls.step_keys[0]
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=shift), now_ms=1) == 'guard'
    assert not battle.press_guard()
    battle.player.action = None
    assert controls.guard_held and battle.press_guard(allow_dodge=False)
    assert battle.guarding and battle.guard_started_at == battle.time_ms
    assert controls.track(pygame.event.Event(pygame.KEYUP, key=shift), now_ms=2) == 'guard_release'


@pytest.mark.parametrize('mode', ['dodge', 'guard', 'released'])
def test_guard_and_dodge_resolve_at_enemy_impact(encounter, mode):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    impact = enemy.action.impact_at
    before = battle.player.hp
    if mode == 'dodge':
        encounter.step(enemy.action.spec.phases_ms[0] + enemy.action.late_charge_start_ms)
        assert battle.press_guard()
        assert battle.evade_count == 1 and battle.last_evade_at == battle.time_ms
        battle.release_guard()
    else:
        assert battle.press_guard()
        if mode == 'released':
            battle.release_guard()
    encounter.step(enemy.action.impact_at - battle.time_ms)
    if mode == 'dodge':
        assert battle.player.hp == before
        assert battle.evade_count == 1 and battle.last_evade_at is not None
    elif mode == 'guard':
        assert 0 < before - battle.player.hp < enemy.attack_power
        assert battle.evade_count == 0
    else:
        assert before - battle.player.hp == enemy.attack_power
        assert battle.evade_count == 0


def test_guard_only_reduces_attacks_from_front(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (-1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak') and battle.press_guard()
    encounter.step(enemy.action.impact_at)
    assert battle.player.hp == battle.player.max_hp - enemy.attack_power


@pytest.mark.parametrize(('position', 'dodge'), [('early', False), ('late', True), ('attack', True)])
def test_guard_timing_uses_enemy_charge_halves(encounter, position, dodge):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    action.late_charge_start_ms = action.spec.phases_ms[1] / 2
    boundary = action.spec.phases_ms[0] + action.late_charge_start_ms
    when = {'early': boundary - 1, 'late': boundary, 'attack': action.active_at}[position]
    encounter.step(when - battle.time_ms)
    assert battle.press_guard()
    assert (battle.evade_count == 1) is dodge
    encounter.step(action.impact_at - battle.time_ms)
    if dodge:
        assert battle.player.hp == battle.player.max_hp
    elif position == 'early':
        assert 0 < battle.player.max_hp - battle.player.hp < enemy.attack_power


def test_guard_just_before_impact_dodges_without_restarting_attack(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    impact, started = action.impact_at, action.started_ms
    encounter.step(impact - battle.time_ms - 1)
    assert battle.press_guard()
    assert battle.evade_count == 1
    assert action.impact_at == impact and action.started_ms == started
    encounter.step(1)
    assert battle.player.hp == battle.player.max_hp


@pytest.mark.parametrize('offset', [0, 1])
def test_guard_at_or_after_impact_does_not_dodge(encounter, offset):
    battle = encounter.battle
    enemy = battle.enemies[0]
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    battle.time_ms = enemy.action.impact_at + offset
    assert battle.press_guard()
    assert battle.evade_count == 0


def test_guard_does_not_dodge_an_already_resolved_reaction(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    battle.time_ms = enemy.action.active_at
    enemy.action.reaction = 'evade'
    assert battle.press_guard()
    assert battle.evade_count == 0


def test_guard_started_during_attack_reduces_other_incoming_hit(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    encounter.step(action.active_at - battle.time_ms)
    assert battle.press_guard(allow_dodge=False)
    encounter.step(action.impact_at - battle.time_ms)
    assert 0 < battle.player.max_hp - battle.player.hp < enemy.attack_power


def test_enemy_late_charge_warning_uses_same_boundary_as_dodge(encounter, screen):
    battle = encounter.battle
    enemy = battle.enemies[0]
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    boundary = action.started_ms + action.spec.phases_ms[0] + action.late_charge_start_ms
    renderer = DungeonRenderer(screen)
    warning = renderer._enemy_sprites._charge_warning
    image = pygame.Surface((2, 2), pygame.SRCALPHA)
    image.fill((20, 90, 150, 255))
    assert warning.apply(image, action, boundary - 1) is image
    assert warning.apply(image, action, boundary).get_alpha() == warning.dim_alpha
    assert warning.apply(image, action, action.active_at) is image


def test_held_guard_from_early_charge_does_not_automatically_dodge(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    action.late_charge_start_ms = action.spec.phases_ms[1] / 2
    encounter.step(action.spec.phases_ms[0] + action.late_charge_start_ms / 2)
    assert battle.press_guard()
    encounter.step(action.impact_at - battle.time_ms)
    assert battle.evade_count == 0
    assert 0 < battle.player.max_hp - battle.player.hp < enemy.attack_power


def test_dodge_starts_enemy_attack_then_normal_recovery(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    encounter.step(action.spec.phases_ms[0] + action.late_charge_start_ms)
    before = battle.player.hp
    assert battle.phase(enemy) == 1
    assert battle.press_guard()
    assert battle.phase(enemy) == 2
    assert action.charge_elapsed_ms == pytest.approx(action.late_charge_start_ms)
    assert battle.player.actor_id in action.hit_ids
    assert battle.last_evade_at == battle.time_ms
    battle.release_guard()
    encounter.step(action.impact_at - battle.time_ms)
    assert battle.player.hp == before
    encounter.step(action.recovery_at - battle.time_ms)
    assert battle.phase(enemy) == 3
    assert battle.player.hp == before and battle.evade_count == 1


@pytest.mark.parametrize('original_impact_ms', [0, 80, 360, 800])
def test_dodge_synchronizes_enemies_with_different_attack_speeds(encounter, screen, original_impact_ms):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    original = action.spec
    action.spec = replace(original, phases_ms=(*original.phases_ms[:2], original_impact_ms + 100,
                                              original.phases_ms[3]), impact_delay_ms=original_impact_ms)
    encounter.step(action.spec.phases_ms[0] + action.late_charge_start_ms)
    assert battle.press_guard()
    assert action.impact_at - battle.last_evade_at == pytest.approx(ceil(battle.evade_peak_delay_ms))
    assert action.spec.phases_ms[3] == original.phases_ms[3]
    renderer = DungeonRenderer(screen)
    at_impact = renderer._enemy_sprites.attack_position(
        battle.position(enemy), enemy, action.impact_at, battle.retreat_ms)
    assert at_impact is not None and at_impact[0] < battle.position(enemy)[0]
    before = battle.player.hp
    encounter.step(action.impact_at - battle.time_ms)
    assert battle.player.hp == before and battle.evade_count == 1
    encounter.step(action.recovery_at - battle.time_ms)
    assert battle.phase(enemy) == 3


@pytest.mark.parametrize(('phase', 'roll', 'outcome'), [
    (0, 0, 'evade'), (0, 99, 'counter'),
    (3, 0, 'evade'), (3, 99, 'counter'),
])
def test_enemy_response_to_attack_depends_on_phase(encounter, phase, roll, outcome):
    battle = encounter.battle
    enemy = battle.enemies[0]
    assert battle.attack(enemy, 'weak')
    assert battle.attack(battle.player, 'weak')
    battle.time_ms = enemy.action.started_ms + sum(enemy.action.spec.phases_ms[:phase])
    with patch('game.system.gameplay.combat.battle.randrange', return_value=roll):
        results = battle._build_hit_results([(battle.player, enemy)])
    assert enemy.last_evade_at == battle.time_ms
    assert enemy.last_evade_direction == enemy.direction
    assert 'evade' in battle.take_sound_events()
    if outcome == 'evade':
        assert results == [] and enemy.last_evade_at == battle.time_ms
    else:
        assert len(results) == 1 and results[0][0:2] == (enemy, battle.player)
        assert results[0][-1] is True


@pytest.mark.parametrize('reduction', [0, 20, 50])
def test_attack_during_enemy_charge_interrupts_with_reduced_damage(encounter, reduction):
    battle = encounter.battle
    enemy = battle.enemies[0]
    enemy.profile['charge_damage_reduction_percent'] = reduction
    assert battle.attack(enemy, 'weak')
    assert battle.attack(battle.player, 'weak')
    battle.time_ms = enemy.action.started_ms + enemy.action.spec.phases_ms[0]
    base = battle.damage_calculator.calculate(battle.player, enemy, battle.player.action.spec)
    with patch('game.system.gameplay.combat.battle.randrange', return_value=0):
        result = battle._build_hit_results([(battle.player, enemy)])
    reduced = max(battle.damage_calculator.minimum_damage, base * (100 - reduction) // 100)
    assert result[0][2] == max(battle.damage_calculator.minimum_damage, reduced * 50 // 100)
    assert result[0][-1] is False
    battle._resolve_hit_priority(result)
    battle._apply_hits(result)
    assert battle.counter_count == 0
    assert enemy.action.interrupted and battle.phase(enemy) == 3
    assert 'counter' not in battle.take_sound_events()


def test_space_during_enemy_attack_before_impact_counters(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    encounter.step(action.active_at - battle.time_ms)
    assert battle.time_ms < action.impact_at
    hp = enemy.hp
    assert battle.press_attack()
    assert enemy.hp < hp and battle.counter_count == 1
    assert enemy.action.interrupted


def test_space_at_or_after_impact_is_not_counter(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    encounter.step(action.impact_at - battle.time_ms)
    battle.press_attack()
    assert battle.counter_count == 0


def test_attack_is_interrupted_by_enemy_attack(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    assert battle.attack(enemy, 'weak')
    assert battle.attack(battle.player, 'weak')
    battle.time_ms = enemy.action.active_at
    assert battle._build_hit_results([(battle.player, enemy)]) == []
    assert battle.player.action.interrupted


def test_guard_and_dodge_render_with_shared_effect(encounter, screen):
    battle = encounter.battle
    renderer = DungeonRenderer(screen, armed=True)
    assert battle.press_guard()
    renderer.draw(encounter.dungeon, 0, battle=battle, show_hud=False)
    battle._begin_evade()
    renderer.draw(encounter.dungeon, 1, battle=battle, show_hud=False)


def test_enemy_dodge_effect_matches_in_game_and_training(encounter, screen):
    battle = encounter.battle
    battle._begin_evade(battle.enemies[0])
    battle.step(60)
    expected = []
    game = DungeonRenderer(screen)
    demo = BattleRenderer(screen)
    for renderer in (game, demo):
        with patch.object(renderer._evade_effect, 'draw', wraps=renderer._evade_effect.draw) as draw:
            if renderer is game:
                renderer.draw(encounter.dungeon, 60, battle=battle, show_hud=False)
            else:
                renderer.draw(battle, BattleReactionOperate(combat=True))
            expected.append(next(call.args[2] for call in draw.call_args_list if call.args[2] is not None))
    assert expected[0] == pytest.approx(expected[1])


@pytest.mark.parametrize('style', ('lines', 'clones'))
def test_training_enemy_dodge_is_visible_over_sprite(encounter, screen, style):
    battle = encounter.battle
    enemy = battle.enemies[0]
    renderer = BattleRenderer(screen)
    renderer._evade_effect.style = style
    position = battle.position(enemy)
    cx, cy = renderer.map_to_screen(position)
    screen.fill((18, 24, 34))
    renderer._draw_actor(battle, enemy, None, position=position)
    without_effect = screen.copy()
    battle._begin_evade(enemy)
    battle.step(50)
    screen.fill((18, 24, 34))
    renderer._draw_actor(battle, enemy, None, position=position)
    changed_blue = 0
    for y in range(cy - 45, cy - 10):
        for x in range(cx - 45, cx + 45):
            before = without_effect.get_at((x, y))
            after = screen.get_at((x, y))
            if after != before:
                changed_blue += 1
    assert changed_blue >= 30


@pytest.mark.parametrize('scenario', ['hit', 'dodge', 'attack'])
def test_held_direction_resumes_after_combat_action(screen, encounter, scenario):
    controls = BattleReactionOperate(combat=True)
    battle = encounter.battle
    enemy = battle.enemies[0]
    enemy.think_at = 100000
    battle.player.direction = (1, 0)
    enemy.direction = (-1, 0)
    arrow = controls.movement.settings.move_up
    press = pygame.event.Event(pygame.KEYDOWN, key=arrow)
    if scenario == 'hit':
        controls.track(press, now_ms=0)
        assert battle.attack(enemy, 'weak')
        encounter.step(enemy.action.impact_at - battle.time_ms)
        assert battle.player_staggered
    elif scenario == 'dodge':
        assert battle.attack(enemy, 'weak')
        encounter.step(enemy.action.spec.phases_ms[0] + enemy.action.late_charge_start_ms)
        shift = controls.step_keys[0]
        assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=shift), now_ms=battle.time_ms) == 'guard'
        assert battle.press_guard() and battle.evade_count == 1
    else:
        assert battle.attack(battle.player, 'weak')
    assert battle.space_action_pending
    controls.update_input_lock(battle.time_ms, action_pending=True)
    if scenario != 'hit':
        controls.track(press, now_ms=battle.time_ms + 1)
    assert controls.held_direction is None
    if scenario == 'dodge':
        controls.track(pygame.event.Event(pygame.KEYUP, key=shift), now_ms=battle.time_ms + 2)
        battle.release_guard()
        duration = battle.evade_peak_delay_ms + battle._evade_return_ms + 1
    elif scenario == 'attack':
        duration = sum(battle.player.action.spec.phases_ms) + 1
    else:
        duration = battle.player_hit_stun_ms + 1
    encounter.step(duration)
    controls.update_input_lock(battle.time_ms, action_pending=battle.space_action_pending)
    assert not battle.space_action_pending
    assert controls.held_direction == (0, -1)
    assert encounter.move(controls.held_direction, int(battle.time_ms)).moved


def test_guard_release_restores_a_held_direction_but_not_a_released_one(screen):
    controls = BattleReactionOperate(combat=True)
    shift, arrow = controls.step_keys[0], controls.movement.settings.move_up
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=shift), now_ms=0)
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=arrow), now_ms=1)
    assert controls.held_direction is None
    controls.track(pygame.event.Event(pygame.KEYUP, key=shift), now_ms=2)
    assert controls.held_direction == (0, -1)
    controls.track(pygame.event.Event(pygame.KEYUP, key=arrow), now_ms=3)
    assert controls.held_direction is None


def test_direction_released_or_focus_lost_during_action_does_not_resume(screen):
    for lose_focus in (False, True):
        controls = BattleReactionOperate(combat=True)
        arrow = controls.movement.settings.move_up
        controls.track(pygame.event.Event(pygame.KEYDOWN, key=arrow), now_ms=0)
        controls.update_input_lock(1, action_pending=True)
        event = (pygame.event.Event(pygame.WINDOWFOCUSLOST) if lose_focus else
                 pygame.event.Event(pygame.KEYUP, key=arrow))
        controls.track(event, now_ms=2)
        controls.update_input_lock(3, action_pending=False)
        assert controls.held_direction is None


def test_direction_order_and_menu_reset_during_action_lock(screen):
    controls = BattleReactionOperate(combat=True)
    up, right = controls.movement.settings.move_up, controls.movement.settings.move_right
    controls.update_input_lock(0, action_pending=True)
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=up), now_ms=1)
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=right), now_ms=2)
    controls.track(pygame.event.Event(pygame.KEYUP, key=right), now_ms=3)
    controls.update_input_lock(4, action_pending=False)
    assert controls.held_direction == (0, -1)
    controls.restrict_keys('menu', (controls.menu_key,))
    controls.release_keys('menu')
    assert controls.held_direction is None


def test_held_direction_resumes_after_fixed_step_landing(screen):
    controls = BattleReactionOperate(combat=True)
    arrow = controls.movement.settings.move_up
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=arrow), now_ms=0)
    controls.lock_step_until_landing()
    controls.update_input_lock(1, action_pending=False, step_pending=True)
    assert controls.held_direction is None
    controls.update_input_lock(2, action_pending=False, step_pending=False)
    assert controls.held_direction == (0, -1)


@pytest.mark.parametrize('who', ['player', 'enemy'])
def test_afterimage_receives_sprite_in_game_and_training(encounter, screen, who):
    from copy import deepcopy
    from game.system.renderer import EvadeEffect
    from game.system.configuration import load_settings

    battle = encounter.battle
    actor = battle.player if who == 'player' else battle.enemies[0]
    battle._begin_evade(actor)
    battle.step(50)
    config = deepcopy(load_settings('renderer.yml')['battle']['evade_effect'])
    config['style'] = 'afterimage'
    for renderer in (DungeonRenderer(screen, armed=True), BattleRenderer(screen)):
        renderer._evade_effect = EvadeEffect(config)
        with patch.object(renderer._evade_effect, 'draw', wraps=renderer._evade_effect.draw) as draw:
            if isinstance(renderer, DungeonRenderer):
                renderer.draw(encounter.dungeon, 50, battle=battle, show_hud=False)
            else:
                renderer.draw(battle, BattleReactionOperate(combat=True))
            visible = [call for call in draw.call_args_list if call.args[2] is not None]
            assert visible and all(call.kwargs['sprite'] is not None for call in visible)
            assert all(call.kwargs['sprite_rect'] is not None for call in visible)
