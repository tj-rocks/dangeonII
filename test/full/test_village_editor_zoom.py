"""拡大してもエディタの表示と選択位置が対応する。"""

import pygame
import pytest
from copy import deepcopy

from tool.village_editor import VillageEditor


def test_plan_and_quarter_zoom_keep_tile_selection():
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    editor = VillageEditor(screen)
    before = editor.cell_size
    editor._adjust_zoom(1)
    assert editor.cell_size > before
    assert editor._grid_point(editor._cell_rect(25, 25).center) == (25, 25)
    editor._pan_plan_key(pygame.K_RIGHT)
    point = editor.canvas.center
    tile = editor._grid_point(point)
    assert tile is not None and editor._cell_rect(*tile).collidepoint(point)
    editor.quarter_view = True
    editor.draw()
    point = editor.canvas.center
    frame_point = editor._quarter_frame_point(point)
    assert frame_point is not None
    picked = editor._view_point(point)
    assert picked in editor.quarter_tiles
    assert editor._quarter_frame_point((editor.canvas.left - 1, editor.canvas.centery)) is None


def test_erase_area_clears_map_and_can_be_undone():
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    editor = VillageEditor(screen)
    original = deepcopy(editor.data)
    editor.brush = 'Erase area'
    editor.area_selection = ((0, 0), (editor.width - 1, editor.height - 1))
    editor._finish_area((0, 0))
    assert all(value == 0 for row in editor.data['terrain'] for value in row)
    assert all(value == 0 for row in editor.data['elevations'] for value in row)
    assert all(value is None for row in editor.data['textures'] for value in row)
    assert not editor.data['stairs'] and not editor.data['npcs'] and not editor.data['portals']
    assert not editor.data.get('buildings') and not editor.data.get('items')
    assert editor.data['player_start'] == original['player_start']
    editor._undo()
    assert editor.data == original


def test_void_boundary_walls_toggle_and_undo():
    from game.system.gameplay.dungeon.fixed_map import build_fixed_map

    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)))
    previous = editor.data.get('void_boundary_walls', False)
    editor.brush = 'Void'
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor.void_wall_button.center))
    assert editor.data['void_boundary_walls'] is not previous
    assert build_fixed_map(editor.data).void_boundary_walls is not previous
    editor._undo()
    assert editor.data.get('void_boundary_walls', False) is previous


def test_void_boundary_wall_texture_is_saved_from_wall_palette():
    from game.system.gameplay.dungeon.fixed_map import build_fixed_map

    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)))
    editor.brush = 'Wall'
    editor._reload_textures()
    name = 'village/common/wood/wood3.sprite.png'
    editor._select_texture(editor.texture_ids.index(name))
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1,
                                    pos=editor.void_wall_texture_button.center))
    assert editor.data['void_wall_texture'] == name
    assert build_fixed_map(editor.data).void_wall_texture == name


def test_wall_menu_erases_only_walls_and_supports_undo():
    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)))
    editor.brush = 'Wall'
    editor._reload_textures()
    original = deepcopy(editor.data)
    editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor.erase_wall_button.center))
    assert editor.erasing_wall
    editor.area_selection = ((0, 0), (editor.width - 1, editor.height - 1))
    editor._finish_area((0, 0))
    for y, row in enumerate(original['terrain']):
        for x, tile in enumerate(row):
            if tile == 1:
                assert editor.data['terrain'][y][x] == 0
                assert editor.data['textures'][y][x] is None
            else:
                assert editor.data['terrain'][y][x] == tile
                assert editor.data['textures'][y][x] == original['textures'][y][x]
    editor._undo()
    assert editor.data == original


def test_erasing_guild_counter_removes_only_its_conversation_marker(tmp_path):
    from game.system.gameplay.dungeon.fixed_map import VILLAGE_PATH, load_fixed_map, save_fixed_map

    pygame.init()
    path = tmp_path / 'guild.yml'
    original = load_fixed_map(VILLAGE_PATH.with_name('guild.yml'))
    original['terrain'][4][6:8] = [1, 1]
    original['elevations'][4][6:8] = [0, 0]
    original['elevation_textures'] = [entry for entry in original.get('elevation_textures', [])
                                      if entry['position'] not in ([6, 4], [7, 4])]
    original['conversation_pass_through'] = [[6, 4], [7, 4]]
    save_fixed_map(original, path)
    editor = VillageEditor(pygame.display.set_mode((1088, 708)), path)
    editor.brush = 'Wall'
    editor.erasing_wall = True
    editor.area_selection = ((7, 4), (7, 4))
    editor._finish_area((7, 4))
    assert editor.data['terrain'][4][7] == 0
    assert [7, 4] not in editor.data['conversation_pass_through']
    assert [6, 4] in editor.data['conversation_pass_through']
    editor._save()
    assert load_fixed_map(path)['terrain'][4][7] == 0
    editor._undo()
    assert editor.data == original


def test_arrow_keys_pan_zoomed_plan_without_editing_map():
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    editor = VillageEditor(screen)
    for _ in range(4):
        editor._adjust_zoom(1)
    original = deepcopy(editor.data)
    before = editor.grid.topleft
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0))
    assert editor.grid.left < before[0]
    assert editor.data == original and editor.area_selection is None
    editor.area_selection = ((1, 1), (2, 2))
    before = editor.grid.topleft
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0))
    assert editor.grid.topleft == before


@pytest.mark.parametrize('quarter_view', [False, True])
def test_selected_tile_moves_and_shift_extends_area(quarter_view):
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    editor = VillageEditor(screen)
    editor.quarter_view = quarter_view
    editor.brush = 'Elevation'
    editor.area_selection = ((10, 10), (10, 10))
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0))
    assert editor.area_selection == ((11, 10), (11, 10))
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN, mod=pygame.KMOD_SHIFT))
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=pygame.KMOD_SHIFT))
    assert editor.area_selection == ((11, 10), (12, 11))
    editor._adjust_area_elevation(1)
    assert editor.pending_heights
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN, mod=pygame.KMOD_SHIFT))
    assert editor.area_selection == ((11, 10), (12, 12))
    assert not editor.pending_heights and editor.pending_elevation_offset == 0
    editor.handle(pygame.event.Event(pygame.KEYUP, key=pygame.K_LSHIFT, mod=0))
    editor.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_LEFT, mod=0))
    assert editor.area_selection == ((11, 12), (11, 12))
    editor.draw()
