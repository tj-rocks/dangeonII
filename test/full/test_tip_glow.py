"""装備の先端光が正しい所作と位置で表示される。"""
from copy import deepcopy
from types import SimpleNamespace
import pygame
import pytest
from game.system.configuration import load_settings
from game.system.renderer import DungeonRenderer, TipGlowEffect
from tool.sword_tuner import SwordTuner


def test_tip_glow_fades_and_expires():
    config = load_settings('renderer.yml')['battle']['player_sprite']['one_handed_sword']['tip_glow']
    effect = TipGlowEffect(config)
    canvas = pygame.Surface((100, 100), pygame.SRCALPHA)
    effect.draw(canvas, pygame.Vector2(45, 45), 0)
    assert pygame.mask.from_surface(canvas).count() > 0
    canvas.fill((0, 0, 0, 0))
    effect.draw(canvas, pygame.Vector2(45, 45), config['duration_ms'])
    assert not pygame.mask.from_surface(canvas).count()


@pytest.mark.parametrize('direction', ['SE', 'SW', 'NW', 'NE'])
def test_tip_glow_tracks_sword_and_requires_equipment(monkeypatch, direction):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        tuner = SwordTuner(pygame.display.set_mode((970, 600)))
        weapon = tuner._weapon()
        calls = []
        monkeypatch.setattr(weapon._tip_glow, 'draw', lambda target, tip, elapsed: calls.append((tip, elapsed)))
        variant = deepcopy(weapon.swing_variants[0])
        variant['effect'] = 'glow'
        canvas = pygame.Surface((400, 400), pygame.SRCALPHA)
        weapon.draw(canvas, (200, 250), direction, 2, 0.5, 255, weak=True, lowered_sink=None,
                    strike_duration_ms=160, swing_variant=variant)
        assert len(calls) == 1 and calls[0][1] == 80
        calls.clear()
        weapon._weapon_equipped = False
        weapon.draw(canvas, (200, 250), direction, 2, 0.5, 255, weak=True, lowered_sink=None,
                    strike_duration_ms=160, swing_variant=variant)
        assert not calls
    finally:
        pygame.quit()


@pytest.mark.parametrize(('staff_id', 'expected'), [('training_staff', True), (None, False)])
def test_magic_tip_glow_respects_weapon_type(monkeypatch, staff_id, expected):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        pygame.display.set_mode((1, 1))
        renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
        renderer.set_equipment('training_sword', None, staff_id)
        renderer._battle_player_pose(None, 250, 250, 0)
        sprite = renderer._battle_player_sprite
        calls = []
        monkeypatch.setattr(sprite._magic_weapon_action._tip_glow, 'draw', lambda *args: calls.append(args))
        magic = SimpleNamespace(busy=True, phase='attack', cast_direction=(1, 0), cast_effect_elapsed_ms=0)
        sprite.draw(sprite.surface, (150, 150), None, magic=magic)
        assert bool(calls) is expected
        if expected:
            magic.phase = 'recovery'
            magic.cast_effect_elapsed_ms = 100
            sprite.draw(sprite.surface, (150, 150), None, magic=magic)
            assert len(calls) == 2 and calls[1][-1] == 100
    finally:
        pygame.quit()


def test_large_glow_has_space_in_rotated_and_character_buffers(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        pygame.display.set_mode((1, 1))
        renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
        renderer.set_equipment('training_staff', None)
        renderer.config['battle']['player_sprite']['one_handed_sword']['tip_glow']['radius_pixels'] = 96
        renderer._battle_player_pose(None, 250, 250, 0)
        sprite = renderer._battle_player_sprite
        assert sprite.surface.get_width() > 96 * 4
        assert sprite.weapon_action._tilt_surface.get_width() > 96 * 4
        image = pygame.Surface((900, 900), pygame.SRCALPHA)
        pose = {'sword_offset_degrees': 0, 'arm_offset_degrees': 0, 'crouch_offset_pixels': 0, 'tilt_offset_degrees': 45}
        sprite.weapon_action.draw(image, (450, 500), 'SE', 2, 0.5, 255, weak=False,
                                  lowered_sink=None, magic_pose=pose, magic_glow_elapsed=0)
        bounds = image.get_bounding_rect()
        assert bounds.left > 0 and bounds.right < image.get_width()
        assert bounds.top > 0 and bounds.bottom < image.get_height()
    finally:
        pygame.quit()


@pytest.mark.parametrize('direction', [(1, 0), (-1, 0), (0, 1), (0, -1)])
@pytest.mark.parametrize('staff_id', ['training_staff', None])
def test_cast_switches_equipped_weapon_and_restores_it(monkeypatch, direction, staff_id):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        pygame.display.set_mode((1, 1))
        renderer = DungeonRenderer(pygame.Surface((500, 500)), armed=True)
        renderer.set_equipment('training_sword', None, staff_id)
        renderer._battle_player_pose(None, 250, 250, 0)
        sprite = renderer._battle_player_sprite
        calls = []
        monkeypatch.setattr(sprite.weapon_action, 'draw', lambda *a, **k: calls.append('weapon'))
        monkeypatch.setattr(sprite._magic_weapon_action, 'draw', lambda *a, **k: calls.append('staff'))
        magic = SimpleNamespace(busy=True, phase='prepare', cast_direction=direction, cast_effect_elapsed_ms=None)
        sprite.draw(sprite.surface, (150, 150), None)
        sprite.draw(sprite.surface, (150, 150), None, magic=magic)
        magic.phase = 'recovery'
        sprite.draw(sprite.surface, (150, 150), None, magic=magic)
        sprite.draw(sprite.surface, (150, 150), None)
        assert calls == ['weapon', 'staff', 'staff', 'weapon']
        assert sprite._magic_weapon_action._weapon_equipped is (staff_id is not None)
    finally:
        pygame.quit()
