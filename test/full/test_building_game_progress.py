import pygame
import pytest

from game.save.save_logic import SaveData
from game.system.gameplay.dungeon.fixed_map import build_fixed_map
from game.system.renderer import DungeonRenderer


def test_progress_save_preserves_other_data_and_validates(tmp_path):
    path = tmp_path / 'save.yml'
    path.write_text('other: preserved\n', encoding='utf-8')
    save = SaveData(path)
    assert save.load_game_progress() == 1
    save.save_game_progress(3)
    assert save.load_game_progress() == 3
    assert save.load()['other'] == 'preserved'
    with pytest.raises(ValueError):
        save.save_game_progress(0)


def test_building_frame_follows_progress_and_clamps(tmp_path, monkeypatch):
    pygame.init()
    screen = pygame.display.set_mode((320, 240))
    (tmp_path / 'house.png').touch()
    monkeypatch.setattr('game.system.gameplay.dungeon.fixed_map.BUILDING_ROOT', tmp_path)
    data = {'terrain': [[0] * 5 for _ in range(5)], 'elevations': [[0] * 5 for _ in range(5)],
            'stairs': [], 'player_start': [0, 0], 'npcs': {}, 'portals': {},
            'buildings': [{'sprite': 'house.png', 'origin': [1, 1], 'size': [1, 1],
                           'anchor_tile': [1, 1], 'anchor_uv': [0.5, 1], 'width_tiles': 1}]}
    world = build_fixed_map(data)
    renderer = DungeonRenderer(screen)
    colors = [(200, 0, 0), (0, 200, 0)]
    frames = []
    for color in colors:
        frame = pygame.Surface((64, 64), pygame.SRCALPHA)
        frame.fill(color)
        frames.append(frame)
    renderer._building_images['house.png'] = frames
    renderer._building_grids['house.png'] = None
    for progress, color in [(1, colors[0]), (2, colors[1]), (5, colors[1])]:
        renderer.game_progress = progress
        image, _, _ = renderer._building_pose(world, world.buildings[0])
        assert image.get_at((image.get_width() // 2, image.get_height() // 2))[:3] == color
