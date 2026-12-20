"""村の範囲を選択して移動する。"""

from copy import deepcopy

import pygame

from game.system.gameplay.dungeon.fixed_map import load_fixed_map, save_fixed_map
from tool.village_editor import VillageEditor


def make_editor(tmp_path):
    data = {
        'terrain': [[0] * 12 for _ in range(10)],
        'elevations': [[0] * 12 for _ in range(10)],
        'textures': [[None] * 12 for _ in range(10)],
        'player_start': [1, 1],
        'stairs': [{'position': [3, 4], 'base_height': 0, 'up': 'N'}],
        'npcs': {'villager': {'position': [4, 2]}},
        'portals': {'gate': {'position': [4, 3], 'return_position': [4, 3], 'destination_map': 'inn'}},
        'items': {'herb': {'position': [5, 3], 'item': 'heal_portion'}},
        'surface_overlays': [{'position': [4, 4], 'texture': 'overlay/river.sprite.png',
                              'height': 1, 'opacity': 70}],
        'elevation_textures': [{'position': [5, 5], 'texture': 'elevation/river.sprite.png'}],
        'buildings': [{'origin': [2, 2], 'size': [2, 2], 'anchor_tile': [3, 3],
                       'anchor_uv': [0.5, 1], 'width_tiles': 2, 'sprite': 'house1.sprite.png'}],
    }
    data['elevations'][5][5] = 2
    data['textures'][5][4] = 'floor/renga.sprite.png'
    path = tmp_path / 'map.yml'
    save_fixed_map(data, path)
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    return VillageEditor(screen, path)


def test_cut_paste_moves_tiles_objects_and_can_undo(tmp_path):
    editor = make_editor(tmp_path)
    original = deepcopy(editor.data)
    editor.brush = 'Cut / paste'
    editor.area_selection = ((2, 2), (5, 5))
    editor._finish_area((3, 3))
    assert editor.cut_bounds == (2, 2, 5, 5) and editor.data == original
    editor._paste_cut_area((6, 2))
    assert editor.cut_bounds is None
    assert editor.data['textures'][5][8] == 'floor/renga.sprite.png'
    assert editor.data['elevations'][5][9] == 2
    assert editor.data['stairs'][0]['position'] == [7, 4]
    assert editor.data['npcs']['villager']['position'] == [8, 2]
    assert editor.data['items']['herb']['position'] == [9, 3]
    assert editor.data['portals']['gate']['position'] == [8, 3]
    assert editor.data['portals']['gate']['return_position'] == [8, 3]
    assert editor.data['buildings'][0]['origin'] == [6, 2]
    assert editor.data['buildings'][0]['anchor_tile'] == [7, 3]
    assert editor.data['surface_overlays'][0]['position'] == [8, 4]
    assert editor.data['elevation_textures'][0]['position'] == [9, 5]
    assert editor.data['textures'][5][4] is None and editor.data['elevations'][5][5] == 0
    editor._save()
    assert load_fixed_map(editor.path) == editor.data
    editor._undo()
    assert editor.data == original


def test_cut_rejects_partial_buildings_and_cancel_is_non_destructive(tmp_path):
    editor = make_editor(tmp_path)
    original = deepcopy(editor.data)
    editor._select_cut_area((2, 2, 2, 2))
    assert editor.cut_bounds is None and editor.data == original
    editor._select_cut_area((2, 2, 5, 5))
    editor._paste_cut_area((10, 8))
    assert editor.cut_bounds is not None and editor.data == original
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0))
    assert editor.cut_bounds is None and editor.data == original


def test_overlapping_move_preserves_source_snapshot(tmp_path):
    editor = make_editor(tmp_path)
    editor._select_cut_area((2, 2, 5, 5))
    editor._paste_cut_area((3, 2))
    assert editor.cut_bounds is None
    assert editor.data['buildings'][0]['origin'] == [3, 2]
    assert editor.data['npcs']['villager']['position'] == [5, 2]
    assert editor.data['textures'][5][5] == 'floor/renga.sprite.png'


def test_cut_tool_can_be_used_by_mouse(tmp_path):
    editor = make_editor(tmp_path)
    button = next(rect for label, rect in editor._tools() if label == 'Cut / paste')
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=button.center))
    start = editor._cell_rect(2, 2).center
    end = editor._cell_rect(5, 5).center
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
    editor.handle(pygame.event.Event(pygame.MOUSEMOTION, pos=end, rel=(0, 0), buttons=(1, 0, 0)))
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end))
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
    assert editor.cut_bounds == (2, 2, 5, 5)
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor._cell_rect(6, 2).center))
    assert editor.cut_bounds is None and editor.data['buildings'][0]['origin'] == [6, 2]
