"""拡大時もタイルの境界まで床テクスチャを描画する。"""

import pygame
import pytest

from game.system.gameplay.dungeon import Dungeon
from game.system.renderer import DungeonRenderer


@pytest.mark.parametrize('zoom', [1.0, 1.15])
def test_opaque_floor_texture_covers_adjacent_tiles(zoom):
    pygame.init()
    screen = pygame.display.set_mode((960, 600))
    renderer = DungeonRenderer(screen, zoom=zoom)
    renderer.camera = (5, 5)
    renderer.camera_height = 0
    dungeon = Dungeon(11, 11)
    texture = pygame.Surface((32, 32), pygame.SRCALPHA)
    texture.fill((255, 0, 0, 255))
    renderer.textures.fixed_images['floor/test.png'] = (texture,)
    expected = pygame.Surface(screen.get_size())
    expected.fill((0, 0, 0))
    screen.fill((0, 0, 0))
    tiles = [(x, y) for x in range(2, 9) for y in range(2, 9)]
    for x, y in sorted(tiles, key=lambda tile: sum(tile)):
        cx, cy = renderer.map_to_screen(x, y, dungeon)
        pygame.draw.polygon(expected, (255, 0, 0), renderer._diamond(cx, cy))
        renderer._draw_floor(cx, cy, False, 0, texture_kind='fixed_floor',
                             texture_index='floor/test.png', show_grid=False)
    for y in range(240, 360):
        for x in range(300, 660):
            if expected.get_at((x, y))[:3] == (255, 0, 0):
                assert screen.get_at((x, y))[:3] == (255, 0, 0), (zoom, x, y)
