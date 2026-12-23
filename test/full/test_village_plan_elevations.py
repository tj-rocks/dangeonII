"""平面図の高さを連続領域ごとにまとめる。"""

import pygame

from tool.village_editor import VillageEditor


def test_regions_and_boundaries_include_void_stairs_and_pending_heights():
    editor = VillageEditor.__new__(VillageEditor)
    editor.data = {'terrain': [[0, 0, 2, 1], [0, 0, 2, 0]],
                   'elevations': [[0, 0, 2, 0], [0, 2, 2, 0]]}
    editor.pending_heights = {(1, 1): 0}
    editor.brush = 'Elevation'
    regions, boundaries = editor._plan_elevation_regions({}, {})
    groups = {(height, frozenset(cells)) for height, cells in regions}
    assert groups == {(0, frozenset({(0, 0), (1, 0), (0, 1), (1, 1)})),
                      (2, frozenset({(2, 0), (2, 1)})),
                      (0, frozenset({(3, 1)}))}
    assert set(boundaries) == {(1, 0, 'east'), (1, 1, 'east'), (2, 1, 'east')}
    editor.pending_heights = {}
    stairs = {(0, 1): {'base_height': 1}}
    regions, boundaries = editor._plan_elevation_regions(stairs, {})
    assert any(height == 3 and cells == [(0, 1)] for height, cells in regions)
    editor.brush = 'Overlay'
    regions, _ = editor._plan_elevation_regions(stairs, {(2, 0): {'height': 1}})
    assert any(height == 3 and cells == [(2, 0)] for height, cells in regions)


def test_plan_draws_with_grouped_elevation_labels():
    pygame.init()
    screen = pygame.display.set_mode((1088, 708))
    editor = VillageEditor(screen)
    editor.draw()
    editor.quarter_view = True
    editor.draw()


def test_plan_cache_rebuilds_after_map_and_zoom_change(monkeypatch):
    pygame.init()
    monkeypatch.setattr(pygame.time, 'get_ticks', lambda: 0)
    screen = pygame.display.set_mode((1088, 708))
    editor = VillageEditor(screen)
    original = editor._plan_elevation_regions
    calls = []

    def regions(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(editor, '_plan_elevation_regions', regions)
    editor.draw()
    editor.draw()
    assert len(calls) == 1
    editor.data['elevations'][0][0] += 1
    editor.draw()
    assert len(calls) == 2
    editor.view_zoom = 2
    editor._update_grid()
    editor.draw()
    assert len(calls) == 3


def test_quarter_preview_reuses_world_until_map_changes(monkeypatch):
    import tool.village_editor as module

    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)))
    original = module.build_fixed_map
    calls = []

    def build(data):
        calls.append(1)
        return original(data)

    monkeypatch.setattr(module, 'build_fixed_map', build)
    editor._quarter_preview()
    pick = editor.quarter_pick
    editor._quarter_preview()
    assert len(calls) == 1
    assert editor.quarter_pick is pick
    editor._set_quarter_center(10, 10)
    editor._quarter_preview()
    assert editor.quarter_pick is not pick
    editor.data['show_floor_grid'] = not editor.data.get('show_floor_grid', True)
    editor._quarter_preview()
    assert len(calls) == 2
