from unittest.mock import patch

import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Player, Tile
from game.system.gameplay.exploration import Exploration
from game.system.operate import BattleReactionOperate
from game.system.renderer import DungeonRenderer


def test_walk_in_every_direction_with_the_movement_keys(screen):
    dungeon = Dungeon(5, 5)
    dungeon.place(Player(), 2, 2)
    controls = BattleReactionOperate()
    exploration = Exploration(dungeon, 90)
    keys = controls.movement.settings
    moves = [(keys.move_up, (2, 1)), (keys.move_right, (3, 1)),
             (keys.move_down, (3, 2)), (keys.move_left, (2, 2))]
    for now, (key, destination) in enumerate(moves):
        controls.track(pygame.event.Event(pygame.KEYDOWN, key=key))
        result = exploration.move(controls.movement.held_direction, now * 90)
        assert result.moved, f'{pygame.key.name(key)}: {result.reason}'
        assert dungeon.player_position == destination
        controls.track(pygame.event.Event(pygame.KEYUP, key=key))
        assert controls.movement.held_direction is None


@pytest.mark.parametrize('obstacle', ['高い床', '低い床', Tile.WALL, Tile.VOID])
def test_walk_stops_at_a_ledge_or_non_floor(obstacle):
    dungeon = Dungeon(5, 5)
    if isinstance(obstacle, Tile):
        dungeon.set_tile(3, 2, obstacle)
    else:
        x = 3 if obstacle == '高い床' else 2
        dungeon.set_elevation(x, 2, 2)
    dungeon.place(Player(), 2, 2)
    exploration = Exploration(dungeon, 90)
    before = dungeon.actors
    result = exploration.move((1, 0), 0)
    assert not result.moved, f'{obstacle}: {result.reason}'
    assert dungeon.player_position == (2, 2)
    assert dungeon.actors == before
    assert exploration.take_move(0) is None


def test_blocked_walk_faces_wall_without_moving(screen):
    dungeon = Dungeon(5, 5)
    dungeon.set_tile(3, 2, Tile.WALL)
    dungeon.place(Player(), 2, 2)
    exploration = Exploration(dungeon, 90)
    renderer = DungeonRenderer(screen)
    renderer.move_animation.start((2, 3), (2, 2), 0)
    result = exploration.move((1, 0), 100)
    assert not result.moved
    renderer.move_animation.face((1, 0))
    renderer.draw(dungeon, 100)
    assert dungeon.player_position == (2, 2)
    assert renderer.move_animation.direction == (1, 0)
    assert renderer.player_sprites.direction == 'SE'


def test_blocked_walk_faces_adjacent_enemy(screen, encounter):
    battle = encounter.battle
    battle.face_player((0, -1))
    assert encounter.move((1, 0), 0) is None
    assert encounter.dungeon.player_position == (3, 3)
    assert battle.player.direction == (1, 0)
    renderer = DungeonRenderer(screen, armed=True)
    renderer.draw(encounter.dungeon, 0, battle=battle)
    assert renderer._battle_player_sprite._player_walk.direction == 'SE'


@pytest.mark.parametrize('finish', ['timeout', 'shift-release'])
def test_shift_single_tap_turns_without_moving(screen, encounter, finish):
    controls = BattleReactionOperate()
    battle, dungeon = encounter.battle, encounter.dungeon
    start = dungeon.player_position
    initial_direction = battle.player.direction
    shift, up = controls.step_keys[0], controls.movement.settings.move_up
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=shift), now_ms=0)
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=up), now_ms=10)
    controls.track(pygame.event.Event(pygame.KEYUP, key=up), now_ms=20)
    assert controls.take_turn() is None and battle.player.direction == initial_direction
    if finish == 'timeout':
        controls.update_input_lock(10 + controls.double_tap_ms, action_pending=False)
        assert controls.take_turn() is None
        controls.update_input_lock(11 + controls.double_tap_ms, action_pending=False)
    else:
        controls.track(pygame.event.Event(pygame.KEYUP, key=shift), now_ms=30)
    direction = controls.take_turn()
    assert direction == (0, -1)
    battle.face_player(direction)
    assert dungeon.player_position == start and battle.player.direction == direction
    assert controls.take_turn() is None and controls.held_direction is None
    renderer = DungeonRenderer(screen, armed=True)
    renderer.draw(dungeon, 300, battle=battle)
    assert renderer._battle_player_sprite._player_walk.direction == 'NE'


def test_shift_double_tap_steps_without_turning_or_protecting_from_hits(screen, encounter):
    controls = BattleReactionOperate()
    battle, dungeon = encounter.battle, encounter.dungeon
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    facing = battle.player.direction
    start = dungeon.player_position
    left = controls.movement.settings.move_left
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=controls.step_keys[0]), now_ms=0)
    press = pygame.event.Event(pygame.KEYDOWN, key=left)
    release = pygame.event.Event(pygame.KEYUP, key=left)
    assert controls.track(press, now_ms=10) is None
    assert controls.track(press, now_ms=20) is None
    up = controls.movement.settings.move_up
    assert not controls.allows_key(up) and controls.allows_key(left)
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=up), now_ms=25) is None
    assert controls.held_direction is None and dungeon.player_position == start
    controls.track(release, now_ms=40)
    command = controls.track(press, now_ms=90)
    assert command == ('step', (-1, 0))
    assert controls.take_turn() is None
    assert encounter.move(command[1], 90, keep_facing=True).moved
    controls.lock_step_until_landing()
    assert dungeon.player_position == (start[0] - 1, start[1])
    assert battle.player.direction == facing and battle.player.move_keeps_facing
    assert not battle.player_evade_invulnerable
    until_landing = battle.player.ready_at - battle.visual_time_ms
    encounter.step(until_landing - 1)
    controls.update_input_lock(90 + until_landing - 1, action_pending=False, step_pending=battle.fixed_step_pending)
    space = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
    assert controls.track(space, now_ms=90 + until_landing - 1) is None
    encounter.step(1)
    controls.update_input_lock(90 + until_landing, action_pending=False, step_pending=battle.fixed_step_pending)
    assert controls.allows_key(controls.reaction_key) and controls.allows_key(up)
    assert controls.held_direction is None
    encounter.step(enemy.action.impact_at - battle.time_ms)
    assert battle.player.hp < battle.player.max_hp


def test_space_blocks_other_keys_through_attack_recovery(screen, encounter):
    controls = BattleReactionOperate(exploration=True)
    battle = encounter.battle
    battle.enemies[0].think_at = 100000
    space = controls.reaction_key
    arrow = controls.movement.settings.move_up
    first = pygame.event.Event(pygame.KEYDOWN, key=space)
    release = pygame.event.Event(pygame.KEYUP, key=space)
    move = pygame.event.Event(pygame.KEYDOWN, key=arrow)

    controls.track(move, now_ms=0)
    assert controls.held_direction == (0, -1)
    assert controls.track(first, now_ms=1) == 'react' and battle.press_space()
    assert controls.held_direction is None
    assert controls.track(release, now_ms=2) == 'attack_release'
    assert battle.release_attack(controls.attack_tap_ms)
    controls.update_input_lock(1 + controls.double_tap_ms, action_pending=False)
    assert controls.track(move, now_ms=1 + controls.double_tap_ms) is None
    assert controls.track(first, now_ms=1 + controls.double_tap_ms) == 'react'
    controls.track(release, now_ms=1 + controls.double_tap_ms)

    now = controls.double_tap_ms + 2
    encounter.step(now)
    assert battle.phase(battle.player) == 3 and battle.space_action_pending
    controls.update_input_lock(now, action_pending=battle.space_action_pending)
    for key in (space, arrow, controls.attack_key, controls.restart_key, controls.movement.settings.quit, pygame.K_m):
        assert not controls.allows_key(key)
        assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=key), now_ms=now) is None
    assert controls.track(pygame.event.Event(pygame.QUIT), now_ms=now) == 'quit'

    finish = sum(battle.player.attacks['weak'].phases_ms)
    encounter.step(finish - battle.time_ms)
    assert not battle.space_action_pending
    controls.update_input_lock(finish, action_pending=battle.space_action_pending)
    assert controls.held_direction is None
    controls.track(pygame.event.Event(pygame.KEYUP, key=arrow), now_ms=finish)
    controls.track(move, now_ms=finish + 1)
    assert controls.held_direction == (0, -1)


def test_attack_uses_yaml_pose_for_each_phase(screen, encounter):
    dungeon, battle = encounter.dungeon, encounter.battle
    for enemy in battle.enemies:
        enemy.think_at = float('inf')
    renderer = DungeonRenderer(screen, armed=True)
    renderer.draw(dungeon, 0, battle=battle)
    weapon = renderer._battle_player_sprite.weapon_action
    player = load_settings('player.yml')['attack']
    sword = load_settings('renderer.yml')['battle']['player_sprite']['one_handed_sword']
    assert battle.press_attack()
    action = battle.player.action
    durations = action.spec.phases_ms
    assert weapon is not None
    with patch.object(weapon, '_weapon_pose', wraps=weapon._weapon_pose) as pose, \
         patch('pygame.transform.rotate', wraps=pygame.transform.rotate) as rotate:
        for phase, name in enumerate(('prepare', 'charge', 'strike', 'recovery')):
            start = sum(durations[:phase])
            sample = start + (durations[phase] * sword['plant_at'] + 1 if phase == 2 else 0)
            encounter.step(sample - battle.time_ms)
            rotate.reset_mock()
            renderer.draw(dungeon, round(sample), battle=battle)
            _, pose_key, drawn_phase = pose.call_args.args[:3]
            direction, frame, _, sink, drawn = pose_key
            expected_phase = -1 if phase == 0 else phase
            assert drawn_phase == expected_phase, f'{name}: phase={drawn_phase}, time={sample}'
            assert sink == (0 if phase == 0 else player[name].get('crouch_pixels', 0)), name
            assert not drawn, name
            if phase in (2, 3):
                assert frame == sword['step_frame'], name
            angle = player['strike']['tilt_degrees'].get(direction, 0)
            if phase in (2, 3) and angle:
                assert any(call.args == (weapon._tilt_surface, -angle) for call in rotate.call_args_list), name
    assert battle.enemies[0].hp < battle.enemies[0].max_hp


@pytest.mark.parametrize('phase', ['prepare', 'charge', 'attack', 'recovery'])
def test_arrow_step_depends_on_enemy_phase(screen, encounter, phase):
    from game.system.gameplay.combat.battle import BattleAction

    battle = encounter.battle
    enemy = battle.enemies[0]
    spec = enemy.attacks['weak']
    index = ('prepare', 'charge', 'attack', 'recovery').index(phase)
    enemy.action = BattleAction(spec, battle.time_ms - sum(spec.phases_ms[:index]), 1)
    controls = BattleReactionOperate()
    facing = battle.player.direction
    up = controls.movement.settings.move_up
    step_facing = facing if battle.directional_step_available else None
    command = controls.track(pygame.event.Event(pygame.KEYDOWN, key=up),
                             now_ms=0, step_facing=step_facing)
    if phase in ('charge', 'attack'):
        assert command == ('step', (0, -1))
        assert controls.held_direction is None
        assert encounter.move(command[1], 0, keep_facing=True).moved
        assert battle.player.direction == facing
        assert not battle.player_evade_invulnerable
    else:
        assert command is None
        assert controls.held_direction == (0, -1)


def test_arrow_step_keeps_forward_walk_and_shift_controls(screen, encounter):
    from game.system.gameplay.combat.battle import BattleAction

    battle = encounter.battle
    enemy = battle.enemies[0]
    enemy.action = BattleAction(enemy.attacks['weak'],
                                -enemy.attacks['weak'].phases_ms[0], 1)
    controls = BattleReactionOperate()
    facing = battle.player.direction
    forward = next(key for key, direction in controls.movement.directions.items() if direction == facing)
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=forward),
                          now_ms=0, step_facing=facing) is None
    assert controls.held_direction == facing
    controls.track(pygame.event.Event(pygame.KEYUP, key=forward), now_ms=1, step_facing=facing)

    shift = controls.step_keys[0]
    up = controls.movement.settings.move_up
    controls.track(pygame.event.Event(pygame.KEYDOWN, key=shift), now_ms=10, step_facing=facing)
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=up), now_ms=20, step_facing=facing) is None
    controls.track(pygame.event.Event(pygame.KEYUP, key=up), now_ms=30, step_facing=facing)
    assert controls.track(pygame.event.Event(pygame.KEYDOWN, key=up), now_ms=40,
                          step_facing=facing) == ('step', (0, -1))


def test_blocked_arrow_step_does_not_turn_or_resume_walking(screen, encounter):
    from game.system.gameplay.combat.battle import BattleAction

    battle = encounter.battle
    enemy = battle.enemies[0]
    enemy.action = BattleAction(enemy.attacks['weak'],
                                -enemy.attacks['weak'].phases_ms[0], 1)
    start = encounter.dungeon.player_position
    encounter.dungeon.set_tile(start[0], start[1] - 1, Tile.WALL)
    controls = BattleReactionOperate()
    facing = battle.player.direction
    up = controls.movement.settings.move_up
    command = controls.track(pygame.event.Event(pygame.KEYDOWN, key=up),
                             now_ms=0, step_facing=facing)
    assert command == ('step', (0, -1))
    assert encounter.move(command[1], 0, keep_facing=True) is None
    assert controls.held_direction is None
    assert encounter.dungeon.player_position == start and battle.player.direction == facing
