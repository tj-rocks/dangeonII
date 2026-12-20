from unittest.mock import patch

import pygame
import pytest

from game.system.gameplay.dungeon.fixed_map import build_fixed_map, parse_texture_ref, side_texture_ref
from game.system.renderer import DungeonRenderer, TexturePalette
from tool.village_editor import VillageEditor


def test_wall_placement_draws_each_frame_once_and_saves_the_result():
    editor = VillageEditor.__new__(VillageEditor)
    editor.brush = 'Wall'
    editor.texture_flips = {'Wall': 'horizontal'}
    editor.texture_ids = ('stone.png',)
    editor.texture_index = 0
    editor.texture_frames = {'stone.png': (None,) * 4}
    editor.texture_frame_weights = {4: [50, 25, 15, 10]}
    data = {'terrain': [[0, 0]], 'elevations': [[0, 0]], 'textures': [[None, None]],
            'player_start': [0, 0], 'stairs': [], 'npcs': {}, 'portals': {}}
    with patch('tool.village_editor.choices', side_effect=[[0], [2]]) as draw:
        editor._paint_ground(data, (0, 0, 1, 0))
    assert data['textures'][0] == ['frame=0:horizontal:stone.png', 'frame=2:horizontal:stone.png']
    assert draw.call_count == 2
    assert draw.call_args.kwargs['weights'] == [50, 25, 15, 10]
    assert parse_texture_ref(data['textures'][0][1]) == ('stone.png', 'horizontal', 2)
    # The map validator and world preserve the chosen frame without rerolling.
    data['terrain'][0][0] = 0
    data['textures'][0][0] = None
    assert build_fixed_map(data).wall_textures[1, 0] == 'frame=2:horizontal:stone.png'


def test_saved_frames_stay_fixed_but_overlay_keeps_animating():
    palette = TexturePalette({kind: [] for kind in TexturePalette.KINDS}, '.', 20, 100)
    frames = tuple(pygame.Surface((2, 2)) for _ in range(2))
    frames[0].fill('red')
    frames[1].fill('blue')
    palette.fixed_images['stone.png'] = frames
    points = [(0, 0), (3, 0), (3, 3), (0, 3)]
    target = pygame.Surface((4, 4))
    palette.now_ms = 100
    palette.draw(target, 'fixed_wall', 'frame=0:stone.png', points)
    assert target.get_at((1, 1))[:3] == (255, 0, 0)
    palette.draw(target, 'fixed_overlay', 'stone.png', points)
    assert target.get_at((1, 1))[:3] == (0, 0, 255)
    with pytest.raises(ValueError, match='範囲外'):
        palette.draw(target, 'fixed_wall', 'frame=2:stone.png', points)


def test_frame_weights_require_valid_configuration():
    assert VillageEditor._validate_texture_frame_choice(
        {'default': 'uniform', 'weights_by_frame_count': {4: [50, 25, 15, 10]}})[4][0] == 50
    with pytest.raises(ValueError):
        VillageEditor._validate_texture_frame_choice(
            {'default': 'uniform', 'weights_by_frame_count': {4: [1, 2]}})


def test_riser_segments_use_stable_weighted_frames():
    from unittest.mock import Mock

    editor = VillageEditor.__new__(VillageEditor)
    editor.texture_frames = {'stone.png': (None,) * 4}
    editor.texture_frame_weights = {4: [50, 25, 15, 10]}
    with patch('tool.village_editor.getrandbits', return_value=9):
        reference = editor._with_side_frames('frame=2:horizontal:stone.png')
    assert editor._with_side_frames(reference) == reference
    assert parse_texture_ref(reference) == ('stone.png', 'horizontal', 2)
    first = [side_texture_ref(reference, i) for i in range(8)]
    assert first == [side_texture_ref(reference, i) for i in range(8)]
    assert len(set(first)) > 1
    data = {'terrain': [[0]], 'elevations': [[4]], 'textures': [[reference]],
            'player_start': [0, 0], 'stairs': [], 'npcs': {}, 'portals': {}}
    assert build_fixed_map(data).floor_textures[0, 0] == reference
    renderer = DungeonRenderer.__new__(DungeonRenderer)
    renderer.screen = pygame.Surface((50, 50))
    renderer.tile_height = 10
    renderer.colors = {'platform_side_left': (0, 0, 0)}
    renderer.config = {'surface_debug': {'enabled': False},
                       'elevation_style': {'side_texture_brightness': 1}}
    renderer._diamond = Mock(return_value=((10, 0), (20, 10), (10, 20), (0, 10)))
    renderer._surface_color = Mock(side_effect=lambda kind, color: color)
    renderer.textures = Mock()
    renderer._draw_riser(10, 10, 'south', 25, ('fixed_floor', reference))
    assert [call.args[2] for call in renderer.textures.draw.call_args_list] == first[:3]


def test_reroll_updates_existing_map_textures_and_preserves_overlay_and_undo():
    from copy import deepcopy

    editor = VillageEditor.__new__(VillageEditor)
    editor.texture_frame_weights = {4: [10, 20, 30, 40]}
    editor.history = []
    editor.data = {
        'terrain': [[0, 1, 0]], 'elevations': [[4, 0, 0]],
        'textures': [['frame=0:horizontal:stone.png', 'frame=0:stone.png', None]],
        'player_start': [0, 0], 'npcs': {}, 'portals': {},
        'stairs': [{'position': [2, 0], 'up': 'N', 'base_height': 0, 'texture': 'stone.png'}],
        'elevation_textures': [{'position': [0, 0], 'texture': 'stone.png'}],
        'pillar_texture': 'vertical:stone.png',
        'surface_overlays': [{'position': [0, 0], 'texture': 'stone.png', 'height': 0, 'opacity': 100}],
    }
    original = deepcopy(editor.data)
    with patch('tool.village_editor.load_texture_sprite', return_value=(None,) * 4), \
            patch('tool.village_editor.choices', side_effect=[[1], [2], [3], [1], [2]]) as draw, \
            patch('tool.village_editor.getrandbits', side_effect=[10, 20]):
        assert editor._reroll_map_textures() == (5, 0)
    assert draw.call_count == 5
    assert all(call.kwargs['weights'] == [10, 20, 30, 40] for call in draw.call_args_list)
    assert parse_texture_ref(editor.data['textures'][0][0]) == ('stone.png', 'horizontal', 1)
    assert parse_texture_ref(editor.data['textures'][0][1]) == ('stone.png', None, 2)
    assert parse_texture_ref(editor.data['stairs'][0]['texture'])[2] == 3
    assert editor.data['textures'][0][0].startswith('side=10,10,20,30,40:')
    assert editor.data['elevation_textures'][0]['texture'].startswith('side=20,10,20,30,40:')
    assert editor.data['surface_overlays'] == original['surface_overlays']
    assert editor.history == [original]


def test_reroll_selection_does_not_change_outside_or_shared_pillar():
    from copy import deepcopy

    editor = VillageEditor.__new__(VillageEditor)
    editor.texture_frame_weights = {4: [50, 25, 15, 10]}
    editor.history = []
    editor.data = {
        'terrain': [[0, 1, 0]], 'elevations': [[2, 0, 0]],
        'textures': [['frame=0:a.png', 'frame=0:a.png', 'frame=0:a.png']],
        'player_start': [0, 0], 'npcs': {}, 'portals': {}, 'stairs': [],
        'elevation_textures': [{'position': [0, 0], 'texture': 'frame=0:a.png'},
                               {'position': [2, 0], 'texture': 'frame=0:a.png'}],
        'pillar_texture': 'frame=0:a.png',
        'surface_overlays': [{'position': [0, 0], 'texture': 'a.png', 'height': 0, 'opacity': 100}],
    }
    original = deepcopy(editor.data)
    with patch('tool.village_editor.load_texture_sprite', return_value=(None,) * 4), \
            patch('tool.village_editor.choices', return_value=[2]), \
            patch('tool.village_editor.getrandbits', return_value=5):
        assert editor._reroll_map_textures((0, 0, 1, 0)) == (3, 0)
    assert parse_texture_ref(editor.data['textures'][0][0])[2] == 2
    assert parse_texture_ref(editor.data['textures'][0][1])[2] == 2
    assert editor.data['textures'][0][2] == original['textures'][0][2]
    assert editor.data['elevation_textures'][1] == original['elevation_textures'][1]
    assert editor.data['pillar_texture'] == original['pillar_texture']
    assert editor.data['surface_overlays'] == original['surface_overlays']
    assert editor.history == [original]


@pytest.mark.parametrize('brush', ['Floor', 'Elevation'])
def test_reload_button_uses_selection_without_dismissing_it(brush):
    pygame.init()
    editor = VillageEditor(pygame.display.set_mode((1088, 708)))
    editor.brush = brush
    editor.area_selection = ((3, 4), (1, 2))
    editor.area_dragging = False
    with patch('tool.village_editor.export_texture_sprites'), \
            patch.object(editor, '_reroll_map_textures', return_value=(2, 0)) as reroll:
        editor.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=editor.reload_button.center))
    reroll.assert_called_once_with((1, 2, 3, 4))
    assert editor.area_selection == ((3, 4), (1, 2))
    assert 'selection' in editor.status
