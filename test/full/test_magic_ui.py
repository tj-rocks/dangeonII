"""魔法の共通HUDとエフェクト表示。"""
from types import SimpleNamespace

import pygame

from game.system.configuration import load_settings
from game.system.renderer import FireExplosionEffect, MagicUI


def test_magic_ui_lights_surroundings_and_shows_persistent_barrier():
    pygame.font.init()
    ui = MagicUI(load_settings('renderer.yml'))
    screen = pygame.Surface((400, 300))
    screen.fill((30, 30, 30))
    world = SimpleNamespace(player_position=(1, 1), in_bounds=lambda x, y: True,
                            surface_height=lambda x, y: 0)
    state = SimpleNamespace(magic_uses={'light': 2})
    magic = SimpleNamespace(time_ms=1000, light_until_ms=2000, barrier_cell=(2, 1),
                            blocks=lambda x, y: (x, y) == (2, 1), last_effect=None,
                            selected_id='light', effects={'light': {'name': 'レミーラ'}},
                            player_state=state, world=world)
    renderer = SimpleNamespace(map_to_screen=lambda x, y, dungeon, height: (100 + x * 20, 100 + y * 10))
    ui.draw_exploration(screen, renderer, world, magic)
    assert screen.get_at((120, 110)).r > 30
    assert screen.get_at((140, 82)) != pygame.Color(30, 30, 30, 255)
    assert screen.get_at((390, 285)) != pygame.Color(30, 30, 30, 255)


def test_fire_explosion_appears_and_disappears():
    config = load_settings('renderer.yml')['battle']['magic_effects']['fire_explosion']
    effect = FireExplosionEffect(config)
    image = pygame.Surface((150, 150), pygame.SRCALPHA)
    effect.draw(image, (75, 90), config['duration_ms'] / 4)
    assert pygame.mask.from_surface(image).count() > 0
    image.fill((0, 0, 0, 0))
    effect.draw(image, (75, 90), config['duration_ms'])
    assert pygame.mask.from_surface(image).count() == 0


def test_fire_cells_project_in_exploration_and_battle(monkeypatch):
    pygame.font.init()
    ui = MagicUI(load_settings('renderer.yml'))
    screen = pygame.Surface((400, 300))
    world = SimpleNamespace(player_position=(1, 1), in_bounds=lambda x, y: True,
                            surface_height=lambda x, y: 0)
    cells = [(2, 1), (2, 2), (3, 1)]
    magic = SimpleNamespace(time_ms=100, light_until_ms=0, barrier_cell=None,
                            last_effect={'kind': 'fire', 'cells': cells, 'at_ms': 0},
                            selected_id='fire', effects={'fire': {'name': '火炎'}},
                            player_state=SimpleNamespace(magic_uses={'fire': 2}), world=world)
    calls = []
    monkeypatch.setattr(ui.fire_explosion, 'draw', lambda target, position, elapsed: calls.append((position, elapsed)))
    ui.draw_exploration(screen, SimpleNamespace(map_to_screen=lambda x, y, dungeon, z: (x * 10, y * 10)), world, magic)
    assert calls == [(point, 100) for point in sorted(((x * 10, y * 10) for x, y in cells), key=lambda p: p[1])]
    calls.clear()
    ui.draw_battle(screen, SimpleNamespace(map_to_screen=lambda cell: (cell[0] * 5, cell[1] * 5)), magic)
    assert calls == [(point, 100) for point in sorted(((x * 5, y * 5) for x, y in cells), key=lambda p: p[1])]
