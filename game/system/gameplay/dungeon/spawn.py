"""生成後の床へ主人公・敵・アイテムを初期配置する。"""

from collections import deque
from random import Random, choice

from .dungeon import Dungeon, Enemy, Item, Player, Tile

GridPoint = tuple[int, int]


def enemy_spawn_limit(settings: dict, depth: int) -> int:
    """入口を深さ0として、現在の階層の生存敵数の上限を返す。"""
    base, extra = settings['base_max_alive'], settings['extra_per_depth']
    if any(type(value) is not int or value < 0 for value in (base, extra, depth)):
        raise ValueError('敵の基準上限・階層ごとの増加数・深さは0以上の整数が必要です')
    return base + depth * extra


def enemy_spawn_range(encounter: dict) -> tuple[int, int]:
    minimum = encounter['spawn_min_distance_tiles']
    radius = encounter['spawn_radius_tiles']
    if any(type(value) is not int or value < 1 for value in (minimum, radius)):
        raise ValueError('敵の配置距離は1以上の整数が必要です')
    if minimum > radius:
        raise ValueError('敵の最小配置距離は配置半径以下にしてください')
    return minimum, radius


def spawn_floor(dungeon: Dungeon, start: GridPoint, random: Random, player_name: str,
                item_names: list[str], enemy_names: list[str | Enemy], *,
                excluded: tuple[GridPoint, ...] = (), reserve_level_stairs: bool = True,
                avoid_occupied: bool = False, enemy_distance: tuple[int, int] | None = None) -> None:
    """ジェネレーターごとの予約条件を使い、従来の順で配置する。"""
    stairs = dungeon.stair_blocks
    level_stairs = dungeon.level_stairs if reserve_level_stairs else None
    actors = dungeon.actors if avoid_occupied else None
    items = dungeon.items if avoid_occupied else None
    reserved = {start, *excluded}
    candidates = [(x, y) for y, row in enumerate(dungeon.terrain)
                  for x, tile in enumerate(row) if tile == Tile.FLOOR
                  and (x, y) not in reserved and stairs[y][x] is None
                  and (level_stairs is None or level_stairs[y][x] is None)
                  and (actors is None or actors[y][x] is None and items[y][x] is None)]
    capacity = len(candidates) - len(item_names)
    if capacity < 0 or (enemy_distance is None and capacity < len(enemy_names)):
        raise ValueError("配置する敵・アイテムに対して床が足りません")
    random.shuffle(candidates)
    reserved_enemies = []
    if enemy_distance is not None and enemy_names:
        nearby = _nearby_flat_cells(dungeon, start, enemy_distance, stairs)
        preferred = [cell for cell in candidates if cell in nearby]
        count = min(len(preferred), len(enemy_names), capacity)
        if count:
            reserved_enemies = preferred[-count:]
            reserved_cells = set(reserved_enemies)
            candidates = [cell for cell in candidates if cell not in reserved_cells]
    dungeon.place(Player(player_name), *start)
    for name in item_names:
        dungeon.place(Item(name), *candidates.pop())
    if enemy_distance is not None:
        candidates = reserved_enemies
        enemy_names = enemy_names[:len(candidates)]
    for enemy in enemy_names:
        dungeon.place(Enemy(enemy) if isinstance(enemy, str) else enemy, *candidates.pop())


def _nearby_flat_cells(dungeon: Dungeon, start: GridPoint, distance_range: tuple[int, int],
                       stairs: list) -> set[GridPoint]:
    """距離内にある、開始地点と同じ平床でつながった候補を返す。"""
    minimum, maximum = distance_range
    queue = deque([(start, 0)])
    seen = {start}
    nearby = set()
    height = dungeon.floor_height(*start)
    while queue:
        (x, y), distance = queue.popleft()
        if distance >= minimum:
            nearby.add((x, y))
        if distance == maximum:
            continue
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            cell = nx, ny
            if (cell not in seen and dungeon.can_step(x, y, nx, ny)
                    and stairs[ny][nx] is None and dungeon.floor_height(nx, ny) == height):
                seen.add(cell)
                queue.append((cell, distance + 1))
    return nearby


def reinforcement_cell(dungeon: Dungeon, start: GridPoint, distance_range: tuple[int, int], *,
                       reserved: set[GridPoint]) -> GridPoint | None:
    """主人公から歩いて届く空き平床を増援の候補にする。"""
    actors, items, stairs = dungeon.actors, dungeon.items, dungeon.level_stairs
    cells = [(x, y) for x, y in _nearby_flat_cells(dungeon, start, distance_range, dungeon.stair_blocks)
             if (x, y) not in reserved and actors[y][x] is None and items[y][x] is None and stairs[y][x] is None]
    return choice(cells) if cells else None
