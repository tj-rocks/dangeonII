from pathlib import Path

import pytest

from game.system.gameplay.dungeon.fixed_map import build_fixed_map, load_fixed_map
from tool.village_editor import VillageEditor


def test_editor_can_select_and_place_a_dungeon_destination():
    editor = VillageEditor.__new__(VillageEditor)
    editor.path = Path('game/value/maps/tutorial_gateway.yml')
    editor._map_paths = lambda: []
    editor.dungeon_entrance_maps = {'village'}
    editor.dungeon_entrance_id = 'dungeon_1'
    editor.portal_destination = 'dungeon:dungeon_2'
    editor.data = {'terrain': [[0] * 4 for _ in range(4)],
                   'elevations': [[0] * 4 for _ in range(4)], 'stairs': [],
                   'player_start': [0, 0], 'npcs': {}, 'portals': {}}
    editor.history = []
    assert 'dungeon:dungeon_2' in editor._portal_destinations()
    editor._place_portal((2, 2))
    portal = editor.data['portals']['portal_1']
    assert portal['destination_dungeon'] == 'dungeon_2'
    assert 'destination_map' not in portal
    build_fixed_map(editor.data)


def test_portal_cannot_target_both_map_and_dungeon():
    data = {'terrain': [[0, 0]], 'elevations': [[0, 0]], 'stairs': [],
            'player_start': [0, 0], 'npcs': {},
            'portals': {'gate': {'position': [1, 0], 'return_position': [1, 0],
                                 'destination_map': 'village', 'destination_dungeon': 'dungeon_1'}}}
    with pytest.raises(ValueError, match='both a map and a dungeon'):
        build_fixed_map(data)


def test_gateway_stair_is_walkable_without_object_conversion():
    path = Path('game/value/maps/tutorial_gateway.yml')
    data = load_fixed_map(path)
    assert not data.get('objects')
    assert data['level_stairs'][0]['kind'] == 'up'
    dungeon = build_fixed_map(data)
    assert dungeon.move_player(-1, 0).moved  # (9,14) → (8,14)
    assert dungeon.move_player(0, -1).moved
    result = dungeon.move_player(0, -1)
    assert result.moved and result.level_stair.kind == 'up'


def test_editor_places_and_removes_level_stair_as_portal():
    editor = VillageEditor.__new__(VillageEditor)
    editor.path = Path('game/value/maps/tutorial_gateway.yml')
    editor._map_paths = lambda: []
    editor.dungeon_entrance_maps = {'village'}
    editor.dungeon_entrance_id = 'dungeon_1'
    editor.portal_destination = 'level_stair:up'
    editor.data = {'terrain': [[0] * 4 for _ in range(4)],
                   'elevations': [[0] * 4 for _ in range(4)], 'stairs': [],
                   'player_start': [0, 0], 'npcs': {}, 'portals': {}}
    editor.history = []
    editor._place_portal((2, 2))
    assert editor.data['level_stairs'][0]['kind'] == 'up'
    assert not editor.data.get('objects')
    assert build_fixed_map(editor.data).level_stairs[2][2].kind == 'up'
    editor._erase_portal_at((2, 2))
    assert editor.data['level_stairs'] == []
