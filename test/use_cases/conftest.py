import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, PatternDungeonGenerator, Player
from game.system.gameplay.dungeon.spawn import enemy_spawn_range
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.exploration import Exploration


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
                           [Enemy(catalog[entry['id']]['name'], entry['id']) for entry in enemies['initial']],
                           enemy_distance=enemy_distance or enemy_spawn_range(enemies['encounter']))
        return world, settings
    return generate


@pytest.fixture
def encounter():
    world = Dungeon(9, 9)
    world.place(Player(), 3, 3)
    world.place(Enemy(), 4, 3)
    settings = load_settings('enemies.yml')['encounter']
    del settings['respawn']
    exploration = Exploration(world, 90, encounter=settings)
    exploration.battle.enemies[0].profile['prepare_cancel_probability'] = 0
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
