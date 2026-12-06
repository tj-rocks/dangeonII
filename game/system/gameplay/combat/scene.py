"""固定の試遊シーンを読み込み、戦闘に渡す盤面と参加者を用意する。"""

from dataclasses import dataclass

from game.system.gameplay.dungeon import Dungeon, Enemy, Player, Tile


@dataclass(frozen=True)
class BattleSpawn:
    entity: Player | Enemy
    profile: dict
    direction: tuple[int, int]
    delay_ms: int = 0


@dataclass(frozen=True)
class BattleScene:
    name: str
    title: str
    world: Dungeon
    player: BattleSpawn
    enemies: tuple[BattleSpawn, ...]
    engagement_radius: int | None = None


def load_battle_scene(settings: dict, name: str | None) -> BattleScene:
    name = settings['initial_scene'] if name is None else name
    scene = settings['scenes'][name]
    rows = scene['map']
    if not rows or not all(isinstance(row, str) and len(row) == len(rows[0]) for row in rows):
        raise ValueError('戦闘マップは同じ幅の文字列で指定してください')
    if any(cell not in '.#' for row in rows for cell in row):
        raise ValueError('戦闘マップは床.と壁#で指定してください')
    world = Dungeon(len(rows[0]), len(rows))
    for y, row in enumerate(rows):
        for x, cell in enumerate(row):
            world.set_tile(x, y, Tile.WALL if cell == '#' else Tile.FLOOR)

    player = _place_actor(world, Player, settings['player'], scene['player'])
    enemies = tuple(_place_actor(world, Enemy, settings['enemy_profiles'][entry['profile']],
                                entry, delay_ms=entry['delay_ms']) for entry in scene['enemies'])
    return BattleScene(name, scene['name'], world, player, enemies)


def _place_actor(world: Dungeon, entity_type: type[Player] | type[Enemy], profile: dict,
                 entry: dict, *, delay_ms: int = 0) -> BattleSpawn:
    x, y = entry['position']
    if type(x) is not int or type(y) is not int:
        raise ValueError('配置座標は整数が必要です')
    entity = entity_type(profile['name'])
    world.place(entity, x, y)
    return BattleSpawn(entity, profile, tuple(entry['direction']), delay_ms)
