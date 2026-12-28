"""敵の状況を読み、移動方向か使用する技を選ぶ。"""

from collections import deque
from random import randint, random
from typing import TYPE_CHECKING

from game.system.gameplay.dungeon import Enemy, Tile

if TYPE_CHECKING:
    from ..combat.battle import BattleActor, BattleSession, GridPoint


class EnemyAI:
    """敵の攻撃判断を受け持つ。"""

    def choose_charge_ms(self, minimum_ms: int, maximum_ms: int) -> int:
        """現段階では設定された範囲から溜め時間を一様に選ぶ。"""
        return randint(minimum_ms, maximum_ms)

    def choose_prepare_ms(self, short_ms: int, long_ms: int, long_probability: float) -> int:
        """普段は短く構え、設定された確率で長く構える。"""
        return long_ms if random() < long_probability else short_ms

    def should_cancel_prepare(self, probability: float) -> bool:
        """構えを解くか一度だけ抽選する。"""
        return random() < probability


def point_towards(origin: tuple[int, int], target: tuple[int, int],
                  current: tuple[int, int]) -> tuple[int, int]:
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    if dx == dy == 0:
        return current
    return ((1 if dx > 0 else -1), 0) if abs(dx) >= abs(dy) else (0, (1 if dy > 0 else -1))


def ally_blocks_player(battle: 'BattleSession', enemy: 'BattleActor', player: 'GridPoint') -> bool:
    x, y = battle.position(enemy)
    px, py = player
    if x != px and y != py:
        return False
    dx, dy = point_towards((x, y), player, enemy.direction)
    terrain, actors = battle.world.terrain, battle.world.actors
    for n in range(1, abs(px - x) + abs(py - y)):
        cx, cy = x + dx * n, y + dy * n
        if terrain[cy][cx] != Tile.FLOOR:
            return False
        if isinstance(actors[cy][cx], Enemy):
            return True
    return False


def _dungeon_approach(battle: 'BattleSession', origin: 'GridPoint', target: 'GridPoint',
                      radius: int) -> 'GridPoint | None':
    """通れる最短経路の最初の一歩を返す。探索範囲は主人公からの距離で制限する。"""
    world = battle.world
    reserved = battle.reserved_enemy_cells
    queue = deque([(origin, None)])
    seen = {origin}
    while queue:
        (x, y), first = queue.popleft()
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = x + dx, y + dy
            cell = nx, ny
            if (cell in seen or abs(nx - target[0]) + abs(ny - target[1]) > radius
                    or not world.can_step(x, y, nx, ny)):
                continue
            direction = first if first is not None else (dx, dy)
            if cell == target:
                return direction
            if world.actors[ny][nx] is None and cell not in reserved:
                seen.add(cell)
                queue.append((cell, direction))
    return None


def choose_enemy_action(battle: 'BattleSession', enemy: 'BattleActor') -> 'GridPoint | str | None':
    """次の観察時刻と狙いを更新し、選んだ指示を戦闘側へ返す。"""
    profile = enemy.profile
    sequence = profile['attack_sequence']
    key = sequence[enemy.attack_index % len(sequence)]
    spec = enemy.attacks[key]
    enemy.think_at = battle.time_ms + profile['observe_ms']
    player_position = battle.position(battle.player)
    if ally_blocks_player(battle, enemy, player_position):
        return None
    origin = battle.position(enemy)
    if profile['behavior'] == 'bait_and_punish':
        phase = battle.phase(battle.player)
        toward = point_towards(origin, player_position, enemy.direction)
        if phase in (0, 1, 2):
            enemy.target = None
            if origin in battle.attack_cells(battle.player):
                return -toward[0], -toward[1]
            return None
        enemy.direction = toward
    if battle.engagement_radius is not None:
        enemy.direction = point_towards(origin, player_position, enemy.direction)
        if player_position in battle.attack_cells(enemy, spec):
            return key
        return _dungeon_approach(battle, origin, player_position,
                                 enemy.profile.get('lose_sight_range_tiles', battle.engagement_radius))
    if enemy.target is None:
        enemy.target = player_position
        enemy.approach_left = profile['approach_steps']
    enemy.direction = point_towards(origin, enemy.target, enemy.direction)
    if enemy.target in battle.attack_cells(enemy, spec):
        return key
    enemy.approach_left -= 1
    if enemy.approach_left <= 0:
        enemy.target = None
    return enemy.direction
