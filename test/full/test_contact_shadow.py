from unittest.mock import patch

import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Tile
from game.system.gameplay.dungeon.dungeon import Building
from game.system.renderer import ContactShadowCache, DungeonRenderer
from game.system.texture_sprite import load_building_grid
from tool.building_builder import BuildingModel, BuildingPainter
from tool.village_editor import VillageEditor


def test_building_export_records_actual_ground_blocks_including_l_shape(tmp_path):
    pygame.init()
    pygame.display.set_mode((640, 480))
    config = load_settings('building_builder.yml')
    model = BuildingModel.sample(config)
    model.blocks = {(0, 0, 0): 'stone', (1, 0, 0): 'stone', (0, 1, 0): 'stone',
                    (2, 2, 1): 'stone'}
    model.block_heights = {}
    model.roof_enabled = False
    painter = BuildingPainter(config, 64, 32)
    path = tmp_path / 'l_shape.png'
    painter.export(model, path)
    assert load_building_grid(path)['ground_cells'] == [[0, 0], [0, 1], [1, 0]]


def test_l_shape_shadow_is_clipped_to_tiles_and_cached():
    settings = load_settings('renderer.yml')['contact_shadow']
    cache = ContactShadowCache(settings, 64, 32, 1, 8)
    building = Building('a.png', (3, 3), (4, 4), (3, 3), (0.5, 1), 1)
    grid = {'footprint_tiles': 4, 'canvas': [256, 256], 'tile_pixels': [64, 32],
            'front_corner': [128, 254], 'ground_cells': [[0, 0], [0, 1], [1, 0]]}
    patches = cache.patches(building, grid, True)
    assert cache.patches(building, grid, True) is patches
    assert len(cache.cache) == 1
    assert (1, 1) in {(x, y) for x, y, _ in patches}  # L字の内側にも影がある
    assert all(image.get_at((0, 0)).a == 0 for _, _, image in patches)
    assert 0 < max(image.get_at((x, y)).a for _, _, image in patches
                   for y in range(image.get_height()) for x in range(image.get_width())) <= 77
    grid['ground_cells'] = [[0, 0]]
    assert cache.patches(building, grid, True) is not patches
    assert len(cache.cache) == 2


def test_shadows_follow_floor_depth_and_do_not_cross_height_or_wall():
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    renderer = DungeonRenderer(screen)
    source = pygame.Surface((256, 256), pygame.SRCALPHA)
    renderer._building_images['a.png'] = (source,)
    renderer._building_grids['a.png'] = {'footprint_tiles': 4, 'canvas': [256, 256],
        'tile_pixels': [64, 32], 'front_corner': [128, 254], 'ground_cells': [[1, 1]]}
    world = Dungeon(10, 10)
    building = Building('a.png', (3, 3), (4, 4), (3, 3), (0.5, 1), 1)
    world.place_building(building)
    world.set_elevation(3, 3, 2)
    world.set_elevation(4, 3, 2)
    world.set_tile(3, 4, Tile.WALL)
    seen = []
    order = renderer._command_order
    def collect(command):
        seen.append(command)
        return order(command)
    with patch.object(renderer, '_command_order', side_effect=collect):
        renderer.draw(world, 0, show_hud=False, view_center=(4, 4))
    shadows = [command for command in seen if command[1] == 'contact_shadow']
    # The cache contains patches on all sides; only equal-height floor cells receive commands.
    candidate = renderer.contact_shadows.patches(building, renderer._building_grids['a.png'], True)
    assert len(candidate) > len(shadows) > 0
    for depth, _, (image, position, _, _, _) in shadows:
        matching = [(x, y) for x, y, patch_image in candidate if patch_image is image]
        assert len(matching) == 1
        x, y = matching[0][0] + 3, matching[0][1] + 3
        assert world.terrain[y][x] == Tile.FLOOR and world.floor_height(x, y) == 1
        assert depth == pytest.approx(x + y + 0.01)
        assert position == tuple(a - b for a, b in zip(renderer.map_to_screen(x, y, world, 1), (32, 16)))
    renderer.contact_shadows.enabled = False
    seen.clear()
    with patch.object(renderer, '_command_order', side_effect=collect):
        renderer.draw(world, 0, show_hud=False, view_center=(4, 4))
    assert not any(command[1] == 'contact_shadow' for command in seen)


def test_quarter_editor_can_toggle_shadow_without_changing_map():
    from copy import deepcopy

    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)))
    original = deepcopy(editor.data)
    editor.quarter_view = True
    before = editor.contact_shadow_enabled
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor.shadow_button.center))
    assert editor.contact_shadow_enabled is not before
    assert editor.data == original
