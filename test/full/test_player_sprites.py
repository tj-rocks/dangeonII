"""Sprite integration: projected facing and exact occlusion shape."""
import pygame
import pytest
from game.system.configuration import load_settings
from game.system.renderer import DungeonRenderer, PlayerSprites
from game.system.gameplay.dungeon import Player


@pytest.fixture
def renderer(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER','dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER','dummy')
    pygame.init()
    try:
        yield DungeonRenderer(pygame.Surface((320,240)))
    finally:
        pygame.quit()


def test_map_movement_uses_projected_direction(renderer):
    sprites=renderer.player_sprites
    assert sprites.direction == 'SE'
    for delta,direction in [((1,0),'SE'),((0,1),'SW'),((-1,0),'NW'),((0,-1),'NE'),
                            ((1,-1),'E'),((-1,1),'W'),((1,1),'S'),((-1,-1),'N')]:
        sprites.face_move(delta)
        assert sprites.direction == direction
    sprites.face_move((0,0))
    assert sprites.direction == 'N'


@pytest.mark.parametrize('gender', ['man', 'woman'])
@pytest.mark.parametrize('side,expected', [
    ('front', ('right_arm', 'body', 'left_arm')),
    ('back', ('right_arm', 'body', 'left_arm')),
])
def test_arm_layer_order_is_shared_by_both_genders(renderer, gender, side, expected):
    from game.system.character_appearance import CharacterAppearance

    parts = load_settings('renderer.yml')['player_sprite']['parts']
    selected = CharacterAppearance(parts).sprite_parts({'gender': gender})
    order = [part for part in selected['draw_order_by_folder'][side] if part in expected]
    assert tuple(order) == expected
    isolated = {**selected, 'draw_order_by_folder': {side: order}}
    actual = PlayerSprites._compose_layered_frame(isolated, f'{side}/01', (64, 128))
    reference = PlayerSprites._compose_layered_frame(selected, f'{side}/01', (64, 128), draw_order=expected)
    assert pygame.image.tobytes(actual, 'RGBA') == pygame.image.tobytes(reference, 'RGBA')


@pytest.mark.parametrize('gender', ['man', 'woman'])
@pytest.mark.parametrize('frame', range(1, 5))
def test_front_arm_assets_use_same_left_right_convention(renderer, gender, frame):
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / 'game/assets/characters' / gender
    bounds = [pygame.image.load(str(root / arm / 'front/walk' / f'standard_{frame:02}.png')).get_bounding_rect()
              for arm in ('left_arm', 'right_arm')]
    assert all(bounds)
    assert bounds[0].centerx < bounds[1].centerx


def test_snapshot_matches_visible_sprite_pixels_and_excludes_shadow(renderer):
    renderer._draw_actor(Player(),160,120)
    rect,original,shape=renderer._player_visibility_snapshot(160,120)
    image=renderer.player_sprites.images[renderer.player_sprites.direction]
    assert rect == pygame.Rect(143,54,34,68)
    for y in range(rect.height):
        for x in range(rect.width):
            assert bool(shape.get_at((x,y)).a) == bool(image.get_at((x,y)).a)
    assert renderer.player_sprites.rect(160,120).move(17,66).topleft == (160,120)


def test_partial_offscreen_sprite_snapshot_is_clipped(renderer):
    renderer._draw_actor(Player(),2,20)
    rect,original,shape=renderer._player_visibility_snapshot(2,20)
    assert renderer.screen.get_rect().contains(rect)
    assert shape.get_size() == original.get_size() == rect.size


def test_fully_offscreen_sprite_has_no_visibility_snapshot(renderer):
    assert renderer._player_visibility_snapshot(160, 400) is None


def test_idle_walk_frames_and_silhouettes_advance_together(renderer):
    sprites = renderer.player_sprites
    player = load_settings('player.yml')
    for moving, action, duration in (
        (False, 'idle', player['idle']['breathing']['frame_duration_ms']),
        (True, 'walk', player['walk']['breathing']['frame_duration_ms']['dungeon']),
    ):
        sprites.update(1000, moving)
        assert sprites.action == action and sprites.frame_index == 0
        sprites.update(1000 + duration, moving)
        next_index = 1 % sprites.frame_counts[action]
        assert sprites.frame_index == next_index
        assert sprites.images['SE'] is sprites.frames[action]['SE'][next_index]
        assert sprites.shapes['SE'] is sprites.masks[action]['SE'][next_index]
        sprites.update(1000 + duration * sprites.frame_counts[action], moving)
        assert sprites.frame_index == 0
    sprites.update(2000, False)
    assert sprites.action == 'idle' and sprites.frame_index == 0
    assert sprites.direction == 'SE'


@pytest.mark.parametrize(('direction', 'source', 'flipped'), [
    ('SE', 'SE', False),
    ('SW', 'SE', True),
    ('NW', 'SW', False),
    ('NE', 'SW', True),
])
def test_game_and_preview_share_the_current_parts(renderer, direction, source, flipped):
    config = load_settings('renderer.yml')['player_sprite']['parts']
    offsets = load_settings('player.yml')['walk']['breathing']['offsets_y']
    preview = DungeonRenderer(renderer.screen, preview_walk=True).player_sprites
    game = renderer.player_sprites
    assert preview.durations['walk'] == game.durations['walk']
    for index, filename in enumerate(config['frames']['walk'][source]):
        actual = game.frames['walk'][direction][index]
        original = PlayerSprites._compose_layered_frame(config, filename, tuple(config['canvas']), walk_offsets=offsets)
        expected = pygame.transform.scale(original, actual.get_size())
        if flipped:
            expected = pygame.transform.flip(expected, True, False)
        assert pygame.image.tobytes(actual, 'RGBA') == pygame.image.tobytes(expected, 'RGBA')
        assert pygame.image.tobytes(actual, 'RGBA') == pygame.image.tobytes(
            preview.frames['walk'][direction][index], 'RGBA'
        )
    assert game.frames['idle'][direction][0] is game.frames['walk'][direction][0]



def test_village_outfits_use_shared_arms():
    from game.system.character_appearance import CharacterAppearance
    from game.system.configuration import load_settings

    parts = load_settings('renderer.yml')['player_sprite']['parts']
    appearance = CharacterAppearance(parts)
    for body in ('mura1', 'mura2', 'mura3'):
        outfit = appearance.sprite_parts({'body': body, 'hair': 'standard'})['outfit_parts']
        assert outfit['body'] == body and outfit['hair'] == 'standard'
        assert all(outfit[part] == 'standard' for part in ('left_arm', 'right_arm', 'left_leg', 'right_leg'))


def test_equipment_definitions_drive_appearance_and_legacy_saves():
    from game.system.character_appearance import CharacterAppearance
    from game.system.configuration import load_settings

    parts = load_settings('renderer.yml')['player_sprite']['parts']
    appearance = CharacterAppearance(parts)
    assert appearance.resolve({'body': 'adventures'})['equipment'] == 'adventure_cloth'
    assert appearance.resolve({'body': 'adventurer'})['equipment'] == 'adventure_cloth'
    chosen = appearance.sprite_parts({'body': 'pilgrim_armor', 'hair': 'standard'})
    images = load_settings('equipment.yml')['pilgrim_armor']['image']
    assert chosen['outfit_sources']['body'] == images['body']
    assert chosen['outfit_sources']['hair'] == images['head']
    for frame in ('front/01', 'back/01'):
        assert PlayerSprites._compose_layered_frame(chosen, frame, (64, 128)).get_bounding_rect()
