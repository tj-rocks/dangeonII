"""段差の側面はマスごとに画像を繰り返す。"""

import pygame
import pytest

from game.system.renderer import DungeonRenderer


@pytest.mark.parametrize('kind', ['fixed_floor', 'fixed_elevation'])
@pytest.mark.parametrize('direction', ['south', 'east'])
@pytest.mark.parametrize('flip', [False, True])
def test_full_and_half_risers_repeat_and_use_top_half(kind, direction, flip):
    pygame.init()
    screen = pygame.display.set_mode((400, 240))
    renderer = DungeonRenderer(screen)
    texture = pygame.Surface((8, 8), pygame.SRCALPHA)
    texture.fill((240, 0, 0, 255), (0, 0, 8, 4))
    texture.fill((0, 0, 240, 255), (0, 4, 8, 4))
    renderer.textures.fixed_images['test.png'] = (texture,)
    screen.fill((0, 0, 0))
    cx, cy = 200, 60
    reference = 'vertical:test.png' if flip else 'test.png'
    renderer._draw_riser(cx, cy, direction, renderer.tile_height * 5 // 2, (kind, reference))
    corners = renderer._diamond(cx, cy)
    a, b = (corners[i] for i in ((3, 2) if direction == 'south' else (2, 1)))
    x, top = (a[0] + b[0]) // 2, (a[1] + b[1]) // 2
    unit = renderer.tile_height
    expected = [(unit // 4, 'red'), (3 * unit // 4, 'blue'),
                (unit + unit // 4, 'red'), (unit + 3 * unit // 4, 'blue'),
                (2 * unit + unit // 4, 'red')]
    for offset, color in expected:
        if flip:
            color = 'blue' if color == 'red' else 'red'
        r, _, b, _ = screen.get_at((x, top + offset))
        assert (r > 100 and b == 0) if color == 'red' else (b > 100 and r == 0)
