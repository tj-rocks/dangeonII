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

    @property
    def minimum_elevation(self) -> int | None:
        """半マス単位の下限。None は下限なし。"""
        return None if self == Tile.VOID else 0

    def clamp_elevation(self, half_steps: int) -> int:
        """地形に設定できる高さへ丸める。壁の高さは隣接する床で決まる。"""
        if self == Tile.WALL:
            return 0
        minimum = self.minimum_elevation
        return half_steps if minimum is None else max(minimum, half_steps)


# 頂点は投影後の上・右・下・左の順。三角形の名前は尖った側。
OVERLAY_SHAPES = {
    'full': (0, 1, 2, 3),
    'up': (3, 0, 1),
    'right': (0, 1, 2),
    'down': (1, 2, 3),
    'left': (2, 3, 0),
}


@dataclass(frozen=True, eq=False)
class Player:
    name: str = "Player"


@dataclass(frozen=True, eq=False)
class Enemy:
    name: str = "Enemy"
    enemy_id: str | None = None


@dataclass(frozen=True, eq=False)
class Npc:
    npc_id: str


@dataclass(frozen=True, eq=False)
class Item:
    name: str = "Item"
    placement_id: str | None = None
    weapon: dict | None = None


@dataclass(frozen=True)
class Building:
    sprite: str
    origin: tuple[int, int]
    size: tuple[int, int]
    anchor_tile: tuple[int, int]
    anchor_uv: tuple[float, float]
    width_tiles: float
    rotation_degrees: float = 0
    decorations: tuple[tuple[str, tuple[float, float]], ...] = ()
    flip_x: bool = False
    flip_y: bool = False
    grid_aligned: bool = False


@dataclass(frozen=True)
class MapObject:
    """マップの矩形範囲に立てて置く飾り。"""
    sprite: str
    position: tuple[int, int]
    flip_x: bool = False  # 左右反転。1枚絵のため向きは正面と反対面の2通り
    size: tuple[int, int] = (1, 1)


@dataclass(frozen=True)
class MoveResult:
    moved: bool
    reason: str
    # アイテム到達イベント。呼び出し側で回復・効果音・表示などを処理する。
    item: Item | None = None
    # 階層移動階段へ到達したイベント。実際の階層切り替えはmain側で行う。
    level_stair: "LevelStair | None" = None
    additional_items: tuple[Item, ...] = ()
    item_positions: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class StairBlock:
    """1マスの高さを接続する専用ブロック。床の半段とは別の地形情報。"""
    base_height: int
    up_direction: tuple[int, int]
    texture: str | None = None


@dataclass(frozen=True)
class BuildingFoundation:
    """建物占有範囲内の基礎と、地形からの高さの差。"""
    kind: str
    height: int
    up_direction: tuple[int, int] | None = None


@dataclass(frozen=True)
class LevelStair:
    """階層移動用の階段。標高用のStairBlockとは別の地形情報。"""
    direction: tuple[int, int]
    visible_treads: int
    kind: str = 'down'
    size: int = 1  # 1辺のマス数。size×sizeの全マスが同じインスタンスを指す
    origin: tuple[int, int] = (0, 0)  # 占有範囲の左上（x・yが最小）のマス。描画は1回だけここで行う

    @property
    def cells(self) -> tuple[tuple[int, int], ...]:
        """占有する全マス。左上を先頭に並べる。"""
        ox, oy = self.origin
        return tuple((ox + dx, oy + dy) for dy in range(self.size) for dx in range(self.size))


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
        self._actors: list[list[Player | Enemy | Npc | None]] = [
            [None for _ in range(width)] for _ in range(height)
        ]
        self._items: list[list[Item | None]] = [
            [None for _ in range(width)] for _ in range(height)
        ]
        self._player: Player | None = None
        # 1は0.5マス。整数のハーフブロック数で高さを管理する。
        self._floor_kinds = [["floor" for _ in range(width)] for _ in range(height)]
        self._floor_textures: dict[tuple[int, int], str] = {}
        self._elevation_textures: dict[tuple[int, int], str] = {}
        self._wall_textures: dict[tuple[int, int], str] = {}
        self.pillar_texture: str | None = None
        self.level_wall_tops = False
        self.boundary_walls = True
        self.void_boundary_walls = False
        self.void_wall_texture: str | None = None
        self.floor_brightness_by_elevation: dict[int, float] = {}
        self.show_floor_grid = True
        self.dark = False  # 暗闇（視界の制限）を描くか。生成ダンジョンのパターンで決まる
        self.bgm: str | None = None
        self.allow_half_tile_steps = False
        self.conversation_pass_through: frozenset[tuple[int, int]] = frozenset()
        self.void_color: tuple[int, int, int] | None = None
        self.void_styles: dict[tuple[int, int], str] = {}
        self.surface_overlays: dict[tuple[int, int], tuple[str | tuple[str, ...], int, int, str]] = {}
        self._buildings: list[Building] = []
        self._building_cells: set[tuple[int, int]] = set()
        self._building_solid_cells: set[tuple[int, int]] = set()
        self._building_entrances: set[tuple[int, int]] = set()
        self.building_foundations: dict[tuple[int, int], BuildingFoundation] = {}
        self._objects: dict[tuple[int, int], MapObject] = {}
        self._object_cells: dict[tuple[int, int], MapObject] = {}
        self._support_depths = [[0 for _ in range(width)] for _ in range(height)]
        self._elevations = [[0 for _ in range(width)] for _ in range(height)]
        self._stair_blocks: list[list[StairBlock | None]] = [[None for _ in range(width)] for _ in range(height)]
        self._level_stairs: list[list[LevelStair | None]] = [[None for _ in range(width)] for _ in range(height)]

    @property
    def width(self) -> int:
        return self._width

    @property
    def buildings(self) -> tuple[Building, ...]:
        return tuple(self._buildings)

    def place_building(self, building: Building) -> set[tuple[int, int]]:
        left, top = building.origin
        width, height = building.size
        cells = {(x, y) for y in range(top, top + height) for x in range(left, left + width)}
        if not cells or cells & self._building_cells:
            raise ValueError('建物の範囲が空か、別の建物と重複しています')
        for x, y in cells:
            if (not self.in_bounds(x, y) or self._terrain[y][x] != Tile.FLOOR
                    or self._stair_blocks[y][x] is not None):
                raise ValueError('建物はマップ範囲内の階段がない床に配置してください')
        self._buildings.append(building)
        self._building_cells.update(cells)
        return cells

    @property
    def map_objects(self) -> tuple[MapObject, ...]:
        return tuple(self._objects.values())

    def place_object(self, obj: MapObject) -> None:
        """床の矩形範囲へ飾りを置き、全マスを通行不可にする。"""
        x, y = obj.position
        width, height = obj.size
        if type(width) is not int or type(height) is not int or width < 1 or height < 1:
            raise ValueError('オブジェクトの範囲は正の整数で指定してください')
        cells = [(cx, cy) for cy in range(y, y + height) for cx in range(x, x + width)]
        for cx, cy in cells:
            if (not self.in_bounds(cx, cy) or self._terrain[cy][cx] != Tile.FLOOR
                    or self._stair_blocks[cy][cx] is not None or self._level_stairs[cy][cx] is not None):
                raise ValueError('オブジェクトはマップ範囲内の階段がない床に配置してください')
            if (cx, cy) in self._object_cells or (cx, cy) in self._building_cells:
                raise ValueError('オブジェクトは別のオブジェクトや建物と重ねられません')
        if len({self._elevations[cy][cx] for cx, cy in cells}) != 1:
            raise ValueError('オブジェクトは同じ高さの床に配置してください')
        self._objects[obj.position] = obj
        self._object_cells.update({cell: obj for cell in cells})

    def open_building_entrance(self, point: tuple[int, int]) -> None:
        """建物内の入口だけ、外の床から歩けるようにする。"""
        if point not in self._building_cells:
            return
        foundation = self.building_foundations.get(point)
        if foundation is not None and foundation.kind == 'normal':
            raise ValueError(f'Building portal at {point} needs a walkable foundation.')
        self._building_entrances.add(point)
        if not any(neighbor not in self._building_cells for neighbor in self.reachable_from(point)):
            self._building_entrances.remove(point)
            raise ValueError(f'Building portal at {point} needs a walkable tile outside the building.')

    def _building_blocks(self, point: tuple[int, int]) -> bool:
        foundation = self.building_foundations.get(point)
        return (point in self._object_cells or (foundation.kind == 'normal' if foundation is not None else
                point in self._building_solid_cells and point not in self._building_entrances))

    def set_building_foundation(self, x: int, y: int, kind: str, height: int,
                                up_direction: tuple[int, int] | None = None) -> None:
        """建物内に基礎を置き、歩行面は既存の地形と階段で管理する。"""
        if (x, y) not in self._building_cells or (x, y) in self.building_foundations:
            raise ValueError('基礎は建物内の重複しないマスに置いてください')
        if kind not in ('normal', 'entrance', 'stair') or type(height) is not int or height < 0:
            raise ValueError('基礎の種類または高さが不正です')
        if self._stair_blocks[y][x] is not None:
            raise ValueError('地形の階段と基礎は重ねられません')
        level = self._elevations[y][x] + height
        if kind == 'stair':
            if level % 2 or up_direction not in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                raise ValueError('基礎階段の下端は整数標高、方向は上下左右で指定してください')
            self.set_stair_block(x, y, level // 2, up_direction)
        else:
            if up_direction is not None:
                raise ValueError('階段以外の基礎に方向は指定できません')
            self.set_elevation(x, y, level)
        self.building_foundations[x, y] = BuildingFoundation(kind, height, up_direction)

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
    def elevation_textures(self) -> dict[tuple[int, int], str]:
        return self._elevation_textures.copy()

    def set_elevation_texture(self, x: int, y: int, texture: str) -> None:
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.FLOOR or self._stair_blocks[y][x] is not None:
            raise ValueError('段差の側面画像は階段以外の床に設定してください')
        self._elevation_textures[x, y] = texture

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
    def actors(self) -> list[list[Player | Enemy | Npc | None]]:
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
        tile = self._terrain[y][x]
        if tile == Tile.WALL:
            raise ValueError("高さは床または空白マスに設定してください")
        if type(half_steps) is not int or tile.clamp_elevation(half_steps) != half_steps:
            raise ValueError("高さは0.5マス単位の整数で指定し、床は0以上にしてください")
        if self._actors[y][x] is not None or self._items[y][x] is not None:
            raise ValueError("高さは配置前に設定してください")
        self._elevations[y][x], self._stair_blocks[y][x] = half_steps, None

    def set_stair_block(self, x: int, y: int, base_height: int, up_direction: tuple[int, int],
                        *, texture: str | None = None) -> None:
        if type(base_height) is not int or base_height < 0 or up_direction not in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            raise ValueError("階段の下端は0以上の整数標高、上り方向は上下左右で指定してください")
        self.set_elevation(x, y, base_height * 2 + 1)
        self._elevation_textures.pop((x, y), None)
        self._floor_textures.pop((x, y), None)
        self._stair_blocks[y][x] = StairBlock(base_height, up_direction, texture)

    def set_level_stair(self, x: int, y: int, direction: tuple[int, int], visible_treads: int, *,
                        kind: str = 'down', size: int = 1) -> None:
        """階層移動階段を(x, y)を左上とするsize×sizeの床へ設定する。全マスが同じLevelStairを指す。"""
        if direction not in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            raise ValueError("階層階段の方向は上下左右で指定してください")
        if type(visible_treads) is not int or visible_treads <= 0:
            raise ValueError("階層階段の踏み段数は正の整数にしてください")
        if kind not in ('up', 'down'):
            raise ValueError('階層階段の種類はupまたはdownにしてください')
        if type(size) is not int or size < 1:
            raise ValueError('階層階段の大きさは正の整数にしてください')
        stair = LevelStair(direction, visible_treads, kind, size, (x, y))
        for cx, cy in stair.cells:
            self._check_bounds(cx, cy)
            if self._terrain[cy][cx] != Tile.FLOOR:
                raise ValueError("階層階段は床に設定してください")
            if self._stair_blocks[cy][cx] is not None:
                raise ValueError("標高用階段と階層階段は同じマスに置けません")
            if self._level_stairs[cy][cx] is not None:
                raise ValueError("階層階段同士は重ねられません")
            if self._actors[cy][cx] is not None or self._items[cy][cx] is not None:
                raise ValueError("配置物のあるマスには階層階段を置けません")
            if (cx, cy) in self._object_cells or (cx, cy) in self._building_cells:
                raise ValueError("オブジェクトや建物のあるマスには階層階段を置けません")
        if len({self._elevations[cy][cx] for cx, cy in stair.cells}) != 1:
            raise ValueError("階層階段は同じ標高の床に置いてください")
        for cx, cy in stair.cells:
            self._level_stairs[cy][cx] = stair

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
        if self._building_blocks((x, y)) or self._building_blocks((nx, ny)):
            return False
        dx, dy = nx - x, ny - y
        source = self.edge_height(x, y, dx, dy)
        target = self.edge_height(nx, ny, -dx, -dy)
        if source is None or target is None:
            return False
        if source == target:
            return True
        return (self.allow_half_tile_steps and abs(source - target) == 0.5
                and self._stair_blocks[y][x] is None and self._stair_blocks[ny][nx] is None)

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

    def position_of(self, entity: Player | Enemy | Npc | Item) -> tuple[int, int]:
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
        if tile == Tile.FLOOR and self._terrain[y][x] == Tile.VOID:
            self._elevations[y][x] = 0
        self._terrain[y][x] = tile
        if tile != Tile.WALL:
            self._wall_textures.pop((x, y), None)
        if tile != Tile.FLOOR:
            self._floor_textures.pop((x, y), None)
            self._elevation_textures.pop((x, y), None)
            self._elevations[y][x], self._stair_blocks[y][x] = 0, None
            if (stair := self._level_stairs[y][x]) is not None:
                for cx, cy in stair.cells:  # 一部のマスが床でなくなったら階段全体を外す
                    self._level_stairs[cy][cx] = None
            self._support_depths[y][x] = 0

    def place(self, entity: Player | Enemy | Npc | Item, x: int, y: int) -> None:
        if not isinstance(entity, (Player, Enemy, Npc, Item)):
            raise TypeError("Player・Enemy・Npc・Itemを指定してください")
        self._check_bounds(x, y)
        if self._terrain[y][x] != Tile.FLOOR or self._building_blocks((x, y)):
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

    def move_actor(self, actor: Player | Enemy | Npc, dx: int, dy: int) -> MoveResult:
        """上下左右に1マス移動。失敗した場合は配列を変更しない。

        プレイヤーがアイテムに到達したら配列から取り除き、結果に返す。
        敵とは同じマスに入れない。戦闘処理は今後追加する。
        """
        if not isinstance(actor, (Player, Enemy, Npc)):
            raise TypeError("移動できるのはPlayer・Enemy・Npcだけです")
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
        return MoveResult(True, "level_stair" if level_stair is not None else "moved", item, level_stair,
                          item_positions=((nx, ny),) if item is not None else ())

    def remove_actor(self, actor: Player | Enemy | Npc) -> None:
        """配置物をマスから取り除く。"""
        if not isinstance(actor, (Player, Enemy, Npc)):
            raise TypeError("取り除けるのはPlayer・Enemy・Npcだけです")
        x, y = self.position_of(actor)
        self._actors[y][x] = None
        if actor is self._player:
            self._player = None
