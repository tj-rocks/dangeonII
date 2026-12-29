"""暗闇の視界と、発見済みの地形・敵・アイテムの記録。"""

from math import ceil, hypot, sqrt

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Enemy, Tile


def _number(value, name, low, high=None):
    if type(value) not in (int, float) or value < low or (high is not None and value > high):
        raise ValueError(f'light.yml: {name}は{low}以上{"" if high is None else f"{high}以下"}の数にしてください')
    return value


class LightSettings:
    """light.ymlを検証して持つ。足りない値・不正な値は黙って補わない。"""

    def __init__(self, data=None):
        data = load_settings('light.yml') if data is None else data
        if not isinstance(data, dict) or set(data) != {'vertical_ratio', 'base', 'sources', 'discover'}:
            raise ValueError('light.yml: vertical_ratio・base・sources・discoverを持つマッピングにしてください')
        self.vertical_ratio = _number(data['vertical_ratio'], 'vertical_ratio', 0.1, 1)
        base = data['base']
        keys = {'full_radius', 'dim_radius', 'blend_tiles', 'dim_brightness', 'dark_brightness', 'color'}
        if not isinstance(base, dict) or set(base) != keys:
            raise ValueError(f'light.yml: baseは{", ".join(sorted(keys))}を持ってください')
        self.full_radius = _number(base['full_radius'], 'base.full_radius', 0)
        self.dim_radius = _number(base['dim_radius'], 'base.dim_radius', 0)
        self.blend_tiles = _number(base['blend_tiles'], 'base.blend_tiles', 0)
        self.dim_brightness = _number(base['dim_brightness'], 'base.dim_brightness', 0, 1)
        self.dark_brightness = _number(base['dark_brightness'], 'base.dark_brightness', 0, 1)
        color = base['color']
        if (not isinstance(color, list) or len(color) != 3
                or any(type(c) is not int or not 0 <= c <= 255 for c in color)):
            raise ValueError('light.yml: base.colorは0〜255の整数3つにしてください')
        self.color = tuple(color)
        if self.dim_brightness < self.dark_brightness:
            raise ValueError('light.yml: dim_brightnessはdark_brightness以上にしてください')
        sources = data['sources']
        if not isinstance(sources, dict):
            raise ValueError('light.yml: sourcesはマッピングにしてください')
        self.sources = {}
        for source_id, source in sources.items():
            if not isinstance(source, dict) or set(source) != {'name', 'full_radius', 'dim_radius'}:
                raise ValueError(f'light.yml: sources.{source_id}はname・full_radius・dim_radiusを持ってください')
            self.sources[source_id] = {'name': source['name'],
                                       'full_radius': _number(source['full_radius'], f'sources.{source_id}.full_radius', 0),
                                       'dim_radius': _number(source['dim_radius'], f'sources.{source_id}.dim_radius', 0)}
        if data['discover'] not in ('full', 'dim'):
            raise ValueError('light.yml: discoverはfullかdimにしてください')
        self.discover = data['discover']
        self.radii(None)  # 基本値の組み合わせも検証する

    def radii(self, source_id):
        """光源（装備）の補正を足した(完全に見える半径, 薄暗い半径)。"""
        full, dim = self.full_radius, self.dim_radius
        if source_id is not None:
            if source_id not in self.sources:
                raise ValueError(f'light.yml: 未定義の光源です: {source_id}')
            full += self.sources[source_id]['full_radius']
            dim += self.sources[source_id]['dim_radius']
        if dim - full < self.blend_tiles:
            raise ValueError('light.yml: dim_radiusはfull_radiusよりblend_tiles以上大きくしてください')
        return full, dim


class LightField:
    """主人公からの距離と明るさの対応。描画と発見判定で同じ式を使う。"""

    def __init__(self, settings: LightSettings, source_id=None, *, tile_width=64, tile_height=32):
        self.settings = settings
        self.full_radius, self.dim_radius = settings.radii(source_id)
        self.blend = settings.blend_tiles
        self.tile_width, self.tile_height = tile_width, tile_height
        self.vertical_ratio = settings.vertical_ratio
        self.discover_radius = self.full_radius if settings.discover == 'full' else self.dim_radius

    @property
    def key(self):
        s = self.settings
        return (self.full_radius, self.dim_radius, self.blend, s.dim_brightness, s.dark_brightness, s.color,
                self.vertical_ratio, self.tile_width, self.tile_height)

    def distance(self, dx, dy):
        """マスの差(dx, dy)の、光の形で測った距離（マス）。"""
        screen_x = (dx - dy) * self.tile_width / 2
        screen_y = (dx + dy) * self.tile_height / 2
        return hypot(screen_x, screen_y / self.vertical_ratio) / (self.tile_width / sqrt(2))

    def brightness(self, distance):
        """距離での明るさ。完全に見える範囲は1、暗闇は dark_brightness。"""
        s = self.settings

        def smooth(start, end, a, b):
            t = 1 if self.blend == 0 else min(1, max(0, (distance - start) / self.blend))
            t = t * t * (3 - 2 * t)
            return a + (b - a) * t

        if distance <= self.full_radius:
            return 1
        if distance <= self.dim_radius:
            return smooth(self.full_radius, self.full_radius + self.blend, 1, s.dim_brightness)
        return smooth(self.dim_radius, self.dim_radius + self.blend, s.dim_brightness, s.dark_brightness)

    def level(self, distance):
        """'full'・'dim'・'dark'のいずれか。"""
        if distance <= self.full_radius:
            return 'full'
        return 'dim' if distance <= self.dim_radius else 'dark'

    def is_discovered(self, dx, dy):
        return self.distance(dx, dy) <= self.discover_radius

    def search_box(self):
        """発見判定で調べるマスの範囲（中心からの最大差）。"""
        return ceil(self.discover_radius * 3 * max(0.5, self.vertical_ratio))


class ExploredMemory:
    """1つの階で発見した地形・敵・アイテムの記録。階ごとに持ち、戻ってきても残る。"""

    def __init__(self):
        self.seen: set[tuple[int, int]] = set()
        self.enemies: dict[int, tuple[int, int]] = {}  # 敵(id) -> 最後に見たマス
        self.items: set[tuple[int, int]] = set()
        self.revealed = False  # レミーラ後は全情報を現在の状態で表示する

    def observe(self, dungeon, field: LightField, revealed=False):
        """主人公の周りで見える範囲を記録する。revealedなら階の全体を記録する。"""
        self.revealed = revealed
        terrain, actors, items = dungeon.terrain, dungeon.actors, dungeon.items
        if revealed:
            self.seen = {(x, y) for y, row in enumerate(terrain) for x, tile in enumerate(row) if tile != Tile.VOID}
            self.enemies = {id(actor): (x, y) for y, row in enumerate(actors) for x, actor in enumerate(row)
                            if isinstance(actor, Enemy)}
            self.items = {(x, y) for y, row in enumerate(items) for x, item in enumerate(row) if item is not None}
            return
        origin = dungeon.player_position
        if origin is None:
            return
        px, py = origin
        box = field.search_box()
        visible = set()
        for y in range(max(0, py - box), min(dungeon.height, py + box + 1)):
            for x in range(max(0, px - box), min(dungeon.width, px + box + 1)):
                if field.is_discovered(x - px, y - py) and terrain[y][x] != Tile.VOID:
                    visible.add((x, y))
        self.seen |= visible
        present = {id(actors[y][x]): (x, y) for x, y in visible if isinstance(actors[y][x], Enemy)}
        # 見えている場所から居なくなった敵・拾われたアイテムの記録を消し、見つけたものを足す
        self.enemies = {key: cell for key, cell in self.enemies.items()
                        if cell not in visible or present.get(key) == cell}
        self.enemies.update(present)
        self.items = {cell for cell in self.items if cell not in visible or items[cell[1]][cell[0]] is not None}
        self.items |= {(x, y) for x, y in visible if items[y][x] is not None}
