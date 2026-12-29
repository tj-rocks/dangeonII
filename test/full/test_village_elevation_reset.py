"""村エディタで選択範囲の高さを0へ戻す。"""

from game.system.gameplay.dungeon.fixed_map import load_fixed_map
from tool.village_editor import VillageEditor


def test_reset_area_can_be_adjusted_applied_or_cancelled():
    editor = VillageEditor.__new__(VillageEditor)
    editor.data = load_fixed_map()
    editor.data['elevations'][1][1:3] = [2, 4]
    editor.area_selection = ((1, 1), (2, 1))
    editor.pending_heights = {}
    editor.pending_elevation_offset = 0
    editor.pending_elevation_reset = False
    editor.brush = 'Elevation'
    editor.history = []
    editor.texture_ids = (None,)
    editor.texture_index = 0
    editor.texture_frames = {}
    editor._reset_area_elevation()
    assert editor.pending_heights == {(1, 1): 0, (2, 1): 0}
    assert editor.data['elevations'][1][1:3] == [2, 4]
    editor._adjust_area_elevation(1)
    assert editor.pending_heights == {(1, 1): 1, (2, 1): 1}
    editor._finish_area((1, 1))
    assert editor.data['elevations'][1][1:3] == [1, 1]
    editor.area_selection = ((1, 1), (2, 1))
    editor._reset_area_elevation()
    editor._finish_area(None)
    assert editor.data['elevations'][1][1:3] == [1, 1]
    assert not editor.pending_elevation_reset
