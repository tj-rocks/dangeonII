"""探索の進行を管理し、入力の指示からマス移動を実行する。"""

from random import choices

from game.system.configuration import load_settings
from game.system.gameplay.combat.battle import BattleSession, positive
from game.system.gameplay.combat.scene import BattleScene, BattleSpawn
from game.system.gameplay.dungeon import Dungeon, Enemy, MoveResult, Player
from game.system.gameplay.dungeon.spawn import enemy_spawn_limit, enemy_spawn_range, reinforcement_cell
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.light import ExploredMemory
from game.system.gameplay.magic import MagicSystem
from game.system.gameplay.player_state import PlayerState
from game.system.logs.tracing import logger, trace_class


@trace_class(info_methods=("__init__", "move"))
class Exploration:
    def __init__(self, dungeon: Dungeon, move_duration_ms: int, *, encounter: dict | None = None,
                 depth: int = 0, player_growth: dict[str, int] | None = None, player_state=None,
                 reserved_cells=(), floor_battles=None) -> None:
        if type(move_duration_ms) is not int or move_duration_ms <= 0:
            raise ValueError("move_duration_msは正の整数にしてください")
        self.floor_battles = floor_battles  # 同じダンジョンの探索済み階の戦闘を返す関数。討伐の証の数え上げ用
        self.dungeon = dungeon
        self.reserved_cells = set(reserved_cells)
        self.move_duration_ms = move_duration_ms
        self.ready_at = 0
        if encounter is not None:
            self._enemy_id = encounter['enemy_id']
            self._enemies = resolve_enemies(load_settings('enemies.yml'))
            self._despawn_distance = positive(encounter['despawn_distance_tiles'], 'despawn_distance_tiles')
            if self._despawn_distance < enemy_spawn_range(encounter)[1]:
                raise ValueError('despawn_distance_tilesはspawn_radius_tiles以上にしてください')
            selected_ids = {actor.enemy_id or self._enemy_id for row in dungeon.actors for actor in row
                            if isinstance(actor, Enemy)}
            if respawn := encounter.get('respawn'):
                ids, weights = respawn['enemy_ids'], respawn['enemy_weights']
                if (not isinstance(ids, list) or not isinstance(weights, list) or not ids or len(ids) != len(weights)
                        or any(not isinstance(enemy_id, str) or enemy_id not in self._enemies for enemy_id in ids)
                        or any(type(weight) is not int or weight < 0 for weight in weights) or not any(weights)):
                    raise ValueError('増援のenemy_idsとenemy_weightsは対応する有効な配列にしてください')
                selected_ids.update(enemy_id for enemy_id, weight in zip(ids, weights) if weight > 0)
            if any(enemy_id not in self._enemies for enemy_id in selected_ids):
                raise ValueError('初期配置の敵IDが存在しません')
            if any(self._enemies[enemy_id]['lose_sight_range_tiles'] > self._despawn_distance
                   for enemy_id in selected_ids):
                raise ValueError('敵のlose_sight_range_tilesはdespawn_distance_tiles以下にしてください')
        self._respawn = encounter.get('respawn') if encounter is not None else None
        if self._respawn is not None:
            self._max_enemies = enemy_spawn_limit(self._respawn, depth)
            self._respawn_delay = positive(self._respawn['delay_ms'], 'respawn.delay_ms')
            self._defeat_cooldown = positive(self._respawn['defeat_cooldown_ms'], 'respawn.defeat_cooldown_ms', True)
            self._respawn_distance = enemy_spawn_range(encounter)
            self._respawn_enemy_ids = self._respawn['enemy_ids']
            self._respawn_enemy_weights = self._respawn['enemy_weights']
            self._respawn_at: float | None = None
        self.battle = self._start_battle(encounter, player_growth, player_state) if encounter is not None else None
        state = self.battle.player.state if self.battle is not None else player_state or PlayerState.create(player_growth)
        self.player_state = state
        self._regen_interval_ms = positive(load_settings('regeneration.yml')['milliseconds_per_hp'],
                                           'regeneration.milliseconds_per_hp')
        self._regen_progress = 0.0
        self.magic = MagicSystem(dungeon, state)
        self.memory = ExploredMemory()  # この階で発見した地形・敵・アイテム（ミニマップ用）
        if self.battle is not None:
            self.battle.magic = self.magic
        self._move_serial = 0
        self._pending_move: tuple[tuple[int, int], MoveResult] | None = None

    def _start_battle(self, encounter: dict, player_growth: dict[str, int] | None, player_state) -> BattleSession | None:
        actors = [actor for row in self.dungeon.actors for actor in row if actor is not None]
        enemies = [actor for actor in actors if isinstance(actor, Enemy)]
        if not enemies and self._respawn is None:
            return None
        player = next(actor for actor in actors if isinstance(actor, Player))
        settings = load_settings('combat.yml')['battle']
        spawn = BattleSpawn(player, {**settings['player'], 'name': player.name}, (1, 0))
        scene = BattleScene('exploration', 'Dungeon', self.dungeon, spawn, tuple(
            self._enemy_spawn(enemy, settings) for enemy in enemies
        ), positive(encounter['activate_radius_tiles'], 'activate_radius_tiles'))
        battle = BattleSession(settings=settings, scene=scene, player_growth=player_growth, player_state=player_state)
        battle.floor_battles = self.floor_battles
        logger.info1("探索用の敵を配置: %s体", len(enemies))
        return battle

    def _enemy_spawn(self, enemy: Enemy, settings: dict) -> BattleSpawn:
        individual = self._enemies[enemy.enemy_id if enemy.enemy_id is not None else self._enemy_id]
        profile = settings['enemy_profiles'][individual['battle_profile']]
        return BattleSpawn(enemy, {**profile, **individual, 'name': enemy.name,
                                  'enemy_id': enemy.enemy_id if enemy.enemy_id is not None else self._enemy_id}, (-1, 0))

    def step(self, delta_ms: int) -> None:
        hp_before = self.player_state.hp
        if self.battle is not None:
            self.battle.sync_weapon()
            finished = self.battle.finished
            self.magic.advance(delta_ms, self.battle)
            if not finished and self.battle.finished:
                logger.info1("探索中の戦闘終了: HP=%s 敵残り=%s", self.battle.player.hp,
                             sum(enemy.hp > 0 for enemy in self.battle.enemies))
            if self.battle.player.hp > 0:
                self._despawn_distant_enemies(self.battle)
                if self._respawn is not None:
                    self._try_respawn(self.battle)
        else:
            self.magic.advance(delta_ms)
        self._regenerate(delta_ms, hp_before)

    def _regenerate(self, delta_ms: float, hp_before: int) -> None:
        """生存中の自然回復を経過時間に応じて蓄積し、HP全快時には繰り越さない。"""
        state = self.player_state
        regen = max(0, state.equipment_bonuses.get('regen', 0))
        if state.hp <= 0 or state.hp >= state.max_hp:
            self._regen_progress = 0.0
            return
        if hp_before >= state.max_hp:
            return  # 同フレームで負傷した場合、過去の時間を回復に使わない
        self._regen_progress += delta_ms * regen / self._regen_interval_ms
        amount = int(self._regen_progress)
        if amount:
            state.heal(amount)
            self._regen_progress -= amount
            if state.hp >= state.max_hp:
                self._regen_progress = 0.0

    def _despawn_distant_enemies(self, battle: BattleSession) -> None:
        px, py = self.dungeon.player_position
        for enemy in tuple(battle.enemies):
            if enemy.hp <= 0:
                continue
            x, y = battle.position(enemy)
            if abs(x - px) + abs(y - py) > self._despawn_distance:
                battle.despawn_enemy(enemy)
                logger.info1("距離で敵を解除: %s", enemy.name)
                logger.info3("解除した敵の座標: %s", (x, y))

    def _try_respawn(self, battle: BattleSession) -> None:
        alive = sum(enemy.hp > 0 for enemy in battle.enemies)
        if alive >= self._max_enemies:
            self._respawn_at = None
            return
        if self._respawn_at is None:
            self._respawn_at = battle.time_ms + self._respawn_delay
        last_defeat = max((enemy.last_hit_at for enemy in battle.enemies
                           if enemy.hp <= 0 and enemy.last_hit_at is not None), default=None)
        ready_at = self._respawn_at
        if last_defeat is not None:
            ready_at = max(ready_at, last_defeat + self._defeat_cooldown)
        if battle.visual_time_ms < ready_at:
            return
        self._respawn_at = battle.visual_time_ms + self._respawn_delay
        reserved = battle.reserved_enemy_cells | self.reserved_cells
        if self.magic.barrier_cell is not None and self.magic.blocks(*self.magic.barrier_cell):
            reserved = reserved | {self.magic.barrier_cell}
        position = reinforcement_cell(self.dungeon, self.dungeon.player_position, self._respawn_distance,
                                      reserved=reserved)
        if position is not None:
            enemy_id = choices(self._respawn_enemy_ids, weights=self._respawn_enemy_weights, k=1)[0]
            name = self._enemies[enemy_id]['name']
            battle.spawn_enemy(self._enemy_spawn(Enemy(name, enemy_id), battle.settings), position)
            self._respawn_at = None
            logger.info1("探索中の増援: %s (%s/%s体)", name, alive + 1, self._max_enemies)
            logger.info3("増援の配置座標: %s", position)

    def move(self, direction: tuple[int, int], now_ms: int, *, keep_facing: bool = False) -> MoveResult | None:
        if now_ms < self.ready_at or self.magic.busy:
            return None
        px, py = self.dungeon.player_position
        if self.magic.blocks(px + direction[0], py + direction[1]):
            if self.battle is not None and not keep_facing:
                self.battle.face_player(direction)
            return None
        if self.battle is not None:
            if self.battle.player.hp <= 0 or self.battle.player.move_serial != self._move_serial:
                return None
            if keep_facing:
                return self.battle.player.move_result if self.battle.step_with_fixed_facing(direction) else None
            if not self.battle.finished:
                if self.battle.move(self.battle.player, direction):
                    return self.battle.player.move_result
                return None
        if keep_facing:
            return None
        before = self.dungeon.player_position
        result = self.dungeon.move_player(*direction)
        logger.info3("現在座標: %s 移動: %s (%s)",
                     self.dungeon.player_position, result.moved, result.reason)
        if self.battle is not None:
            self.battle.face_player(direction)
        if result.moved:
            self.ready_at = now_ms + self.move_duration_ms
            self._pending_move = before, result
        return result

    def take_move(self, now_ms: int) -> tuple[tuple[int, int], MoveResult] | None:
        """移動とカウンターの踏み込みを、描画と到達処理へ一度だけ渡す。"""
        battle = self.battle
        if battle is not None and battle.player.move_serial != self._move_serial:
            actor = battle.player
            self._move_serial = actor.move_serial
            self.ready_at = now_ms + actor.move_duration
            self._pending_move = actor.move_from, actor.move_result
        moved, self._pending_move = self._pending_move, None
        if moved is not None and moved[1].item is not None:
            logger.info2("アイテム取得: %s", moved[1].item.name)
            for item in moved[1].additional_items:
                logger.info2("アイテム取得: %s", item.name)
        return moved
