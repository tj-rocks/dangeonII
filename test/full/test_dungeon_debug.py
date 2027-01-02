"""ダンジョン確認画面の階層切替と本編データの表示。"""
import pygame

from game.system.gameplay.dungeon import Enemy
from tool.dungeon_debug import DungeonDebug


def test_debug_generates_only_selected_floor_and_shows_actual_contents(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    try:
        debug = DungeonDebug(pygame.display.set_mode((1280, 800)))
        debug.index = next(i for i, path in enumerate(debug.paths) if path.stem == 'tutorial_dungeon')
        debug.floor_number = 1
        debug.seed = 7
        debug.load_floor()
        assert not debug.error and set(debug.journey._floors) == {1}
        assert any(isinstance(actor, Enemy) for row in debug.floor.dungeon.actors for actor in row)
        assert any(item is not None for row in debug.floor.dungeon.items for item in row)
        debug.draw()
        debug.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_n))
        assert debug.floor_number == 2 and set(debug.journey._floors) == {2}
        debug.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b))
        assert debug.floor_number == 1 and set(debug.journey._floors) == {1}
        debug.floor_number = 5
        debug.load_floor()
        assert not debug.error and debug.floor.fixed and set(debug.journey._floors) == {5}
        debug.draw()
    finally:
        pygame.quit()
