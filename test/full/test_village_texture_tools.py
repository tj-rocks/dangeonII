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
