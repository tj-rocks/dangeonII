"""複数敵が独立した時間で行動する、描画から独立したマス戦闘。"""
from dataclasses import dataclass, field, replace
from math import ceil, isfinite
from random import random, randrange
from typing import Any, TypeAlias

from game.system.configuration import load_settings
from game.system.gameplay.guild import proof_quest_shortfall
from game.system.gameplay.player_state import PlayerState, PlayerStatusRules
from game.system.gameplay.dungeon import Enemy, Item, MoveResult, Player, Tile
from ..enemy.ai import EnemyAI, choose_enemy_action, point_towards
from .scene import BattleScene, BattleSpawn, load_battle_scene
from game.system.logs.tracing import logger, trace_class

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
    max_hp_damage_percent: int
    recovery_bonus: int
    reach: int
    tracking_phases: tuple[int, ...]
    impact_delay_ms: int

    @classmethod
    def from_dict(cls, data: BattleConfig) -> "BattleAttack":
        phases = data['phases_ms']
        if set(phases) != set(PHASE_KEYS):
            raise ValueError('phases_msには構え・溜め・攻撃・残心が必要です')
        durations = tuple(positive(phases[key], key) for key in PHASE_KEYS)
        if not isinstance(data['name'], str) or not data['name']:
            raise ValueError('攻撃名が必要です')
        tracking = data['tracking_phases']
        if not isinstance(tracking, list) or any(p not in ('prepare', 'charge') for p in tracking):
            raise ValueError('追従できるのは構え・溜めだけです')
        delay = positive(data['impact_delay_ms'], 'impact_delay_ms', True)
        if delay >= durations[2]:
            raise ValueError('impact_delay_msは攻撃フェーズの長さ未満にしてください')
        hp_percent = positive(data['max_hp_damage_percent'], 'max_hp_damage_percent', True)
        if hp_percent > 100:
            raise ValueError('max_hp_damage_percentは100以下にしてください')
        return cls(data['name'], durations, hp_percent,
                   positive(data['recovery_bonus'], 'recovery_bonus', True),
                   positive(data['reach'], 'reach'),
                   tuple(PHASE_KEYS.index(p) for p in tracking), delay)


@dataclass
class BattleAction:
    spec: BattleAttack
    started_ms: float
    cycle: int
    late_charge_start_ms: float | None = None
    hit_ids: set[int] = field(default_factory=set)
    suppressed: bool = False
    interrupted: bool = False
    reaction: str | None = None
    charge_elapsed_ms: float | None = None
    dodge_synced: bool = False
    lunge_tiles: int | None = None
    prepare_resolved: bool = False
    sound_played: bool = False

    @property
    def windup_ms(self) -> int:
        """構えと溜めを合わせた、攻撃フェーズ開始までの長さ。"""
        return sum(self.spec.phases_ms[:2])

    @property
    def strike_end_ms(self) -> int:
        """攻撃フェーズ終了（残心開始）までの長さ。"""
        return sum(self.spec.phases_ms[:3])

    @property
    def impact_at(self) -> float:
        return self.active_at + self.spec.impact_delay_ms

    @property
    def active_at(self) -> float:
        return self.started_ms + self.windup_ms

    @property
    def recovery_at(self) -> float:
        return self.active_at + self.spec.phases_ms[2]

    def phase_at(self, now_ms: float) -> int:
        """指定時刻の所作番号を返し、終了後は-1を返す。"""
        elapsed = now_ms - self.started_ms
        end = 0
        for index, duration in enumerate(self.spec.phases_ms):
            end += duration
            if elapsed < end - 1e-7:
                return index
        return -1

    def is_late_charge(self, now_ms: float) -> bool:
        """溜めの後半かを描画と回避判定で共通に使う。"""
        if self.suppressed or self.late_charge_start_ms is None or self.phase_at(now_ms) != 1:
            return False
        elapsed = now_ms - self.started_ms - self.spec.phases_ms[0]
        return elapsed + 1e-7 >= self.late_charge_start_ms


class ChargePhaseRules:
    """溜め時間から回避可能になる境界を計算する。"""

    def __init__(self, config: BattleConfig) -> None:
        self.short_ms = positive(config['short_charge_ms'], 'charge_split.short_charge_ms')
        self.long_ms = positive(config['long_charge_ms'], 'charge_split.long_charge_ms')
        self.short_percent = config['short_late_percent']
        self.long_percent = config['long_late_percent']
        if self.short_ms >= self.long_ms:
            raise ValueError('charge_splitの溜め時間は短い順に指定してください')
        if any(type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 100
               for value in (self.short_percent, self.long_percent)):
            raise ValueError('charge_splitの割合は0〜100の有限数にしてください')
        if self.short_percent < self.long_percent:
            raise ValueError('charge_splitの短い溜めの後半割合は長い溜め以上にしてください')

    def late_start_ms(self, charge_ms: int) -> float:
        ratio = max(0, min(1, (charge_ms - self.short_ms) / (self.long_ms - self.short_ms)))
        late_percent = self.short_percent + (self.long_percent - self.short_percent) * ratio
        return charge_ms * (100 - late_percent) / 100


@dataclass
class BattleActor:
    actor_id: int
    entity: Player | Enemy
    name: str
    state: PlayerState
    direction: tuple[int, int]
    attacks: dict[str, BattleAttack]
    profile: dict
    action: BattleAction | None = None
    cycle: int = 0
    ready_at: float = 0
    think_at: float = 0
    target: tuple[int, int] | None = None
    approach_left: int = 0
    attack_index: int = 0
    move_serial: int = 0
    move_from: tuple[int, int] | None = None
    move_to: GridPoint | None = None
    move_at: float = 0
    move_duration: int = 0
    move_result: MoveResult | None = None
    move_keeps_facing: bool = False
    last_hit_at: float | None = None
    last_hit_direction: tuple[int, int] = (0, 0)
    last_evade_at: float | None = None
    last_evade_direction: GridPoint = (0, 0)
    player_detected: bool = False
    stunned_until: float = 0

    @property
    def hp(self):
        return self.state.hp

    @hp.setter
    def hp(self, value):
        self.state.hp = value

    @property
    def max_hp(self):
        return self.state.max_hp

    @max_hp.setter
    def max_hp(self, value):
        self.state.max_hp = value

    @property
    def attack_power(self):
        return self.state.attack_power

    @attack_power.setter
    def attack_power(self, value):
        self.state.attack_power = value

    @property
    def damage_reduction_percent(self):
        return self.state.damage_reduction_percent

    @damage_reduction_percent.setter
    def damage_reduction_percent(self, value):
        self.state.damage_reduction_percent = value

    @property
    def move_midpoint_at(self) -> float:
        return self.move_at + self.move_duration / 2


class DamageCalculator:
    """戦闘で確定した命中条件から、敵味方共通のダメージを計算する。"""

    def __init__(self, settings: BattleConfig) -> None:
        self.minimum_damage = positive(settings['minimum_damage'], 'minimum_damage', True)
        self.counter_multiplier = settings['counter_damage_multiplier']
        if (type(self.counter_multiplier) not in (int, float)
                or not isfinite(self.counter_multiplier) or self.counter_multiplier < 1):
            raise ValueError('counter_damage_multiplierは1以上の有限な数値にしてください')

    def calculate(self, attacker: BattleActor, defender: BattleActor, attack: BattleAttack,
                  *, side: bool = False, recovery: bool = False, counter: bool = False) -> int:
        base = attacker.attack_power * 100 + defender.max_hp * attack.max_hp_damage_percent
        reduction = 0 if side else min(100, defender.damage_reduction_percent)
        reduced = base * (100 - reduction) / 10_000
        if counter:
            reduced *= self.counter_multiplier
        damage = max(self.minimum_damage, int(reduced))
        return damage + attack.recovery_bonus if recovery else damage


HitResult: TypeAlias = tuple[BattleActor, BattleActor, int, bool, bool, bool]


@dataclass(frozen=True)
class SpaceTap:
    input_ms: float
    origin: GridPoint
    direction: GridPoint
    evade_at: float | None


class BattleActorFactory:
    """戦闘用プロファイルを検証し、BattleActorと攻撃仕様を構築する。"""

    def __init__(self, settings: BattleConfig) -> None:
        self.settings = settings

    def create(self, number: int, spawn: BattleSpawn) -> BattleActor:
        profile = spawn.profile
        hp = positive(profile['hp'], 'hp')
        attack_power = positive(profile['attack_power'], 'attack_power', True)
        reduction = positive(profile['damage_reduction_percent'], 'damage_reduction_percent', True)
        if reduction > 100:
            raise ValueError('damage_reduction_percentは100以下にしてください')
        if number != 0 and 'charge_damage_reduction_percent' in profile:
            charge_reduction = positive(profile['charge_damage_reduction_percent'],
                                        'charge_damage_reduction_percent', True)
            if charge_reduction > 100:
                raise ValueError('charge_damage_reduction_percentは100以下にしてください')
        direction = spawn.direction
        if direction not in DIRECTIONS:
            raise ValueError('向きは上下左右の単位ベクトルが必要です')
        attacks = self.build_attacks(number, profile)
        if number == 0:
            if not {'weak', 'charged'} <= attacks.keys():
                raise ValueError('Playerにはweakとchargedが必要です')
        else:
            self.validate_enemy_profile(profile, attacks)
        return BattleActor(number, spawn.entity, profile['name'], PlayerState(hp, hp, attack_power, reduction), direction, attacks, profile)

    def build_attacks(self, number: int, profile: dict) -> dict[str, BattleAttack]:
        """攻撃定義から、主人公・敵別の調整を反映した攻撃仕様を作る。"""
        recovery_ms = None
        if number != 0 and 'recovery_ms' in profile:
            recovery_ms = positive(profile['recovery_ms'], 'recovery_ms')
        track_prepare = profile.get('prepare_tracks_target', False) if number != 0 else False
        if type(track_prepare) is not bool:
            raise ValueError('prepare_tracks_targetは真偽値にしてください')
        attacks = {}
        for key, data in profile['attacks'].items():
            if number == 0 and key == 'charged':
                data = self._resolve_charged(data)
            spec = BattleAttack.from_dict(data)
            if number == 0 and 'weapon_type' in profile:
                weapon_type = profile['weapon_type']
                for name in ('prepare_multiplier', 'recovery_multiplier'):
                    value = weapon_type[name]
                    if type(value) not in (int, float) or not isfinite(value) or value <= 0:
                        raise ValueError(f'weapon_type.{name}は有限の正の数値にしてください')
                prepare, charge, strike, recovery = spec.phases_ms
                prepare = max(1, round(prepare * weapon_type['prepare_multiplier']))
                recovery = max(1, round(recovery * weapon_type['recovery_multiplier']))
                reach = positive(weapon_type['reach'][key], f'weapon_type.reach.{key}')
                percentages = weapon_type['distance_damage_percent']
                if (not isinstance(percentages, list) or len(percentages) < reach
                        or any(type(value) is not int or value < 0 for value in percentages)):
                    raise ValueError('武器種の距離別ダメージ補正が不正です')
                spec = replace(spec, phases_ms=(prepare, charge, strike, recovery), reach=reach)
            if recovery_ms is not None:
                spec = replace(spec, phases_ms=(*spec.phases_ms[:3], recovery_ms))
            if track_prepare and 0 not in spec.tracking_phases:
                spec = replace(spec, tracking_phases=(0, *spec.tracking_phases))
            attacks[key] = spec
        if not attacks:
            raise ValueError('攻撃が必要です')
        return attacks

    def _resolve_charged(self, data: BattleConfig) -> BattleConfig:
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
        return data

    @staticmethod
    def validate_enemy_profile(profile: dict, attacks: dict[str, BattleAttack]) -> None:
        if profile['behavior'] not in ('approach_and_attack', 'bait_and_punish'):
            raise ValueError('未知の敵behaviorです')
        if not profile['attack_sequence'] or any(k not in attacks for k in profile['attack_sequence']):
            raise ValueError('attack_sequenceには定義済みの技が必要です')
        for key in ('observe_ms', 'move_ms', 'wait_ms', 'approach_steps'):
            positive(profile[key], key)
        if 'detection_range_tiles' in profile or 'lose_sight_range_tiles' in profile:
            detection = positive(profile['detection_range_tiles'], 'detection_range_tiles', True)
            lost = positive(profile['lose_sight_range_tiles'], 'lose_sight_range_tiles', True)
            if lost < detection:
                raise ValueError('lose_sight_range_tilesはdetection_range_tiles以上にしてください')
        if 'feint' in profile:
            feint = profile['feint']
            if not isinstance(feint, dict):
                raise ValueError('feintにはprobabilityとrecovery_msが必要です')
            probability = feint['probability']
            if type(probability) not in (int, float) or not isfinite(probability) or not 0 <= probability <= 1:
                raise ValueError('feint.probabilityは0〜1の有限の数値にしてください')
            positive(feint['recovery_ms'], 'feint.recovery_ms')
        if 'prepare_timing' in profile:
            timing = profile['prepare_timing']
            short = positive(timing['short_ms'], 'prepare_timing.short_ms')
            long = positive(timing['long_ms'], 'prepare_timing.long_ms')
            probability = timing['long_probability']
            if long < short:
                raise ValueError('prepare_timing.long_msはshort_ms以上にしてください')
            if type(probability) not in (int, float) or not 0 <= probability <= 1:
                raise ValueError('prepare_timing.long_probabilityは0〜1の数値にしてください')
        if 'charge_range_ms' in profile:
            bounds = profile['charge_range_ms']
            if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                raise ValueError('charge_range_msには最短・最長の2値が必要です')
            minimum, maximum = (positive(value, 'charge_range_ms') for value in bounds)
            if minimum > maximum:
                raise ValueError('charge_range_msは最短、最長の順に指定してください')


@trace_class(info_methods=('__init__', 'attack', 'move', 'step', 'react', 'press_space', 'press_guard', 'release_guard'))
class BattleSession:
    """位置の正本はDungeon。戦闘状態・攻撃サイクルはキャラごとに保持。"""

    def __init__(self, scene_name: str | None = None, settings: BattleConfig | None = None,
                 *, scene: BattleScene | None = None, player_growth: dict[str, int] | None = None,
                 player_state: PlayerState | None = None, training: bool = False) -> None:
        self.settings = load_settings('combat.yml')['battle'] if settings is None else settings
        self.charge_phase_rules = ChargePhaseRules(self.settings['charge_split'])
        self.charge_damage_reduction_percent = positive(
            self.settings['charge_damage_reduction_percent'], 'charge_damage_reduction_percent', True)
        if self.charge_damage_reduction_percent > 100:
            raise ValueError('charge_damage_reduction_percentは100以下にしてください')
        self.training = training
        self._actor_factory = BattleActorFactory(self.settings)
        self._enemy_ai = EnemyAI()
        player_settings = load_settings('player.yml')
        self.status_rules = PlayerStatusRules(player_settings['status_rules'])
        self.motion = dict(player_settings['walk'])
        movement = player_settings['combat_movement']
        self._maneuver_ms = positive(movement['duration_ms_per_tile'], 'combat_movement.duration_ms_per_tile')
        self._dash_tiles = positive(movement['dash_tiles'], 'dash_tiles', True)
        self._backstep_tiles = positive(movement['backstep_tiles'], 'backstep_tiles', True)
        self.player_hit_stun_ms = positive(player_settings['hit_stun_ms'], 'hit_stun_ms', True)
        positive(self.motion['duration_ms'], '移動時間')
        try:
            scene = load_battle_scene(self.settings, scene_name) if scene is None else scene
            self.scene_name, self.scene_title = scene.name, scene.title
            self.world = scene.world
            self.engagement_radius = scene.engagement_radius
            state = player_state if player_state is not None else PlayerState.create(player_growth)
            self.motion['duration_ms'] = self.status_rules.walk_duration_ms(state, self.motion['duration_ms'])
            profile = {**scene.player.profile, 'attack_power': state.attack_power,
                       'damage_reduction_percent': min(100, state.damage_reduction_percent)}
            if state.weapon_id is not None:
                weapon = (state.weapon_instances[state.weapon_id] if state.weapon_id in state.weapon_instances
                          else load_settings('weapons.yml')[state.weapon_id])
                profile['weapon_type'] = load_settings('weapon_types.yml')[weapon['weapon_type']]
            self.player = self._create_actor(0, replace(scene.player, profile=profile))
            self.player.state = state
            self._weapon_id = state.weapon_id
            self.enemies = []
            for number, spawn in enumerate(scene.enemies, 1):
                state = self._create_actor(number, spawn)
                state.think_at = positive(spawn.delay_ms, 'delay_ms', True)
                self.enemies.append(state)
            if not self.enemies and self.engagement_radius is None:
                raise ValueError('戦闘シーンには敵が必要です')
            self._next_enemy_id = len(self.enemies) + 1
            self.time_ms = 0.0
            self._finished_elapsed_ms = 0.0
            self._equipment_skill_rules = load_settings('equipment_combat_skills.yml')
            skill_rules = self._equipment_skill_rules
            if (not isinstance(skill_rules, dict)
                    or type(skill_rules.get('full_strength_count')) is not int
                    or skill_rules['full_strength_count'] <= 0
                    or type(skill_rules.get('critical_chance')) not in (int, float)
                    or not isfinite(skill_rules['critical_chance'])
                    or not 0 <= skill_rules['critical_chance'] <= 1
                    or type(skill_rules.get('critical_multiplier')) not in (int, float)
                    or not isfinite(skill_rules['critical_multiplier'])
                    or skill_rules['critical_multiplier'] < 1):
                raise ValueError('equipment_combat_skills.ymlの会心率・会心倍率・スキル数が不正です')
            self.defeated_positions = {}
            self._pending_guild_drops = []  # (位置, 証, 敵ID, 受注した依頼)
            self.floor_battles = None  # 同じダンジョンの探索済み階の戦闘を返す関数（探索側が設定）
            self.evade_count = 0
            self.last_evade_at: float | None = None
            self.last_evade_direction = self.player.direction
            self.guarding = False
            self.guard_started_at = None
            guard = self.settings['guard']
            self.guard_reduction_percent = positive(guard['damage_reduction_percent'], 'guard.damage_reduction_percent', True)
            self.dodge_input_interval_ms = positive(guard['dodge_input_interval_ms'], 'guard.dodge_input_interval_ms', True)
            self.last_dodge_input_at: float | None = None
            self.dodge_attack_followthrough_ms = positive(
                guard['dodge_attack_followthrough_ms'], 'guard.dodge_attack_followthrough_ms')
            if self.guard_reduction_percent > 100:
                raise ValueError('guard.damage_reduction_percentは100以下にしてください')
            self.enemy_reactions = self.settings['enemy_reactions']
            for key in ('prepare_evade_percent', 'recovery_evade_percent'):
                chance = self.enemy_reactions[key]
                if type(chance) is not int or not 0 <= chance <= 100:
                    raise ValueError(f'enemy_reactions.{key}は0〜100の整数にしてください')
            self._backstep_tap: SpaceTap | None = None
            self._backstep_released = False
            self._backstep_at = None
            self._dash_tap: SpaceTap | None = None
            self._dash_weak_at: float | None = None
            self._dash_first_at = 0.0
            self.last_backstep_at = None
            self.last_backstep_direction = self.player.direction
            self._backstep_visual_distance = 0.0
            evade_effect = load_settings('renderer.yml')['battle']['evade_effect']
            self.evade_peak_delay_ms = positive(guard['dodge_peak_delay_ms'], 'guard.dodge_peak_delay_ms')
            self._evade_retreat_tiles = evade_effect['retreat_tiles']
            self._evade_return_ms = positive(guard['dodge_return_ms'], 'guard.dodge_return_ms', True)
            self.held_attack_cycle = None
            self.counter_count = 0
            self.counter_motion: tuple[BattleAction, tuple[int, int]] | None = None
            self.enemy_punishes = 0
            self.side_count = 0
            self.message = 'Spaceで攻撃。Shiftで防御、命中直前ならドッジ。'
            self.message_at = 0
            self.events = []
            self._sound_events = []
            self._attack_sound_lead_ms = positive(
                load_settings('music.yml')['audio']['attack_lead_ms'], 'attack_lead_ms', True)
            self.retreat_ms = positive(self.settings['reaction']['retreat_ms'], 'reaction.retreat_ms')
            self._double_tap_ms = positive(
                load_settings('setting.yml')['battle_input']['double_tap_ms'], 'battle_input.double_tap_ms')
            self.damage_calculator = DamageCalculator(self.settings)
            if self.settings['charge_input']['release_policy'] not in ('cancel', 'weak', 'finish'):
                raise ValueError('charge_input.release_policyが不正です')
            if type(self.settings['evasion']['side_includes_back']) is not bool:
                raise ValueError('side_includes_backは真偽値が必要です')
        except (KeyError, TypeError) as error:
            raise ValueError(f'combat.yml: battleの設定が不足または不正です: {error}') from error

    def _create_actor(self, number: int, spawn: BattleSpawn) -> BattleActor:
        return self._actor_factory.create(number, spawn)

    @property
    def actors(self) -> list[BattleActor]:
        return [self.player, *self.enemies]

    @property
    def finished(self) -> bool:
        return self.player.hp <= 0 or all(e.hp <= 0 for e in self.enemies)

    def spawn_enemy(self, spawn: BattleSpawn, position: GridPoint) -> None:
        """探索中の同じ主人公と盤面に増援を配置する。"""
        if self.player.hp <= 0 or self.engagement_radius is None:
            raise ValueError('探索で主人公が生存している場合に増援を配置できます')
        enemy = self._create_actor(self._next_enemy_id, spawn)
        self.world.place(spawn.entity, *position)
        self._next_enemy_id += 1
        self.time_ms = self.visual_time_ms
        self._finished_elapsed_ms = 0.0
        enemy.think_at = self.time_ms
        self.enemies[:] = [actor for actor in self.enemies if actor.hp > 0]
        self.enemies.append(enemy)
        self.defeated_positions.clear()
        self._finish_actions()

    def despawn_enemy(self, enemy: BattleActor) -> None:
        """生存中の探索敵を盤面と戦闘から取り除く。"""
        self.world.remove_actor(enemy.entity)
        self.enemies.remove(enemy)

    def position(self, actor: BattleActor) -> GridPoint:
        if actor.actor_id in self.defeated_positions:
            return self.defeated_positions[actor.actor_id]
        return self.world.position_of(actor.entity)

    @property
    def reserved_enemy_cells(self) -> set[GridPoint]:
        return {enemy.move_to for enemy in self.enemies if enemy.hp > 0 and enemy.move_to is not None}

    def enemy_draw_position(self, enemy: BattleActor) -> tuple[float, float]:
        """占有マスの切り替えをまたいで、出発地点から到着地点まで補間する。"""
        if enemy.move_to is None or enemy.hp <= 0:
            return self.position(enemy)
        x, y = enemy.move_from
        nx, ny = enemy.move_to
        progress = max(0, min(1, (self.time_ms - enemy.move_at) / enemy.move_duration))
        return x + (nx - x) * progress, y + (ny - y) * progress

    def phase(self, actor: BattleActor) -> int:
        return actor.action.phase_at(self.time_ms) if actor.action is not None else -1

    @property
    def visual_time_ms(self) -> float:
        """決着後も残っている描画の時間を進める。"""
        return self.time_ms + self._finished_elapsed_ms

    @property
    def space_action_pending(self) -> bool:
        """入力で開始した攻撃・回避・後退がまだ終わっていないか返す。"""
        now = self.visual_time_ms
        if self.player_staggered:
            return True
        if self._backstep_at is not None or (not self.finished and self._dash_weak_at is not None):
            return self.player.hp > 0
        if self.player.action is not None and self.player.action.phase_at(now) >= 0:
            return True
        if self.counter_motion is not None:
            counter, _ = self.counter_motion
            if (counter.phase_at(now) >= 0
                    and (self.last_backstep_at is None or self.last_backstep_at < counter.active_at)):
                return True
        if self.backstep_origin() is not None and now < self.player.ready_at:
            return True
        return self.dodge_recovery_pending

    @property
    def dodge_recovery_pending(self) -> bool:
        """回避後の硬直。次のドッジだけは新しい回避で上書きできる。"""
        return (self.evades_in_place
                and self.visual_time_ms < self.last_evade_at + self.evade_peak_delay_ms + self._evade_return_ms)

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

    def press_space(self, *, input_ms: float | None = None) -> bool:
        """正面から狙われていれば反応し、それ以外では通常攻撃を始める。"""
        if self.dodge_recovery_pending:
            return False
        now = self.visual_time_ms if input_ms is None else input_ms
        tap = self._backstep_tap
        if self._backstep_at is not None:
            return False
        if tap is not None and 0 <= now - tap.input_ms <= self._double_tap_ms:
            return self._schedule_backstep(tap)
        self._backstep_tap = None
        if not self.can_act(self.player):
            return False
        if any(self._threatens_player(enemy) for enemy in self.enemies):
            return self._react_to_threat(now)
        tap = self._dash_tap
        if tap is not None and self._dash_weak_at is not None and 0 <= now - tap.input_ms <= self._double_tap_ms:
            if self._dash_attack(tap):
                self._clear_dash_input()
                return True
            return False
        if self._dash_weak_at is not None:
            return False
        started = self._start_attack_input()
        if started:
            self._dash_tap = SpaceTap(now, self.position(self.player), self.player.direction, None)
            self._dash_first_at = self.time_ms
        return started

    def _schedule_backstep(self, tap: SpaceTap) -> bool:
        """反応直後の2回目のSpaceで、バックステップの実行時刻を予約する。"""
        if not self._backstep_released:
            return False
        if self.player.hp <= 0 or self.position(self.player) != tap.origin or not self._can_backstep(tap):
            self._backstep_tap = None
            return False
        self._backstep_at = max(self.visual_time_ms, self.player.ready_at)
        if tap.evade_at is not None:
            self._backstep_at = max(self._backstep_at, tap.evade_at + self.evade_peak_delay_ms)
        return True

    def press_guard(self, *, allow_dodge: bool = True) -> bool:
        """防御を開始し、溜め後半から攻撃命中前の脅威を回避する。"""
        dodge_ready = (self.last_dodge_input_at is None
                       or self.time_ms - self.last_dodge_input_at >= self.dodge_input_interval_ms)
        if allow_dodge:
            # 成功・失敗・受付間隔中の押下すべてを数える。自動防御復帰は数えない。
            self.last_dodge_input_at = self.time_ms
        if not self.can_act(self.player) or self.player_staggered:
            return False
        candidates = [enemy for enemy in self.enemies if enemy.hp > 0 and enemy.action is not None
                      and enemy.action.reaction is None
                      and (enemy.action.is_late_charge(self.time_ms)
                           or (enemy.action.phase_at(self.time_ms) == 2
                               and not enemy.action.suppressed
                               and self.time_ms < enemy.action.impact_at - 1e-7))
                      and self.player.actor_id not in enemy.action.hit_ids
                      and self.position(self.player) in self.attack_cells(enemy)]
        if self.dodge_recovery_pending and (not allow_dodge or not dodge_ready or not candidates):
            return False
        self.guarding = True
        self.guard_started_at = self.time_ms
        if allow_dodge and dodge_ready and candidates:
            enemy = min(candidates, key=lambda e: (e.action.impact_at, e.actor_id))
            enemy.action.hit_ids.add(self.player.actor_id)
            if enemy.action.phase_at(self.time_ms) == 1:
                self._release_enemy_attack(enemy, sync_dodge=True)
            self._begin_evade()
            self.evade_count += 1
            self.notify('ドッジ成功！')
        return True

    def release_guard(self, *, cancel_dodge: bool = False) -> None:
        self.guarding = False
        self.guard_started_at = None

    def _react_to_threat(self, now: float) -> bool:
        """狙われている間のSpaceを反応として処理し、成立時は後退入力待ちを記録する。"""
        self._clear_dash_input()
        previous_evade, previous_counters = self.last_evade_at, self.counter_count
        reacted = self.react()
        if reacted and (self.last_evade_at != previous_evade or self.counter_count != previous_counters):
            evade_at = self.last_evade_at if self.counter_count == previous_counters else None
            self._backstep_tap = SpaceTap(now, self.position(self.player), self.player.direction, evade_at)
            self._backstep_released = False
        return reacted

    def _clear_dash_input(self) -> None:
        """ダッシュ攻撃の入力待ち（1回目のタップと弱攻撃予約）を破棄する。"""
        self._dash_tap = None
        self._dash_weak_at = None

    def _dash_attack(self, tap: SpaceTap) -> bool:
        player = self.player
        if (self.position(player) != tap.origin or player.direction != tap.direction
                or self.time_ms < player.ready_at - 1e-7
                or not self._flat_maneuver_path(tap.origin, tap.direction, self._dash_tiles)
                or not self.attack(player, 'weak')):
            return False
        duration = self._move_maneuver(tap.origin, tap.direction, self._dash_tiles, self.time_ms)
        player.action.started_ms += duration
        self.notify('ダッシュ攻撃！')
        return True

    def _start_attack_input(self) -> bool:
        if not self.press_attack():
            return False
        self.notify('Space短押しで弱攻撃、長押しで強攻撃')
        return True

    def _can_counter_step(self, enemy: BattleActor) -> bool:
        """2マス先の敵に対し、間の1マスだけ踏み込めるか判定する。"""
        x, y = self.position(self.player)
        dx, dy = self.player.direction
        if self.position(enemy) != (x + 2 * dx, y + 2 * dy):
            return False
        nx, ny = x + dx, y + dy
        return ((getattr(self, 'magic', None) is None or not self.magic.blocks(nx, ny))
                and self.world.can_step(x, y, nx, ny) and self.world.actors[ny][nx] is None
                and (nx, ny) not in self.reserved_enemy_cells)

    def reaction_target(self) -> BattleActor | None:
        """主人公の正面から届く未使用の攻撃を、命中予定時刻と敵ID順に選ぶ。"""
        candidates = []
        for enemy in self.enemies:
            phase = self.reaction_phase(enemy)
            if phase < 0 or enemy.action.reaction is not None:
                continue
            if not self._threatens_player(enemy):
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
        phase = self.reaction_phase(enemy)
        if phase == 0:
            if not self.attack(self.player, 'weak'):
                return False
            self._interrupt_attack(self.player)
            action.started_ms = self.time_ms + self.retreat_ms - action.windup_ms
            action.reaction = 'retaliate'
            self.notify('攻撃をかわされた！ 敵が反撃する')
        elif phase == 1:
            action.reaction = 'evade'
            self._release_enemy_attack(enemy)
            self._begin_evade()
            self.notify('回避開始')
        else:
            return self._counter(enemy)
        return True

    def _release_enemy_attack(self, enemy: BattleActor, *, sync_dodge: bool = False) -> None:
        """回避に合わせて溜めを切り上げ、通常の攻撃・残心へ進める。"""
        action = enemy.action
        action.charge_elapsed_ms = self.time_ms - action.started_ms - action.spec.phases_ms[0]
        if sync_dodge:
            impact_delay = max(1, ceil(self.evade_peak_delay_ms))
            phases = (*action.spec.phases_ms[:2], impact_delay + self.dodge_attack_followthrough_ms,
                      action.spec.phases_ms[3])
            action.spec = replace(action.spec, phases_ms=phases, impact_delay_ms=impact_delay)
            action.dodge_synced = True
        action.started_ms = self.time_ms - action.windup_ms
        self._record_enemy_lunge(enemy)

    def _begin_evade(self, actor: BattleActor | None = None) -> None:
        """主人公と敵で共通の回避時刻・方向・音を記録する。"""
        actor = self.player if actor is None else actor
        self._sound_events.append('evade')
        if actor is self.player:
            self.last_evade_at = self.time_ms
            self.last_evade_direction = actor.direction
        else:
            actor.last_evade_at = self.time_ms
            actor.last_evade_direction = actor.direction

    def _counter(self, enemy: BattleActor) -> bool:
        if self.player_staggered:
            return False
        spec = self.player.attacks['weak']
        if self.position(enemy) not in self.attack_cells(self.player, spec):
            if not self._can_counter_step(enemy):
                return False
            before = self.position(self.player)
            result = self.world.move_actor(self.player.entity, *self.player.direction)
            if not result.moved:
                return False
            self._record_move(self.player, before, self._maneuver_ms, result)
        enemy.action.reaction = 'counter'
        damage = self.damage_calculator.calculate(self.player, enemy, spec, counter=True)
        damage = self._weapon_distance_damage(self.player, enemy, damage)
        self._apply_hits([(self.player, enemy, damage, False, False, True)])
        return True

    def notify(self, message: str) -> None:
        self.message, self.message_at = message, self.time_ms

    def can_act(self, actor: BattleActor) -> bool:
        return (not self.finished and actor.hp > 0 and actor.action is None
                and self.time_ms >= actor.stunned_until
                and not (actor is self.player and getattr(self, 'magic', None) is not None and self.magic.busy))

    @property
    def player_staggered(self) -> bool:
        hit_at = self.player.last_hit_at
        return hit_at is not None and self.time_ms < hit_at + self.player_hit_stun_ms - 1e-7

    def attack(self, actor: BattleActor, attack_name: str = 'weak') -> bool:
        if attack_name not in actor.attacks:
            raise ValueError(f'未定義の攻撃です: {attack_name}')
        if not self.can_act(actor):
            return False
        if actor is not self.player and (actor.move_to is not None or self.time_ms < actor.ready_at - 1e-7):
            return False
        if actor is self.player:
            if self.player_staggered or self.dodge_recovery_pending:
                return False
            self.counter_motion = None
        spec = actor.attacks[attack_name]
        if actor is not self.player:
            prepare, charge, strike, recovery = spec.phases_ms
            if 'prepare_timing' in actor.profile:
                prepare = self._enemy_ai.choose_prepare_ms(**actor.profile['prepare_timing'])
            if 'charge_range_ms' in actor.profile:
                charge = self._enemy_ai.choose_charge_ms(*actor.profile['charge_range_ms'])
            phases = (prepare, charge, strike, recovery)
            if phases != spec.phases_ms:
                spec = replace(spec, phases_ms=phases)
        actor.cycle += 1
        late_start = self.charge_phase_rules.late_start_ms(spec.phases_ms[1]) if actor is not self.player else None
        actor.action = BattleAction(spec, self.time_ms, actor.cycle, late_charge_start_ms=late_start)
        actor.target = None
        return True

    def press_attack(self) -> bool:
        """攻撃中の敵に命中前ならカウンター、それ以外は通常攻撃を始める。"""
        if self.dodge_recovery_pending:
            return False
        if self.guarding:
            self.notify('防御を解除してから攻撃')
            return False
        if self.held_attack_cycle is not None:
            return False
        if self.can_act(self.player) and not self.player_staggered:
            candidates = [enemy for enemy in self.enemies
                          if self.reaction_phase(enemy) == 2 and enemy.action.reaction is None
                          and self._is_in_front(enemy, self.player) and self._threatens_player(enemy)]
            for enemy in sorted(candidates, key=lambda e: (e.action.impact_at, e.actor_id)):
                if self._counter(enemy):
                    return True
        if not self.attack(self.player, 'charged'):
            return False
        self._clear_dash_input()
        self.held_attack_cycle = self.player.cycle
        return True

    def release_attack(self, tap_ms: int) -> bool:
        """短押しは通常攻撃。溜め途中の解放はYAMLの指定に従う。"""
        positive(tap_ms, 'attack_tap_ms')
        action = self.player.action
        accepted = self.held_attack_cycle
        self.held_attack_cycle = None
        self._backstep_released = True
        if action is None or action.cycle != accepted or self.player.hp <= 0:
            return False
        if self.phase(self.player) >= 2:
            return True  # 発動後は解放しても攻撃・残心をやり切る。
        elapsed = self.time_ms - action.started_ms
        policy = self.settings['charge_input']['release_policy']
        if elapsed < tap_ms or policy == 'weak':
            self.player.action = None
            tap = self._dash_tap
            if (elapsed < tap_ms and tap is not None and self.position(self.player) == tap.origin
                    and self.player.direction == tap.direction
                    and self._flat_maneuver_path(tap.origin, tap.direction, self._dash_tiles)
                    and self.time_ms < self._dash_first_at + self._double_tap_ms):
                self._dash_weak_at = self._dash_first_at + self._double_tap_ms
                return True
            self._dash_tap = None
            started = self.attack(self.player, 'weak')
            if started:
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
        self._backstep_tap = None
        self._backstep_at = None
        self._clear_dash_input()

    def attack_cells(self, actor: BattleActor, spec: BattleAttack | None = None) -> list[GridPoint]:
        """壁までの床を返す。敵の攻撃は味方の手前まで届く。"""
        spec = actor.action.spec if spec is None and actor.action else spec
        if spec is None:
            return []
        x, y = self.position(actor)
        dx, dy = actor.direction
        terrain, actors = self.world.terrain, self.world.actors
        stairs = self.world.stair_blocks if self.engagement_radius is not None else None
        if stairs is not None and stairs[y][x] is not None:
            return []
        height = self.world.floor_height(x, y)
        result = []
        for n in range(1, spec.reach + 1):
            nx, ny = x + dx * n, y + dy * n
            if getattr(self, 'magic', None) is not None and self.magic.blocks(nx, ny):
                break
            if not self.world.in_bounds(nx, ny) or terrain[ny][nx] != Tile.FLOOR:
                break
            if stairs is not None and (stairs[ny][nx] is not None or self.world.floor_height(nx, ny) != height):
                break
            if actor is not self.player and isinstance(actors[ny][nx], Enemy):
                break
            result.append((nx, ny))
        return result

    def _record_move(self, actor: BattleActor, before: GridPoint, duration: int, result: MoveResult,
                     *, at: float | None = None, keep_facing: bool = False) -> None:
        now = self.time_ms if at is None else at
        actor.move_serial += 1
        actor.move_from, actor.move_at, actor.move_duration = before, now, duration
        actor.ready_at = now + duration
        actor.move_result = result
        actor.move_keeps_facing = keep_facing

    def backstep_origin(self) -> tuple[float, float] | None:
        """半マスの回避からバックステップの補間をつなぐ座標を返す。"""
        if self.last_backstep_at is None or self.last_backstep_at != self.player.move_at:
            return None
        x, y = self.player.move_from
        dx, dy = self.last_backstep_direction
        return x - dx * self._backstep_visual_distance, y - dy * self._backstep_visual_distance

    @property
    def evades_in_place(self) -> bool:
        return self.last_evade_at is not None and (
            self.last_backstep_at is None or self.last_backstep_at < self.last_evade_at
        )

    @property
    def player_evade_invulnerable(self) -> bool:
        return (self.last_evade_at is not None
                and self.time_ms < self.last_evade_at + self.evade_peak_delay_ms - 1e-7)

    def _flat_maneuver_path(self, origin: GridPoint, direction: GridPoint, tiles: int) -> bool:
        if tiles == 0:
            return False
        x, y = origin
        dx, dy = direction
        actors, stairs, exits = self.world.actors, self.world.stair_blocks, self.world.level_stairs
        reserved = self.reserved_enemy_cells
        for _ in range(tiles):
            nx, ny = x + dx, y + dy
            if ((getattr(self, 'magic', None) is not None and self.magic.blocks(nx, ny))
                    or not self.world.can_step(x, y, nx, ny) or actors[ny][nx] is not None
                    or stairs[ny][nx] is not None or exits[ny][nx] is not None or (nx, ny) in reserved):
                return False
            x, y = nx, ny
        return True

    def _can_backstep(self, tap: SpaceTap) -> bool:
        dx, dy = tap.direction
        return self._flat_maneuver_path(tap.origin, (-dx, -dy), self._backstep_tiles)

    def _move_maneuver(self, origin: GridPoint, direction: GridPoint, tiles: int, now: float, *,
                       keep_facing: bool = False) -> int:
        items = []
        item_positions = []
        for _ in range(tiles):
            result = self.world.move_actor(self.player.entity, *direction)
            if result.item is not None:
                items.append(result.item)
                item_positions.extend(result.item_positions)
        collected = MoveResult(True, 'moved', items[0] if items else None, additional_items=tuple(items[1:]),
                               item_positions=tuple(item_positions))
        duration = self._maneuver_ms * tiles
        self._record_move(self.player, origin, duration, collected, at=now, keep_facing=keep_facing)
        return duration

    def step_with_fixed_facing(self, direction: GridPoint) -> bool:
        """向きを保持して平床へ1マス移る。回避状態は付けない。"""
        player = self.player
        now = self.visual_time_ms
        if (direction not in DIRECTIONS or player.hp <= 0 or player.action is not None
                or (getattr(self, 'magic', None) is not None and self.magic.busy)
                or self.dodge_recovery_pending or now < player.ready_at - 1e-7):
            return False
        start = self.position(player)
        if not self._flat_maneuver_path(start, direction, 1):
            return False
        self._move_maneuver(start, direction, 1, now, keep_facing=True)
        return True

    def face_player(self, direction: GridPoint) -> None:
        """占有マスを維持したまま主人公の向きだけを変更する。"""
        if (direction in DIRECTIONS and self.player.hp > 0
                and not (getattr(self, 'magic', None) is not None and self.magic.busy)
                and not self.space_action_pending and not self.fixed_step_pending):
            self.player.direction = direction

    @property
    def fixed_step_pending(self) -> bool:
        """向きを保ったステップがまだ着地していないか返す。"""
        return self.player.hp > 0 and self.player.move_keeps_facing and self.visual_time_ms < self.player.ready_at

    def _finish_backstep(self) -> None:
        now = self.visual_time_ms
        if self._backstep_at is None or now < self._backstep_at - 1e-7:
            return
        self._backstep_at = None
        tap, self._backstep_tap = self._backstep_tap, None
        player = self.player
        if (tap is None or player.hp <= 0 or player.action is not None
                or self.position(player) != tap.origin or not self._can_backstep(tap)):
            return
        dx, dy = tap.direction
        self._move_maneuver(tap.origin, (-dx, -dy), self._backstep_tiles, now)
        self._backstep_visual_distance = 0.0
        if tap.evade_at is not None:
            since_peak = max(0, now - tap.evade_at - self.evade_peak_delay_ms)
            self._backstep_visual_distance = self._evade_retreat_tiles * max(0, 1 - since_peak / self._evade_return_ms)
        self.last_backstep_at = now
        self.last_backstep_direction = tap.direction
        self.notify('バックステップ成功！')

    def _finish_dash_weak(self) -> None:
        if self._dash_weak_at is None or self.time_ms < self._dash_weak_at - 1e-7:
            return
        self._clear_dash_input()
        if self.attack(self.player, 'weak'):
            self.notify('弱攻撃')

    def move(self, actor: BattleActor, direction: GridPoint) -> bool:
        if direction not in DIRECTIONS:
            raise ValueError('通常移動は上下左右の1マスだけです')
        if (not self.can_act(actor) or actor.move_to is not None
                or (actor is self.player and self.dodge_recovery_pending)):
            return False
        actor.direction = direction
        if self.time_ms < actor.ready_at - 1e-7:
            return False
        before = self.position(actor)
        nx, ny = before[0] + direction[0], before[1] + direction[1]
        if getattr(self, 'magic', None) is not None and self.magic.blocks(nx, ny):
            return False
        if (nx, ny) in self.reserved_enemy_cells:
            return False
        if actor is not self.player:
            if not self.world.can_step(*before, nx, ny) or self.world.actors[ny][nx] is not None:
                return False
            actor.move_from = before
            actor.move_to = nx, ny
            actor.move_at = self.time_ms
            actor.move_duration = actor.profile['move_ms']
            actor.ready_at = self.time_ms + actor.move_duration
            return True
        result = self.world.move_actor(actor.entity, *direction)
        if result.moved:
            self._record_move(actor, before, self.motion['duration_ms'], result)
        return result.moved

    def _advance_enemy_moves(self) -> None:
        for enemy in self.enemies:
            if enemy.hp <= 0 or enemy.move_to is None or self.time_ms < enemy.move_midpoint_at - 1e-7:
                continue
            x, y = self.position(enemy)
            nx, ny = enemy.move_to
            if (x, y) != (nx, ny):
                result = self.world.move_actor(enemy.entity, nx - x, ny - y)
                logger.info3("敵の占有マス変更: %s (%s, %s) → (%s, %s) 時刻=%s 結果=%s",
                             enemy.name, x, y, nx, ny, self.time_ms, result.reason)
                if not result.moved:
                    enemy.move_to = None
            if self.time_ms >= enemy.ready_at - 1e-7:
                enemy.move_to = None

    def _targets(self, actor: BattleActor) -> list[BattleActor]:
        return self.enemies if actor is self.player else [self.player]

    def _finish_actions(self) -> None:
        for actor in self.actors:
            if actor.action and self.phase(actor) < 0:
                actor.action = None
                if actor is not self.player:
                    actor.think_at = self.time_ms + actor.profile['wait_ms']

    def _track_attacks(self) -> None:
        for enemy in self.enemies:
            if enemy.hp > 0 and enemy.action and self.phase(enemy) in enemy.action.spec.tracking_phases:
                enemy.direction = point_towards(self.position(enemy), self.position(self.player), enemy.direction)

    def _resolve_enemy_prepares(self) -> None:
        """構え終了時に一度抽選し、フェイントなら指定時間の残心へ入る。"""
        for enemy in self.enemies:
            action = enemy.action
            if (enemy.hp <= 0 or action is None or action.reaction is not None
                    or action.prepare_resolved or self.phase(enemy) != 1):
                continue
            action.prepare_resolved = True
            feint = enemy.profile.get('feint')
            probability = feint['probability'] if feint is not None else 0
            if probability and self._enemy_ai.should_cancel_prepare(probability):
                # 実際の斬撃を挟まず、既存の残心フェーズへ直接入る。
                phases = (*action.spec.phases_ms[:3], feint['recovery_ms'])
                action.spec = replace(action.spec, phases_ms=phases)
                action.started_ms = self.time_ms - sum(phases[:3])
                action.reaction = 'feint'
                action.sound_played = True
                self.notify(f'{enemy.name}がフェイントから残心へ入った')

    def _enemy_decisions(self) -> None:
        """同時刻の判断は開始時の占有を参照し、移動先をID順に予約する。"""
        occupied = {self.position(a) for a in self.actors if a.hp > 0}
        intents = []
        player_position = self.position(self.player) if self.engagement_radius is not None else None
        for enemy in self.enemies:
            if enemy.hp <= 0:
                continue
            if self.time_ms < enemy.stunned_until:
                continue
            if player_position is not None:
                x, y = self.position(enemy)
                px, py = player_position
                distance = abs(px - x) + abs(py - y)
                same_height = self.world.floor_height(x, y) == self.world.floor_height(px, py)
                detection = max(0, enemy.profile.get('detection_range_tiles', self.engagement_radius)
                                + self.player.state.equipment_bonuses.get('detection', 0))
                lost = enemy.profile.get('lose_sight_range_tiles', self.engagement_radius)
                if enemy.player_detected:
                    enemy.player_detected = distance <= lost
                elif same_height and distance <= detection:
                    enemy.player_detected = True
                if not enemy.player_detected or not same_height:
                    enemy.target = None
                    if not enemy.action and self.time_ms >= max(enemy.think_at, enemy.ready_at) - 1e-7:
                        enemy.think_at = self.time_ms + enemy.profile['observe_ms']
                    continue
            if enemy.action or self.time_ms < max(enemy.think_at, enemy.ready_at) - 1e-7:
                continue
            choice = choose_enemy_action(self, enemy)
            if isinstance(choice, str):
                if self.attack(enemy, choice):
                    enemy.attack_index += 1
            elif choice is not None:
                intents.append((enemy, choice))
        for enemy, direction in intents:
            x, y = self.position(enemy)
            destination = x + direction[0], y + direction[1]
            if destination in occupied:
                continue
            self.move(enemy, direction)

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
        candidates = self._collect_hit_candidates()
        results = self._build_hit_results(candidates)
        self._resolve_hit_priority(results)
        self._apply_hits(results)

    def _collect_hit_candidates(self) -> list[tuple[BattleActor, BattleActor]]:
        """命中可能な（攻撃者, 対象）を集める。回避成立はここで記録する。"""
        candidates = []
        for actor in self.actors:
            if (actor.hp <= 0 or self.phase(actor) != 2 or actor.action.suppressed
                    or self.time_ms < actor.action.impact_at - 1e-7):
                continue
            for other in self._targets(actor):
                if (other is self.player and actor.action.reaction == 'evade'
                        and other.actor_id not in actor.action.hit_ids):
                    actor.action.hit_ids.add(other.actor_id)
                    self.evade_count += 1
                    self.notify(f'その場回避成功！ {actor.actor_id}番の攻撃を見切った')
                    continue
                if (other.hp > 0 and other.actor_id not in actor.action.hit_ids
                        and self.position(other) in self.attack_cells(actor)):
                    if other is self.player and self.player_evade_invulnerable:
                        actor.action.hit_ids.add(other.actor_id)
                        self.evade_count += 1
                        self.notify(f'回避成功！ {actor.actor_id}番の攻撃をかわした')
                        continue
                    candidates.append((actor, other))
        return candidates

    def sync_weapon(self) -> None:
        """現在の装備を攻撃仕様へ反映し、再訪した階層でも最新に保つ。"""
        base_walk = load_settings('player.yml')['walk']['duration_ms']
        self.motion['duration_ms'] = self.status_rules.walk_duration_ms(self.player.state, base_walk)
        weapon_id = self.player.state.weapon_id
        if weapon_id == self._weapon_id:
            return
        profile = dict(self.player.profile)
        profile.pop('weapon_type', None)
        if weapon_id is not None:
            weapon = (self.player.state.weapon_instances[weapon_id] if weapon_id in self.player.state.weapon_instances
                      else load_settings('weapons.yml')[weapon_id])
            profile['weapon_type'] = load_settings('weapon_types.yml')[weapon['weapon_type']]
        attacks = self._actor_factory.build_attacks(0, profile)
        # 装備変更中の攻撃を旧武器の仕様のまま継続すると、射程や威力が新旧混在する。
        self.player.action = None
        self.held_attack_cycle = None
        self.counter_motion = None
        self._clear_dash_input()
        self.player.profile = profile
        self.player.attacks = attacks
        self._weapon_id = weapon_id

    def _weapon_distance_damage(self, actor: BattleActor, other: BattleActor, damage: int) -> int:
        if actor is not self.player or 'weapon_type' not in actor.profile:
            return damage
        x, y = self.position(actor)
        ox, oy = self.position(other)
        distance = abs(ox - x) + abs(oy - y)
        percentages = actor.profile['weapon_type']['distance_damage_percent']
        return max(self.damage_calculator.minimum_damage, damage * percentages[distance - 1] // 100)

    def _build_hit_results(self, candidates: list[tuple[BattleActor, BattleActor]]) -> list[HitResult]:
        """候補を命中判定（主人公のみ乱数）とダメージ計算で確定結果にする。"""
        results: list[HitResult] = []
        candidate_pairs = {(actor.actor_id, other.actor_id) for actor, other in candidates}
        for actor, other in candidates:
            phase = self.phase(other)
            if (actor is self.player and phase == 2
                    and (other.actor_id, actor.actor_id) not in candidate_pairs):
                actor.action.hit_ids.add(other.actor_id)
                self._interrupt_attack(actor)
                self.notify('攻撃を止められた！')
                continue
            if actor is self.player and phase in (0, 3):
                chance = self.enemy_reactions['prepare_evade_percent' if phase == 0 else 'recovery_evade_percent']
                if randrange(100) < chance:
                    self._enemy_recovery_evade(other)
                else:
                    actor.action.hit_ids.add(other.actor_id)
                    self._begin_evade(other)
                    damage = self.damage_calculator.calculate(other, actor, other.action.spec, counter=True)
                    results.append((other, actor, damage, False, False, True))
                    self.notify(f'{other.name}がカウンター！')
                continue
            if actor is self.player and randrange(100) >= self.status_rules.hit_percent(actor.state):
                actor.action.hit_ids.add(other.actor_id)
                self.notify(f'{other.name}への攻撃が外れた')
                continue
            side = self._is_side(actor, other)
            recovery = self.phase(other) == 3
            spec = actor.action.spec
            damage = self.damage_calculator.calculate(actor, other, spec, side=side, recovery=recovery)
            damage = self._weapon_distance_damage(actor, other, damage)
            if actor is self.player and phase == 1:
                charge_reduction = other.profile.get('charge_damage_reduction_percent',
                                                     self.charge_damage_reduction_percent)
                damage = max(self.damage_calculator.minimum_damage,
                             damage * (100 - charge_reduction) // 100)
            if (other is self.player and self.guarding and self.guard_started_at is not None
                    and self.guard_started_at < actor.action.impact_at
                    and self._is_in_front(actor, other)):
                damage = (damage * (100 - self.guard_reduction_percent) + 99) // 100
            results.append((actor, other, damage, side, recovery, False))
        return results

    def _enemy_recovery_evade(self, enemy: BattleActor) -> None:
        """構え・残心中に届いた主人公の攻撃をかわす。"""
        self.player.action.hit_ids.add(enemy.actor_id)
        self._begin_evade(enemy)
        logger.info1("主人公の攻撃を回避: %s", enemy.name)
        self.notify(f'{enemy.name}が攻撃をかわした！')

    def _resolve_hit_priority(self, results: list[HitResult]) -> None:
        """強攻撃の溜めを被弾で中断し、相互射程の攻撃は先着を優先する。"""
        hits = {(actor.actor_id, other.actor_id) for actor, other, *_ in results}
        for actor, other, _, _, _, counter in results:
            if other is self.player and self.phase(other) == 3:
                other.action = None
                self.held_attack_cycle = None
                continue
            if counter:
                continue
            phase = self.phase(other)
            if actor is self.player and phase == 1:
                self._interrupt_attack(other)
                continue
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
        action.started_ms = self.time_ms - action.strike_end_ms

    def _apply_hits(self, results: list[HitResult], *, weapon_skills: bool = True) -> None:
        for hit in results:
            self._apply_hit(*hit, weapon_skills=weapon_skills)
        self._register_defeats()

    def _apply_hit(self, actor: BattleActor, other: BattleActor, damage: int,
                   side: bool, recovery: bool, counter: bool, *, weapon_skills: bool = True) -> None:
        """1件の命中を反映し、音・イベント・集計・カウンター演出・通知を行う。"""
        critical = False
        skills = getattr(actor.state, 'equipment_skills', {}) if actor is self.player and weapon_skills else {}
        if skills and any(skills.get(key, {}).get('count', 0) > 0
                          for key in ('backstab', 'stun', 'lifesteal')):
            chance = self._equipment_skill_rules['critical_chance']
            backstab = skills.get('backstab', {})
            count = backstab.get('count', 0)
            if count:
                ax, ay = self.position(actor)
                dx, dy = self.position(other)
                dot = (ax - dx) * other.direction[0] + (ay - dy) * other.direction[1]
                if dot < 0 or (dot == 0 and count >= self._equipment_skill_rules['full_strength_count']):
                    chance += backstab.get('chance', 0)
            critical = random() < min(1, chance)
            if critical:
                damage = max(self.damage_calculator.minimum_damage,
                             int(damage * self._equipment_skill_rules['critical_multiplier']))
        if actor.action is not None:
            actor.action.hit_ids.add(other.actor_id)
        self._sound_events.append('counter' if counter else 'hit')
        if not self.training:
            other.state.take_damage(damage)
        other.last_hit_at = self.time_ms
        other.last_hit_direction = actor.direction
        self.events.append({'at': self.time_ms, 'attacker': actor.actor_id,
                            'target': other.actor_id, 'damage': damage,
                            'side': side, 'recovery': recovery, 'counter': counter})
        if actor is self.player:
            self.side_count += int(side)
        elif recovery:
            self.enemy_punishes += 1
        if counter:
            if actor is self.player:
                self.counter_count += 1
            else:
                self.enemy_punishes += 1
            if other.action is not None:
                self._interrupt_attack(other)
            if actor is self.player and actor.action is None:
                spec = actor.attacks['weak']
                visual = BattleAction(spec, self.time_ms - sum(spec.phases_ms[:2]), actor.cycle)
                self.counter_motion = visual, actor.direction
        label = 'カウンター成功・攻撃中断！ ' if counter else ''
        label += ('側面・' if side else '') + ('残心に反撃' if recovery else '命中')
        self.notify(f'{actor.name} → {other.name}：{label}' + ('' if self.training else f' {damage}ダメージ'))
        if weapon_skills:
            self._apply_equipment_skills(actor, other, damage, critical)

    def _apply_equipment_skills(self, actor: BattleActor, other: BattleActor, damage: int, critical: bool) -> None:
        """確定した命中に装備スキルを適用する。自動反撃は再帰しない。"""
        rules = self._equipment_skill_rules

        def strength(skill):
            return min(1, skill.get('count', 0) / rules['full_strength_count'])

        def succeeds(skill):
            return strength(skill) > 0 and random() < min(1, skill.get('chance', 0) * strength(skill))

        if actor is self.player:
            skills = getattr(actor.state, 'equipment_skills', {})
            stun = skills.get('stun', {})
            # スタンは前作と同じく、重ねた数による半減をかけず合計の発動率で抽選する
            if critical and other.hp > 0 and stun.get('duration_ms', 0) > 0 and random() < min(1, stun.get('chance', 0)):
                other.stunned_until = max(other.stunned_until, self.time_ms + stun['duration_ms'])
                other.action = None
                other.move_to = None
                other.ready_at = max(other.ready_at, other.stunned_until)
                other.think_at = max(other.think_at, other.stunned_until)
                self.notify(f'{other.name}がスタン！')
            drain = skills.get('lifesteal', {})
            if critical and not self.training and actor.hp > 0 and succeeds(drain):
                actor.state.heal(max(0, int(damage * drain.get('power', 0) * strength(drain))))
            knockback = skills.get('knockback', {})
            if other.hp > 0 and knockback.get('distance', 0) > 0 and succeeds(knockback):
                other.move_to = None
                for _ in range(knockback['distance']):
                    x, y = self.position(other)
                    dx, dy = actor.direction
                    destination = x + dx, y + dy
                    if destination in self.reserved_enemy_cells or (getattr(self, 'magic', None) is not None
                                                                    and self.magic.blocks(*destination)):
                        break
                    if not self.world.move_actor(other.entity, dx, dy).moved:
                        break
        elif other is self.player and other.hp > 0:
            skill = getattr(other.state, 'equipment_skills', {}).get('counter', {})
            if actor.hp > 0 and succeeds(skill):
                counter_damage = max(0, int(other.attack_power * skill.get('power', 0) * strength(skill)))
                if not self.training:
                    actor.state.take_damage(counter_damage)
                actor.last_hit_at = self.time_ms
                actor.last_hit_direction = other.direction
                self._sound_events.append('hit')
                self.notify(f'{other.name}が自動反撃！ {counter_damage}ダメージ')

    def _register_defeats(self) -> None:
        """倒れた敵の位置を記録し、盤面から取り除く。"""
        for enemy in self.enemies:
            if enemy.hp <= 0 and enemy.actor_id not in self.defeated_positions:
                self._sound_events.append('defeat')
                self.defeated_positions[enemy.actor_id] = self.position(enemy)
                self.world.remove_actor(enemy.entity)
                proof = enemy.profile.get('guild_proof_item')
                if self.engagement_radius is not None and proof:
                    if self._guild_proof_shortfall(enemy.profile.get('enemy_id'), proof) > 0:
                        self._pending_guild_drops.append(
                            (self.defeated_positions[enemy.actor_id], proof, enemy.profile['enemy_id'],
                             self.player.state.active_quest))
        self._place_guild_drops()

    def _guild_proof_shortfall(self, enemy_id: str | None, proof: str) -> int:
        """受注中の討伐依頼（通常・昇格試験）にあと何個の証が必要か。

        所持品＋同じダンジョンの探索済み全階の未回収・配置待ちを重複なく数える。
        配置待ちは、受注時の依頼が現在の依頼と同一のものだけ数える。
        """
        state = self.player.state
        quest = state.active_quest
        battles = [self]
        for other in (self.floor_battles() if self.floor_battles is not None else ()):
            if all(other is not known for known in battles):
                battles.append(other)
        secured = state.inventory.get(proof, 0)
        for battle in battles:
            secured += sum(1 for row in battle.world.items for item in row if item is not None and item.name == proof)
            secured += sum(1 for _, item_id, _, owner in battle._pending_guild_drops
                           if item_id == proof and owner is quest)
        return proof_quest_shortfall(quest, enemy_id, proof, secured)

    def _place_guild_drops(self) -> None:
        """敵の位置か近くの空き床へ証を置き、空きがない場合は保留する。依頼が無効・充足済みなら破棄する。"""
        for entry in list(self._pending_guild_drops):
            position, proof, enemy_id, owner = entry
            self._pending_guild_drops.remove(entry)  # 自分自身を数えずに判定する
            if owner is not self.player.state.active_quest or self._guild_proof_shortfall(enemy_id, proof) <= 0:
                continue  # キャンセル・報告・再受注・納品数到達で不要になった保留は捨てる
            items = self.world.items
            if items[position[1]][position[0]] is None:
                available = [position]
            else:
                cells = self.world.reachable_from(position)
                available = sorted((p for p in cells if items[p[1]][p[0]] is None),
                                   key=lambda p: (abs(p[0] - position[0]) + abs(p[1] - position[1]), p))
            if available:
                self.world.place(Item(proof), *available[0])
            else:
                self._pending_guild_drops.append(entry)

    def _record_enemy_lunge(self, enemy: BattleActor) -> None:
        """射程内の主人公までの距離を斬撃開始時に記録する。"""
        action = enemy.action
        if action is None or action.spec.reach < 2 or action.lunge_tiles is not None or self.phase(enemy) != 2:
            return
        target = self.position(self.player)
        action.lunge_tiles = next((distance for distance, cell in enumerate(self.attack_cells(enemy), 1)
                                   if cell == target), 0)

    def _next_event(self, target: float) -> float:
        times = [target]
        if self._backstep_at is not None and self._backstep_at > self.time_ms + 1e-7:
            times.append(self._backstep_at)
        if self._dash_weak_at is not None and self._dash_weak_at > self.time_ms + 1e-7:
            times.append(self._dash_weak_at)
        for actor in self.actors:
            if actor.hp > 0:
                times.extend(self._actor_event_times(actor))
        return min(times)

    def _actor_event_times(self, actor: BattleActor) -> list[float]:
        """生存中の1キャラについて、現在時刻より後の移動・攻撃・思考の節目を返す。"""
        now = self.time_ms + 1e-7
        times = []
        if actor.move_to is not None:
            times.extend(when for when in (actor.move_midpoint_at, actor.ready_at) if when > now)
        if actor.stunned_until > now:
            times.append(actor.stunned_until)
        action = actor.action
        if action:
            sound_at = action.active_at - self._attack_sound_lead_ms
            if not action.sound_played and sound_at > now:
                times.append(sound_at)
            if action.impact_at > now:
                times.append(action.impact_at)
            end = action.started_ms
            for duration in action.spec.phases_ms:
                end += duration
                if end > now:
                    times.append(end)
                    break
        elif actor is not self.player:
            when = max(actor.think_at, actor.ready_at)
            if when > now:
                times.append(when)
        return times

    def take_sound_events(self) -> list[str]:
        events, self._sound_events = self._sound_events, []
        return events

    def step(self, delta_ms: float) -> None:
        if not isinstance(delta_ms, (int, float)) or not isfinite(delta_ms) or delta_ms < 0:
            raise ValueError('経過時間は有限の0以上の数値が必要です')
        if self._pending_guild_drops:
            self._place_guild_drops()
        target = self.time_ms + delta_ms
        while not self.finished:
            self._advance_enemy_moves()
            self._finish_actions()
            self._finish_dash_weak()
            self._resolve_enemy_prepares()
            self._track_attacks()
            self._enemy_decisions()
            for enemy in self.enemies:
                if enemy.hp > 0:
                    self._record_enemy_lunge(enemy)
            for actor in self.actors:
                action = actor.action
                if action is not None and not action.sound_played and self.time_ms >= action.active_at - self._attack_sound_lead_ms:
                    action.sound_played = True
                    if actor is self.player:
                        self._sound_events.append('player_attack')
                    elif actor.profile.get('attack_motion') == 'fish':
                        self._sound_events.append('enemy_attack')
            self._resolve_hits()
            self._finish_backstep()
            if self.time_ms >= target - 1e-7 or self.finished:
                break
            self.time_ms = self._next_event(target)
        if self.finished:
            self._finished_elapsed_ms += target - self.time_ms
            self._finish_backstep()
