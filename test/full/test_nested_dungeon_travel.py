"""村から4つのダンジョンへ往復する本編の遷移を検証する。"""

from pathlib import Path

import pygame

import game.main as game_main
from game.save import SaveData
from game.system.gameplay.dungeon.dungeon import MoveResult
from game.system.gameplay.dungeon.journey import DungeonJourney
from game.system.gameplay.exploration import Exploration


def test_main_returns_from_each_dungeon_to_its_gateway_entrance(tmp_path, monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    state = {'step': 0, 'instances': [], 'ticks': 0, 'frames': 0, 'returns': []}
    route = ([('tutorial_dungeon', n, 'down') for n in range(1, 5)]
             + [step for n in range(1, 5) for step in
                [('tutorial_dungeon', 5, f'portal_{n}'), (f'dungeon_{n}', 1, 'up')]]
             + [('tutorial_dungeon', n, 'up') for n in range(5, 0, -1)])
    settings = game_main.load_settings('setting.yml')['dungeon']
    _, village_portals = game_main._load_fixed_area('village', settings)
    entrance = next(point for point, portal in village_portals.items()
                    if portal.get('destination_dungeon') == 'tutorial_dungeon')

    class SpyJourney(DungeonJourney):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            state['instances'].append(self)

    def fake_move(self, now_ms):
        step = state['step']
        if step == 0:
            target = entrance
        elif step <= len(route):
            name, number, kind = route[step - 1]
            journey = next((item for item in state['instances'] if item.dungeon_id == name
                            and item.current == number and item.floor(number).dungeon is self.dungeon), None)
            if journey is None:
                return None
            floor = journey.floor(number)
            if kind.startswith('portal_'):
                if kind != 'portal_1':
                    state['returns'].append(self.dungeon.player_position)
                target = next(pos for pos, portal in floor.portals.items()
                              if portal['destination_dungeon'] == 'dungeon_' + kind[-1])
            else:
                if name == 'tutorial_dungeon' and number == 5 and kind == 'up':
                    state['returns'].append(self.dungeon.player_position)
                target = journey.stair_position(number, kind)
        else:
            return None
        dungeon = self.dungeon
        x, y = dungeon.player_position
        player = dungeon.actors[y][x]
        dungeon.remove_actor(player)
        dungeon.place(player, *target)
        state['step'] += 1
        return target, MoveResult(True, 'test')

    def events():
        state['frames'] += 1
        finished = state['step'] > len(route) and all(item.current is None for item in state['instances'])
        return [pygame.event.Event(pygame.QUIT)] if finished or state['frames'] > 2000 else []

    def ticks():
        state['ticks'] += 200
        return state['ticks']

    class Clock:
        def tick(self, fps):
            return 16

    save_path = Path(tmp_path) / 'save.yml'
    monkeypatch.setattr(game_main, 'SaveData', lambda: SaveData(save_path))
    monkeypatch.setattr(game_main, 'DungeonJourney', SpyJourney)
    monkeypatch.setattr(game_main, 'refresh_map_sprites', lambda: [])
    monkeypatch.setattr(game_main, 'configure_logging', lambda *_: None)
    monkeypatch.setattr(Exploration, 'take_move', fake_move)
    monkeypatch.setattr(Exploration, 'step', lambda *_: None)
    monkeypatch.setattr(game_main.DungeonRenderer, 'draw', lambda *args, **kwargs: None)
    monkeypatch.setattr(pygame.event, 'get', events)
    monkeypatch.setattr(pygame.time, 'get_ticks', ticks)
    monkeypatch.setattr(pygame.time, 'Clock', Clock)
    game_main.main()

    assert state['frames'] <= 2000 and state['step'] == len(route) + 1
    assert state['returns'] == [(5, 5), (13, 5), (5, 11), (13, 11)]
    saved = SaveData(save_path).load()
    assert saved['dungeon'] is False and saved['player_state']['map'] == 'village'
