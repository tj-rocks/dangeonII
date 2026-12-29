from copy import deepcopy
from unittest.mock import patch

import pygame
from game.system.gameplay.dungeon.fixed_map import parse_texture_ref
from tool.village_editor import VillageEditor


def editor_for(data, brush):
    editor = VillageEditor.__new__(VillageEditor)
    editor.data = deepcopy(data)
    editor.history = []
    editor.brush = brush
    editor.area_selection = ((0, 0), (2, 1))
    editor.pending_heights = {}
    editor.pending_elevation_offset = 0
    editor.pending_elevation_reset = False
    editor.texture_ids = (None, 'stone.png')
    editor.texture_index = 1
    editor.texture_flips = {}
    editor.texture_frames = {'stone.png': (None,) * 4}
    editor.texture_frame_weights = {4: [50, 25, 15, 10]}
    return editor


def map_data():
    return {
        'terrain': [[0, 0, 1], [0, 2, 0]], 'elevations': [[2, 0, 0], [0, 0, 0]],
        'textures': [['grass.png', None, 'wall.png'], [None, 'water', None]],
        'stairs': [{'position': [0, 1], 'up': 'N', 'base_height': 0, 'texture': 'stair.png'}],
        'elevation_textures': [{'position': [0, 0], 'texture': 'old.png'}],
        'surface_overlays': [{'position': [0, 0], 'texture': 'overlay.png', 'height': 0, 'opacity': 100}],
        'player_start': [1, 0], 'npcs': {}, 'portals': {},
    }


def test_elevation_changes_only_height_even_if_a_texture_was_selected():
    data = map_data()
    editor = editor_for(data, 'Elevation')
    editor.pending_heights = {(0, 0): 4}
    editor._finish_area((0, 0))
    assert editor.data['elevations'][0][0] == 4
    assert editor.data['textures'] == data['textures']
    assert editor.data['elevation_textures'] == data['elevation_textures']


def test_vertical_paints_and_clears_sides_without_changing_heights():
    data = map_data()
    editor = editor_for(data, 'Vertical')
    with patch('tool.village_editor.choices', return_value=[2]), \
            patch('tool.village_editor.getrandbits', return_value=7):
        editor._finish_area((0, 0))
    assert editor.data['elevations'] == data['elevations']
    assert editor.data['textures'] == data['textures']
    sides = {tuple(entry['position']): entry['texture'] for entry in editor.data['elevation_textures']}
    assert set(sides) == {(0, 0), (1, 0), (2, 1)}
    assert all(parse_texture_ref(reference) == ('stone.png', None, 2) for reference in sides.values())
    editor.texture_index = 0
    editor.area_selection = ((0, 0), (2, 1))
    editor._finish_area((0, 0))
    assert editor.data['elevation_textures'] == []


def test_clear_area_textures_keeps_terrain_height_void_style_and_overlay():
    data = map_data()
    editor = editor_for(data, 'Clear textures')
    editor._finish_area((0, 0))
    assert editor.data['terrain'] == data['terrain']
    assert editor.data['elevations'] == data['elevations']
    assert editor.data['textures'] == [[None, None, None], [None, 'water', None]]
    assert editor.data['stairs'][0].get('texture') is None
    assert editor.data['elevation_textures'] == []
    assert editor.data['surface_overlays'] == data['surface_overlays']
    assert editor.history == [data]


def test_editor_buttons_open_vertical_and_texture_clear_modes():
    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)))
    buttons = dict(editor._tools())
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=buttons['Vertical'].center))
    assert editor.brush == 'Vertical'
    editor.draw()
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor.clear_textures_button.center))
    assert editor.brush == 'Clear textures'
    editor.draw()
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=buttons['Elevation'].center))
    assert editor.brush == 'Elevation'
    editor.draw()


def test_texture_can_be_selected_after_area_without_cancelling_it(tmp_path):
    from game.system.gameplay.dungeon.fixed_map import save_fixed_map

    pygame.init()
    path = tmp_path / 'map.yml'
    save_fixed_map({'terrain': [[0] * 4 for _ in range(4)], 'elevations': [[0] * 4 for _ in range(4)],
                    'stairs': [], 'player_start': [0, 0], 'npcs': {}, 'portals': {}}, path)
    editor = VillageEditor(pygame.display.set_mode((1088, 708)), path)
    editor.brush = 'Floor'
    editor._reload_textures()
    editor.area_selection = ((1, 1), (2, 2))
    index, rect = list(editor._texture_choices())[1]
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=rect.center))
    assert editor.area_selection == ((1, 1), (2, 2))
    assert editor.texture_index == index
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor._cell_rect(1, 1).center))
    assert editor.data['textures'][1][1] is not None
    assert editor.data['textures'][2][2] is not None


def test_apply_all_wall_textures_keeps_floor_and_supports_undo(tmp_path):
    from game.system.gameplay.dungeon.fixed_map import save_fixed_map, load_fixed_map

    pygame.init()
    path = tmp_path / 'map.yml'
    data = {'terrain': [[1, 1, 1], [1, 0, 1], [1, 1, 1]],
            'elevations': [[0] * 3 for _ in range(3)],
            'textures': [[None] * 3, [None, 'village/common/wood/wood2.sprite.png', None], [None] * 3],
            'stairs': [], 'player_start': [1, 1], 'npcs': {}, 'portals': {}}
    save_fixed_map(data, path)
    editor = VillageEditor(pygame.display.set_mode((1088, 708)), path)
    editor.brush = 'Wall'
    editor._reload_textures()
    name = 'village/common/wood/wood3.sprite.png'
    editor._select_texture(editor.texture_ids.index(name))
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor.all_wall_texture_button.center))
    assert all(editor.data['textures'][y][x] == name for y, row in enumerate(data['terrain'])
               for x, tile in enumerate(row) if tile == 1)
    assert editor.data['textures'][1][1] == data['textures'][1][1]
    assert editor.data['void_wall_texture'] == name and editor.data['pillar_texture'] == name
    editor._save()
    assert load_fixed_map(path)['void_wall_texture'] == name
    editor._undo()
    assert editor.data == data
