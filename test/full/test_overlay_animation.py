from unittest.mock import Mock

from game.system.gameplay.dungeon.fixed_map import build_fixed_map
from game.system.renderer import DungeonRenderer
from tool.village_editor import VillageEditor


def test_overlay_selection_saves_frames_and_renderer_switches_them():
    editor = VillageEditor.__new__(VillageEditor)
    editor.brush = 'Overlay'
    editor.texture_ids = (None, 'grass/a.png', 'grass/b.png')
    editor.overlay_frames = []
    editor.texture_flips = {}
    editor.overlay_settings = {'height': 0, 'opacity': 100}
    editor.overlay_shape = 'full'
    editor._select_texture(1)
    editor._select_texture(2)
    data = {'terrain': [[0]], 'elevations': [[0]], 'textures': [[None]],
            'player_start': [0, 0], 'stairs': [], 'npcs': {}, 'portals': {}}
    editor._paint_overlay(data, (0, 0, 0, 0))
    assert data['surface_overlays'][0]['frames'] == ['grass/a.png', 'grass/b.png']
    overlay = build_fixed_map(data).surface_overlays[0, 0]
    renderer = DungeonRenderer.__new__(DungeonRenderer)
    renderer.textures = Mock(now_ms=0, frame_duration_ms=200)
    renderer.config = {'surface_debug': {'enabled': False}}
    renderer.tile_height = 32
    renderer.screen = Mock()
    renderer._diamond = Mock(return_value=((0, 0), (1, 0), (1, 1), (0, 1)))
    renderer._draw_surface_overlay(0, 0, overlay)
    assert renderer.textures.draw.call_args.args[2] == 'grass/a.png'
    renderer.textures.now_ms = 200
    renderer._draw_surface_overlay(0, 0, overlay)
    assert renderer.textures.draw.call_args.args[2] == 'grass/b.png'
    editor._select_texture(1)
    assert editor.overlay_frames == ['grass/b.png']
