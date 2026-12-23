from copy import deepcopy

import pygame
import pytest

from game.system.gameplay.dungeon.fixed_map import build_fixed_map, save_fixed_map, load_fixed_map
from tool.village_editor import VillageEditor


def map_data():
    return {'terrain': [[0] * 6 for _ in range(4)], 'elevations': [[0] * 6 for _ in range(4)],
            'stairs': [], 'player_start': [0, 1], 'npcs': {}, 'portals': {},
            'buildings': [{'origin': [2, 1], 'size': [3, 2], 'anchor_tile': [4, 2],
                           'anchor_uv': [0.5, 1], 'width_tiles': 3, 'sprite': 'house.png'}]}


def test_buildings_are_walkable_and_foundations_control_height_and_passage(tmp_path):
    data = map_data()
    world = build_fixed_map(data)
    assert world.can_step(1, 1, 2, 1)
    data['building_foundations'] = [
        {'position': [2, 1], 'kind': 'stair', 'height': 0, 'up': 'E'},
        {'position': [3, 1], 'kind': 'entrance', 'height': 2},
        {'position': [4, 1], 'kind': 'normal', 'height': 2},
    ]
    path = tmp_path / 'map.yml'
    save_fixed_map(data, path)
    world = build_fixed_map(load_fixed_map(path))
    assert world.can_step(1, 1, 2, 1)
    assert world.can_step(2, 1, 3, 1)
    assert not world.can_step(3, 1, 4, 1)
    assert not world.can_step(2, 2, 2, 1)
    assert world.surface_height(1.75, 1) == 0.25
    assert world.surface_height(2.25, 1) == 0.75
    assert world.surface_height(3, 1) == 1
    assert data['elevations'][1][3] == 0

    data['portals'] = {'door': {'position': [3, 1], 'return_position': [3, 1], 'destination_map': 'shop'}}
    assert build_fixed_map(data).can_step(2, 1, 3, 1)


def test_village_guild_builder_cells_block_walls_and_leave_door_open():
    from game.system.gameplay.dungeon.fixed_map import VILLAGE_PATH

    world = build_fixed_map(load_fixed_map(VILLAGE_PATH))
    assert (54, 16) not in world.building_foundations
    assert world._building_blocks((54, 16))
    assert not world.can_step(54, 19, 54, 18)
    assert not world.can_step(54, 19, 53, 19)
    assert world.can_step(55, 19, 55, 18)
    assert world.can_step(54, 19, 55, 19)


def test_guild_courtyard_is_drawn_in_front_of_its_recessed_walls():
    from game.system.gameplay.dungeon.fixed_map import BUILDING_ROOT, VILLAGE_PATH
    from game.system.renderer import DungeonRenderer
    from game.system.texture_sprite import load_building_grid

    world = build_fixed_map(load_fixed_map(VILLAGE_PATH))
    building = next(item for item in world.buildings if item.sprite == 'ぎるど.sprite.png')
    grid = load_building_grid(BUILDING_ROOT / building.sprite)
    in_front = DungeonRenderer._actor_in_front_of_building
    assert in_front(building, grid, (54, 19))
    assert in_front(building, grid, (55, 19))
    assert not in_front(building, grid, (49, 13))


def test_foundation_rejects_outside_duplicate_and_invalid_stairs():
    data = map_data()
    for entries in ([{'position': [1, 1], 'kind': 'normal', 'height': 1}],
                    [{'position': [2, 1], 'kind': 'stair', 'height': 1, 'up': 'E'}],
                    [{'position': [2, 1], 'kind': 'normal', 'height': 0}] * 2):
        candidate = deepcopy(data)
        candidate['building_foundations'] = entries
        with pytest.raises(ValueError):
            build_fixed_map(candidate)


def test_editor_foundations_are_restricted_to_buildings_and_undoable(tmp_path):
    path = tmp_path / 'map.yml'
    save_fixed_map(map_data(), path)
    pygame.init()
    try:
        editor = VillageEditor(pygame.display.set_mode((1088, 708)), path)
        button = next(rect for name, rect in editor._tools() if name == 'Foundation')
        editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=button.center))
        assert editor.brush == 'Foundation'
        editor._paint((1, 1))
        assert not editor.data.get('building_foundations')
        editor._paint((2, 1))
        assert editor.data['building_foundations'] == [{'position': [2, 1], 'kind': 'normal', 'height': 0}]
        assert not build_fixed_map(editor.data).can_step(1, 1, 2, 1)
        editor._undo()
        assert not editor.data.get('building_foundations')
    finally:
        pygame.quit()


def test_cut_paste_moves_foundations_with_building(tmp_path):
    data = map_data()
    data['building_foundations'] = [{'position': [2, 1], 'kind': 'normal', 'height': 1}]
    path = tmp_path / 'map.yml'
    save_fixed_map(data, path)
    pygame.init()
    try:
        editor = VillageEditor(pygame.display.set_mode((1088, 708)), path)
        editor._select_cut_area((2, 1, 4, 2))
        editor._paste_cut_area((3, 2))
        assert editor.data['buildings'][0]['origin'] == [3, 2]
        assert editor.data['building_foundations'][0]['position'] == [3, 2]
        assert build_fixed_map(editor.data).building_foundations[3, 2].height == 1
        editor._undo()
        assert editor.data['building_foundations'][0]['position'] == [2, 1]
    finally:
        pygame.quit()
