"""描画から独立したダンジョン。座標は (x, y)、配列へのアクセスは [y][x]。"""

from dataclasses import dataclass
from enum import IntEnum
from math import floor
from collections import deque
from game.system.logs.tracing import trace_class


class Tile(IntEnum):
    FLOOR = 0
    WALL = 1
    VOID = 2


@dataclass(frozen=True, eq=False)
class Player:
    name: str = "Player"


@dataclass(frozen=True, eq=False)
class Enemy:
    name: str = "Enemy"
    enemy_id: str | None = None


@dataclass(frozen=True, eq=False)
class Item:
    name: str = "Item"


@dataclass(frozen=True)
class MoveResult:
    moved: bool
    reason: str
    # アイテム到達イベント。呼び出し側で回復・効果音・表示などを処理する。
    item: Item | None = None
    # 階層移動階段へ到達したイベント。実際の階層切り替えはmain側で行う。
    level_stair: "LevelStair | None" = None
    additional_items: tuple[Item, ...] = ()


@dataclass(frozen=True)
class StairBlock:
    """1マスの高さを接続する専用ブロック。床の半段とは別の地形情報。"""
    base_height: int
    up_direction: tuple[int, int]


@dataclass(frozen=True)
class LevelStair:
    """階層移動用の下り階段。標高用のStairBlockとは別の地形情報。"""
    direction: tuple[int, int]
    visible_treads: int


@trace_class(info_methods=("__init__", "set_tile", "place", "move_player", "move_actor", "remove_actor"))
class Dungeon:
    """地形・キャラクター・アイテムを同じサイズの2次元配列で管理。

    位置の正本は配列のみ。Player/Enemy/Itemには座標を重複保持しない。
    外部には配列のコピーを返し、更新はこのクラスのメソッドを通す。
    """

    def __init__(self, width: int, height: int):
        if width <= 0 or height <= 0:
            raise ValueError("マップの幅と高さは1以上にしてください")
        self._width = width
        self._height = height
        self._terrain = [[Tile.FLOOR for _ in range(width)] for _ in range(height)]
        self._actors: list[list[Player | Enemy | None]] = [
            [None for _ in range(width)] for _ in range(height)
        ]
        self._items: list[list[Item | None]] = [
            [None for _ in range(width)] for _ in range(height)
        ]
        self._player: Player | None = None
        # 1は0.5マス。整数のハーフブロック数で高さを管理する。
        self._floor_kinds = [["floor" for _ in range(width)] for _ in range(height)]
        self._floor_textures: dict[tuple[int, int], str] = {}
        self._wall_textures: dict[tuple[int, int], str] = {}
        self.pillar_texture: str | None = None
        self._support_depths = [[0 for _ in range(width)] for _ in range(height)]
        self._elevations = [[0 for _ in range(width)] for _ in range(height)]
        self._stair_blocks: list[list[StairBlock | None]] = [[None for _ in range(width)] for _ in range(height)]
        self._level_stairs: list[list[LevelStair | None]] = [[None for _ in range(width)] for _ in range(height)]

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def terrain(self) -> list[list[Tile]]:
        return [row[:] for row in self._terrain]

    @property
    def floor_kinds(self) -> list[list[str]]:
        return [row[:] for row in self._floor_kinds]

    @property
    def floor_textures(self) -> dict[tuple[int, int], str]:
        return self._floor_textures.copy()

    def set_floor_texture(self, x: int, y: int, texture: str) -> None:
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.FLOOR or self._stair_blocks[y][x] is not None:
            raise ValueError("テクスチャは床に設定してください")
        self._floor_textures[x, y] = texture

    @property
    def wall_textures(self) -> dict[tuple[int, int], str]:
        return self._wall_textures.copy()

    def set_wall_texture(self, x: int, y: int, texture: str) -> None:
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.WALL:
            raise ValueError("壁のテクスチャは壁に設定してください")
        self._wall_textures[x, y] = texture

    @property
    def support_depths(self) -> list[list[int]]:
        """床面から下へ伸ばす描画専用の土台の厚み（マス単位）。"""
        return [row[:] for row in self._support_depths]

    def set_support_depth(self, x: int, y: int, depth: int) -> None:
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.FLOOR or type(depth) is not int or depth < 0:
            raise ValueError("土台の厚みは床に0以上の整数で設定してください")
        self._support_depths[y][x] = depth

    def set_floor_kind(self, x: int, y: int, kind: str) -> None:
        self._check_bounds(x,y)
        if self._terrain[y][x] != Tile.FLOOR or kind not in ("floor","corridor"):
            raise ValueError("床にfloorまたはcorridorを指定してください")
        self._floor_kinds[y][x] = kind

    @property
    def actors(self) -> list[list[Player | Enemy | None]]:
        return [row[:] for row in self._actors]

    @property
    def items(self) -> list[list[Item | None]]:
        return [row[:] for row in self._items]

    @property
    def elevations(self) -> list[list[int]]:
        return [row[:] for row in self._elevations]

    @property
    def stair_blocks(self) -> list[list[StairBlock | None]]:
        return [row[:] for row in self._stair_blocks]

    @property
    def level_stairs(self) -> list[list[LevelStair | None]]:
        return [row[:] for row in self._level_stairs]

    def floor_height(self, x: int, y: int) -> float:
        self._check_bounds(x, y)
        return self._elevations[y][x] / 2

    def set_elevation(self, x: int, y: int, half_steps: int) -> None:
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.FLOOR:
            raise ValueError("高さは床に設定してください")
        if type(half_steps) is not int or half_steps < 0:
            raise ValueError("高さは0以上の整数（0.5マス単位）にしてください")
        if self._actors[y][x] is not None or self._items[y][x] is not None:
            raise ValueError("高さは配置前に設定してください")
        self._elevations[y][x], self._stair_blocks[y][x] = half_steps, None

    def set_stair_block(self, x: int, y: int, base_height: int, up_direction: tuple[int, int]) -> None:
        if type(base_height) is not int or base_height < 0 or up_direction not in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            raise ValueError("階段の下端は0以上の整数標高、上り方向は上下左右で指定してください")
        self.set_elevation(x, y, base_height * 2 + 1)
        self._floor_textures.pop((x, y), None)
        self._stair_blocks[y][x] = StairBlock(base_height, up_direction)

    def set_level_stair(self, x: int, y: int, direction: tuple[int, int], visible_treads: int) -> None:
        """階層移動階段の開口部を床へ設定する。"""
        if direction not in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            raise ValueError("階層階段の方向は上下左右で指定してください")
        if type(visible_treads) is not int or visible_treads <= 0:
            raise ValueError("階層階段の踏み段数は正の整数にしてください")
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.FLOOR:
            raise ValueError("階層階段は床に設定してください")
        if self._stair_blocks[y][x] is not None:
            raise ValueError("標高用階段と階層階段は同じマスに置けません")
        if self._actors[y][x] is not None or self._items[y][x] is not None:
            raise ValueError("配置物のあるマスには階層階段を置けません")
        self._level_stairs[y][x] = LevelStair(direction, visible_treads)

    def edge_height(self, x: int, y: int, dx: int, dy: int) -> float | None:
        """マスの出入口の標高。階段の横面には出入口がない。"""
        block = self._stair_blocks[y][x]
        if block is None:
            return self._elevations[y][x] / 2
        if (dx, dy) == block.up_direction:
            return block.base_height + 1
        if (-dx, -dy) == block.up_direction:
            return block.base_height
        return None

    def surface_height(self, x: float, y: float) -> float:
        """移動中の位置に対応する標高。階段内では斜面として連続する。"""
        ix, iy = floor(x + 0.5), floor(y + 0.5)
        self._check_bounds(ix, iy)
        block = self._stair_blocks[iy][ix]
        if block is None:
            return self._elevations[iy][ix] / 2
        dx, dy = block.up_direction
        progress = max(0, min(1, (x - ix) * dx + (y - iy) * dy + 0.5))
        return block.base_height + progress

    def can_step(self, x: int, y: int, nx: int, ny: int) -> bool:
        if not self.in_bounds(x, y) or not self.in_bounds(nx, ny):
            return False
        if abs(nx - x) + abs(ny - y) != 1:
            return False
        if self._terrain[y][x] != Tile.FLOOR or self._terrain[ny][nx] != Tile.FLOOR:
            return False
        dx, dy = nx - x, ny - y
        source = self.edge_height(x, y, dx, dy)
        target = self.edge_height(nx, ny, -dx, -dy)
        return source is not None and target is not None and source == target

    def reachable_from(self, start: tuple[int, int]) -> set[tuple[int, int]]:
        """配置物を除いた、階段・段差ルール上の到達範囲。"""
        if not self.in_bounds(*start) or self._terrain[start[1]][start[0]] != Tile.FLOOR:
            return set()
        seen, queue = {start}, deque([start])
        while queue:
            x, y = queue.popleft()
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if (nx, ny) not in seen and self.can_step(x, y, nx, ny):
                    seen.add((nx, ny))
                    queue.append((nx, ny))
        return seen

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def _check_bounds(self, x: int, y: int) -> None:
        if not self.in_bounds(x, y):
            raise ValueError(f"マップの範囲外です: {(x, y)}")

    def position_of(self, entity: Player | Enemy | Item) -> tuple[int, int]:
        grid = self._items if isinstance(entity, Item) else self._actors
        for y, row in enumerate(grid):
            for x, occupant in enumerate(row):
                if occupant is entity:
                    return x, y
        raise ValueError("そのオブジェクトは配置されていません")

    @property
    def player_position(self) -> tuple[int, int] | None:
        return None if self._player is None else self.position_of(self._player)

    def set_tile(self, x: int, y: int, tile: Tile) -> None:
        self._check_bounds(x, y)
        tile = Tile(tile)
        if tile != Tile.FLOOR and (
            self._actors[y][x] is not None or self._items[y][x] is not None
        ):
            raise ValueError("配置物のあるマスを壁・空白にはできません")
        self._terrain[y][x] = tile
        if tile != Tile.WALL:
            self._wall_textures.pop((x, y), None)
        if tile != Tile.FLOOR:
            self._floor_textures.pop((x, y), None)
            self._elevations[y][x], self._stair_blocks[y][x] = 0, None
            self._level_stairs[y][x] = None
            self._support_depths[y][x] = 0

    def place(self, entity: Player | Enemy | Item, x: int, y: int) -> None:
        if not isinstance(entity, (Player, Enemy, Item)):
            raise TypeError("Player・Enemy・Itemを指定してください")
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.FLOOR:
            raise ValueError("床の上に配置してください")
        grid = self._items if isinstance(entity, Item) else self._actors
        if any(occupant is entity for row in grid for occupant in row):
            raise ValueError("同じオブジェクトは二重配置できません")
        if grid[y][x] is not None:
            raise ValueError("そのレイヤーのマスは使用中です")
        if isinstance(entity, Player) and self._player is not None:
            raise ValueError("プレイヤーは1人だけ配置できます")
        grid[y][x] = entity
        if isinstance(entity, Player):
            self._player = entity

    def move_player(self, dx: int, dy: int) -> MoveResult:
        if self._player is None:
            raise ValueError("先にプレイヤーを配置してください")
        return self.move_actor(self._player, dx, dy)

    def move_actor(self, actor: Player | Enemy, dx: int, dy: int) -> MoveResult:
        """上下左右に1マス移動。失敗した場合は配列を変更しない。

        プレイヤーがアイテムに到達したら配列から取り除き、結果に返す。
        敵とは同じマスに入れない。戦闘処理は今後追加する。
        """
        if not isinstance(actor, (Player, Enemy)):
            raise TypeError("移動できるのはPlayer・Enemyだけです")
        if (dx, dy) not in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            raise ValueError("移動は上下左右の1マスを指定してください")
        x, y = self.position_of(actor)
        nx, ny = x + dx, y + dy
        if not self.in_bounds(nx, ny):
            return MoveResult(False, "out_of_bounds")
        if self._terrain[ny][nx] != Tile.FLOOR:
            return MoveResult(False, "wall")
        if not self.can_step(x, y, nx, ny):
            return MoveResult(False, "height_blocked")
        if self._actors[ny][nx] is not None:
            return MoveResult(False, "occupied")
        self._actors[y][x] = None
        self._actors[ny][nx] = actor
        item = None
        if isinstance(actor, Player):
            item = self._items[ny][nx]
            self._items[ny][nx] = None
        level_stair = self._level_stairs[ny][nx] if isinstance(actor, Player) else None
        return MoveResult(True, "level_stair" if level_stair is not None else "moved", item, level_stair)

    def remove_actor(self, actor: Player | Enemy) -> None:
        """配置物をマスから取り除く。"""
        if not isinstance(actor, (Player, Enemy)):
            raise TypeError("取り除けるのはPlayer・Enemyだけです")
        x, y = self.position_of(actor)
        self._actors[y][x] = None
        if actor is self._player:
            self._player = None
