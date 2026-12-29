"""攻撃・回避調整画面と本編の共通描画を確認する。"""
from copy import deepcopy
from types import SimpleNamespace
from random import Random
import random

import pygame
import pytest
import yaml

from game.system.configuration import SETTINGS_DIR, load_settings
from game.system.gameplay.combat.battle import BattleAction, BattleSession
from game.system.renderer import BattleRenderer, DungeonRenderer, EvadeEffect, SlashEffect, SwingPatternSelector, ThrustEffect
from tool.sword_tuner import EVADE_ROOT, PLAYER_ROOT, TILE_VECTORS, SwordTuner


@pytest.fixture
def tuner(monkeypatch, tmp_path):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    class FakeSave:
        def load_character(self):
            return {'equipment': 'adventure_cloth', 'face': 'standard', 'hair': 'standard'}

        def load_equipment(self):
            return {'weapon': 'training_sword', 'shield': 'training_shield'}

    monkeypatch.setattr('tool.sword_tuner.SaveData', FakeSave)
    pygame.init()
    try:
        tuner = SwordTuner(pygame.display.set_mode((970, 600)))
        for attribute, filename in (('path', 'renderer.yml'), ('player_path', 'player.yml'),
                                    ('weapon_action_path', 'weapon_actions.yml')):
            path = tmp_path / filename
            path.write_text((SETTINGS_DIR / filename).read_text())
            setattr(tuner, attribute, path)
        yield tuner
    finally:
        pygame.quit()


def test_each_tab_renders_and_uses_saved_character_and_equipment(tuner):
    assert tuner.equipment == {'weapon': 'training_sword', 'shield': 'training_shield'}
    for tab in ('Action', 'Sword', 'Swing', 'Slash', 'Evade'):
        tuner._select(tab)
        for direction in ('NW', 'NE', 'SW', 'SE'):
            tuner._select(direction)
            for style in (('Lines', 'Afterimage', 'None') if tab == 'Evade' else (None,)):
                if style:
                    tuner._select(style)
                weapon = tuner._weapon()
                tuner.draw(weapon, tuner.walk, tuner.started_ms + 200)
                assert pygame.mask.from_surface(tuner.preview).count() > 0


def test_magic_tab_edits_staff_phases_and_plays(tuner, tmp_path):
    tuner.weapon_action_path = tmp_path / 'weapon_actions.yml'
    tuner.weapon_action_path.write_text((SETTINGS_DIR / 'weapon_actions.yml').read_text())
    original_revision = tuner.revision
    tuner._select('Magic')
    assert tuner.revision > original_revision
    rect = next(rect for label, rect, _ in tuner._buttons() if label == 'Magic')
    assert rect.right <= tuner.screen.get_width()
    while tuner.action_type != 'staff':
        before = tuner.revision
        tuner._select('Type Next')
        assert tuner.revision > before
    assert tuner._weapon().config['equipment_weapon']['weapon_type'] == 'staff'
    tuner._select('MCharge')
    field = ('@weapon_actions', 'staff', 'magic', 'poses', 'charge', 'arm_offset_degrees')
    tuner._change_value(field, 33)
    tuner._select('Magic Play')
    for elapsed in (0, 150, 350, 470, 800):
        tuner.draw(tuner._weapon(), tuner.walk, tuner.started_ms + elapsed)
    tuner._select('Save')
    saved = yaml.safe_load(tuner.weapon_action_path.read_text())
    assert saved['staff']['magic']['poses']['charge']['arm_offset_degrees'] == 33


def test_normal_attack_edits_remain_separate_for_each_weapon_type(tuner):
    tuner._select('Swing')
    first = tuner.action_type
    field = ('swing_variants', 0, 'sword_offsets_degrees', 0)
    before_first = tuner._get(field)
    tuner._change_value(field, before_first + 1)
    tuner._select('Type Next')
    second = tuner.action_type
    assert second != first
    before_second = tuner._get(field)
    tuner._change_value(field, before_second + 2)
    assert tuner._weapon().config['equipment_weapon']['weapon_type'] == second
    tuner._select('Magic')
    assert tuner._weapon().config['equipment_weapon']['weapon_type'] == second
    tuner._select('Save')
    saved = yaml.safe_load(tuner.weapon_action_path.read_text())
    assert saved[first]['attack']['swing_variants'][0]['sword_offsets_degrees'][0] == before_first + 1
    assert saved[second]['attack']['swing_variants'][0]['sword_offsets_degrees'][0] == before_second + 2


def test_magic_pose_does_not_use_swing_offsets(tuner):
    tuner._select('Magic')
    while tuner.action_type != 'staff':
        tuner._select('Type Next')
    tuner._select('MAttack')
    tuner.draw(tuner._weapon(), tuner.walk, tuner.started_ms + 1)
    before = pygame.image.tobytes(tuner.preview, 'RGBA')
    for variant in tuner.config['swing_variants']:
        variant['sword_offsets_degrees'] = [120, 90, 60]
        variant['arm_offsets_degrees'] = [-100, -80, -60]
    tuner.draw(tuner._weapon(), tuner.walk, tuner.started_ms + 1)
    assert pygame.image.tobytes(tuner.preview, 'RGBA') == before


def test_magic_tab_switch_rebuilds_weapon_in_ui_loop(monkeypatch):
    from tool.sword_tuner import run_sword_tuner
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    class FakeSave:
        def load_character(self):
            return None
        def load_equipment(self):
            return {'weapon': 'training_staff', 'shield': None}
    monkeypatch.setattr('tool.sword_tuner.SaveData', FakeSave)
    built = []
    original = SwordTuner._weapon
    def record_weapon(tuner):
        weapon = original(tuner)
        built.append(weapon.config['equipment_weapon']['weapon_type'])
        return weapon
    monkeypatch.setattr(SwordTuner, '_weapon', record_weapon)
    def click(point):
        return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=point)
    # ボタンの位置はレイアウトから求める（座標を直書きしない）
    pygame.init()
    probe = SwordTuner(pygame.display.set_mode((970, 600)))
    probe.tab = 'Magic'
    centers = {label: rect.center for label, rect, _ in probe._buttons()}
    batches = iter([[click(centers['Magic'])], [click(centers['Type Next'])], [click(centers['Type Prev'])],
                    [pygame.event.Event(pygame.QUIT)]])
    monkeypatch.setattr(pygame.event, 'get', lambda: next(batches, [pygame.event.Event(pygame.QUIT)]))
    run_sword_tuner()
    assert built[:4] == ['staff', 'staff', 'sword', 'staff']


def test_attack_preview_keeps_the_equipped_weapon_within_its_type(tuner):
    alternate = deepcopy(tuner.weapons['training_sword'])
    alternate['name'] = '別の剣'
    alternate['blade_length_scale'] = 1.25
    tuner.weapons['alternate_sword'] = alternate
    tuner.equipment['weapon'] = 'alternate_sword'
    tuner.action_type = 'sword'
    tuner._set_attack_type()
    tuner._select('Swing')
    assert tuner._weapon().config['equipment_weapon'] == alternate


def test_action_preview_keeps_normal_recovery_internal(tuner):
    phases = tuner.attack_phases['weak']['phases_ms']
    recovery_at = phases['prepare'] + phases['charge'] + phases['attack']
    assert tuner._action_frame(recovery_at)[0] == -1
    assert tuner._action_frame(recovery_at)[2] == 'Recovery'
    tuner._select('Charged')
    assert tuner._action_frame(tuner.charge_hold_ms // 2)[0] == 1


def test_tool_saves_swing_dodge_and_player_settings_with_comments(tuner, tmp_path):
    renderer_path = tmp_path / 'renderer.yml'
    player_path = tmp_path / 'player.yml'
    renderer_path.write_text((SETTINGS_DIR / 'renderer.yml').read_text())
    player_path.write_text((SETTINGS_DIR / 'player.yml').read_text())
    tuner.path, tuner.player_path = renderer_path, player_path
    variant = ('swing_variants', 0, 'sword_offsets_degrees', 0)
    original = tuner._get(variant)
    tuner._change_value(variant, original + 1)
    tuner._change_value((EVADE_ROOT, 'style'), 'afterimage')
    sink = (PLAYER_ROOT, 'attack', 'charge', 'crouch_pixels')
    tuner._change_value(sink, tuner._get(sink) + 1)
    tuner._select('Save')
    assert not tuner.changes and tuner.status == 'Saved action settings'
    renderer = yaml.safe_load(renderer_path.read_text())
    player = yaml.safe_load(player_path.read_text())
    assert yaml.safe_load(tuner.weapon_action_path.read_text())[tuner.action_type]['attack']['swing_variants'][0]['sword_offsets_degrees'][0] == original + 1
    assert renderer['battle']['evade_effect']['style'] == 'afterimage'
    assert player['attack']['charge']['crouch_pixels'] == tuner._get(sink)
    assert '# 各攻撃の見た目だけに使う補正角' in renderer_path.read_text()


def test_tool_checks_both_files_for_conflicts_before_saving(tuner, tmp_path):
    renderer_path, player_path = tmp_path / 'renderer.yml', tmp_path / 'player.yml'
    renderer_path.write_text((SETTINGS_DIR / 'renderer.yml').read_text())
    player_path.write_text((SETTINGS_DIR / 'player.yml').read_text())
    tuner.path, tuner.player_path = renderer_path, player_path
    variant = ('swing_variants', 0, 'sword_offsets_degrees', 0)
    tuner._change_value(variant, tuner._get(variant) + 1)
    sink = (PLAYER_ROOT, 'attack', 'charge', 'crouch_pixels')
    tuner._change_value(sink, tuner._get(sink) + 1)
    before = renderer_path.read_text()
    edited = yaml.safe_load(player_path.read_text())
    edited['attack']['charge']['crouch_pixels'] = tuner._get(sink) + 3
    player_path.write_text(yaml.safe_dump(edited, allow_unicode=True))
    tuner._select('Save')
    assert tuner.changes and 'changed on disk' in tuner.status
    assert renderer_path.read_text() == before


@pytest.mark.parametrize('direction', ['SE', 'SW', 'NW', 'NE'])
def test_swing_variants_animate_arm_and_sword_in_all_directions(tuner, direction):
    weapon = tuner._weapon()
    samples = []
    for variant in weapon.swing_variants:
        variant = {**variant, 'motion': 'rotate'}
        frames = []
        for progress in (0.2, 0.5, 0.8):
            image = pygame.Surface((180, 180), pygame.SRCALPHA)
            weapon.draw(image, (90, 130), direction, 2, progress, 255, weak=True,
                        lowered_sink=None, strike_duration_ms=160, swing_variant=variant)
            frames.append(pygame.image.tobytes(image, 'RGBA'))
        assert len(set(frames)) == 3
        samples.append(frames[1])
    assert len(set(samples)) == len(weapon.swing_variants)


@pytest.mark.parametrize('direction', ['SE', 'SW', 'NW', 'NE'])
def test_fixed_swing_keeps_angles_and_position(tuner, direction):
    weapon = tuner._weapon()
    variant = weapon.swing_variants[tuner.variant]
    variant = {**variant, 'motion': 'fixed'}
    frame, lean, sink = weapon._poses[3]
    pose = (direction, frame, lean, sink, False)
    poses = [weapon._weapon_pose((50, 50), pose, 2, progress, 255, weak=True,
                                swing_variant=variant, geometry_only=True)
             for progress in (0, 0.5, 1)]
    assert poses[0][3] == poses[1][3] == poses[2][3]
    assert poses[0][2].distance_to(poses[1][2]) == pytest.approx(0)
    assert poses[0][2].distance_to(poses[2][2]) == pytest.approx(0)


def test_rotation_mode_can_be_changed_and_saved(tuner, tmp_path):
    tuner.path = tmp_path / 'renderer.yml'
    tuner.path.write_text((SETTINGS_DIR / 'renderer.yml').read_text())
    old_mode = tuner.config['swing_variants'][tuner.variant]['motion']
    tuner._select('Motion')
    tuner._select('Save')
    saved = yaml.safe_load(tuner.weapon_action_path.read_text())[tuner.action_type]['attack']
    assert saved['swing_variants'][tuner.variant]['motion'] != old_mode


def test_action_chooses_once_and_keeps_game_rng_independent(tuner):
    renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
    renderer._battle_player_pose(None, 250, 250, 0)
    sprite = renderer._battle_player_sprite
    sprite._swing_selector.rng = Random(11)
    session = BattleSession('practice')
    variants = []
    for cycle in range(1, 7):
        action = BattleAction(session.player.attacks['weak'], session.time_ms, cycle)
        session.player.action = action
        session.time_ms = action.active_at
        game_rng_before = random.getstate()
        sprite.draw(sprite.surface, (150, 150), session)
        assert random.getstate() == game_rng_before
        selected = sprite._swing_variant
        sprite.draw(sprite.surface, (150, 150), session)
        assert sprite._swing_variant is selected
        variants.append(selected['name'])
    assert len(set(variants)) > 1
    assert all(left != right for left, right in zip(variants, variants[1:]))
    assert all(len(set(variants[i:i + 3])) == 3 for i in (0, 3))


@pytest.mark.parametrize(('magic_phase', 'expected'), [('prepare', 0), ('charge', 1), ('attack', 2), ('recovery', 3)])
def test_magic_uses_shared_player_pose_without_weapon_swing(tuner, monkeypatch, magic_phase, expected):
    renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
    renderer._battle_player_pose(None, 250, 250, 0)
    sprite = renderer._battle_player_sprite
    seen = []
    monkeypatch.setattr(sprite._magic_weapon_action, 'draw', lambda *args, **kwargs: seen.append((args, kwargs)))
    magic = SimpleNamespace(busy=True, phase=magic_phase, cast_direction=(1, 0))
    sprite.draw(sprite.surface, (150, 150), None, moving=True, facing=(-1, 0), magic=magic)
    assert seen[0][0][3] == expected
    assert seen[0][1]['show_slash'] is False
    assert seen[0][1]['swing_variant']['motion'] == 'fixed'
    assert sprite._swing_selector._last is None


@pytest.mark.parametrize('allowed', [['sweeping'], ['diagonal'], ['diagonal', 'upward', 'sweeping']])
def test_equipped_weapon_selects_weapon_type_swing_variants(tuner, monkeypatch, allowed):
    import game.system.renderer as render_module
    original = render_module.load_settings

    def settings(name):
        if name == 'weapon_types.yml':
            return {'test_type': {'swing_variants': allowed}}
        if name == 'weapon_actions.yml':
            data = deepcopy(original(name)['sword']); data['attack']['swing_variants'] = [v for v in data['attack']['swing_variants'] if v['name'] in allowed]; return {'test_type': data}
        result = original(name)
        if name == 'weapons.yml':
            result = deepcopy(result)
            result['training_sword']['weapon_type'] = 'test_type'
        return result

    monkeypatch.setattr(render_module, 'load_settings', settings)
    renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
    renderer.set_equipment('training_sword', None)
    renderer._battle_player_pose(None, 250, 250, 0)
    assert [v['name'] for v in renderer._battle_player_sprite.weapon_action.swing_variants] == allowed


def test_battle_playtest_uses_saved_weapon_for_animation(tuner, monkeypatch):
    import game.system.renderer as render_module
    from game.save import SaveData
    original = render_module.load_settings

    def settings(name):
        if name == 'weapon_types.yml':
            return {'spear': {'swing_variants': ['sweeping']}}
        result = original(name)
        if name == 'weapons.yml':
            result = deepcopy(result)
            result['training_sword']['weapon_type'] = 'spear'
        return result

    monkeypatch.setattr(render_module, 'load_settings', settings)
    monkeypatch.setattr(SaveData, 'load_equipment', lambda self: {'weapon': 'training_sword', 'shield': None})
    renderer = BattleRenderer(pygame.Surface((970, 600)))
    assert [v['name'] for v in renderer._player_sprite.weapon_action.swing_variants] == ['sweeping']


@pytest.mark.parametrize('mode', ['shuffle', 'sequence'])
def test_swing_selection_uses_each_pattern_once_per_cycle(mode):
    selector = SwingPatternSelector(('a', 'b', 'c'), mode, Random(11))
    choices = [selector.next_index() for _ in range(30)]
    assert all(set(choices[i:i + 3]) == {0, 1, 2} for i in range(0, 30, 3))
    assert all(a != b for a, b in zip(choices, choices[1:]))
    if mode == 'sequence':
        assert choices == [0, 1, 2] * 10


def test_hidden_attack_does_not_consume_swing_and_equipment_rebuild_keeps_it(tuner):
    renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
    session = BattleSession('practice')
    session.player.action = BattleAction(session.player.attacks['charged'], session.time_ms, 1)
    renderer._battle_player_pose(session, 250, 250, 0)
    selector = renderer._swing_selector
    assert selector._last is None
    action = BattleAction(session.player.attacks['weak'], session.time_ms, 2)
    session.player.action = action
    session.time_ms = action.active_at
    renderer._battle_player_pose(session, 250, 250, 0)
    selected = selector._last
    renderer.set_equipment(renderer.weapon_id, renderer.shield_id)
    renderer._battle_player_pose(session, 250, 250, 0)
    assert renderer._swing_selector is selector
    assert selector._last == selected


def test_swing_selection_mode_can_be_changed_in_tool(tuner):
    tuner._select('Selection')
    assert tuner.config['swing_selection'] == 'sequence'
    assert ('@weapon_actions', tuner.action_type, 'attack', 'swing_selection') in tuner.changes
    tuner._select('Action')
    weapon = tuner._weapon()
    cycle = sum(tuner.attack_phases['weak']['phases_ms'].values()) + 600
    for i in range(3):
        tuner.draw(weapon, tuner.walk, tuner.started_ms + i * cycle + 100)
        assert tuner.variant == i


def test_exploration_player_attack_steps_forward_and_returns(tuner):
    renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
    session = BattleSession('practice')
    session.player.direction = (1, 0)
    action = BattleAction(session.player.attacks['weak'], 0, 1)
    session.player.action = action
    origin = (5, 5)
    logical_position = session.position(session.player)
    assert renderer._player_effect_position(None, session, origin, 0) == origin
    plant = renderer.config['battle']['player_sprite']['one_handed_sword']['plant_at']
    session.time_ms = action.active_at + action.spec.phases_ms[2] * plant
    assert renderer._player_effect_position(None, session, origin, 0) == (5.5, 5)
    session.time_ms = action.recovery_at + action.spec.phases_ms[3]
    assert renderer._player_effect_position(None, session, origin, 0) == origin
    assert session.position(session.player) == logical_position


def test_action_preview_steps_using_game_distance(tuner, monkeypatch):
    tuner._select('Action')
    positions = []
    monkeypatch.setattr(tuner, '_draw_weapon', lambda weapon, foot, *args, **kwargs: positions.append(foot))
    attack = tuner.attack_phases['weak']['phases_ms']
    elapsed = attack['prepare'] + attack['charge'] + attack['attack'] * tuner.config['plant_at']
    tuner.draw(tuner._weapon(), tuner.walk, tuner.started_ms + elapsed)
    dx, dy = TILE_VECTORS[tuner.direction]
    assert positions[-1] == (75 + round((dx - dy) * tuner.tile[0] / 4),
                             113 + round((dx + dy) * tuner.tile[1] / 4))


def test_slash_uses_the_path_of_the_actual_sword():
    config = load_settings('renderer.yml')['battle']['player_sprite']['one_handed_sword']['slash_effect']
    effect = SlashEffect(config)
    paths = [
        [(pygame.Vector2(60, 60), a) for a in (0, 25, 50)],
        [(pygame.Vector2(60, 60), a) for a in (180, 205, 230)],
    ]
    results = []
    for path in paths:
        surface = pygame.Surface((120, 120), pygame.SRCALPHA)
        effect.draw(surface, path)
        assert pygame.mask.from_surface(surface).count() > 0
        results.append(pygame.image.tobytes(surface, 'RGBA'))
    assert results[0] != results[1]


def test_thrust_triangle_follows_tip_and_direction_and_fades():
    config = load_settings('renderer.yml')['battle']['player_sprite']['one_handed_sword']['thrust_effect']
    effect = ThrustEffect(config)
    surface = pygame.Surface((160, 160), pygame.SRCALPHA)
    effect.draw(surface, pygame.Vector2(70, 70), 0, 0)
    bounds = surface.get_bounding_rect()
    assert bounds.left >= 70 and bounds.right > 70
    surface.fill((0, 0, 0, 0))
    effect.draw(surface, pygame.Vector2(70, 70), 180, 0)
    assert surface.get_bounding_rect().right <= 71
    surface.fill((0, 0, 0, 0))
    effect.draw(surface, pygame.Vector2(70, 70), 0, config['duration_ms'])
    assert not surface.get_bounding_rect()


def test_thrust_variant_effect_is_drawn_at_sword_tip(tuner, monkeypatch):
    weapon = tuner._weapon()
    variant = deepcopy(weapon.swing_variants[0])
    variant['effect'] = 'thrust'
    positions = []
    monkeypatch.setattr(weapon._thrust_effect, 'draw',
                        lambda target, tip, angle, elapsed: positions.append((tip, angle, elapsed)))
    weapon.draw(pygame.Surface((300, 300), pygame.SRCALPHA), (150, 200), 'SE', 2, 0, 255,
                weak=True, lowered_sink=None, strike_duration_ms=160, swing_variant=variant)
    assert len(positions) == 1
    assert positions[0][2] == 0


@pytest.mark.parametrize('scale', [0.65, 1.4])
def test_weapon_blade_scale_applies_to_image_and_thrust_tip(tuner, monkeypatch, scale):
    tuner.weapons['training_sword']['blade_length_scale'] = scale
    weapon = tuner._weapon()
    expected = max(1, round(tuner.config['direction_tuning']['SE']['blade_length_pixels'] * scale))
    assert weapon._blade_lengths['SE'] == expected
    assert expected in weapon._sword_images
    variant = deepcopy(weapon.swing_variants[0])
    variant['effect'] = 'thrust'
    positions = []
    monkeypatch.setattr(weapon._thrust_effect, 'draw',
                        lambda target, tip, angle, elapsed: positions.append((tip, angle)))
    monkeypatch.setattr(weapon, '_weapon_pose', lambda *args, **kwargs:
                        (None, (40, 40), pygame.Vector2(40, 40), 0))
    weapon.draw(pygame.Surface((300, 300), pygame.SRCALPHA), (150, 200), 'SE', 2, 0, 255,
                weak=True, lowered_sink=None, strike_duration_ms=160, swing_variant=variant)
    offset = weapon._direction_tuning['SE']['position_offset']
    assert positions[0][0] == pygame.Vector2(40 + offset[0] + expected, 40 + offset[1])


def test_tool_selects_and_saves_thrust_effect(tuner, tmp_path):
    tuner.path = tmp_path / 'renderer.yml'
    tuner.path.write_text((SETTINGS_DIR / 'renderer.yml').read_text())
    tuner._select('Slash')
    if tuner.config['swing_variants'][tuner.variant]['effect'] != 'thrust':
        tuner._select('Effect')
    assert any(field == ('thrust_effect', 'length_pixels') for _, field, *_ in tuner._controls())
    tuner._select('Save')
    saved = yaml.safe_load(tuner.weapon_action_path.read_text())[tuner.action_type]['attack']
    assert saved['swing_variants'][tuner.variant]['effect'] == 'thrust'


def test_tool_selects_and_edits_glow_effect(tuner):
    tuner._select('Slash')
    while tuner.config['swing_variants'][tuner.variant]['effect'] != 'glow':
        tuner._select('Effect')
    assert any(field == ('tip_glow', 'radius_pixels') for _, field, *_ in tuner._controls())
    assert any(field == ('tip_glow', 'duration_ms') for _, field, *_ in tuner._controls())
    assert tuner._weapon()._tip_glow is not None
    tuner._select('Slash Off')
    assert tuner._weapon()._tip_glow is None
    tuner._select('Slash On')
    assert tuner._weapon()._tip_glow is not None


def test_magic_preview_displays_glow_during_attack(tuner, monkeypatch):
    tuner._select('Magic')
    tuner._select('MAttack')
    if not tuner.weapon_actions[tuner.action_type]['magic']['tip_glow_enabled']:
        tuner._select('Glow Toggle')
    weapon = tuner._weapon()
    calls = []
    monkeypatch.setattr(weapon._tip_glow, 'draw', lambda *args: calls.append(args))
    tuner.draw(weapon, tuner.walk, tuner.started_ms + 20)
    assert len(calls) == 1


def test_magic_glow_toggle_is_saved_per_weapon_type(tuner):
    tuner._select('Magic')
    before_type = tuner.action_type
    before = tuner.weapon_actions[before_type]['magic']['tip_glow_enabled']
    tuner._select('Glow Toggle')
    tuner._select('Type Next')
    other_type = tuner.action_type
    other = tuner.weapon_actions[other_type]['magic']['tip_glow_enabled']
    tuner._select('Save')
    saved = yaml.safe_load(tuner.weapon_action_path.read_text())
    assert saved[before_type]['magic']['tip_glow_enabled'] is not before
    assert saved[other_type]['magic']['tip_glow_enabled'] is other


@pytest.mark.parametrize('style', ['lines', 'afterimage', 'none'])
def test_dodge_effect_styles_draw_safely(style):
    config = deepcopy(load_settings('renderer.yml')['battle']['evade_effect'])
    config['style'] = style
    effect = EvadeEffect(config)
    canvas = pygame.Surface((200, 200), pygame.SRCALPHA)
    sprite = pygame.Surface((15, 30), pygame.SRCALPHA)
    sprite.fill((255, 255, 255, 255))
    effect.draw(canvas, (100, 100), 0.4, sprite=sprite, sprite_rect=sprite.get_rect(center=(100, 100)))
    assert (pygame.mask.from_surface(canvas, 0).count() == 0) is (style == 'none')


def test_visual_dodge_duration_does_not_change_combat_timing(monkeypatch):
    from game.system.gameplay.combat import battle as battle_module
    real_load = battle_module.load_settings
    baseline = BattleSession('practice')

    def altered(filename):
        data = real_load(filename)
        if filename == 'renderer.yml':
            data['battle']['evade_effect'].update(duration_ms=900, retreat_peak=0.9)
        return data

    monkeypatch.setattr(battle_module, 'load_settings', altered)
    modified = BattleSession('practice')
    assert (modified.evade_peak_delay_ms, modified._evade_return_ms) == (
        baseline.evade_peak_delay_ms, baseline._evade_return_ms)


def test_all_waist_sliders_stay_within_valid_sprite_dimensions(tuner):
    for tab in ('Action', 'Evade'):
        tuner._select(tab)
        for _, field, _, _, _, bar in list(tuner._sliders()):
            if field[-1] not in ('crouch_pixels', 'waist_sink_pixels', 'guard_waist_sink_pixels'):
                continue
            tuner._set_slider(field, bar.right)
            assert tuner._get(field) == tuner.sink_limit
            tuner._weapon()


def test_slash_can_be_disabled_and_reenabled_in_tool(tuner):
    tuner._select('Slash')
    tuner._select('Slash Off')
    assert not tuner.config['slash_effect']['enabled']
    assert tuner._weapon()._slash_effect is None
    tuner._select('Slash On')
    assert tuner.config['slash_effect']['enabled']
    assert tuner._weapon()._slash_effect is not None


def test_action_preview_randomizes_once_per_attack_and_can_lock_variant(tuner):
    tuner._select('Action')
    tuner._preview_random = Random(2)
    weapon = tuner._weapon()
    tuner.draw(weapon, tuner.walk, tuner.started_ms + 100)
    first = tuner.variant
    tuner.draw(weapon, tuner.walk, tuner.started_ms + 200)
    assert tuner.variant == first
    phases = tuner.attack_phases['weak']['phases_ms']
    cycle_ms = sum(phases.values()) + 600
    tuner.draw(weapon, tuner.walk, tuner.started_ms + cycle_ms + 100)
    assert tuner.variant != first
    tuner._select('Next')
    assert not tuner.preview_random
    manual = tuner.variant
    tuner.draw(weapon, tuner.walk, tuner.started_ms + cycle_ms * 2 + 100)
    assert tuner.variant == manual


def test_charged_action_preview_uses_game_charge_blink(tuner, monkeypatch):
    tuner._select('Action')
    tuner._select('Charged')
    frames = []
    monkeypatch.setattr(tuner, '_draw_weapon', lambda *args, **kwargs: frames.append(args))
    phase_start = tuner.attack_phases['charged']['phases_ms']['prepare']
    now = phase_start + tuner.charge_blink['interval_ms']
    assert now >= tuner.tap_ms
    tuner.draw(tuner._weapon(), tuner.walk, tuner.started_ms + now)
    assert frames[-1][2] == 1
    assert frames[-1][4] == tuner.charge_blink['dim_alpha']


@pytest.mark.parametrize('direction', ['SE', 'SW', 'NW', 'NE'])
@pytest.mark.parametrize('stage', ['Start', 'Middle', 'End'])
def test_swing_stage_sliders_set_the_displayed_screen_angles(tuner, direction, stage):
    tuner._select('Swing')
    tuner._select(direction)
    tuner._select(stage)
    assert [control[0] for control in tuner._controls()] == ['剣の角度', '腕の角度']
    for _, field, minimum, maximum, step, bar in tuner._sliders():
        x = bar.x + round(bar.width * 0.68)
        expected = tuner._quantize(minimum, maximum, step, (x - bar.left) / bar.width)
        tuner._set_slider(field, x)
        assert tuner._normalize_angle(tuner._display_value(field) - expected) == 0
        assert not tuner.swing_playing
    # 各スライダー値は実際の腕・剣描画に使う角度と一致する。
    weapon = tuner._weapon()
    variant = tuner.config['swing_variants'][tuner.variant]
    progress = tuner.swing_stage / 2
    angle, arm_rotation = weapon._weapon_angles(weapon.config, direction, 2, progress,
                                                weak=tuner.weak, swing_variant=variant)
    frame, lean, sink = weapon._poses[3]
    grip = weapon._arms[direction, frame, lean, sink, False][2]
    tilt = tuner.player['attack']['strike']['tilt_degrees'][direction]
    from math import atan2, degrees
    expected_angles = [tuner._normalize_angle(angle + tilt),
                       tuner._normalize_angle(arm_rotation + degrees(atan2(grip.y, grip.x)) + tilt)]
    assert [tuner._display_value(control[1]) for control in tuner._controls()] == expected_angles


def test_swing_stage_preview_then_slash_workflow(tuner, monkeypatch):
    tuner._select('Swing')
    tuner._select('Middle')
    weapon = tuner._weapon()
    calls = []
    monkeypatch.setattr(weapon, 'draw', lambda *args, **kwargs: calls.append((args, kwargs)))
    tuner.draw(weapon, tuner.walk, tuner.started_ms + 200)
    start = weapon.plant_fraction
    end = weapon._swing_end
    assert calls[-1][0][4] == pytest.approx((start + end) / 2)
    assert calls[-1][1]['show_slash'] is False
    tuner.playing = False
    tuner._select('Preview swing')
    assert tuner.playing and tuner.swing_playing
    tuner._select('Next: Slash')
    assert tuner.tab == 'Slash'
    tuner.draw(weapon, tuner.walk, tuner.started_ms + 500)
    assert calls[-1][1]['show_slash'] is True


@pytest.mark.parametrize('direction', ['SE', 'SW', 'NW', 'NE'])
def test_rotation_modes_preserve_three_stage_angles_and_follow_chosen_direction(tuner, direction):
    weapon = tuner._weapon()
    config = weapon.config
    source = deepcopy(weapon.swing_variants[2])
    auto = [weapon._weapon_angles(config, direction, 2, p, weak=True, swing_variant=source)
            for p in (0, 0.5, 1)]
    for component, key in enumerate(('sword_rotation', 'arm_rotation')):
        other = 1 - component
        for mode, sign in (('clockwise', 1), ('counterclockwise', -1)):
            variant = deepcopy(source)
            variant[key][direction] = mode
            points = [weapon._weapon_angles(config, direction, 2, p, weak=True, swing_variant=variant)
                      for p in (0, 0.25, 0.5, 0.75, 1)]
            for index, point in enumerate(points[::2]):
                assert abs(tuner._normalize_angle(point[component] - auto[index][component])) <= 1
                assert abs(tuner._normalize_angle(point[other] - auto[index][other])) <= 1
            for left, right in zip(points, points[1:]):
                delta = tuner._normalize_angle(right[component] - left[component])
                assert delta * sign >= 0


def test_rotation_choice_is_independent_by_direction_and_saved(tuner, tmp_path):
    renderer_path, player_path = tmp_path / 'renderer.yml', tmp_path / 'player.yml'
    renderer_path.write_text((SETTINGS_DIR / 'renderer.yml').read_text())
    player_path.write_text((SETTINGS_DIR / 'player.yml').read_text())
    tuner.path, tuner.player_path = renderer_path, player_path
    tuner._select('Swing')
    tuner._select('SE')
    variant = tuner.config['swing_variants'][tuner.variant]
    previous_sw = variant['sword_rotation']['SW']
    tuner._select('sword_rotation:clockwise')
    tuner._select('arm_rotation:counterclockwise')
    assert variant['sword_rotation']['SE'] == 'clockwise'
    assert variant['arm_rotation']['SE'] == 'counterclockwise'
    assert variant['sword_rotation']['SW'] == previous_sw
    tuner._select('Save')
    result = yaml.safe_load(tuner.weapon_action_path.read_text())[tuner.action_type]['attack']['swing_variants']
    assert result[tuner.variant]['sword_rotation']['SE'] == 'clockwise'
    assert result[tuner.variant]['arm_rotation']['SE'] == 'counterclockwise'
    assert result[tuner.variant]['sword_rotation']['SW'] == previous_sw


def test_current_sweeping_poses_move_clockwise_through_all_three_stages(tuner):
    tuner._select('Swing')
    tuner._select('SE')
    tuner.variant = 2
    for stage, sword_target, arm_target in [('Start', -80, -73), ('Middle', 0, 20), ('End', 54, 63)]:
        tuner._select(stage)
        for target, (_, field, minimum, maximum, _, bar) in zip((sword_target, arm_target), tuner._sliders()):
            position = bar.left + round(bar.width * (target - minimum) / (maximum - minimum))
            tuner._set_slider(field, position)
    tuner._select('sword_rotation:clockwise')
    tuner._select('arm_rotation:clockwise')
    variant = tuner.config['swing_variants'][tuner.variant]
    weapon = tuner._weapon()
    angles = [weapon._weapon_angles(weapon.config, 'SE', 2, p, weak=True, swing_variant=variant)
              for p in (0, 0.25, 0.5, 0.75, 1)]
    for component in (0, 1):
        for first, second in zip(angles, angles[1:]):
            assert tuner._normalize_angle(second[component] - first[component]) >= 0


@pytest.mark.parametrize('direction', ['SE', 'SW', 'NW', 'NE'])
@pytest.mark.parametrize('stage', [0, 1, 2])
def test_new_interpolation_keeps_existing_keyframe_positions(tuner, direction, stage):
    weapon = tuner._weapon()
    config = weapon.config
    variant = config['swing_variants'][2]
    tuning = config['direction_tuning'][direction]
    attack = tuning['weak_swing']
    p = stage / 2
    sign = -1 if direction in config['left_facing'] else 1
    old_sword = weapon._swing_angle(attack['angles_degrees'][0], attack['strike_angle_degrees'],
                                    attack['angles_degrees'][1], p)
    old_sword += weapon._swing_angle(*variant['sword_offsets_degrees'], p)
    if sign == -1:
        old_sword = 180 - old_sword
    old_arm = (weapon._swing_angle(*attack['drawn_arm_angles_degrees'], p)
               + sign * weapon._swing_angle(*variant['arm_offsets_degrees'], p))
    for mode in ('auto', 'clockwise', 'counterclockwise'):
        selected = deepcopy(variant)
        selected['motion'] = 'rotate'
        selected['sword_rotation'][direction] = mode
        selected['arm_rotation'][direction] = mode
        sword, arm = weapon._weapon_angles(config, direction, 2, p, weak=True, swing_variant=selected)
        assert tuner._normalize_angle(sword - old_sword) == 0
        assert tuner._normalize_angle(arm - old_arm) == 0


def test_slash_samples_follow_the_selected_sword_rotation(tuner, monkeypatch):
    weapon = tuner._weapon()
    results = {}
    monkeypatch.setattr(weapon._slash_effect, 'draw', lambda target, poses, **kwargs:
                        results.setdefault(current_mode, [angle for _, angle in poses]))
    for current_mode in ('clockwise', 'counterclockwise'):
        variant = deepcopy(weapon.swing_variants[2])
        variant['motion'] = 'rotate'
        variant['effect'] = 'slash'
        variant['sword_rotation']['SE'] = current_mode
        surface = pygame.Surface((180, 180), pygame.SRCALPHA)
        weapon.draw(surface, (90, 130), 'SE', 2, 0.55, 255, weak=True,
                    lowered_sink=None, strike_duration_ms=160, swing_variant=variant)
    assert set(results) == {'clockwise', 'counterclockwise'}
    for mode, sign in (('clockwise', 1), ('counterclockwise', -1)):
        for first, second in zip(results[mode], results[mode][1:]):
            assert tuner._normalize_angle(second - first) * sign >= 0


def test_rotation_buttons_update_the_visible_direction(tuner):
    tuner._select('Swing')
    if tuner.config['swing_variants'][tuner.variant]['motion'] != 'rotate':
        tuner._select('Motion')
    tuner._select('NE')
    buttons = {label: rect for label, rect, _ in tuner._buttons()}
    tuner.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1,
                                          pos=buttons['arm_rotation:clockwise'].center))
    assert tuner.config['swing_variants'][tuner.variant]['arm_rotation']['NE'] == 'clockwise'
    selected = {label for label, _, active in tuner._buttons() if active}
    assert 'arm_rotation:clockwise' in selected


def test_invalid_rotation_mode_is_rejected(tuner):
    tuner.config['swing_variants'][0]['sword_rotation']['SE'] = 'invalid'
    with pytest.raises(ValueError, match='回転方向'):
        tuner._weapon()
