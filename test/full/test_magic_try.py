"""戦闘Tryでも本編と同じ魔法入力と描画を通す。"""
import pygame

from game.system.gameplay.combat.demo import run_combat_demo
from game.system.gameplay.magic import MagicSystem


def test_combat_try_cycles_and_casts_magic_without_changing_save(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    monkeypatch.setattr('game.system.logs.tracing.configure_logging', lambda *_: None)
    class ReadOnlySave:
        def load_owned_equipment(self):
            return None
        def load_generated_weapons(self):
            return {}
        def load_equipment(self):
            return {'weapon': 'training_sword', 'shield': None, 'staff': None}
        def save_magic(self, *_):
            raise AssertionError('戦闘Tryは本編の魔法をセーブしない')
    monkeypatch.setattr('game.save.SaveData', ReadOnlySave)
    casts = []
    states = []
    original_cast = MagicSystem.cast
    def record_cast(magic, direction, battle=None):
        result = original_cast(magic, direction, battle)
        casts.append((magic.selected_id, result, magic.player_state.magic_uses[magic.selected_id]))
        states.append(magic.player_state)
        return result
    monkeypatch.setattr(MagicSystem, 'cast', record_cast)
    keys = []
    for _ in range(3):
        keys.extend((pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c),
                     pygame.event.Event(pygame.KEYUP, key=pygame.K_c)))
    keys.extend((pygame.event.Event(pygame.KEYDOWN, key=pygame.K_LSHIFT),
                 pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE),
                 pygame.event.Event(pygame.KEYUP, key=pygame.K_SPACE),
                 pygame.event.Event(pygame.KEYUP, key=pygame.K_LSHIFT)))
    class Clock:
        def tick(self, fps):
            return 1000
    monkeypatch.setattr(pygame.time, 'Clock', Clock)
    batches = iter([keys, [], [pygame.event.Event(pygame.QUIT)]])
    monkeypatch.setattr(pygame.event, 'get', lambda: next(batches, [pygame.event.Event(pygame.QUIT)]))
    run_combat_demo()
    assert casts == [('light', True, 3)]
    assert states[0].magic_uses['light'] == 2
