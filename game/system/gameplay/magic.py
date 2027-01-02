"""探索・戦闘共通の仮魔法と一時的な障壁。"""

from dataclasses import replace
from math import isfinite

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Enemy, Tile
from game.system.gameplay.player_state import load_magic_config


class MagicSystem:
    def __init__(self, world, player_state):
        self.world = world
        self.player_state = player_state
        config = load_magic_config()
        world.magic = self
        self.order = config['order']
        self.effects = config['effects']
        self.phases_ms = dict(config['phases_ms'])
        self.time_ms = 0
        self.barrier_cell = None
        self.barrier_until_ms = 0
        self.light_until_ms = 0
        self.floor_revealed = False  # レミーラで、この階の全情報を表示して暗闇を解除した
        self.last_effect = None
        self.last_error = ''
        self.cast_direction = None
        self._cast = None
        self.effect_serial = 0
        self.resolution_serial = 0
        self._phase_weapon_id = object()
        self.sync_equipment()

    def sync_equipment(self):
        """装備した杖に応じて魔法の各段階の時間を更新する。"""
        weapon_id = self.player_state.staff_id
        if weapon_id == self._phase_weapon_id:
            return
        if weapon_id is None:
            phases = None
        else:
            weapon = load_settings('weapons.yml')[weapon_id]
            phases = load_settings('weapon_actions.yml')[weapon['weapon_type']]['magic']['phases_ms']
        self.set_phase_override(phases)
        if self.busy:
            self.cancel()
        self._phase_weapon_id = weapon_id

    @property
    def busy(self):
        return self._cast is not None

    @property
    def cast_effect_elapsed_ms(self):
        """現在の魔法が発動済みなら、その発動からの経過時間を返す。"""
        if self._cast is None or self._cast['effect_at_ms'] is None:
            return None
        return max(0, self.time_ms - self._cast['effect_at_ms'])

    @property
    def phase(self):
        if self._cast is None:
            return None
        elapsed = self.time_ms - self._cast['started_ms']
        boundary = 0
        for name in ('prepare', 'charge', 'attack', 'recovery'):
            boundary += self._cast['phases'][name]
            if elapsed < boundary:
                return name
        return None

    def set_phase_override(self, phases=None):
        if phases is None:
            self.phases_ms = dict(load_magic_config()['phases_ms'])
            return
        if (not isinstance(phases, dict) or set(phases) != {'prepare', 'charge', 'attack', 'recovery'}
                or any(type(value) is not int or value <= 0 for value in phases.values())):
            raise ValueError('魔法の各フェーズは正の整数で指定してください')
        self.phases_ms = dict(phases)

    def cancel(self, message='魔法が中断されました'):
        if self._cast is None:
            return False
        if not self._cast['activated']:
            self.resolution_serial += 1
        self._cast = None
        self.cast_direction = None
        self.last_error = message
        return True

    @property
    def selected_id(self):
        return self.player_state.selected_magic

    def select_next(self):
        index = (self.order.index(self.selected_id) + 1) % len(self.order)
        self.player_state.selected_magic = self.order[index]
        return self.selected_id

    def restore_uses(self, amount=None):
        if amount is None:
            amount = load_magic_config()['item_restore_amount']
        return self.player_state.restore_magic_uses(amount)

    def blocks(self, x, y):
        return self.barrier_cell == (x, y) and self.time_ms < self.barrier_until_ms

    def step(self, delta_ms):
        if type(delta_ms) not in (int, float) or not isfinite(delta_ms) or delta_ms < 0:
            raise ValueError('経過時間は0以上にしてください')
        end = self.time_ms + delta_ms
        cast = self._cast
        if cast is not None:
            battle = cast['battle']
            if (self.player_state.hp <= 0 or (battle is not None and battle.player.last_hit_at is not None
                    and battle.player.last_hit_at >= cast['battle_started_ms'])):
                self.cancel()
            else:
                activate = cast['started_ms'] + cast['phases']['prepare'] + cast['phases']['charge']
                if not cast['activated'] and end >= activate:
                    self.time_ms = activate
                    cast['activated'] = True
                    if self._resolve_cast(cast['kind'], cast['direction'], battle, apply=True):
                        cast['effect_at_ms'] = activate
                        self.effect_serial += 1
                    self.resolution_serial += 1
                self.time_ms = end
                if self.phase is None:
                    self._cast = None
                    self.cast_direction = None
        self.time_ms = end
        if self.time_ms >= self.barrier_until_ms:
            self.barrier_cell = None

    def advance(self, delta_ms, battle=None):
        self.sync_equipment()
        if type(delta_ms) not in (int, float) or not isfinite(delta_ms) or delta_ms < 0:
            raise ValueError('経過時間は0以上にしてください')
        if delta_ms == 0:
            if battle is not None:
                battle.step(0)
            self.step(0)
            return
        left = delta_ms
        while left > 0:
            chunk = left
            if self._cast is not None:
                cast = self._cast
                elapsed = self.time_ms - cast['started_ms']
                boundary = 0
                for name in ('prepare', 'charge', 'attack', 'recovery'):
                    boundary += cast['phases'][name]
                    if boundary > elapsed:
                        chunk = min(chunk, boundary - elapsed)
                        break
            if battle is not None:
                battle.step(chunk)
            self.step(chunk)
            left -= chunk

    def _fire_area(self, origin, direction, effect, battle):
        """中央と左右の列を独立して前へ走査し、壁・段差・障壁で止める。"""
        x, y = origin
        dx, dy = direction
        sx, sy = -dy, dx
        half = effect['width_tiles'] // 2
        cells, enemies = [], []
        by_entity = {enemy.entity: enemy for enemy in battle.enemies if enemy.hp > 0} if battle else {}
        for side in range(-half, half + 1):
            lane_x, lane_y = x, y
            side_dx, side_dy = sx * (1 if side > 0 else -1), sy * (1 if side > 0 else -1)
            clear = True
            for _ in range(abs(side)):
                nx, ny = lane_x + side_dx, lane_y + side_dy
                if self.blocks(nx, ny) or not self.world.can_step(lane_x, lane_y, nx, ny):
                    clear = False
                    break
                lane_x, lane_y = nx, ny
            if not clear:
                continue
            for _ in range(effect['range_tiles']):
                nx, ny = lane_x + dx, lane_y + dy
                if self.blocks(nx, ny) or not self.world.can_step(lane_x, lane_y, nx, ny):
                    break
                entity = self.world.actors[ny][nx]
                if entity is not None and not isinstance(entity, Enemy):
                    break
                cells.append((nx, ny))
                if entity in by_entity:
                    enemies.append(by_entity[entity])
                lane_x, lane_y = nx, ny
        return cells, enemies

    def cast(self, direction, battle=None):
        self.sync_equipment()
        self.last_error = ''
        if direction not in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            raise ValueError('魔法の向きが不正です')
        if self.player_state is None or self.player_state.hp <= 0:
            return False
        if self.busy or (battle is not None and (battle.player.action is not None or battle.player_staggered
                                   or battle.dodge_recovery_pending
                                   or battle.time_ms < battle.player.ready_at)):
            self.last_error = '今は魔法を使えません'
            return False
        kind = self.selected_id
        if not self._resolve_cast(kind, direction, battle, apply=False):
            return False
        self.cast_direction = direction
        self._cast = {'kind': kind, 'direction': direction, 'battle': battle, 'started_ms': self.time_ms,
                      'battle_started_ms': battle.time_ms if battle is not None else 0,
                      'phases': dict(self.phases_ms), 'activated': False, 'effect_at_ms': None}
        if battle is not None:
            battle.release_guard()
            battle._clear_dash_input()
        return True

    def _resolve_cast(self, kind, direction, battle, *, apply):
        x, y = self.world.player_position
        dx, dy = direction
        effect = self.effects[kind]
        if self.player_state.magic_uses[kind] <= 0:
            self.last_error = '魔法の使用回数がありません'
            return False
        target = (x + dx, y + dy)
        if kind == 'barrier':
            tx, ty = target
            if (not self.world.in_bounds(tx, ty) or self.world.terrain[ty][tx] != Tile.FLOOR
                    or self.world.actors[ty][tx] is not None or not self.world.can_step(x, y, tx, ty)
                    or (battle is not None and (tx, ty) in battle.reserved_enemy_cells)):
                self.last_error = '障壁を置けません'
                return False
            if apply:
                self.barrier_cell = target
                self.barrier_until_ms = self.time_ms + effect['duration_ms']
        elif kind == 'heal':
            if self.player_state.hp >= self.player_state.max_hp:
                self.last_error = 'HPは満タンです'
                return False
            if apply:
                self.player_state.heal(effect['amount'])
        elif kind == 'light':
            if self.floor_revealed:
                self.last_error = 'この階はすでに照らされています'
                return False
            if apply:
                self.light_until_ms = self.time_ms + effect['duration_ms']  # 光の輪の演出。効果は階にいる間ずっと続く
                self.floor_revealed = True
        elif kind == 'fire':
            cells, enemies = self._fire_area((x, y), direction, effect, battle)
            if enemies and apply:
                spec = replace(battle.player.attacks['weak'], max_hp_damage_percent=0, recovery_bonus=0)
                hits = []
                for enemy in enemies:
                    base = battle.damage_calculator.calculate(battle.player, enemy, spec)
                    damage = max(battle.damage_calculator.minimum_damage, base * effect['damage_percent'] // 100)
                    hits.append((battle.player, enemy, damage, False, False, False))
                target = battle.position(enemies[0])
                battle._apply_hits(hits, weapon_skills=False)
        elif kind == 'knockback':
            found = False
            for distance in range(1, effect['range_tiles'] + 1):
                tx, ty = x + dx * distance, y + dy * distance
                prior_x, prior_y = tx - dx, ty - dy
                if (not self.world.in_bounds(tx, ty) or self.blocks(tx, ty)
                        or self.world.terrain[ty][tx] != Tile.FLOOR
                        or not self.world.can_step(prior_x, prior_y, tx, ty)):
                    break
                entity = self.world.actors[ty][tx]
                if isinstance(entity, Enemy):
                    target = (tx, ty)
                    enemy = next((e for e in battle.enemies if e.entity is entity), None) if battle else None
                    if enemy is not None:
                        found = True
                        for _ in range(effect['distance_tiles'] if apply else 0):
                            nx, ny = tx + dx, ty + dy
                            if (self.blocks(nx, ny) or (nx, ny) in battle.reserved_enemy_cells
                                    or not self.world.can_step(tx, ty, nx, ny)):
                                break
                            result = self.world.move_actor(entity, dx, dy)
                            if not result.moved:
                                break
                            tx, ty = nx, ny
                        if apply:
                            enemy.move_to = None
                    break
                if entity is not None:
                    break
            if not found:
                self.last_error = '正面に対象がいません'
                return False
        if not apply:
            return True
        self.player_state.magic_uses[kind] -= 1
        self.last_effect = {'kind': kind, 'at_ms': self.time_ms, 'origin': (x, y),
                            'target': target, 'direction': direction}
        if kind == 'fire':
            self.last_effect['cells'] = cells
        return True
