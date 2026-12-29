"""高いVoidの側面にも、そのマスのテクスチャを描く。"""

from unittest.mock import patch

import pygame
import pytest

from game.system.gameplay.dungeon import Dungeon, Player, Tile
from game.system.renderer import DungeonRenderer


@pytest.mark.parametrize('reference', ['void/river_stone.sprite.png', 'vertical:void/river_stone.sprite.png'])
def test_elevated_void_draws_textured_sides_and_overlay(reference):
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    world = Dungeon(5, 5)
    world.place(Player(), 1, 1)
    world.set_tile(2, 2, Tile.VOID)
    world.set_elevation(2, 2, 2)
    world.void_styles[2, 2] = reference
    world.surface_overlays[2, 2] = ('overlay/river.sprite.png', 1, 65, 'full')
    renderer = DungeonRenderer(screen)
    with patch.object(renderer, '_draw_riser', wraps=renderer._draw_riser) as draw_riser, \
            patch.object(renderer, '_draw_surface_overlay', wraps=renderer._draw_surface_overlay) as draw_overlay:
        renderer.draw(world, 0, show_hud=False)
    calls = [call.args for call in draw_riser.call_args_list
             if len(call.args) == 5 and call.args[4] == ('fixed_void', reference)]
    assert {args[2] for args in calls} == {'south', 'east'}
    assert all(args[3] == renderer.tile_height for args in calls)
    assert any(call.args[2][0] == 'overlay/river.sprite.png' for call in draw_overlay.call_args_list)


def test_void_with_no_height_difference_has_no_side():
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    world = Dungeon(5, 5)
    world.place(Player(), 1, 1)
    world.set_tile(2, 2, Tile.VOID)
    world.void_styles[2, 2] = 'void/river_stone.sprite.png'
    renderer = DungeonRenderer(screen)
    with patch.object(renderer, '_draw_riser', wraps=renderer._draw_riser) as draw_riser:
        renderer.draw(world, 0, show_hud=False)
    assert not any(len(call.args) == 5 and call.args[4][0] == 'fixed_void'
                   for call in draw_riser.call_args_list)


@pytest.mark.parametrize('height', [2, 4, 7])
def test_elevated_void_surface_is_not_hidden_by_lower_floor(height):
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    world = Dungeon(9, 9)
    world.place(Player(), 8, 8)
    world.set_tile(2, 2, Tile.VOID)
    world.set_elevation(2, 2, height)
    world.void_styles[2, 2] = 'black'
    renderer = DungeonRenderer(screen)
    renderer.draw(world, 0, show_hud=False, view_center=(2, 2))
    center = renderer.map_to_screen(2, 2, world, height / 2)
    assert screen.get_at(center)[:3] == (0, 0, 0)
