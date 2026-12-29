import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon.fixed_map import build_fixed_map, save_fixed_map
from game.system.renderer import DungeonRenderer
from game.system.texture_sprite import load_building_grid
from tool.building_builder import BuildingBuilder, BuildingModel, BuildingPainter
from tool.village_editor import VillageEditor


@pytest.mark.parametrize('width,depth', [(5, 3), (3, 5)])
@pytest.mark.parametrize('axis', ['x', 'y'])
def test_rectangular_building_exports_and_places_at_native_grid_size(tmp_path, monkeypatch, width, depth, axis):
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.blocks.clear()
    assert model.resize(width, depth)
    model.roof_axis = axis
    for y in range(depth):
        for x in range(width):
            if x in (0, width - 1) or y in (0, depth - 1):
                for z in range(2):
                    model.set_block(x, y, z, model.wall_geometry_material)
    with pytest.raises(ValueError):
        model.set_block(width, 0, 0, model.wall_geometry_material)
    with pytest.raises(ValueError):
        model.set_block(0, depth, 0, model.wall_geometry_material)
    saved = model.to_data()
    clone = BuildingModel.sample(settings)
    clone.load_data(saved)
    assert clone.to_data() == saved
    assert clone.roof_geometry() == (0, 0, width, depth, 2)
    root = tmp_path / 'buildings'
    root.mkdir()
    image_path = root / 'rectangle.png'
    BuildingPainter(settings, 64, 32).export(clone, image_path)
    grid = load_building_grid(image_path)
    assert grid['footprint_tiles'] == [width, depth]
    assert len(grid['ground_cells']) == width * depth - (width - 2) * (depth - 2)
    monkeypatch.setattr('tool.village_editor.BUILDING_ROOT', root)
    monkeypatch.setattr('game.system.renderer.BUILDING_ROOT', root)
    data = {'terrain': [[0] * 12 for _ in range(12)], 'elevations': [[0] * 12 for _ in range(12)],
            'stairs': [], 'player_start': [0, 0], 'npcs': {}, 'portals': {}}
    path = tmp_path / 'village.yml'
    save_fixed_map(data, path)
    editor = VillageEditor(screen, path)
    editor.brush = 'Building'
    editor._reload_textures()
    editor._place_building((2, 3, 2, 3))
    assert editor.data['buildings'][0]['size'] == [width, depth]
    world = build_fixed_map(editor.data)
    renderer = DungeonRenderer(screen)
    image, rect, aligned = renderer._building_pose(world, world.buildings[0])
    front = renderer.map_to_screen(2 + width - .5, 3 + depth - .5, world, 0)
    assert aligned and image.get_size() == tuple(grid['canvas'])
    assert (rect.x + grid['front_corner'][0], rect.y + grid['front_corner'][1]) == front
    contact = renderer.contact_shadows.patches(world.buildings[0], grid, True)
    assert contact
    assert renderer.map_shadows._building_cells(world.buildings[0], grid) == {
        (x, y) for x in range(width) for y in range(depth)
    }


def test_editor_width_and_depth_controls_and_legacy_square_data():
    pygame.init()
    editor = BuildingBuilder(pygame.display.set_mode((1400, 900)))
    editor.model.blocks.clear()
    editor.model.garden_blocks.clear()
    editor.model.chimneys.clear()
    old_width, old_depth = editor.model.size, editor.model.depth
    editor.action('size_up')
    assert (editor.model.size, editor.model.depth) == (old_width + 1, old_depth)
    editor.action('depth_up')
    assert (editor.model.size, editor.model.depth) == (old_width + 1, old_depth + 1)
    assert editor.grid_dimensions() == (old_width + 1, old_depth + 1)
    editor.action('depth_up')
    editor.component_mode = 'side'
    editor.side_axis = 'east'
    assert editor.grid_dimensions()[0] == old_depth + 2
    editor.side_axis = 'south'
    assert editor.grid_dimensions()[0] == old_width + 1
    old = editor.model.to_data()
    old.pop('depth')
    restored = BuildingModel.sample(editor.settings, editor.all_texture_names)
    restored.load_data(old)
    assert restored.depth == restored.size
