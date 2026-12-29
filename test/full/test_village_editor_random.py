"""ランダム配置は各マスの向きを固定してマップに保存する。"""

from unittest.mock import patch

from game.system.gameplay.dungeon.fixed_map import build_fixed_map, load_fixed_map, save_fixed_map
from tool.village_editor import VillageEditor


def test_random_texture_flips_are_saved_per_tile(tmp_path):
    data = load_fixed_map()
    editor = VillageEditor.__new__(VillageEditor)
    editor.brush = 'Floor'
    editor.texture_flips = {'Floor': 'random'}
    editor.texture_ids = ('floor/glass1.sprite.png',)
    editor.texture_index = 0
    editor.texture_frames = {'floor/glass1.sprite.png': (None,)}
    with patch('tool.village_editor.choice', side_effect=[None, 'horizontal', 'vertical']):
        editor._paint_ground(data, (21, 24, 23, 24))
    path = tmp_path / 'map.yml'
    save_fixed_map(data, path)
    saved = load_fixed_map(path)
    assert saved['textures'][24][21:24] == [
        'floor/glass1.sprite.png', 'horizontal:floor/glass1.sprite.png',
        'vertical:floor/glass1.sprite.png',
    ]
    for _ in range(2):
        world = build_fixed_map(saved)
        assert [world.floor_textures[x, 24] for x in range(21, 24)] == saved['textures'][24][21:24]
