import pygame
import pytest
from game.system.configuration import load_settings

from game.system.renderer import DungeonRenderer


@pytest.fixture
def shield_action():
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    renderer = DungeonRenderer(screen)
    renderer.shield_id = 'training_shield'
    renderer._battle_player_pose(None, 320, 240, 0)
    return renderer._battle_player_sprite.weapon_action


def test_walk_shield_is_behind_body_and_weapon(shield_action, monkeypatch):
    events = []
    def draw_shield(target, *args, **kwargs):
        events.append('shield')
        target.fill((200, 20, 20, 255))
    monkeypatch.setattr(shield_action, '_draw_shield', draw_shield)
    monkeypatch.setattr(shield_action, '_draw_sword', lambda *args, **kwargs: events.append('sword'))
    target = pygame.Surface((200, 200), pygame.SRCALPHA)
    body = pygame.Surface(shield_action._size, pygame.SRCALPHA)
    body.fill((30, 60, 240, 255))
    shield_action.draw_walk(target, (40, 40), 'SE', 0, body)
    assert events == ['shield', 'sword']
    assert target.get_at((45, 45))[:3] == (30, 60, 240)


@pytest.mark.parametrize('direction', ['SE', 'SW', 'NE', 'NW'])
def test_walk_shield_follows_upper_body_offsets(shield_action, monkeypatch, direction):
    parts = load_settings('renderer.yml')['player_sprite']['parts']
    offsets = load_settings('player.yml')['walk']['breathing']['offsets_y']
    source = parts['walk_flip_sources'].get(direction, parts['direction_map'][direction])
    observed = []
    monkeypatch.setattr(shield_action, '_draw_shield',
                        lambda *args, **kwargs: observed.append(kwargs['sink']))
    target = pygame.Surface((200, 200), pygame.SRCALPHA)
    body = pygame.Surface(shield_action._size, pygame.SRCALPHA)
    for index, frame in enumerate(parts['frames']['walk'][source]):
        shield_action.draw_walk(target, (40, 40), direction, index, body)
        folder, number = frame.rsplit('/', 1)
        expected = round(offsets.get(folder, {}).get(number, 0)
                         * shield_action._size[1] / shield_action._canvas[1])
        assert observed[-1] == expected
    assert len(set(observed)) > 1


def test_attack_shield_is_behind_body_and_weapon(shield_action, monkeypatch):
    events = []
    monkeypatch.setattr(shield_action, '_draw_shield', lambda *args, **kwargs: events.append('shield'))
    monkeypatch.setattr(shield_action, '_draw_sword', lambda *args, **kwargs: events.append('sword'))
    target = pygame.Surface((500, 500), pygame.SRCALPHA)
    shield_action.draw(target, (250, 250), 'SE', -1, 0, 255, weak=False, lowered_sink=None)
    assert events == ['shield', 'sword']


@pytest.mark.parametrize('direction', ['SW', 'NW'])
def test_near_shield_covers_body_and_weapon(shield_action, monkeypatch, direction):
    events = []
    def shield(target, *args, **kwargs):
        events.append('shield')
        target.fill((200, 20, 20, 255))
    monkeypatch.setattr(shield_action, '_draw_shield', shield)
    monkeypatch.setattr(shield_action, '_draw_sword', lambda *args, **kwargs: events.append('sword'))
    target = pygame.Surface((500, 500), pygame.SRCALPHA)
    body = pygame.Surface(shield_action._size, pygame.SRCALPHA)
    body.fill((30, 60, 240, 255))
    shield_action.draw_walk(target, (40, 40), direction, 0, body)
    assert events == ['sword', 'shield']
    assert target.get_at((45, 45))[:3] == (200, 20, 20)
    events.clear()
    shield_action.draw(target, (250, 250), direction, -1, 0, 255, weak=False, lowered_sink=None)
    assert events == ['sword', 'shield']


def test_quarter_view_mirrors_opposite_directions_and_preserves_grip(shield_action):
    views = load_settings('shields.yml')['training_shield']['perspective']
    for right, left in [('SE', 'SW'), ('NE', 'NW'), ('E', 'W')]:
        right_image, right_grip = shield_action._make_shield_view(shield_action._shield_image, [8, 11],
            {**views[right], 'rotation_degrees': 0})
        left_image, left_grip = shield_action._make_shield_view(shield_action._shield_image, [8, 11],
            {**views[left], 'rotation_degrees': 0})
        assert right_image.get_size() == left_image.get_size()
        assert pygame.image.tobytes(pygame.transform.flip(right_image, True, False), 'RGBA') == pygame.image.tobytes(left_image, 'RGBA')
        assert left_grip == (left_image.get_width() - 1 - right_grip[0], right_grip[1])


@pytest.mark.parametrize('value', [float('inf'), float('nan'), 1000000])
def test_invalid_shield_shear_is_rejected(shield_action, value):
    with pytest.raises(ValueError):
        shield_action._make_shield_view(shield_action._shield_image, [8, 11],
                                        {'width_scale': 0.7, 'shear': value, 'mirror': False, 'rotation_degrees': 0})


@pytest.mark.parametrize('angle', [-90, 90, 180])
def test_shield_rotation_keeps_grip_pixel_fixed(shield_action, angle):
    image = pygame.Surface((9, 13), pygame.SRCALPHA)
    image.set_at((2, 4), (255, 0, 0, 255))
    image.set_at((2, 1), (0, 255, 0, 255))
    rotated, grip = shield_action._make_shield_view(image, [2, 4],
        {'width_scale': 1, 'shear': 0, 'mirror': False, 'rotation_degrees': angle})
    assert rotated.get_at(grip) == (255, 0, 0, 255)
    offset = pygame.Vector2(0, -3).rotate(angle)
    assert rotated.get_at((round(grip[0] + offset.x), round(grip[1] + offset.y))) == (0, 255, 0, 255)
