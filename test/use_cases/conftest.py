from game.system.gameplay.dungeon.spawn import build_encounter
import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, PatternDungeonGenerator, Player, Tile
from game.system.gameplay.dungeon.spawn import enemy_spawn_range
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.exploration import Exploration
from game.system.gameplay.dungeon.fixed_map import save_fixed_map


@pytest.fixture
def generate_floor():
    def generate(pattern=None, *, enemy_distance=None):
        settings = load_settings('setting.yml')['dungeon']
        if pattern is not None:
            settings['pattern'] = pattern
        settings['generation']['seed'] = 42
        settings['descent_generation']['seed'] = 42
        generator = PatternDungeonGenerator(settings, load_settings('dungeon_patterns.yml'))
        world = generator.generate()
        enemies = load_settings('enemies.yml')
        catalog = resolve_enemies(enemies)
        generator.populate(world, settings['player']['name'],
                           [item['name'] for item in settings['items']],
                           [Enemy(catalog[enemy_id]['name'], enemy_id) for enemy_id in load_settings('dungeons/tutorial_dungeon.yml')['defaults']['enemies']],
                           enemy_distance=enemy_distance or enemy_spawn_range(load_settings('enemy_common.yml')))
        return world, settings
    return generate


@pytest.fixture
def encounter():
    world = Dungeon(9, 9)
    world.place(Player(), 3, 3)
    world.place(Enemy(), 4, 3)
    settings = configured_encounter()
    del settings['respawn']
    exploration = Exploration(world, 90, encounter=settings)
    exploration.battle.enemies[0].profile['feint']['probability'] = 0
    return exploration


@pytest.fixture
def screen(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.display.init()
    pygame.font.init()
    try:
        yield pygame.display.set_mode((960, 720))
    finally:
        pygame.font.quit()
        pygame.display.quit()


@pytest.fixture
def village_item_and_entrance(tmp_path, monkeypatch):
    import game.main as game_main

    size = 30
    data = {
        'terrain': [[int(Tile.FLOOR)] * size for _ in range(size)],
        'elevations': [[0] * size for _ in range(size)],
        'stairs': [], 'player_start': [22, 25], 'npcs': {},
        'items': {'village_yakuso': {'item': 'heal_portion', 'position': [22, 24]}},
        'portals': {'dungeon_1': {'position': [20, 25], 'return_position': [20, 25]}},
    }
    path = tmp_path / 'village.yml'
    save_fixed_map(data, path)
    monkeypatch.setattr(game_main, 'VILLAGE_PATH', path)
    return path


def configured_encounter():
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    catalog = resolve_enemies(load_settings('enemies.yml'))
    return build_encounter(load_settings('enemy_common.yml'), defaults['spawn'], defaults['enemies'], catalog)
