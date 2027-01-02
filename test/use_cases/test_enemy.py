from game.system.gameplay.dungeon.spawn import build_encounter
from collections import Counter
from unittest.mock import patch

import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Enemy, Tile
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.exploration import Exploration
from game.system.renderer import DungeonRenderer


def test_configured_enemies_spawn_and_draw_sprite(generate_floor, screen):
    dungeon, _ = generate_floor()
    enemies = [(x, y, actor) for y, row in enumerate(dungeon.actors)
               for x, actor in enumerate(row) if isinstance(actor, Enemy)]
    settings = load_settings('enemies.yml')
    catalog = resolve_enemies(settings)
    assert Counter(actor.enemy_id for _, _, actor in enemies) == Counter(load_settings('dungeons/tutorial_dungeon.yml')['defaults']['enemies'])
    assert enemies
    renderer = DungeonRenderer(screen)
    renderer.draw(dungeon, 0, show_hud=False)
    for x, y, actor in enemies:
        assert actor.name == catalog[actor.enemy_id]['name']
        assert dungeon.stair_blocks[y][x] is None and dungeon.level_stairs[y][x] is None
        cx, cy = renderer.map_to_screen(x, y, dungeon, dungeon.floor_height(x, y))
        image, rect = renderer._enemy_sprites.pose((cx, cy), (1, 0), -1, 0, None, enemy_id=actor.enemy_id)
        pixel = (cx, cy - 20)
        color = image.get_at((pixel[0] - rect.x, pixel[1] - rect.y))
        assert screen.get_at(pixel)[:3] == pytest.approx(color[:3], abs=255 - color.a + 1)


def test_enemy_sprite_and_shadow_stay_visible_while_crossing_same_height_tiles(encounter, screen):
    battle = encounter.battle
    dungeon = encounter.dungeon
    enemy = battle.enemies[0]
    assert battle.move(enemy, (1, 0))
    encounter.step(enemy.move_duration * 0.8)
    renderer = DungeonRenderer(screen, armed=True)
    renderer.draw(dungeon, round(battle.visual_time_ms), battle=battle, show_hud=False)
    x, y = renderer.map_to_screen(*battle.enemy_draw_position(enemy), dungeon)
    image, rect = renderer._enemy_sprites.pose((x, y), enemy.direction, -1, battle.visual_time_ms, None)
    color = image.get_at((x - rect.x, y - 5 - rect.y))
    assert screen.get_at((x, y - 5))[:3] == pytest.approx(color[:3], abs=255 - color.a + 1)
    assert screen.get_at((x, y + 2))[:3] == tuple(renderer.colors['shadow'])


def test_enemy_color_inherits_family_and_null_restores_original(screen, monkeypatch):
    settings = load_settings('enemies.yml')
    settings['enemy_defaults']['hue_shift_deg'] = 60
    settings['families']['fish']['hue_shift_deg'] = 120
    settings['enemies']['variant'] = {'inherits': 'fish', 'sprite': 'fuguu', 'hp': 12,
                                       'detection_range_tiles': 6, 'lose_sight_range_tiles': 10}
    catalog = resolve_enemies(settings)
    assert catalog['variant']['hue_shift_deg'] == 120
    assert catalog['variant']['hp'] == 12
    assert catalog['fuguu']['hp'] == 27
    assert catalog['fuguu']['hue_shift_deg'] is None

    renderer = DungeonRenderer(screen)
    sprites = renderer._enemy_sprites
    original, _ = sprites.pose((100, 100), (1, 0), -1, 0, None, enemy_id='fuguu')
    monkeypatch.setattr(sprites, '_enemies', catalog)
    for direction in ((1, 0), (-1, 0)):
        for phase in range(-1, 4):
            plain, plain_rect = sprites.pose((100, 100), direction, phase, 0, None, enemy_id='fuguu')
            tinted, tinted_rect = sprites.pose((100, 100), direction, phase, 0, None, enemy_id='variant')
            assert plain_rect == tinted_rect
            assert pygame.image.tobytes(plain, 'RGBA') != pygame.image.tobytes(tinted, 'RGBA')
            assert pygame.image.tobytes(plain, 'RGBA')[3::4] == pygame.image.tobytes(tinted, 'RGBA')[3::4]
    assert sprites.pose((100, 100), (1, 0), -1, 0, None, enemy_id='fuguu')[0] is original


@pytest.mark.parametrize('response', ['evade', 'counter'])
def test_enemy_attack_has_four_stages_and_player_can_respond(encounter, response, screen):
    battle = encounter.battle
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    action = enemy.action
    assert action is not None, f'敵座標={battle.position(enemy)} 主人公座標={battle.position(battle.player)}'
    if response == 'evade':
        dungeon = encounter.dungeon
        renderer = DungeonRenderer(screen, armed=True)
        effect = load_settings('renderer.yml')['battle']['evade_effect']
        position = dungeon.player_position
        actors = dungeon.actors
        before = battle.player.hp
        for phase in range(4):
            now = action.started_ms + sum(action.spec.phases_ms[:phase])
            encounter.step(max(0, now - battle.time_ms))
            assert battle.phase(enemy) == phase, f'{response}: time={now}'
            if phase == 1:
                assert battle.press_space()
                battle.release_attack(180)
                encounter.step(battle.evade_peak_delay_ms)
                x, y = position
                dx, dy = battle.last_evade_direction
                with patch.object(renderer, '_draw_actor', wraps=renderer._draw_actor) as draw_actor:
                    renderer.draw(dungeon, round(battle.visual_time_ms), battle=battle)
                    drawn = next(call.args[1:3] for call in draw_actor.call_args_list
                                 if call.args[0] is battle.player.entity)
                    assert renderer.camera == position
                    assert drawn == renderer.map_to_screen(x - dx * 0.5, y - dy * 0.5, dungeon,
                                                          renderer.camera_height)
        encounter.step(max(0, action.impact_at + effect['duration_ms'] + 1 - battle.time_ms))
        with patch.object(renderer, '_draw_actor', wraps=renderer._draw_actor) as draw_actor:
            renderer.draw(dungeon, round(battle.visual_time_ms), battle=battle)
            drawn = next(call.args[1:3] for call in draw_actor.call_args_list
                         if call.args[0] is battle.player.entity)
            assert drawn == renderer.map_to_screen(*position, dungeon, renderer.camera_height)
        assert dungeon.player_position == position and dungeon.actors == actors
        assert battle.player.hp == before and battle.evade_count == 1
    else:
        before = enemy.hp
        encounter.step(action.active_at - battle.time_ms)
        assert battle.phase(enemy) == 2
        assert battle.press_space()
        assert enemy.hp < before and battle.counter_count == 1
        assert battle.last_evade_at is None and battle.evade_count == 0


@pytest.mark.parametrize('response', ['evade', 'counter'])
@pytest.mark.parametrize('follow_up', ['double_tap', 'held', 'wall', 'void', 'late', 'focus_lost'])
def test_evade_and_counter_backstep_only_on_double_tap_into_floor(encounter, response, follow_up):
    battle = encounter.battle
    dungeon = encounter.dungeon
    start = dungeon.player_position
    behind = (start[0] - 1, start[1])
    if follow_up in ('wall', 'void'):
        dungeon.set_tile(*behind, Tile.WALL if follow_up == 'wall' else Tile.VOID)
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    action = enemy.action
    phase_time = action.started_ms + action.spec.phases_ms[0] if response == 'evade' else action.active_at
    encounter.step(phase_time - battle.time_ms)
    assert battle.press_space()
    if follow_up != 'held':
        battle.release_attack(180)
        tap_window = load_settings('setting.yml')['battle_input']['double_tap_ms']
        encounter.step(tap_window + 1 if follow_up == 'late' else 50)
        if follow_up == 'focus_lost':
            battle.cancel_attack_input()
        pressed = battle.press_space()
        if follow_up in ('double_tap', 'wall', 'void'):
            assert pressed is (follow_up == 'double_tap' and response == 'counter')
    else:
        encounter.step(50)
        assert not battle.press_space()
    encounter.step(battle.evade_peak_delay_ms)
    if follow_up == 'double_tap' and response == 'counter':
        assert dungeon.player_position == behind
        assert encounter.take_move(battle.visual_time_ms)[0] == start
    else:
        assert dungeon.player_position == start
        assert encounter.take_move(battle.visual_time_ms) is None
    if response == 'evade':
        encounter.step(max(0, action.impact_at - battle.time_ms))
        assert battle.evade_count == 1 and battle.counter_count == 0
    else:
        assert battle.counter_count == 1 and battle.evade_count == 0
    assert battle.player.hp == battle.player.max_hp


def test_backstep_is_available_after_a_finishing_counter(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    enemy.hp = 1
    encounter.step(enemy.think_at)
    encounter.step(enemy.action.active_at - battle.time_ms)
    start = encounter.dungeon.player_position
    assert battle.press_space() and battle.finished
    battle.release_attack(180)
    encounter.step(80)
    assert battle.press_space()
    encounter.step(0)
    assert encounter.dungeon.player_position == (start[0] - 1, start[1])
    assert encounter.take_move(battle.visual_time_ms)[0] == start


def test_counter_can_chain_backstep_then_dash_attack(encounter):
    battle = encounter.battle
    world = encounter.dungeon
    enemy = battle.enemies[0]
    second_tap_ms = load_settings('setting.yml')['battle_input']['double_tap_ms'] - 1
    encounter.step(enemy.think_at)
    encounter.step(enemy.action.active_at - battle.time_ms)
    start = world.player_position
    assert battle.press_space()
    battle.release_attack(180)
    encounter.step(second_tap_ms)
    assert battle.press_space()
    encounter.step(0)
    behind = (start[0] - 1, start[1])
    assert world.player_position == behind
    assert encounter.take_move(battle.visual_time_ms)[0] == start
    encounter.step(battle.player.move_duration)
    assert battle.phase(enemy) == -1
    hp = enemy.hp
    assert battle.press_space() and battle.release_attack(180)
    encounter.step(second_tap_ms)
    assert world.player_position == behind and enemy.hp == hp
    assert battle.press_space()
    assert world.player_position == start
    assert encounter.take_move(battle.visual_time_ms)[0] == behind
    impact = battle.player.action.impact_at
    encounter.step(impact - battle.time_ms - 1)
    assert enemy.hp == hp
    encounter.step(1)
    assert enemy.hp < hp and enemy.last_hit_at == battle.time_ms


def test_dash_single_tap_still_attacks_without_moving(encounter):
    battle = encounter.battle
    world = encounter.dungeon
    enemy = battle.enemies[0]
    world.remove_actor(enemy.entity)
    world.place(enemy.entity, 5, 3)
    enemy.think_at = 100000
    start = world.player_position
    assert battle.press_space() and battle.release_attack(180)
    encounter.step(load_settings('setting.yml')['battle_input']['double_tap_ms'])
    assert battle.player.action.spec is battle.player.attacks['weak']
    assert world.player_position == start


def test_charge_evade_ordinary_tap_does_not_backstep(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    action = enemy.action
    encounter.step(action.spec.phases_ms[0])
    start = encounter.dungeon.player_position
    tap_limit = load_settings('operate.yml')['battle']['attack_tap_ms']
    effect = load_settings('renderer.yml')['battle']['evade_effect']
    ordinary_peak = effect['duration_ms'] * effect['retreat_peak']
    assert battle.press_space()
    encounter.step((ordinary_peak + tap_limit) / 2)
    battle.release_attack(tap_limit)
    encounter.step(action.impact_at - battle.time_ms)
    assert encounter.dungeon.player_position == start
    assert encounter.take_move(battle.time_ms) is None
    assert battle.evade_count == 1


def test_second_tap_during_charge_evade_does_not_start_a_counter(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    action = enemy.action
    encounter.step(action.spec.phases_ms[0])
    assert battle.phase(enemy) == 1 and battle.press_space()
    battle.release_attack(180)
    encounter.step(50)
    assert battle.phase(enemy) == 2 and not battle.press_space()
    encounter.step(action.impact_at - battle.time_ms)
    assert battle.evade_count == 1 and battle.counter_count == 0
    assert battle.player.hp == battle.player.max_hp


def test_enemy_prepare_and_charge_choose_durations_for_each_attack(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    minimum, maximum = enemy.profile['charge_range_ms']
    phases = enemy.attacks['weak'].phases_ms
    timing = enemy.profile['prepare_timing']
    assert all(attack.phases_ms[3] == enemy.profile['recovery_ms'] for attack in enemy.attacks.values())
    with patch('game.system.gameplay.enemy.ai.random', side_effect=[0.99, 0]), \
         patch('game.system.gameplay.enemy.ai.randint', side_effect=[minimum, maximum]) as choose:
        assert battle.attack(enemy)
        first = enemy.action
        assert first.spec.phases_ms == (timing['short_ms'], minimum, *phases[2:])
        enemy.action = None
        assert battle.attack(enemy)
        assert enemy.action.spec.phases_ms == (timing['long_ms'], maximum, *phases[2:])
        assert choose.call_count == 2
        choose.assert_called_with(minimum, maximum)
    assert enemy.attacks['weak'].phases_ms == phases


@pytest.mark.parametrize('cancel', [False, True])
def test_fish_tracks_during_prepare_and_can_cancel_once(encounter, cancel):
    battle = encounter.battle
    enemy = battle.enemies[0]
    probability = resolve_enemies(load_settings('enemies.yml'))['fuguu']['feint']['probability']
    enemy.profile['feint']['probability'] = probability
    assert battle.attack(enemy)
    action = enemy.action
    position = battle.position(enemy)
    world = encounter.dungeon
    world.remove_actor(battle.player.entity)
    world.place(battle.player.entity, 4, 4)
    encounter.step(0)
    assert enemy.direction == (0, 1)
    assert battle.position(enemy) == position

    with patch('game.system.gameplay.enemy.ai.random', return_value=0 if cancel else 0.99) as roll:
        encounter.step(action.spec.phases_ms[0])
        if cancel:
            assert enemy.action is action
            assert battle.phase(enemy) == 3
            assert action.spec.phases_ms[3] == enemy.profile['feint']['recovery_ms']
            assert action.recovery_at == battle.time_ms
        else:
            assert battle.phase(enemy) == 1
            world.remove_actor(battle.player.entity)
            world.place(battle.player.entity, 3, 3)
        encounter.step(1)
        roll.assert_called_once()
    assert enemy.direction == (0, 1)
    assert battle.position(enemy) == position


def test_charge_evade_starts_the_strike_and_half_step_immediately(encounter, screen):
    battle = encounter.battle
    dungeon = encounter.dungeon
    renderer = DungeonRenderer(screen, armed=True)
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    action = enemy.action
    encounter.step(action.spec.phases_ms[0])
    assert battle.phase(enemy) == 1
    renderer.draw(dungeon, 0, battle=battle)
    weapon = renderer._battle_player_sprite.weapon_action
    position = dungeon.player_position
    effect = load_settings('renderer.yml')['battle']['evade_effect']

    assert battle.press_space()
    assert battle.phase(enemy) == 2 and action.active_at == battle.time_ms
    assert battle.last_evade_at == battle.time_ms
    battle.release_attack(180)
    dx, dy = battle.last_evade_direction
    encounter.step(max(effect['duration_ms'] * effect['retreat_peak'],
                       load_settings('operate.yml')['battle']['attack_tap_ms']))
    with patch.object(weapon, 'draw', wraps=weapon.draw) as draw_pose, \
         patch.object(renderer, '_draw_actor', wraps=renderer._draw_actor) as draw_actor:
        renderer.draw(dungeon, round(battle.visual_time_ms), battle=battle)
        assert draw_pose.call_args.kwargs['lowered_sink'] == effect['waist_sink_pixels']
        player_draw = next(call.args for call in draw_actor.call_args_list if call.args[0] is battle.player.entity)
        x, y = position
        assert player_draw[1:3] == renderer.map_to_screen(
            x - dx * effect['retreat_tiles'], y - dy * effect['retreat_tiles'], dungeon, renderer.camera_height)
    assert dungeon.player_position == position and battle.evade_count == 0
    encounter.step(action.impact_at - battle.time_ms)
    assert battle.evade_count == 1
    assert battle.player.hp == battle.player.max_hp


def test_player_flashes_and_recoils_half_a_tile_on_hit(encounter, screen):
    battle = encounter.battle
    dungeon = encounter.dungeon
    renderer = DungeonRenderer(screen, armed=True)
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    encounter.step(enemy.action.impact_at - battle.time_ms)
    assert battle.player.hp < battle.player.max_hp
    position = dungeon.player_position
    actors = dungeon.actors
    dx, dy = battle.player.last_hit_direction
    hit_flash = load_settings('renderer.yml')['battle']['hit_flash']

    with patch.object(renderer._hit_flash, 'tint', wraps=renderer._hit_flash.tint) as tint, \
         patch.object(renderer, '_draw_actor', wraps=renderer._draw_actor) as draw_actor:
        renderer.draw(dungeon, round(battle.visual_time_ms), battle=battle)
        tint.assert_called_once()

        encounter.step(hit_flash['interval_ms'])
        draw_actor.reset_mock()
        renderer.draw(dungeon, round(battle.visual_time_ms), battle=battle)
        tint.assert_called_once()
        x, y = position
        player_draw = next(call.args for call in draw_actor.call_args_list
                           if call.args[0] is battle.player.entity)
        assert player_draw[1:3] == renderer.map_to_screen(
            x + dx * 0.5, y + dy * 0.5, dungeon, renderer.camera_height)

        encounter.step(hit_flash['duration_ms'] - hit_flash['interval_ms'])
        draw_actor.reset_mock()
        renderer.draw(dungeon, round(battle.visual_time_ms), battle=battle)
        player_draw = next(call.args for call in draw_actor.call_args_list
                           if call.args[0] is battle.player.entity)
        assert player_draw[1:3] == renderer.map_to_screen(*position, dungeon, renderer.camera_height)
    assert dungeon.player_position == position and dungeon.actors == actors


def test_player_can_attack_again_when_hit_stun_ends(encounter):
    battle = encounter.battle
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    encounter.step(enemy.action.impact_at - battle.time_ms)
    assert battle.player.hp < battle.player.max_hp
    duration = load_settings('player.yml')['hit_stun_ms']
    if duration:
        assert not battle.press_attack()
        encounter.step(duration - 1)
        assert not battle.press_attack()
        encounter.step(1)
    assert battle.press_attack()


@pytest.mark.parametrize('early', [True, False], ids=['early-recovery', 'last-ms-of-recovery'])
def test_enemy_can_evade_a_follow_up_after_player_dodges(encounter, early):
    battle = encounter.battle
    enemy = battle.enemies[0]
    encounter.step(enemy.think_at)
    action = enemy.action
    encounter.step(action.spec.phases_ms[0])
    assert battle.press_space()
    battle.release_attack(180)
    encounter.step(action.recovery_at - battle.time_ms)
    assert battle.evade_count == 1 and battle.phase(enemy) == 3

    weak = battle.player.attacks['weak']
    onset = sum(weak.phases_ms[:2]) + weak.impact_delay_ms
    if not early:
        encounter.step(action.spec.phases_ms[3] - onset - 1)
    hp, position = enemy.hp, battle.position(enemy)
    assert battle.press_space() and battle.release_attack(180)
    with patch('game.system.gameplay.combat.battle.randrange', return_value=0):
        encounter.step(onset)
    assert battle.counter_count == 0
    assert battle.position(enemy) == position
    assert enemy.hp == hp and enemy.last_evade_at == battle.time_ms
    encounter.step(1)
    assert enemy.hp == hp


def test_generated_floor_supports_approach_counter_and_resuming_exploration(generate_floor):
    dungeon, settings = generate_floor(enemy_distance=(3, 5))
    encounter = configured_encounter()
    del encounter['respawn']
    exploration = Exploration(dungeon, 90, encounter=encounter)
    battle = exploration.battle
    assert battle.world is dungeon
    battle.player.state.owned_equipment['weapon'].append('training_dagger')
    battle.player.state.equip('weapon', 'training_dagger')
    battle.sync_weapon()
    enemy = battle.enemies[0]
    enemy.profile['feint']['probability'] = 0
    start = dungeon.player_position
    enemy_start = battle.position(enemy)
    assert exploration.move((-1, 0), 0).moved
    assert exploration.take_move(0)[0] == start
    for _ in range(40):
        if battle.reaction_phase(enemy) == 1:
            break
        exploration.step(100)
    assert battle.reaction_phase(enemy) == 1, (
        f'pattern={settings["pattern"]}, seed={settings["generation"]["seed"]}, '
        f'player={dungeon.player_position}, enemy={battle.position(enemy)}, time={battle.time_ms}'
    )
    assert battle.position(enemy) != enemy_start
    enemy.hp = 1
    player_before = dungeon.player_position
    exploration.step(enemy.action.active_at - battle.time_ms)
    assert battle.press_space()
    assert enemy.hp == 0 and battle.finished and battle.counter_count == 1
    assert exploration.move((1, 0), battle.time_ms) is None
    assert exploration.take_move(battle.time_ms)[0] == player_before
    assert dungeon.player_position != player_before
    assert exploration.take_move(battle.time_ms) is None
    assert exploration.move((1, 0), battle.time_ms + 90).moved
    assert dungeon.player_position == player_before


def configured_encounter():
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    catalog = resolve_enemies(load_settings('enemies.yml'))
    return build_encounter(load_settings('enemy_common.yml'), defaults['spawn'], defaults['enemies'], catalog)
