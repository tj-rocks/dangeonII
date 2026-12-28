"""Pygameのキー入力をゲームへの指示に変換する。"""

from collections.abc import Iterable
from dataclasses import dataclass

import pygame

from game.system.configuration import load_settings
from game.system.logs.tracing import logger, trace_class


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


@trace_class(info_methods=("__init__", "track_event", "is_quit_event"))
class Operate:
    def __init__(self, settings: OperateSettings | None = None):
        self.settings = settings if settings is not None else OperateSettings.load()
        self.directions = {
            self.settings.move_up: (0, -1),
            self.settings.move_down: (0, 1),
            self.settings.move_left: (-1, 0),
            self.settings.move_right: (1, 0),
        }
        self._held_keys = []

    def clear_movement(self) -> None:
        self._held_keys.clear()

    def track_event(self, event: pygame.event.Event) -> bool:
        """移動中もキーの押下・解放を記録。最後に押した方向を優先する。"""
        if event.type == pygame.WINDOWFOCUSLOST:
            self.clear_movement()
        elif event.type == pygame.KEYDOWN and event.key in self.directions:
            if event.key not in self._held_keys and not getattr(event, 'repeat', False):
                self._held_keys.append(event.key)
                return True
        elif event.type == pygame.KEYUP and event.key in self._held_keys:
            self._held_keys.remove(event.key)
        return False

    @property
    def held_direction(self):
        return self.directions[self._held_keys[-1]] if self._held_keys else None

    def is_quit_event(self, event: pygame.event.Event) -> bool:
        return event.type == pygame.QUIT or (
            event.type == pygame.KEYDOWN and event.key == self.settings.quit
        )

class KeyInputPolicy:
    """行動が終わるまで新規のキー入力を拒否する基本ルール。"""

    def allows(self, key: int) -> bool:
        return False


@dataclass(frozen=True)
class AllowedKeysPolicy(KeyInputPolicy):
    """行動中やメニュー表示中に必要なキーだけを例外として通す。"""

    keys: frozenset[int]

    def allows(self, key: int) -> bool:
        return key in self.keys


class KeyInputGate:
    """状態ごとの許可キーを重ね、すべての状態で許可されたキーだけを通す。"""

    def __init__(self) -> None:
        self._policies: dict[str, KeyInputPolicy] = {}
        self._block_keys = KeyInputPolicy()

    def restrict(self, state: str, policy: KeyInputPolicy | None = None) -> bool:
        policy = self._block_keys if policy is None else policy
        if self._policies.get(state) == policy:
            return False
        self._policies[state] = policy
        return True

    def release(self, state: str) -> None:
        self._policies.pop(state, None)

    def allows(self, key: int) -> bool:
        return all(policy.allows(key) for policy in self._policies.values())

    def blocking_states(self, key: int) -> tuple[str, ...]:
        return tuple(state for state, policy in self._policies.items() if not policy.allows(key))


@trace_class(info_methods=('__init__', 'track'))
class BattleReactionOperate:
    """方向キーの長押しと、反応キーの新規押下を受け付ける。"""

    def __init__(self, *, exploration: bool = False, lock_space: bool = True, combat: bool = False):
        self.movement = Operate()
        config = load_settings('operate.yml')['battle']
        self.attack_tap_ms = config['attack_tap_ms']
        if type(self.attack_tap_ms) is not int or self.attack_tap_ms <= 0:
            raise ValueError('attack_tap_msは正の整数が必要です')
        self.reaction_key = pygame.key.key_code(config['reaction'])
        self.magic_next_key = pygame.key.key_code(config['magic_next'])
        self.menu_key = pygame.key.key_code(config['menu'])
        self.step_keys = tuple(pygame.key.key_code(name) for name in config['step_modifiers'])
        self.double_tap_ms = load_settings('setting.yml')['battle_input']['double_tap_ms']
        if type(self.double_tap_ms) is not int or self.double_tap_ms <= 0:
            raise ValueError('double_tap_msは正の整数が必要です')
        self._key_gate = KeyInputGate()
        self.combat = combat
        self._held_guard_keys = set()
        self._lock_space = lock_space
        self._combat_input_until: float | None = None
        self.attack_key = pygame.key.key_code(config['exploration_attack']) if exploration and not combat else None
        self.restart_key = pygame.key.key_code(config['restart'])
        self.slower_key = pygame.key.key_code(config['slower'])
        self.faster_key = pygame.key.key_code(config['faster'])
        self.scene_keys = [pygame.key.key_code(name) for name in config['scenes']]
        codes = [*self.movement.directions, self.movement.settings.quit,
                 self.reaction_key, self.magic_next_key, self.menu_key, self.restart_key, self.slower_key, self.faster_key,
                 *self.scene_keys, *self.step_keys]
        if self.attack_key is not None:
            codes.append(self.attack_key)
        if len(codes) != len(set(codes)):
            raise ValueError('戦闘キーの割り当てが重複しています')
        self._attack_commands = {self.reaction_key: 'react'}
        if self.attack_key is not None:
            self._attack_commands[self.attack_key] = 'attack'
        self._held_attack_keys = set()
        self._attack_input_key = None
        self._magic_next_held = False
        self._magic_cast_held = False
        self._step_modifiers_held = set()
        self._step_tap: tuple[int, float] | None = None
        self._pending_turn: tuple[int, int] | None = None

    @property
    def held_direction(self):
        if self._step_modifiers_held or (self.combat and self._held_guard_keys):
            return None
        direction = self.movement.held_direction
        if direction is not None:
            key = next(key for key, value in self.movement.directions.items() if value == direction)
            if not self.allows_key(key):
                return None
        return direction

    @property
    def guard_held(self):
        return bool(self._held_guard_keys)

    def restrict_keys(self, state: str, allow: Iterable[int] | None = None) -> None:
        policy = AllowedKeysPolicy(frozenset(allow)) if allow is not None else None
        if self._key_gate.restrict(state, policy):
            if not (self.combat and state == 'combat_action'):
                self.movement.clear_movement()
            self._step_modifiers_held.clear()
            self._clear_step_tap()
            self._pending_turn = None

    def release_keys(self, state: str) -> None:
        self._key_gate.release(state)

    def allows_key(self, key: int) -> bool:
        return self._key_gate.allows(key)

    def _clear_step_tap(self) -> None:
        self._step_tap = None
        self.release_keys('step_tap')

    def _expire_step_tap(self, now_ms: float) -> None:
        if self._step_tap is not None and now_ms - self._step_tap[1] > self.double_tap_ms:
            self._pending_turn = self.movement.directions[self._step_tap[0]]
            self._clear_step_tap()

    def take_turn(self) -> tuple[int, int] | None:
        """確定した単押しの向きを一度だけ返す。"""
        direction, self._pending_turn = self._pending_turn, None
        return direction

    def lock_step_until_landing(self) -> None:
        """移動が成立したとき、着地まで次の操作を止める。"""
        self._key_gate.restrict('step_action')
        if not self.combat:
            self.movement.clear_movement()

    def update_input_lock(self, now_ms: float, *, action_pending: bool, step_pending: bool = False) -> None:
        self._expire_step_tap(now_ms)
        if not step_pending:
            self.release_keys('step_action')
        if self._combat_input_until is not None:
            if now_ms <= self._combat_input_until:
                return
            self._combat_input_until = None
        if action_pending:
            self.restrict_keys('combat_action')
        else:
            self.release_keys('combat_action')

    def track(self, event, *, now_ms: float | None = None):
        if event.type == pygame.QUIT:
            return 'quit'
        if event.type == pygame.KEYDOWN:
            now = pygame.time.get_ticks() if now_ms is None else now_ms
            self._expire_step_tap(now)
            blockers = self._key_gate.blocking_states(event.key)
            if (blockers and set(blockers) == {'step_tap'}
                    and (event.key == self.magic_next_key or
                         (event.key == self.reaction_key and (self._held_guard_keys or self._step_modifiers_held)))):
                self._clear_step_tap()
                blockers = ()
            if blockers:
                if (self.combat and event.key in self.movement.directions
                        and set(blockers) <= {'combat_action', 'step_action'}):
                    # 行動中は移動せず、押下・解放だけを記録して解除後に再開する。
                    self.movement.track_event(event)
                    return None
                if (self.combat and event.key in self.step_keys and set(blockers) == {'combat_action'}
                        and not getattr(event, 'repeat', False)):
                    self._held_guard_keys.add(event.key)
                    return 'guard'
                if not getattr(event, 'repeat', False):
                    logger.warn1("キー入力を拒否: %s (制限: %s)", pygame.key.name(event.key), ", ".join(blockers))
                return None
        new_direction = self.movement.track_event(event)
        if self.movement.is_quit_event(event):
            return 'quit'
        if event.type == pygame.WINDOWFOCUSLOST:
            self._attack_input_key = None
            self._held_attack_keys.clear()
            self._magic_next_held = False
            self._magic_cast_held = False
            self._held_guard_keys.clear()
            self._step_modifiers_held.clear()
            self._clear_step_tap()
            self._pending_turn = None
            return 'focus_lost'
        if event.type == pygame.WINDOWFOCUSGAINED:
            pressed = pygame.key.get_pressed()
            self._held_attack_keys = {key for key in self._attack_commands if pressed[key]}
            self._step_modifiers_held = (set() if self.combat else
                {key for key in self.step_keys if pressed[key] and self.allows_key(key)})
        if event.type == pygame.KEYUP:
            if event.key == self.magic_next_key:
                self._magic_next_held = False
            if event.key == self.reaction_key and self._magic_cast_held:
                self._magic_cast_held = False
                self._held_attack_keys.discard(event.key)
                return None
            if self.combat and event.key in self.step_keys:
                self._held_guard_keys.discard(event.key)
                if not self._held_guard_keys:
                    if self._step_tap is not None:
                        self._pending_turn = self.movement.directions[self._step_tap[0]]
                    self._clear_step_tap()
                    return 'guard_release'
                return None
            if event.key in self._step_modifiers_held:
                self._step_modifiers_held.remove(event.key)
                if not self._step_modifiers_held:
                    if self._step_tap is not None:
                        self._pending_turn = self.movement.directions[self._step_tap[0]]
                    self._clear_step_tap()
                    self.movement.clear_movement()
            self._held_attack_keys.discard(event.key)
            if event.key == self._attack_input_key:
                self._attack_input_key = None
                return 'attack_release'
        if event.type != pygame.KEYDOWN or getattr(event, 'repeat', False):
            return None
        if event.key == self.magic_next_key:
            if not self._magic_next_held:
                self._magic_next_held = True
                return 'magic_next'
            return None
        if (event.key == self.reaction_key and (self._held_guard_keys or self._step_modifiers_held)
                and event.key not in self._held_attack_keys):
            self._held_attack_keys.add(event.key)
            self._magic_cast_held = True
            return 'magic_cast'
        if event.key in self.step_keys:
            if self.combat:
                if event.key not in self._held_guard_keys:
                    self._held_guard_keys.add(event.key)
                    return 'guard'
                return None
            self._step_modifiers_held.add(event.key)
            return None
        if new_direction and (self._step_modifiers_held or (self.combat and self._held_guard_keys)):
            tap = self._step_tap
            if tap is not None and tap[0] == event.key and 0 <= now - tap[1] <= self.double_tap_ms:
                self._clear_step_tap()
                return 'step', self.movement.directions[event.key]
            self._step_tap = event.key, now
            self._key_gate.restrict('step_tap', AllowedKeysPolicy(frozenset((event.key, *self.step_keys))))
            return None
        if event.key in self._attack_commands and event.key not in self._held_attack_keys:
            self._held_attack_keys.add(event.key)
            if self._attack_input_key is None:
                self._attack_input_key = event.key
                if not self.combat and event.key == self.reaction_key and self._lock_space and self._combat_input_until is None:
                    self._combat_input_until = now + self.double_tap_ms
                    self.restrict_keys('combat_action', (self.reaction_key,))
                return self._attack_commands[event.key]
        if event.key == self.menu_key:
            return 'menu'
        if event.key == self.restart_key:
            return 'restart'
        if event.key == self.slower_key:
            return 'slower'
        if event.key == self.faster_key:
            return 'faster'
        if event.key in self.scene_keys:
            return 'scene', self.scene_keys.index(event.key)
        return None
