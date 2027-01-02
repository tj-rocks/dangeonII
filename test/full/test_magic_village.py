"""村での魔法禁止と武器の収納をゲーム入口まで通して確認する。"""
import pygame
import pytest
from copy import deepcopy

import game.main as game_main
from game.save import SaveData
from game.system.gameplay.magic import MagicSystem
from game.system.gameplay.player_state import PlayerState


@pytest.mark.parametrize('map_id', ['village', 'guild', 'inn', 'item_shop', 'weapon_shop'])
def test_village_keeps_weapon_equipped_but_does_not_draw_or_cast(monkeypatch, tmp_path, map_id):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    save = SaveData(tmp_path / 'save.yml')
    monkeypatch.setattr(game_main, 'SaveData', lambda: save)
    monkeypatch.setattr(game_main, 'refresh_map_sprites', lambda: [])
    monkeypatch.setattr(game_main, 'configure_logging', lambda *_: None)
    original_settings = game_main.load_settings
    settings = deepcopy(original_settings('setting.yml'))
    settings['start_map'] = map_id
    monkeypatch.setattr(game_main, 'load_settings', lambda name: settings if name == 'setting.yml' else original_settings(name))
    visible = []
    original_equipment = game_main.DungeonRenderer.set_equipment
    def record_equipment(renderer, weapon, shield, staff=None, weapon_definition=None):
        visible.append((weapon, shield, staff))
        return original_equipment(renderer, weapon, shield, staff, weapon_definition)
    monkeypatch.setattr(game_main.DungeonRenderer, 'set_equipment', record_equipment)
    equipped = []
    original_magic_init = MagicSystem.__init__
    def record_magic_init(magic, world, player_state):
        equipped.append(player_state.weapon_id)
        original_magic_init(magic, world, player_state)
    monkeypatch.setattr(MagicSystem, '__init__', record_magic_init)
    monkeypatch.setattr(MagicSystem, 'cast', lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError('村では魔法を発動してはいけない')))
    messages = []
    monkeypatch.setattr(game_main.Notification, 'notify', lambda self, message, *args, **kwargs: messages.append(message))
    events = iter([[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_LSHIFT),
                    pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE),
                    pygame.event.Event(pygame.KEYUP, key=pygame.K_SPACE),
                    pygame.event.Event(pygame.KEYUP, key=pygame.K_LSHIFT)],
                   [pygame.event.Event(pygame.QUIT)]])
    monkeypatch.setattr(pygame.event, 'get', lambda: next(events, [pygame.event.Event(pygame.QUIT)]))
    game_main.main()
    assert visible and visible[0][0] is None
    assert equipped == ['training_sword']
    assert 'ここでは魔法を使えません' in messages
    assert save.load_magic() is None


def test_magic_works_and_saves_outside_village_without_enemies(monkeypatch, tmp_path):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    save = SaveData(tmp_path / 'save.yml')
    player = PlayerState.create()
    player.selected_magic = 'light'
    save.save_magic(player)
    monkeypatch.setattr(game_main, 'SaveData', lambda: save)
    monkeypatch.setattr(game_main, 'refresh_map_sprites', lambda: [])
    monkeypatch.setattr(game_main, 'configure_logging', lambda *_: None)
    original_settings = game_main.load_settings
    settings = deepcopy(original_settings('setting.yml'))
    settings['start_map'] = 'tutorial_gateway'
    monkeypatch.setattr(game_main, 'load_settings', lambda name: settings if name == 'setting.yml' else original_settings(name))
    ticks = [0]
    calls = [0]
    def events():
        calls[0] += 1
        if calls[0] == 1:
            return [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_LSHIFT),
                    pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE),
                    pygame.event.Event(pygame.KEYUP, key=pygame.K_SPACE),
                    pygame.event.Event(pygame.KEYUP, key=pygame.K_LSHIFT)]
        if calls[0] == 2:
            # 構え・ための途中ではまだ消費・保存されない。
            assert save.load_magic()['uses']['light'] == 3
            ticks[0] += 1000
            return []
        return [pygame.event.Event(pygame.QUIT)]
    monkeypatch.setattr(pygame.time, 'get_ticks', lambda: ticks[0])
    monkeypatch.setattr(pygame.event, 'get', events)
    game_main.main()
    assert save.load_magic()['uses']['light'] == 2
