"""複数敵が独立した時間で行動する、描画から独立したマス戦闘。"""
from dataclasses import dataclass, field
from math import ceil, isfinite
from typing import Any, TypeAlias

from system.configuration import load_settings
from system.dungeon import Dungeon, Enemy, Player, Tile
from system.logs.tracing import trace_class

BattleConfig: TypeAlias = dict[str, Any]
GridPoint: TypeAlias = tuple[int, int]

DIRECTIONS = ((0, -1), (1, 0), (0, 1), (-1, 0))
PHASE_KEYS = ('prepare', 'charge', 'attack', 'recovery')
PHASE_NAMES = ('構え', '溜め', '攻撃', '残心')
REACTION_NAMES = ('構え', '溜め', '斬撃', '残心')


def positive(value: object, label: str, allow_zero: bool = False) -> int:
    if type(value) is not int or value < (0 if allow_zero else 1):
        raise ValueError(f'{label}は{0 if allow_zero else 1}以上の整数が必要です')
    return value


@dataclass(frozen=True)
class BattleAttack:
    name: str
    phases_ms: tuple[int, ...]
    damage: int
    recovery_bonus: int
    reach: int
    counter: bool
    tracking_phases: tuple[int, ...]
    impact_delay_ms: int

    @classmethod
    def from_dict(cls, data: BattleConfig) -> "BattleAttack":
        phases = data['phases_ms']
        if set(phases) != set(PHASE_KEYS):
            raise ValueError('phases_msには構え・溜め・攻撃・残心が必要です')
        durations = tuple(positive(phases[key], key) for key in PHASE_KEYS)
        if type(data['counter']) is not bool:
            raise ValueError('counterは真偽値が必要です')
        if not isinstance(data['name'], str) or not data['name']:
            raise ValueError('攻撃名が必要です')
        tracking = data['tracking_phases']
        if not isinstance(tracking, list) or any(p not in ('prepare', 'charge') for p in tracking):
            raise ValueError('追従できるのは構え・溜めだけです')
        delay = positive(data['impact_delay_ms'], 'impact_delay_ms', True)
        if delay >= durations[2]:
            raise ValueError('impact_delay_msは攻撃フェーズの長さ未満にしてください')
        return cls(data['name'], durations, positive(data['damage'], 'damage'),
                   positive(data['recovery_bonus'], 'recovery_bonus', True),
                   positive(data['reach'], 'reach'), data['counter'],
                   tuple(PHASE_KEYS.index(p) for p in tracking), delay)


@dataclass
class BattleAction:
    spec: BattleAttack
    started_ms: float
    cycle: int
    hit_ids: set[int] = field(default_factory=set)
    suppressed: bool = False
    interrupted: bool = False
    reaction: str | None = None

    @property
    def impact_at(self) -> float:
        return self.active_at + self.spec.impact_delay_ms

    @property
    def active_at(self) -> float:
        return self.started_ms + sum(self.spec.phases_ms[:2])

    def phase_at(self, now_ms: float) -> int:
        """指定時刻の所作番号を返し、終了後は-1を返す。"""
        elapsed = now_ms - self.started_ms
        end = 0
        for index, duration in enumerate(self.spec.phases_ms):
            end += duration
            if elapsed < end - 1e-7:
                return index
        return -1


@dataclass
class BattleActor:
    actor_id: int
    entity: Player | Enemy
    name: str
    hp: int
    max_hp: int
    defense: int
    direction: tuple[int, int]
    attacks: dict[str, BattleAttack]
    profile: dict
    action: BattleAction | None = None
    cycle: int = 0
    ready_at: float = 0
    think_at: float = 0
    dodge_until: float = 0
    invulnerable_until: float = 0
    target: tuple[int, int] | None = None
    approach_left: int = 0
    attack_index: int = 0
    move_serial: int = 0
    move_from: tuple[int, int] | None = None
    move_at: float = 0
    move_duration: int = 0
    last_hit_at: float | None = None
    last_hit_direction: tuple[int, int] = (0, 0)


HitResult: TypeAlias = tuple[BattleActor, BattleActor, int, bool, bool, bool, bool]


@trace_class(info_methods=('__init__', 'attack', 'move', 'step', 'evade', 'react', 'press_space'))
class BattleSession:
    """位置の正本はDungeon。戦闘状態・攻撃サイクルはキャラごとに保持。"""

    def __init__(self, scene_name: str | None = None, settings: BattleConfig | None = None,
                 *, reaction_only: bool = False) -> None:
        self.reaction_only = reaction_only
        self.settings = load_settings('combat.yml')['battle'] if settings is None else settings
        self.motion = load_settings('player.yml')['walk']
        positive(self.motion['duration_ms'], '移動時間')
        try:
            scene_name = self.settings['initial_scene'] if scene_name is None else scene_name
            self.scene_name = scene_name
            scene = self.settings['scenes'][scene_name]
            self.scene_title = scene['name']
            rows = scene['map']
            if not rows or not all(isinstance(r, str) and len(r) == len(rows[0]) for r in rows):
                raise ValueError('戦闘マップは同じ幅の文字列で指定してください')
            if any(c not in '.#' for row in rows for c in row):
                raise ValueError('戦闘マップは床.と壁#で指定してください')
            self.world = Dungeon(len(rows[0]), len(rows))
            for y, row in enumerate(rows):
                for x, tile in enumerate(row):
                    self.world.set_tile(x, y, Tile.WALL if tile == '#' else Tile.FLOOR)
            player = self.settings['player']
            self.player = self._create_actor(0, Player(player['name']), player, scene['player'])
            self.enemies = []
            for number, spawn in enumerate(scene['enemies'], 1):
                profile = self.settings['enemy_profiles'][spawn['profile']]
                state = self._create_actor(number, Enemy(profile['name']), profile, spawn)
                state.think_at = positive(spawn['delay_ms'], 'delay_ms', True)
                self.enemies.append(state)
            if not self.enemies:
                raise ValueError('戦闘シーンには敵が必要です')
            self.time_ms = 0.0
            self._finished_elapsed_ms = 0.0
            self.defeated_positions = {}
            self.used_evades = set()
            self.guarded_attacks = set()
            self.avoided_attacks = set()
            self.evade_count = 0
            self.last_evade_at: float | None = None
            self.last_evade_direction = self.player.direction
            self.guard_held = False
            self.guard_at = 0
            self.guard_count = 0
            self.held_attack_cycle = None
            self.counter_count = 0
            self.counter_motion: tuple[BattleAction, tuple[int, int]] | None = None
            self.enemy_punishes = 0
            self.side_count = 0
            self.recovery_count = 0
            self.message = '敵の構えを見て後退。慣れたら溜め中に弱攻撃。'
            if reaction_only:
                self.message = 'Spaceで攻撃。正面から狙われたら、敵の動きに合わせて反応。'
            self.message_at = 0
            self.events = []
            self.retreat_ms = positive(self.settings['reaction']['retreat_ms'], 'reaction.retreat_ms')
            positive(self.settings['minimum_damage'], 'minimum_damage', True)
            if self.settings['charge_input']['release_policy'] not in ('cancel', 'weak', 'finish'):
                raise ValueError('charge_input.release_policyが不正です')
            multiplier = self.settings['guard']['damage_multiplier']
            if type(multiplier) not in (int, float) or not isfinite(multiplier) or not 0 <= multiplier <= 1:
                raise ValueError('防御倍率は0以上1以下の有限数が必要です')
            positive(self.settings['guard']['minimum_damage'], '防御時の最低ダメージ', True)
            evade = self.settings['evasion']
            if evade['distance_tiles'] != 1 or evade['counter_interrupt_phase'] != 'recovery':
                raise ValueError('回避距離は1マス、中断後は残心を指定してください')
            positive(evade['duration_ms'], '回避時間')
            positive(evade['stationary_lock_ms'], 'その場回避の入力拘束時間')
            positive(evade['invulnerable_ms'], '無敵時間', True)
            if evade['invulnerable_ms'] > evade['duration_ms']:
                raise ValueError('無敵時間は回避時間以下にしてください')
            if type(evade['side_includes_back']) is not bool:
                raise ValueError('side_includes_backは真偽値が必要です')
            for key in ('frontal_phases', 'arrow_phases', 'stationary_phases'):
                allowed = ('prepare', 'charge') if key == 'frontal_phases' else ('prepare', 'charge', 'attack')
                if not evade[key] or any(p not in allowed for p in evade[key]):
                    raise ValueError(f'{key}: 回避受付のフェーズが不正です')
        except (KeyError, TypeError) as error:
            raise ValueError(f'combat.yml: battleの設定が不足または不正です: {error}') from error

    def _create_actor(self, number: int, entity: Player | Enemy, profile: BattleConfig,
                      spawn: BattleConfig) -> BattleActor:
        hp = positive(profile['hp'], 'hp')
        defense = positive(profile['defense'], 'defense', True)
        direction = tuple(spawn['direction'])
        if direction not in DIRECTIONS:
            raise ValueError('向きは上下左右の単位ベクトルが必要です')
        attacks = {}
        for key, data in profile['attacks'].items():
            if number == 0 and key == 'charged':
                data = dict(data)
                phases = dict(data['phases_ms'])
                if phases['charge'] != 'remaining_hold':
                    raise ValueError('chargedのchargeはremaining_holdで指定してください')
                hold = positive(self.settings['charge_input']['hold_ms'], 'hold_ms')
                prepare = positive(phases['prepare'], 'charged.prepare')
                if hold <= prepare:
                    raise ValueError('hold_msはchargedの構え時間より長くしてください')
                phases['charge'] = hold - prepare
                data['phases_ms'] = phases
            if number == 0 and key == 'weak' and self.reaction_only:
                timing = self.settings['reaction']['weak_startup_ms']
                phases = {**data['phases_ms'], 'prepare': timing['prepare'], 'charge': timing['charge']}
                data = {**data, 'phases_ms': phases}
            attacks[key] = BattleAttack.from_dict(data)
        if not attacks:
            raise ValueError('攻撃が必要です')
        if number == 0:
            if not {'weak', 'charged'} <= attacks.keys():
                raise ValueError('Playerにはweakとchargedが必要です')
        else:
            if profile['behavior'] not in ('approach_and_attack', 'bait_and_punish'):
                raise ValueError('未知の敵behaviorです')
            if not profile['attack_sequence'] or any(k not in attacks for k in profile['attack_sequence']):
                raise ValueError('attack_sequenceには定義済みの技が必要です')
            for key in ('observe_ms', 'move_ms', 'wait_ms', 'approach_steps'):
                positive(profile[key], key)
        x, y = spawn['position']
        if type(x) is not int or type(y) is not int:
            raise ValueError('配置座標は整数が必要です')
        self.world.place(entity, x, y)
        return BattleActor(number, entity, profile['name'], hp, hp, defense, direction, attacks, profile)

    @property
    def actors(self) -> list[BattleActor]:
        return [self.player, *self.enemies]

    @property
    def finished(self) -> bool:
        return self.player.hp <= 0 or all(e.hp <= 0 for e in self.enemies)

    def position(self, actor: BattleActor) -> GridPoint:
        if actor.actor_id in self.defeated_positions:
            return self.defeated_positions[actor.actor_id]
        return self.world.position_of(actor.entity)

    def phase(self, actor: BattleActor) -> int:
        return actor.action.phase_at(self.time_ms) if actor.action is not None else -1

    @property
    def visual_time_ms(self) -> float:
        """決着後も残っている描画の時間を進める。"""
        return self.time_ms + self._finished_elapsed_ms

    def reaction_phase(self, enemy: BattleActor) -> int:
        """敵の構えから斬撃の命中直前までのSpace受付段階を返す。"""
        action = enemy.action
        if enemy.hp <= 0 or action is None or action.suppressed:
            return -1
        phase = self.phase(enemy)
        return phase if phase in (0, 1, 2) and self.time_ms < action.impact_at - 1e-7 else -1

    def _threatens_player(self, enemy: BattleActor) -> bool:
        return (enemy.hp > 0 and self.phase(enemy) in (0, 1, 2)
                and not enemy.action.suppressed
                and self._is_in_front(enemy, self.player)
                and self.position(self.player) in self.attack_cells(enemy))

    def press_space(self) -> bool:
        """正面から狙われていれば反応し、それ以外では通常攻撃を始める。"""
        if not self.can_act(self.player):
            return False
        if any(self._threatens_player(enemy) for enemy in self.enemies):
            return self.react()
        return self._start_attack_input()

    def _start_attack_input(self) -> bool:
        if self.reaction_only:
            if not self.press_attack():
                return False
            self.notify('Space短押しで弱攻撃、長押しで強攻撃')
            return True
        if not self.attack(self.player, 'weak'):
            return False
        self.notify('通常攻撃')
        return True

    def _can_counter_step(self, enemy: BattleActor) -> bool:
        """2マス先の敵に対し、間の1マスだけ踏み込めるか判定する。"""
        x, y = self.position(self.player)
        dx, dy = self.player.direction
        if self.position(enemy) != (x + 2 * dx, y + 2 * dy):
            return False
        nx, ny = x + dx, y + dy
        return self.world.can_step(x, y, nx, ny) and self.world.actors[ny][nx] is None

    def reaction_target(self) -> BattleActor | None:
        """主人公の正面から届く未使用の攻撃を、命中予定時刻と敵ID順に選ぶ。"""
        player = self.player
        counter_cells = self.attack_cells(player, player.attacks['weak'])
        candidates = []
        for enemy in self.enemies:
            phase = self.reaction_phase(enemy)
            if phase < 0 or enemy.action.reaction is not None:
                continue
            if not self._threatens_player(enemy):
                continue
            if (phase == 1 and self.position(enemy) not in counter_cells
                    and not self._can_counter_step(enemy)):
                continue
            candidates.append(enemy)
        return min(candidates, key=lambda enemy: (enemy.action.impact_at, enemy.actor_id),
                   default=None)

    def react(self) -> bool:
        """最初のSpace押下で対象の攻撃に対する反応を確定する。"""
        if not self.can_act(self.player):
            return False
        enemy = self.reaction_target()
        if enemy is None:
            return False
        action = enemy.action
        reaction = ('retaliate', 'counter', 'evade')[self.reaction_phase(enemy)]
        if reaction == 'retaliate':
            if not self.attack(self.player, 'weak'):
                return False
            self._interrupt_attack(self.player)
            action.started_ms = self.time_ms + self.retreat_ms - sum(action.spec.phases_ms[:2])
            self.notify('攻撃をかわされた！ 敵が反撃する')
        elif reaction == 'evade':
            self.notify('回避待ち')
        elif reaction == 'counter':
            spec = self.player.attacks['weak']
            if self.position(enemy) not in self.attack_cells(self.player, spec):
                before = self.position(self.player)
                if not self.world.move_actor(self.player.entity, *self.player.direction).moved:
                    return False
                self._record_move(self.player, before, self.motion['duration_ms'])
            damage = max(self.settings['minimum_damage'], spec.damage - enemy.defense)
            self._apply_hits([(self.player, enemy, damage, False, False, True, False)])
        action.reaction = reaction
        return True

    def notify(self, message: str) -> None:
        self.message, self.message_at = message, self.time_ms

    def can_act(self, actor: BattleActor) -> bool:
        return (not self.finished and actor.hp > 0 and actor.action is None
                and self.time_ms >= actor.dodge_until - 1e-7)

    def set_guard(self, held: bool, delay_ms: float = 0) -> None:
        if not isinstance(delay_ms, (int, float)) or not isfinite(delay_ms) or delay_ms < 0:
            raise ValueError('防御の開始待ちは有限の0以上の数値が必要です')
        self.guard_held = bool(held)
        self.guard_at = self.time_ms + delay_ms

    @property
    def guarding(self) -> bool:
        return self.guard_held and self.time_ms >= self.guard_at - 1e-7 and self.can_act(self.player)

    def face(self, direction: GridPoint) -> None:
        if direction not in DIRECTIONS:
            raise ValueError('向きは上下左右です')
        if self.can_act(self.player):
            self.player.direction = direction

    def attack(self, actor: BattleActor, attack_name: str = 'weak') -> bool:
        if attack_name not in actor.attacks:
            raise ValueError(f'未定義の攻撃です: {attack_name}')
        if not self.can_act(actor):
            return False
        if actor is not self.player and self.time_ms < actor.ready_at - 1e-7:
            return False
        if actor is self.player:
            self.counter_motion = None
        actor.cycle += 1
        actor.action = BattleAction(actor.attacks[attack_name], self.time_ms, actor.cycle)
        actor.target = None
        return True

    def press_attack(self) -> bool:
        """Space押下で溜め動作へ入り、離すまで自動再発動を許可しない。"""
        if self.held_attack_cycle is not None:
            return False
        if not self.attack(self.player, 'charged'):
            return False
        self.held_attack_cycle = self.player.cycle
        return True

    def release_attack(self, tap_ms: int) -> bool:
        """短押しは通常攻撃。溜め途中の解放はYAMLの指定に従う。"""
        positive(tap_ms, 'attack_tap_ms')
        action = self.player.action
        accepted = self.held_attack_cycle
        self.held_attack_cycle = None
        if action is None or action.cycle != accepted or self.player.hp <= 0:
            return False
        if self.phase(self.player) >= 2:
            return True  # 発動後は解放しても攻撃・残心をやり切る。
        elapsed = self.time_ms - action.started_ms
        policy = self.settings['charge_input']['release_policy']
        if elapsed < tap_ms or policy == 'weak':
            self.player.action = None
            started = self.attack(self.player, 'weak')
            if started and self.reaction_only:
                self.notify('弱攻撃')
            return started
        if policy == 'finish':
            return True
        self.player.action = None
        if policy == 'cancel':
            self.notify('溜め失敗：発動前にSpaceを離した')
            return True
        raise ValueError('未知の溜め解除ルールです')

    def cancel_attack_input(self) -> None:
        """フォーカス喪失時、未発動の押しっぱなしだけを解除する。"""
        action = self.player.action
        if action and action.cycle == self.held_attack_cycle and self.phase(self.player) < 2:
            self.player.action = None
            self.notify('入力解除：溜めを中止')
        self.held_attack_cycle = None

    def attack_cells(self, actor: BattleActor, spec: BattleAttack | None = None) -> list[GridPoint]:
        """壁までの床を返す。敵の攻撃は味方の手前まで届く。"""
        spec = actor.action.spec if spec is None and actor.action else spec
        if spec is None:
            return []
        x, y = self.position(actor)
        dx, dy = actor.direction
        result = []
        for n in range(1, spec.reach + 1):
            cell = x + dx * n, y + dy * n
            if not self.world.in_bounds(*cell) or self.world.terrain[cell[1]][cell[0]] != Tile.FLOOR:
                break
            if actor is not self.player and isinstance(self.world.actors[cell[1]][cell[0]], Enemy):
                break
            result.append(cell)
        return result

    def _record_move(self, actor: BattleActor, before: GridPoint, duration: int) -> None:
        actor.move_serial += 1
        actor.move_from, actor.move_at, actor.move_duration = before, self.time_ms, duration
        actor.ready_at = self.time_ms + duration

    def move(self, actor: BattleActor, direction: GridPoint) -> bool:
        if direction not in DIRECTIONS:
            raise ValueError('通常移動は上下左右の1マスだけです')
        if not self.can_act(actor):
            return False
        actor.direction = direction
        if self.time_ms < actor.ready_at - 1e-7:
            return False
        before = self.position(actor)
        result = self.world.move_actor(actor.entity, *direction)
        if result.moved:
            duration = self.motion['duration_ms'] if actor is self.player else actor.profile['move_ms']
            self._record_move(actor, before, duration)
        return result.moved

    def select_evade_target(self, frontal: bool = True, unused: bool = True,
                            stationary: bool = False) -> BattleActor | None:
        """狙われている攻撃から発動時刻・距離・ID順に選ぶ。技術回避は正面限定。"""
        player_position = self.position(self.player)
        phase_key = 'stationary_phases' if stationary else 'frontal_phases' if frontal else 'arrow_phases'
        phases = {PHASE_KEYS.index(phase) for phase in self.settings['evasion'][phase_key]}
        candidates = []
        for enemy in self.enemies:
            if enemy.hp <= 0 or not enemy.action or self.phase(enemy) not in phases:
                continue
            if (self.player.actor_id in enemy.action.hit_ids or enemy.action.suppressed):
                continue
            if unused and (enemy.actor_id, enemy.action.cycle) in self.used_evades:
                continue
            if player_position not in self.attack_cells(enemy):
                continue
            ex, ey = self.position(enemy)
            dx, dy = ex - player_position[0], ey - player_position[1]
            if frontal and not self._is_in_front(enemy, self.player):
                continue
            candidates.append((enemy.action.active_at, abs(dx) + abs(dy), enemy.actor_id, enemy))
        return min(candidates, key=lambda item: item[:3])[3] if candidates else None

    def evade(self, kind: str, direction: GridPoint | None = None) -> bool:
        """Q/E/Shiftは正面の敵の攻撃ごとに1回。矢印回避は別管理。"""
        actor = self.player
        if not self.can_act(actor) or (kind != 'stationary' and self.time_ms < actor.ready_at - 1e-7):
            return False
        arrow = kind == 'arrow'
        target = self.select_evade_target(frontal=not arrow, unused=not arrow, stationary=kind == 'stationary')
        if target is None:
            if not arrow:
                self.notify('回避は構えから命中前に！ 対象なし／使用済み' if kind == 'stationary'
                            else '正面に回避対象がいない、またはこの攻撃への回避は使用済み')
            return False
        if kind == 'stationary':
            token = (target.actor_id, target.action.cycle)
            self.used_evades.add(token)
            self.guarded_attacks.add(token)
            actor.dodge_until = self.time_ms + self.settings['evasion']['stationary_lock_ms']
            actor.ready_at = actor.dodge_until
            self.notify(f'その場回避：{target.actor_id}番の攻撃を見切る準備')
            return True
        dx, dy = actor.direction
        directions = {'back': (-dx, -dy), 'side': (-dy, dx), 'diagonal': (dx - dy, dy + dx)}
        if arrow:
            if direction not in DIRECTIONS:
                raise ValueError('矢印回避は上下左右です')
            toward = tuple(-n for n in target.direction)
            if direction == toward:
                return self.move(actor, direction)  # 前進は通常移動。
            actor.direction = toward  # 後退・横移動中も敵へ正面を向ける。
        elif kind in directions:
            direction = directions[kind]
        else:
            raise ValueError('未知の回避です')
        before = self.position(actor)
        result = self.world.evade_actor(actor.entity, *direction)
        if not result.moved:
            self.notify('回避先が塞がれている')
            return False  # 失敗した入力は回避権を消費しない。
        evade = self.settings['evasion']
        actor.dodge_until = self.time_ms + evade['duration_ms']
        actor.invulnerable_until = self.time_ms + evade['invulnerable_ms']
        self._record_move(actor, before, evade['duration_ms'])
        if not arrow:
            self.used_evades.add((target.actor_id, target.action.cycle))
        step_name = ('バックステップ' if direction == target.direction else 'サイドステップ') if arrow else {'back': '後退', 'side': '横回避', 'diagonal': '斜め回避'}[kind]
        self.notify(f'{target.actor_id}番の攻撃を{step_name}')
        return True

    def move_player(self, direction: GridPoint) -> bool:
        """矢印のみ。狙われていれば方向回避、それ以外は通常移動。"""
        if direction not in DIRECTIONS:
            raise ValueError('矢印は上下左右です')
        if self.select_evade_target(frontal=False, unused=False) is not None:
            return self.evade('arrow', direction)
        return self.move(self.player, direction)

    def _targets(self, actor: BattleActor) -> list[BattleActor]:
        return self.enemies if actor is self.player else [self.player]

    def _finish_actions(self) -> None:
        for actor in self.actors:
            if actor.action and self.phase(actor) < 0:
                self.used_evades.discard((actor.actor_id, actor.action.cycle))
                self.guarded_attacks.discard((actor.actor_id, actor.action.cycle))
                self.avoided_attacks.discard((actor.actor_id, actor.action.cycle))
                actor.action = None
                if actor is not self.player:
                    actor.think_at = self.time_ms + actor.profile['wait_ms']

    def _point_towards(self, actor: BattleActor, target: GridPoint) -> GridPoint:
        x, y = self.position(actor)
        dx, dy = target[0] - x, target[1] - y
        if dx == dy == 0:
            return actor.direction
        return ((1 if dx > 0 else -1), 0) if abs(dx) >= abs(dy) else (0, (1 if dy > 0 else -1))

    def _track_attacks(self) -> None:
        for enemy in self.enemies:
            if enemy.hp > 0 and enemy.action and self.phase(enemy) in enemy.action.spec.tracking_phases:
                enemy.direction = self._point_towards(enemy, self.position(self.player))

    def _ally_blocks_player(self, enemy: BattleActor, player_position: GridPoint) -> bool:
        """プレイヤーと同じ列にいる味方が間に入っているかを調べる。"""
        x, y = self.position(enemy)
        px, py = player_position
        if x != px and y != py:
            return False
        dx, dy = self._point_towards(enemy, player_position)
        for n in range(1, abs(px - x) + abs(py - y)):
            cx, cy = x + dx * n, y + dy * n
            if self.world.terrain[cy][cx] != Tile.FLOOR:
                return False
            if isinstance(self.world.actors[cy][cx], Enemy):
                return True
        return False

    def _enemy_decisions(self) -> None:
        """同時刻の判断は開始時の占有を参照し、移動先をID順に予約する。"""
        occupied = {self.position(a) for a in self.actors if a.hp > 0}
        reserved = set()
        intents = []
        for enemy in self.enemies:
            if (enemy.hp <= 0 or enemy.action or self.time_ms < max(enemy.think_at, enemy.ready_at) - 1e-7):
                continue
            profile = enemy.profile
            key = profile['attack_sequence'][enemy.attack_index % len(profile['attack_sequence'])]
            spec = enemy.attacks[key]
            enemy.think_at = self.time_ms + profile['observe_ms']
            player_position = self.position(self.player)
            if self._ally_blocks_player(enemy, player_position):
                continue
            if profile['behavior'] == 'bait_and_punish':
                pphase = self.phase(self.player)
                if pphase in (0, 1, 2):
                    if self.position(enemy) in self.attack_cells(self.player):
                        toward = self._point_towards(enemy, player_position)
                        intents.append((enemy, tuple(-n for n in toward)))
                    enemy.target = None
                    continue
                toward = self._point_towards(enemy, player_position)
                enemy.direction = toward
                if not self.reaction_only and pphase < 0 and player_position in self.attack_cells(enemy, spec):
                    continue
            if enemy.target is None:
                enemy.target = player_position
                enemy.approach_left = profile['approach_steps']
            enemy.direction = self._point_towards(enemy, enemy.target)
            if enemy.target in self.attack_cells(enemy, spec):
                if self.attack(enemy, key):
                    enemy.attack_index += 1
            else:
                intents.append((enemy, enemy.direction))
                enemy.approach_left -= 1
                if enemy.approach_left <= 0:
                    enemy.target = None
        for enemy, direction in intents:
            x, y = self.position(enemy)
            destination = x + direction[0], y + direction[1]
            if destination in occupied or destination in reserved:
                continue
            if self.move(enemy, direction):
                reserved.add(destination)

    def _is_in_front(self, actor: BattleActor, observer: BattleActor) -> bool:
        ax, ay = self.position(actor)
        ox, oy = self.position(observer)
        dx, dy = ax - ox, ay - oy
        fx, fy = observer.direction
        return dx * fy - dy * fx == 0 and dx * fx + dy * fy > 0

    def _is_side(self, attacker: BattleActor, defender: BattleActor) -> bool:
        ax, ay = self.position(attacker)
        dx, dy = self.position(defender)
        vx, vy = ax - dx, ay - dy
        dot = vx * defender.direction[0] + vy * defender.direction[1]
        return dot <= 0 if self.settings['evasion']['side_includes_back'] else dot == 0

    def _resolve_hits(self) -> None:
        """開始状態から候補を集める。同時命中は反映順に依存させない。"""
        candidates = []
        for actor in self.actors:
            if (actor.hp <= 0 or self.phase(actor) != 2 or actor.action.suppressed
                    or self.time_ms < actor.action.impact_at - 1e-7):
                continue
            for other in self._targets(actor):
                token = (actor.actor_id, actor.action.cycle)
                if (other is self.player and (token in self.guarded_attacks or actor.action.reaction == 'evade')
                        and other.actor_id not in actor.action.hit_ids
                        and self.position(other) in self.attack_cells(actor)):
                    actor.action.hit_ids.add(other.actor_id)
                    self.guarded_attacks.discard(token)
                    self.avoided_attacks.add(token)
                    self.evade_count += 1
                    self.last_evade_at = self.time_ms
                    self.last_evade_direction = other.direction
                    self.notify(f'その場回避成功！ {actor.actor_id}番の攻撃を見切った')
                    continue
                if (other.hp > 0 and other.actor_id not in actor.action.hit_ids
                        and self.time_ms >= other.invulnerable_until - 1e-7
                        and self.position(other) in self.attack_cells(actor)):
                    candidates.append((actor, other))
        suppressed = set()
        for enemy in self.enemies:
            player = self.player
            if (self.reaction_only or enemy.hp <= 0 or self.phase(enemy) != 2 or self.phase(player) != 2
                    or (enemy.actor_id, enemy.action.cycle) in self.avoided_attacks
                    or enemy.action.suppressed or player.action.suppressed
                    or player.direction != tuple(-n for n in enemy.direction)
                    or self.position(player) not in self.attack_cells(enemy)
                    or self.position(enemy) not in self.attack_cells(player)):
                continue
            difference = player.action.active_at - enemy.action.active_at
            if abs(difference) < 1e-7:
                continue
            loser = player if difference > 0 else enemy
            loser.action.suppressed = True
            suppressed.add(loser.actor_id)
            if any(a is loser for a, _ in candidates):
                self.notify('かち合い負け' if loser is player else f'{enemy.actor_id}番の敵とのかち合い勝ち')
        results: list[HitResult] = []
        for actor, other in candidates:
            if actor.actor_id in suppressed or actor.action.suppressed:
                continue
            side = self._is_side(actor, other)
            recovery = self.phase(other) == 3
            spec = actor.action.spec
            damage = max(self.settings['minimum_damage'], spec.damage - (0 if side else other.defense))
            if recovery:
                damage += spec.recovery_bonus
            counter = (not self.reaction_only and actor is self.player
                       and spec.counter and self.phase(other) == 1)
            guarded = other is self.player and self.guarding and self._is_in_front(actor, other)
            if guarded:
                guard = self.settings['guard']
                damage = max(guard['minimum_damage'], ceil(damage * guard['damage_multiplier']))
            results.append((actor, other, damage, side, recovery, counter, guarded))
        if self.reaction_only:
            self._resolve_hit_priority(results)
        self._apply_hits(results)

    def _resolve_hit_priority(self, results: list[HitResult]) -> None:
        """強攻撃の溜めを被弾で中断し、相互射程の攻撃は先着を優先する。"""
        hits = {(actor.actor_id, other.actor_id) for actor, other, *_ in results}
        for actor, other, *_ in results:
            phase = self.phase(other)
            if (other is self.player and phase in (0, 1)
                    and other.action.spec is other.attacks['charged']):
                self._interrupt_attack(other)
                continue
            if (phase not in (0, 1, 2) or other.action.suppressed
                    or actor.actor_id in other.action.hit_ids
                    or (other.actor_id, actor.actor_id) in hits
                    or self.position(actor) not in self.attack_cells(other)):
                continue
            self._interrupt_attack(other)

    def _interrupt_attack(self, actor: BattleActor) -> None:
        action = actor.action
        action.suppressed = True
        action.interrupted = True
        if actor is self.player and self.held_attack_cycle == action.cycle:
            self.held_attack_cycle = None
        self.guarded_attacks.discard((actor.actor_id, action.cycle))
        action.started_ms = self.time_ms - sum(action.spec.phases_ms[:3])

    def _apply_hits(self, results: list[HitResult]) -> None:
        for actor, other, damage, side, recovery, counter, guarded in results:
            if actor.action is not None:
                actor.action.hit_ids.add(other.actor_id)
            other.hp = max(0, other.hp - damage)
            other.last_hit_at = self.time_ms
            other.last_hit_direction = actor.direction
            self.events.append({'at': self.time_ms, 'attacker': actor.actor_id,
                                'target': other.actor_id, 'damage': damage,
                                'side': side, 'recovery': recovery, 'counter': counter, 'guarded': guarded})
            if guarded:
                self.guard_count += 1
            if actor is self.player:
                self.side_count += int(side)
                self.recovery_count += int(recovery)
            elif recovery:
                self.enemy_punishes += 1
            if counter:
                self.counter_count += 1
                self._interrupt_attack(other)
                if actor is self.player and actor.action is None:
                    spec = actor.attacks['weak']
                    visual = BattleAction(spec, self.time_ms - sum(spec.phases_ms[:2]), actor.cycle)
                    self.counter_motion = visual, actor.direction
            label = ('防御！ ' if guarded else '') + ('カウンター成功・攻撃中断！ ' if counter else '')
            label += ('側面・' if side else '') + ('残心に反撃' if recovery else '命中')
            self.notify(f'{actor.name} → {other.name}：{label} {damage}ダメージ')
        for enemy in self.enemies:
            if enemy.hp <= 0 and enemy.actor_id not in self.defeated_positions:
                self.defeated_positions[enemy.actor_id] = self.position(enemy)
                self.world.remove_actor(enemy.entity)
                self.used_evades = {key for key in self.used_evades if key[0] != enemy.actor_id}
                self.guarded_attacks = {key for key in self.guarded_attacks if key[0] != enemy.actor_id}
                self.avoided_attacks = {key for key in self.avoided_attacks if key[0] != enemy.actor_id}

    def _next_event(self, target: float) -> float:
        times = [target]
        if self.guard_held and self.guard_at > self.time_ms + 1e-7:
            times.append(self.guard_at)
        for actor in self.actors:
            if actor.hp <= 0:
                continue
            if actor.invulnerable_until > self.time_ms + 1e-7:
                times.append(actor.invulnerable_until)
            if actor.action:
                if actor.action.impact_at > self.time_ms + 1e-7:
                    times.append(actor.action.impact_at)
                end = actor.action.started_ms
                for duration in actor.action.spec.phases_ms:
                    end += duration
                    if end > self.time_ms + 1e-7:
                        times.append(end)
                        break
            elif actor is not self.player:
                when = max(actor.think_at, actor.ready_at)
                if when > self.time_ms + 1e-7:
                    times.append(when)
        return min(times)

    def step(self, delta_ms: float) -> None:
        if not isinstance(delta_ms, (int, float)) or not isfinite(delta_ms) or delta_ms < 0:
            raise ValueError('経過時間は有限の0以上の数値が必要です')
        target = self.time_ms + delta_ms
        while not self.finished:
            self._finish_actions()
            self._track_attacks()
            self._enemy_decisions()
            self._resolve_hits()
            if self.time_ms >= target - 1e-7 or self.finished:
                break
            self.time_ms = self._next_event(target)
        if self.finished:
            self._finished_elapsed_ms += target - self.time_ms
