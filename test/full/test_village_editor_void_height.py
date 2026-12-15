"""Voidに変更しても選択範囲の高さを保つ。"""

import pygame

from game.system.gameplay.dungeon import Tile
from game.system.gameplay.dungeon.fixed_map import load_fixed_map, save_fixed_map
from tool.village_editor import VillageEditor


def test_paint_void_preserves_each_height_and_saves(tmp_path):
    data = {'terrain': [[0] * 6 for _ in range(6)],
            'elevations': [[0] * 6 for _ in range(6)],
            'player_start': [0, 0], 'stairs': [], 'npcs': {}, 'portals': {}}
    data['elevations'][2][2:5] = [2, 4, 7]
    path = tmp_path / 'village.yml'
    save_fixed_map(data, path)
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    editor = VillageEditor(screen, path)
    editor.brush = 'Void'
    editor.texture_ids = ('void/river_stone.sprite.png',)
    editor.texture_index = 0
    editor.area_selection = ((2, 2), (4, 2))
    editor._finish_area((2, 2))
    assert editor.data['terrain'][2][2:5] == [Tile.VOID] * 3
    assert editor.data['elevations'][2][2:5] == [2, 4, 7]
    assert editor.data['textures'][2][2:5] == ['void/river_stone.sprite.png'] * 3
    editor._save()
    assert load_fixed_map(path)['elevations'][2][2:5] == [2, 4, 7]
    editor._undo()
    assert editor.data['terrain'][2][2:5] == [Tile.FLOOR] * 3
    assert editor.data['elevations'][2][2:5] == [2, 4, 7]
