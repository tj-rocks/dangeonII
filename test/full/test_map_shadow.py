import pygame

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Tile
from game.system.gameplay.dungeon.dungeon import Building
from game.system.renderer import MapShadowCache


def shadow_cache():
    return MapShadowCache(load_settings('renderer.yml')['cast_shadow'], 64, 32, 1, 256)


def test_high_ground_casts_a_subtle_shadow_in_configured_direction_and_caches():
    pygame.init()
    world = Dungeon(8, 8)
    world.set_elevation(2, 4, 4)
    cache = shadow_cache()
    patches = cache.patches(world, {}, 0.15)
    coords = {(x, y) for x, y, _ in patches}
    assert (3, 3) in coords
    assert (1, 5) not in coords
    assert cache.patches(world, {}, 0.15) is patches
    assert all(image.get_at((0, 0)).a == 0 for _, _, image in patches)
    assert max(image.get_at((x, y)).a for _, _, image in patches
               for y in range(image.get_height()) for x in range(image.get_width())) <= 31
    world.set_elevation(2, 4, 0)
    assert cache.patches(world, {}, 0.15) == ()


def test_building_casts_shadow_from_saved_height_and_footprint():
    pygame.init()
    world = Dungeon(10, 10)
    building = Building('house.png', (2, 4), (2, 2), (3, 5), (0.5, 1), 2, grid_aligned=True)
    world.place_building(building)
    grid = {'footprint_tiles': 2, 'ground_cells': [[0, 0], [1, 0], [0, 1]],
            'shadow_height_tiles': 4}
    cache = shadow_cache()
    patches = cache.patches(world, {'house.png': grid}, 0.15)
    assert (4, 3) in {(x, y) for x, y, _ in patches}
    assert cache._building_cells(building, grid) == {(0, 0), (1, 0), (0, 1)}
    assert cache.patches(world, {'house.png': grid}, 0.15) is patches
    grid['shadow_height_tiles'] = 1
    assert cache.patches(world, {'house.png': grid}, 0.15) is not patches


def test_shadow_does_not_fall_on_void_or_flatten_a_stair():
    pygame.init()
    world = Dungeon(8, 8)
    world.set_elevation(2, 4, 4)
    world.set_tile(3, 3, Tile.VOID)
    world.set_stair_block(3, 4, 0, (1, 0))
    coords = {(x, y) for x, y, _ in shadow_cache().patches(world, {}, 0.15)}
    assert (3, 3) not in coords and (3, 4) not in coords
