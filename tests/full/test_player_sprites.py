"""Sprite integration: projected facing and exact occlusion shape."""
import pygame
import pytest
from pathlib import Path
from system.configuration import load_settings
from system.renderer import PlayerSprites, DungeonRenderer
from system.dungeon import Player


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


def test_snapshot_matches_visible_sprite_pixels_and_excludes_shadow(renderer):
    renderer._draw_actor(Player(),160,120)
    rect,original,shape=renderer._player_visibility_snapshot(160,120)
    image=renderer.player_sprites.images[renderer.player_sprites.direction]
    assert rect == pygame.Rect(116,45,88,88)
    for y in range(88):
        for x in range(88):
            assert bool(shape.get_at((x,y)).a) == bool(image.get_at((x,y)).a)
    assert renderer.player_sprites.rect(160,120).move(44,75).topleft == (160,120)


def test_partial_offscreen_sprite_snapshot_is_clipped(renderer):
    renderer._draw_actor(Player(),2,20)
    rect,original,shape=renderer._player_visibility_snapshot(2,20)
    assert renderer.screen.get_rect().contains(rect)
    assert shape.get_size() == original.get_size() == rect.size


def test_idle_walk_frames_and_silhouettes_advance_together(renderer):
    sprites = renderer.player_sprites
    for moving, action, duration in ((False, 'idle', 180), (True, 'walk', 100)):
        sprites.update(1000, moving)
        assert sprites.action == action and sprites.frame_index == 0
        sprites.update(1000 + duration, moving)
        assert sprites.frame_index == 1
        assert sprites.images['SE'] is sprites.frames[action]['SE'][1]
        assert sprites.shapes['SE'] is sprites.masks[action]['SE'][1]
        sprites.update(1000 + duration * 4, moving)
        assert sprites.frame_index == 0
    sprites.update(2000, False)
    assert sprites.action == 'idle' and sprites.frame_index == 0
    assert sprites.direction == 'SE'
