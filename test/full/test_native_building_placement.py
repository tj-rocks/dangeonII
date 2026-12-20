import json

import pygame
import pytest
from PIL import Image, PngImagePlugin

from game.system.gameplay.dungeon.fixed_map import build_fixed_map, save_fixed_map
from game.system.renderer import DungeonRenderer
from tool.village_editor import VillageEditor


def make_editor(tmp_path, monkeypatch):
    root = tmp_path / 'buildings'
    root.mkdir()
    grid = {'canvas': [256, 256], 'footprint_tiles': 4, 'tile_pixels': [64, 32],
            'front_corner': [128, 254], 'ground_cells': [[0, 0], [1, 0], [0, 1]]}
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text('building_grid', json.dumps(grid))
    Image.new('RGBA', (256, 256), (160, 100, 50, 255)).save(root / 'sample.png', pnginfo=metadata)
    monkeypatch.setattr('tool.village_editor.BUILDING_ROOT', root)
    monkeypatch.setattr('game.system.renderer.BUILDING_ROOT', root)
    data = {'terrain': [[0] * 12 for _ in range(12)], 'elevations': [[0] * 12 for _ in range(12)],
            'stairs': [], 'player_start': [0, 0], 'npcs': {}, 'portals': {}}
    path = tmp_path / 'map.yml'
    save_fixed_map(data, path)
    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)), path)
    editor.brush = 'Building'
    editor._reload_textures()
    return editor


def test_click_places_native_footprint_and_aligns_sprite(tmp_path, monkeypatch):
    editor = make_editor(tmp_path, monkeypatch)
    point = (2, 3)
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor._cell_rect(*point).center))
    entry = editor.data['buildings'][0]
    assert entry['origin'] == [2, 3] and entry['size'] == [4, 4]
    assert entry['anchor_tile'] == [5, 6] and entry['grid_aligned'] is True
    assert editor.area_selection is None
    world = build_fixed_map(editor.data)
    renderer = DungeonRenderer(pygame.display.get_surface())
    image, rect, aligned = renderer._building_pose(world, world.buildings[0])
    front = renderer.map_to_screen(5.5, 6.5, world, 0)
    assert aligned and image.get_size() == (256, 256)
    assert rect.left + 128 == front[0] and rect.top + 254 == front[1]
    assert world.can_step(1, 3, 2, 3)
    editor._undo()
    assert not editor.data.get('buildings')


def test_new_placement_rejects_uneven_ground_and_map_edge(tmp_path, monkeypatch):
    editor = make_editor(tmp_path, monkeypatch)
    editor.data['elevations'][3][3] = 2
    editor._place_building((2, 2, 2, 2))
    assert not editor.data.get('buildings')
    assert 'level ground' in editor.status
    editor._place_building((10, 10, 10, 10))
    assert not editor.data.get('buildings')
    assert 'footprint' in editor.status


def test_grid_aligned_placement_rejects_misaligned_saved_data(tmp_path, monkeypatch):
    editor = make_editor(tmp_path, monkeypatch)
    editor._place_building((2, 2, 2, 2))
    editor.data['buildings'][0]['rotation_degrees'] = 15
    with pytest.raises(ValueError, match='front anchor'):
        build_fixed_map(editor.data)


def test_existing_building_can_be_fitted_with_undo(tmp_path, monkeypatch):
    editor = make_editor(tmp_path, monkeypatch)
    editor.data['buildings'] = [{'sprite': 'sample.png', 'origin': [2, 2], 'size': [2, 3],
                                 'anchor_tile': [3, 4], 'anchor_uv': [0.5, 1], 'width_tiles': 3}]
    editor.selected_building_origin = (2, 2)
    original = editor.data['buildings'][0].copy()
    editor._align_selected_building()
    assert editor.data['buildings'][0]['size'] == [4, 4]
    assert editor.data['buildings'][0]['grid_aligned'] is True
    assert build_fixed_map(editor.data).buildings[0].grid_aligned
    editor._undo()
    assert editor.data['buildings'][0] == original
