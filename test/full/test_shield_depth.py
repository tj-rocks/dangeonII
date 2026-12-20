import pygame
import pytest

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


def test_attack_shield_is_behind_body_and_weapon(shield_action, monkeypatch):
    events = []
    monkeypatch.setattr(shield_action, '_draw_shield', lambda *args, **kwargs: events.append('shield'))
    monkeypatch.setattr(shield_action, '_draw_sword', lambda *args, **kwargs: events.append('sword'))
    target = pygame.Surface((500, 500), pygame.SRCALPHA)
    shield_action.draw(target, (250, 250), 'SE', -1, 0, 255, weak=False, lowered_sink=None)
    assert events == ['shield', 'sword']


def test_quarter_view_mirrors_opposite_directions_and_preserves_grip(shield_action):
    for right, left in [('SE', 'SW'), ('NE', 'NW'), ('E', 'W')]:
        right_image, right_grip = shield_action._shield_views[right]
        left_image, left_grip = shield_action._shield_views[left]
        assert right_image.get_size() == left_image.get_size()
        assert pygame.image.tobytes(pygame.transform.flip(right_image, True, False), 'RGBA') == pygame.image.tobytes(left_image, 'RGBA')
        assert left_grip == (left_image.get_width() - 1 - right_grip[0], right_grip[1])


@pytest.mark.parametrize('value', [float('inf'), float('nan'), 1000000])
def test_invalid_shield_shear_is_rejected(shield_action, value):
    with pytest.raises(ValueError):
        shield_action._make_shield_view(shield_action._shield_image, [8, 11],
                                        {'width_scale': 0.7, 'shear': value, 'mirror': False})
