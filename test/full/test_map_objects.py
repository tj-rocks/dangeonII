"""assets/texture/exterior の画像を、1マスの飾りとして固定マップへ置く。"""

import os

import pytest

from game.system.gameplay.dungeon.fixed_map import OBJECT_ROOT, build_fixed_map, load_fixed_map
from tool.village_editor import VillageEditor

SPRITE = 'まき置.sprite.png'


def _map():
    data = load_fixed_map()
    data['objects'] = []  # 実マップに置かれた飾りに依存しない
    return data


def _free_cell(data):
    """主人公の開始位置の右に、通れる隣り合う2マスを探す。"""
    sx, sy = data['player_start']
    world = build_fixed_map(data)
    for dx in (1, -1):
        if world.can_step(sx, sy, sx + dx, sy) and world.can_step(sx + dx, sy, sx + 2 * dx, sy):
            return sx + dx, sy, dx
    pytest.skip('開始位置の横に連続した通路がない')


def test_object_blocks_the_cell_and_is_listed():
    assert (OBJECT_ROOT / SPRITE).is_file()
    data = _map()
    x, y, dx = _free_cell(data)
    data['objects'] = [{'sprite': SPRITE, 'position': [x, y]}]
    world = build_fixed_map(data)
    sx, sy = data['player_start']
    assert [(o.sprite, o.position) for o in world.map_objects] == [(SPRITE, (x, y))]
    assert not world.can_step(sx, sy, x, y)


@pytest.mark.parametrize('entry', [
    {'sprite': 'missing.sprite.png', 'position': [1, 1]},
    {'sprite': '../exterior/' + SPRITE, 'position': [1, 1]},
    {'sprite': SPRITE, 'position': [-1, 0]},
])
def test_invalid_object_is_rejected(entry):
    data = _map()
    data['objects'] = [entry]
    with pytest.raises(ValueError):
        build_fixed_map(data)


def test_objects_cannot_stack_or_cover_the_player_start():
    data = _map()
    x, y, _ = _free_cell(data)
    data['objects'] = [{'sprite': SPRITE, 'position': [x, y]}] * 2
    with pytest.raises(ValueError):
        build_fixed_map(data)
    data['objects'] = [{'sprite': SPRITE, 'position': data['player_start']}]
    with pytest.raises(ValueError):
        build_fixed_map(data)


def test_object_is_drawn_standing_on_its_cell():
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    import pygame
    from game.system.renderer import DungeonRenderer
    pygame.init()
    data = _map()
    x, y, _ = _free_cell(data)
    data['objects'] = [{'sprite': SPRITE, 'position': [x, y]}]
    world = build_fixed_map(data)
    renderer = DungeonRenderer(pygame.display.set_mode((960, 640)))
    image, rect = renderer._object_pose(world, world.map_objects[0])
    cx, cy = renderer.map_to_screen(x, y, world, world.floor_height(x, y))
    assert rect.collidepoint(cx, cy) and rect.bottom >= cy and image.get_size() == rect.size


def test_editor_places_replaces_and_erases_objects():
    editor = VillageEditor.__new__(VillageEditor)
    editor.data = _map()
    x, y, _ = _free_cell(editor.data)
    editor.history = []
    editor.texture_ids = (SPRITE,)
    editor.texture_index = 0
    editor.quarter_surface = None
    editor.object_flip = False
    editor._place_object((x, y))
    editor._place_object((x, y))
    assert editor.data['objects'] == [{'sprite': SPRITE, 'position': [x, y]}]
    editor.object_flip = True
    editor._place_object((x, y))
    assert editor.data['objects'] == [{'sprite': SPRITE, 'position': [x, y], 'flip_x': True}]
    editor._erase_object((x, y))
    assert editor.data['objects'] == []
    before = len(editor.history)
    editor._erase_object((x, y))
    assert len(editor.history) == before


def test_flipped_object_is_saved_validated_and_mirrored():
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    import pygame
    from game.system.renderer import DungeonRenderer
    pygame.init()
    data = _map()
    x, y, _ = _free_cell(data)
    data['objects'] = [{'sprite': SPRITE, 'position': [x, y], 'flip_x': 'yes'}]
    with pytest.raises(ValueError):
        build_fixed_map(data)
    data['objects'] = [{'sprite': SPRITE, 'position': [x, y], 'flip_x': True}]
    world = build_fixed_map(data)
    assert world.map_objects[0].flip_x
    renderer = DungeonRenderer(pygame.display.set_mode((960, 640)))
    flipped, _ = renderer._object_pose(world, world.map_objects[0])
    data['objects'][0]['flip_x'] = False
    plain, _ = renderer._object_pose(build_fixed_map(data), build_fixed_map(data).map_objects[0])
    assert pygame.image.tobytes(flipped, 'RGBA') == pygame.image.tobytes(pygame.transform.flip(plain, True, False), 'RGBA')
