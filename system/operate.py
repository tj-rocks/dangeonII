"""Pygameのキー入力をダンジョンの移動に変換する。"""

import pygame

from system.dungeon import Dungeon, MoveResult
from system.logs.tracing import logger, trace_class
from dataclasses import dataclass
from system.configuration import load_settings


@dataclass(frozen=True)
class OperateSettings:
    move_up: int
    move_down: int
    move_left: int
    move_right: int
    quit: int

    @classmethod
    def load(cls):
        return cls.from_dict(load_settings("operate.yml"))

    @classmethod
    def from_dict(cls, data):
        actions = ("move_up", "move_down", "move_left", "move_right", "quit")
        try:
            bindings = data["bindings"]
            codes = {}
            for action in actions:
                name = bindings[action]
                if not isinstance(name, str) or not name:
                    raise ValueError(f"{action}: キー名は文字列で指定してください")
                codes[action] = pygame.key.key_code(name)
            if len(set(codes.values())) != len(actions):
                raise ValueError("キー割り当てが重複しています")
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"operate.ymlの設定が不正です: {error}") from error
        return cls(**codes)


@trace_class(info_methods=("__init__", "handle_event", "track_event", "move_held", "is_quit_event"))
class Operate:
    def __init__(self, dungeon: Dungeon, settings: OperateSettings | None = None):
        self.dungeon = dungeon
        self.settings = settings if settings is not None else OperateSettings.load()
        self.directions = {
            self.settings.move_up: (0, -1),
            self.settings.move_down: (0, 1),
            self.settings.move_left: (-1, 0),
            self.settings.move_right: (1, 0),
        }
        self._held_keys = []

    def track_event(self, event: pygame.event.Event) -> None:
        """移動中もキーの押下・解放を記録。最後に押した方向を優先する。"""
        if event.type == pygame.WINDOWFOCUSLOST:
            self._held_keys.clear()
        elif event.type == pygame.KEYDOWN and event.key in self.directions:
            if event.key not in self._held_keys:
                self._held_keys.append(event.key)
        elif event.type == pygame.KEYUP and event.key in self._held_keys:
            self._held_keys.remove(event.key)

    @property
    def held_direction(self):
        return self.directions[self._held_keys[-1]] if self._held_keys else None

    def move_held(self) -> MoveResult | None:
        if not self._held_keys:
            return None
        return self.handle_event(pygame.event.Event(pygame.KEYDOWN, key=self._held_keys[-1]))

    def is_quit_event(self, event: pygame.event.Event) -> bool:
        return event.type == pygame.QUIT or (
            event.type == pygame.KEYDOWN and event.key == self.settings.quit
        )

    def handle_event(self, event: pygame.event.Event) -> MoveResult | None:
        """矢印キーのKEYDOWNを処理する。長押しの繰り返し入力も受け付ける。"""
        if event.type != pygame.KEYDOWN:
            return None
        direction = self.directions.get(event.key)
        if direction is None:
            return None

        result = self.dungeon.move_player(*direction)
        logger.info3("現在座標: %s 移動: %s (%s)",
                    self.dungeon.player_position, result.moved, result.reason)
        if result.item is not None:
            logger.info2("アイテム取得: %s", result.item.name)
        return result


@trace_class(info_methods=('__init__', 'track'))
class CombatDemoOperate:
    """試遊用入力。攻撃は押下1回、移動は押下状態で受け付ける。"""

    def __init__(self):
        self.settings = OperateSettings.load()
        data = load_settings('operate.yml')['combat_demo']
        self.attack = pygame.key.key_code(data['attack'])
        self.restart = pygame.key.key_code(data['restart'])
        self.dodge = pygame.key.key_code(data['dodge'])
        self.directions = {
            self.settings.move_up: (0, -1), self.settings.move_down: (0, 1),
            self.settings.move_left: (-1, 0), self.settings.move_right: (1, 0),
        }
        if len(set((*self.directions, self.settings.quit, self.attack, self.restart, self.dodge))) != 8:
            raise ValueError('combat_demoのキー割り当てが重複しています')
        self.held = []

    def track(self, event):
        if event.type == pygame.QUIT:
            return 'quit'
        if event.type == pygame.WINDOWFOCUSLOST:
            self.held.clear()
        elif event.type == pygame.KEYUP and event.key in self.held:
            self.held.remove(event.key)
        elif event.type == pygame.KEYDOWN:
            if event.key == self.settings.quit:
                return 'quit'
            if event.key == self.dodge:
                return 'dodge'
            if event.key == self.attack:
                return 'attack'
            if event.key == self.restart:
                return 'restart'
            if event.key in self.directions and event.key not in self.held:
                self.held.append(event.key)


@trace_class(info_methods=('__init__', 'track'))
class BattleOperate:
    """Shiftの短押し・長押し・攻撃との同時押しを排他的に判定する。"""

    def __init__(self):
        self.settings = OperateSettings.load()
        config = load_settings('operate.yml')['battle']
        self.directions = {
            self.settings.move_up: (0, -1), self.settings.move_down: (0, 1),
            self.settings.move_left: (-1, 0), self.settings.move_right: (1, 0),
        }
        names = ('weak', 'back', 'side', 'stationary', 'restart')
        self.keys = {action: pygame.key.key_code(config[action]) for action in names}
        self.stationary_aliases = [pygame.key.key_code(name) for name in config['stationary_aliases']]
        self.scene_keys = [pygame.key.key_code(name) for name in config['scenes']]
        codes = [*self.directions, self.settings.quit, *self.keys.values(), *self.stationary_aliases, *self.scene_keys]
        if len(codes) != len(set(codes)):
            raise ValueError('戦闘キーの割り当てが重複しています')
        self.tap_ms = config['shift_tap_ms']
        if type(self.tap_ms) is not int or self.tap_ms <= 0:
            raise ValueError('shift_tap_msは正の整数が必要です')
        self.attack_tap_ms = config['attack_tap_ms']
        if type(self.attack_tap_ms) is not int or self.attack_tap_ms <= 0:
            raise ValueError('attack_tap_msは正の整数が必要です')
        self.reset()

    def reset(self):
        """再開・フォーカス喪失で押下と短押し候補をすべて解除する。"""
        self.held = []
        self._shift_keys = set()
        self._shift_started = None
        self._shift_chord = False
        self._attack_held = False

    @property
    def guard_deadline(self):
        return None if self._shift_started is None else self._shift_started + self.tap_ms

    def guard_requested(self, now_ms):
        return bool(self._shift_keys) and now_ms >= self.guard_deadline

    def track(self, event, now_ms=None):
        now_ms = pygame.time.get_ticks() if now_ms is None else now_ms
        shift_keys = {self.keys['stationary'], *self.stationary_aliases}
        if event.type == pygame.QUIT:
            return 'quit'
        if event.type == pygame.WINDOWFOCUSLOST:
            self.reset()
            return 'focus_lost'
        elif event.type == pygame.KEYUP:
            if event.key in self.held:
                self.held.remove(event.key)
            if event.key == self.keys['weak'] and self._attack_held:
                self._attack_held = False
                return 'attack_release'
            if event.key in self._shift_keys:
                self._shift_keys.remove(event.key)
                if not self._shift_keys:
                    tap = not self._shift_chord and now_ms - self._shift_started < self.tap_ms
                    self._shift_started = None
                    self._shift_chord = False
                    if tap:
                        return 'stationary'
        elif event.type == pygame.KEYDOWN:
            if event.key == self.settings.quit:
                return 'quit'
            if event.key in self.directions and event.key not in self.held:
                self.held.append(event.key)
            if getattr(event, 'repeat', False):
                return None
            if event.key in shift_keys:
                if event.key not in self._shift_keys:
                    if not self._shift_keys:
                        self._shift_started = now_ms
                        self._shift_chord = False
                    self._shift_keys.add(event.key)
                return None
            if event.key == self.keys['weak']:
                if self._attack_held:
                    return None
                self._attack_held = True
                if self._shift_keys:
                    self._shift_chord = True
                return 'attack_press'
            if event.key in self.scene_keys:
                return 'scene', self.scene_keys.index(event.key)
            for action in ('back', 'side', 'restart'):
                if event.key == self.keys[action]:
                    return action
        return None


@trace_class(info_methods=('__init__', 'track'))
class BattleReactionOperate:
    """方向キーの長押しと、反応キーの新規押下を受け付ける。"""

    def __init__(self, dungeon):
        self.movement = Operate(dungeon)
        config = load_settings('operate.yml')['battle']
        self.attack_tap_ms = config['attack_tap_ms']
        if type(self.attack_tap_ms) is not int or self.attack_tap_ms <= 0:
            raise ValueError('attack_tap_msは正の整数が必要です')
        self.reaction_key = pygame.key.key_code(config['reaction'])
        self.restart_key = pygame.key.key_code(config['restart'])
        self.scene_keys = [pygame.key.key_code(name) for name in config['scenes']]
        codes = [*self.movement.directions, self.movement.settings.quit,
                 self.reaction_key, self.restart_key, *self.scene_keys]
        if len(codes) != len(set(codes)):
            raise ValueError('戦闘キーの割り当てが重複しています')
        self._reaction_held = False

    def track(self, event):
        self.movement.track_event(event)
        if self.movement.is_quit_event(event):
            return 'quit'
        if event.type == pygame.WINDOWFOCUSLOST:
            return 'focus_lost'
        if event.type == pygame.WINDOWFOCUSGAINED:
            self._reaction_held = pygame.key.get_pressed()[self.reaction_key]
        if event.type == pygame.KEYUP and event.key == self.reaction_key:
            self._reaction_held = False
            return 'attack_release'
        if event.type != pygame.KEYDOWN or getattr(event, 'repeat', False):
            return None
        if event.key == self.reaction_key and not self._reaction_held:
            self._reaction_held = True
            return 'react'
        if event.key == self.restart_key:
            return 'restart'
        if event.key in self.scene_keys:
            return 'scene', self.scene_keys.index(event.key)
        return None
