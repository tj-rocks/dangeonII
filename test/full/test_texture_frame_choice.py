from unittest.mock import patch

import pygame
import pytest

from game.system.gameplay.dungeon.fixed_map import build_fixed_map, parse_texture_ref, side_texture_ref
from game.system.configuration import load_settings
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


@pytest.mark.parametrize('kind', ['floor', 'corridor', 'wall_upper', 'wall_lower', 'stairs'])
@pytest.mark.parametrize('mode', ['first', 'animate'])
def test_generated_terrain_playback_mode(kind, mode):
    playback = {name: 'first' for name in TexturePalette.KINDS}
    playback[kind] = mode
    palette = TexturePalette({name: [] for name in TexturePalette.KINDS}, '.', 20, 100, playback=playback)
    frames = tuple(pygame.Surface((2, 2)) for _ in range(2))
    frames[0].fill('red')
    frames[1].fill('blue')
    palette.images[kind] = [frames]
    points = [(0, 0), (3, 0), (3, 3), (0, 3)]
    target = pygame.Surface((4, 4))
    for now in (0, 100, 200):
        palette.now_ms = now
        for index in (0, 1):
            palette.draw(target, kind, index, points)
            expected = (0, 0, 255) if mode == 'animate' and now == 100 else (255, 0, 0)
            assert target.get_at((1, 1))[:3] == expected


def test_generated_terrain_invalid_playback_is_rejected():
    playback = {name: 'first' for name in TexturePalette.KINDS}
    playback['floor'] = 'invalid'
    with pytest.raises(ValueError, match='texture_playback'):
        TexturePalette({name: [] for name in TexturePalette.KINDS}, '.', 20, 100, playback=playback)


@pytest.mark.parametrize(('mode', 'expected'), [('first', (255, 0, 0)), ('animate', (0, 0, 255))])
def test_generated_pillar_playback_mode(mode, expected):
    renderer = DungeonRenderer.__new__(DungeonRenderer)
    renderer.config = load_settings('renderer.yml')
    textures = {kind: [] for kind in TexturePalette.KINDS}
    textures['pillar'] = ['assets/texture/dungeon/stone/stone_wall1.sprite.png']
    renderer.set_dungeon_textures(textures, playback={'pillar': mode})
    frames = tuple(pygame.Surface((2, 2)) for _ in range(2))
    frames[0].fill('red')
    frames[1].fill('blue')
    renderer.textures.fixed_images['dungeon/stone/stone_wall1.sprite.png'] = frames
    renderer.textures.now_ms = renderer.textures.frame_duration_ms
    target = pygame.Surface((4, 4))
    renderer.textures.draw(target, 'fixed_pillar', renderer.config['wall_corner_post']['texture'],
                           [(0, 0), (3, 0), (3, 3), (0, 3)])
    assert target.get_at((1, 1))[:3] == expected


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


def test_wall_texture_repeat_uses_each_image_more_than_once():
    palette = TexturePalette({kind: [] for kind in TexturePalette.KINDS}, '.', 20, 100)
    image = pygame.Surface((2, 2))
    image.set_at((0, 0), 'red')
    image.set_at((1, 0), 'green')
    image.set_at((0, 1), 'blue')
    image.set_at((1, 1), 'white')
    palette.fixed_images['repeat.png'] = (image,)
    target = pygame.Surface((9, 9))
    points = [(0, 0), (8, 0), (8, 8), (0, 8)]
    palette.draw(target, 'fixed_wall', 'repeat.png', points, repeat=(2, 2))
    assert target.get_at((1, 1)) == target.get_at((5, 1)) == target.get_at((1, 5))
    assert target.get_at((1, 1)) != target.get_at((3, 1))
    palette.draw(target, 'fixed_wall', 'repeat.png', points, repeat=(1, 1))
    assert target.get_at((1, 1)) != target.get_at((5, 1))
    with pytest.raises(ValueError, match='繰り返し回数'):
        palette.draw(target, 'fixed_wall', 'repeat.png', points, repeat=(0, 1))


def _two_frame_palette(mode, frame_weights=None):
    playback = {name: 'first' for name in TexturePalette.KINDS}
    playback['floor'] = mode
    palette = TexturePalette({name: [] for name in TexturePalette.KINDS}, '.', 64, 100,
                             playback=playback, frame_weights=frame_weights)
    frames = tuple(pygame.Surface((2, 2)) for _ in range(2))
    frames[0].fill('red')
    frames[1].fill('blue')
    palette.images['floor'] = [frames]
    return palette


def _drawn_frame(palette, index):
    target = pygame.Surface((4, 4))
    palette.draw(target, 'floor', index, [(0, 0), (3, 0), (3, 3), (0, 3)])
    return 0 if target.get_at((1, 1))[:3] == (255, 0, 0) else 1


def test_alternate_places_frames_in_a_checkerboard_by_tile():
    from game.system.renderer import TextureCell
    palette = _two_frame_palette('alternate')
    grid = [[_drawn_frame(palette, TextureCell(x, y)) for x in range(4)] for y in range(4)]
    assert grid == [[(x + y) % 2 for x in range(4)] for y in range(4)]


def test_random_is_fixed_per_tile_mixes_frames_and_uses_shared_weights():
    from game.system.renderer import TextureCell
    palette = _two_frame_palette('random')
    first = [[_drawn_frame(palette, TextureCell(x, y)) for x in range(12)] for y in range(12)]
    again = [[_drawn_frame(palette, TextureCell(x, y)) for x in range(12)] for y in range(12)]
    assert first == again  # 描き直しても同じマスは同じコマ
    assert {value for row in first for value in row} == {0, 1}
    assert first != [[(x + y) % 2 for x in range(12)] for y in range(12)]  # 市松とは違う並び
    # 村の配置と同じ重みの仕組み: 重みを片寄らせると、そのコマだけになる
    weighted = _two_frame_palette('random', frame_weights={2: [1, 0]})
    assert {_drawn_frame(weighted, TextureCell(x, y)) for x in range(8) for y in range(8)} == {0}


def test_pillar_only_accepts_first_or_animate():
    renderer = DungeonRenderer.__new__(DungeonRenderer)
    renderer.config = {'texture_playback': {name: 'first' for name in (*TexturePalette.KINDS, 'pillar')},
                       'textures': {}, 'wall_corner_post': {}, 'texture_cache_size': 4,
                       'texture_frame_duration_ms': 100,
                       'texture_frame_choice': {'default': 'uniform', 'weights_by_frame_count': {}}}
    textures = {name: [] for name in (*TexturePalette.KINDS, 'pillar')}
    with pytest.raises(ValueError, match='柱'):
        renderer.set_dungeon_textures(textures, playback={'pillar': 'random'})
    renderer.set_dungeon_textures(textures, playback={'floor': 'random', 'wall_upper': 'alternate'})
    assert renderer.textures.playback['floor'] == 'random'


def test_wall_base_texture_is_optional_and_paints_the_wall_support():
    from game.system.renderer import DungeonRenderer, TextureCell
    renderer = DungeonRenderer(pygame.Surface((400, 400)))
    names = ('floor', 'corridor', 'wall_upper', 'wall_lower', 'stairs', 'pillar')
    renderer.set_dungeon_textures({name: [] for name in names})  # 壁の土台の指定が無くても読み込める
    assert renderer.textures.images['wall_base'] == []
    frame = pygame.Surface((2, 2))
    frame.fill((255, 0, 0))
    renderer.textures.images['wall_base'] = [(frame,)]
    renderer.screen.fill((0, 0, 0))
    renderer._draw_wall_face(200, 100, 'north', 0, -1, support_depths=(2, 2), texture_index=TextureCell(0, 0))
    # 壁の足元から下へ伸びる土台の面だけが、指定した素材の色になる
    assert renderer.screen.get_at((216, 140))[:3] == (255, 0, 0)
