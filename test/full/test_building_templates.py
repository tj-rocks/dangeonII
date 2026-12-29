import pygame
import pytest

from game.system.gameplay.dungeon import Dungeon
from game.system.gameplay.dungeon.dungeon import Building
from game.system.renderer import DungeonRenderer


@pytest.mark.parametrize('source_size,footprint,expected_width', [
    ((256, 256), 4, 256),
    ((256, 256), 2, 128),
    ((256, 512), 4, 256),
    ((512, 512), 8, 512),
    ((512, 512), 4, 256),
])
def test_building_template_fits_selected_footprint(source_size, footprint, expected_width):
    pygame.init()
    try:
        renderer = DungeonRenderer(pygame.display.set_mode((960, 600)))
        source = pygame.Surface(source_size, pygame.SRCALPHA)
        source.fill((255, 255, 255, 255))
        renderer._building_images['sample.png'] = (source,)
        world = Dungeon(20, 20)
        building = Building('sample.png', (3, 3), (footprint, footprint),
                            (3, 3), (0.5, 1), 1)
        image, rect, aligned = renderer._building_pose(world, building)
        assert aligned
        assert image.get_width() == expected_width
        assert image.get_height() == round(source_size[1] * expected_width / source_size[0])
        front = renderer.map_to_screen(3 + footprint - 0.5, 3 + footprint - 0.5, world, 0)
        assert rect.left + image.get_width() // 2 == front[0]
        assert abs(rect.top + round((source_size[1] - 1) * expected_width / source_size[0]) - front[1]) <= 1
    finally:
        pygame.quit()
