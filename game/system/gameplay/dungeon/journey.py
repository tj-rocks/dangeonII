"""ダンジョンの階層移動。階層ごとの地形・敵・階段を保持し、上下移動の到着先を決める。

1階から最終階の手前までは`dungeons/<id>.yml`のrangesを既存生成器の設定へ展開して生成する。
固定階は`maps/<名前>.yml`から階層移動用の階段を読み込む。
このクラスは描画と画面遷移を行わない。呼び出し側は戻り値の`JourneyMove`で切り替える。
"""

from collections import deque
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from random import Random

from game.system.configuration import SETTINGS_DIR, load_settings
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.rank_candidates import filter_items_for_rank
from game.system.logs.tracing import logger, trace_class

from .dungeon import Dungeon, Enemy, Item, Player, Tile
from .fixed_map import build_fixed_map, load_fixed_map
from .generation import PatternDungeonGenerator
from .spawn import build_encounter, enemy_spawn_range, spawn_floor, validate_spawn_settings

GridPoint = tuple[int, int]
UP, DOWN = 'up', 'down'


class StairSpaceError(ValueError):
    """生成した地形に階層階段を置ける範囲がないとき。区画配置からの再生成だけが対象。"""
_STEPS = ((0, -1), (0, 1), (-1, 0), (1, 0))
_TERRAIN_KEYS = ('width', 'height', 'section_count', 'section_sizes', 'adjacent_probability',
                 'corridor_width', 'wall_thickness', 'elevation_candidates', 'corridor_elevation')


def resolve_floor_range(defaults: dict, entry: dict) -> dict:
    """共通の地形・素材を階層範囲で上書きする。配列は丸ごと置き換える。"""
    result = deepcopy(entry)
    if 'weapon_rank' not in result and 'weapon_rank' in defaults:
        result['weapon_rank'] = defaults['weapon_rank']  # 範囲の指定が無ければ共通値、あれば階層単位で優先
    for key in ('pattern', 'terrain', 'textures', 'texture_playback', 'spawn'):
        if key not in defaults:
            continue
        base = defaults[key]
        if isinstance(base, dict) and isinstance(result.get(key, {}), dict):
            overrides = result.get(key, {})
            result[key] = {**deepcopy(base), **overrides}
            if (key == 'spawn' and 'weights' in overrides and isinstance(overrides['weights'], dict)
                    and isinstance(base.get('weights', {}), dict)):
                result[key]['weights'] = {**base.get('weights', {}), **overrides['weights']}
        elif key not in result:
            result[key] = deepcopy(base)
    return result


def floor_world(base: dict, entry: dict, seed: int | None) -> dict:
    """階層設定を生成器の共通world設定へ展開する。"""
    terrain = entry['terrain']
    world = deepcopy(base)
    world['pattern'] = entry['pattern']
    world['width'], world['height'] = terrain['width'], terrain['height']
    world['generation_mode'] = 'classic'
    world['generation'].update(
        section_count=terrain['section_count'], section_sizes=deepcopy(terrain['section_sizes']),
        adjacent_probability=terrain['adjacent_probability'], corridor_width=terrain['corridor_width'],
        wall_thickness=terrain['wall_thickness'], section_elevations=sorted(terrain['elevation_candidates']),
        corridor_elevation=terrain['corridor_elevation'], seed=seed)
    return world


@dataclass(frozen=True)
class JourneyMove:
    """階層移動の結果。kindはenter・descend・ascend・leave。

    leaveのときfloorは0、dungeonとpositionはNone。呼び出し側が入口へ戻す。
    """
    kind: str
    floor: int
    dungeon: Dungeon | None
    position: GridPoint | None

    @property
    def to_origin(self) -> bool:
        return self.kind == 'leave'


@dataclass
class JourneyFloor:
    """1階分の地形と階段。生成後は同じインスタンスを保持する。"""
    number: int
    dungeon: Dungeon
    stairs: dict[GridPoint, str]
    fixed: bool
    textures: dict | None = None  # rangesのtextures。適用は呼び出し側
    start: GridPoint | None = None  # 固定階の開始位置（上から降りたときの到着先）
    encounter: dict | None = None
    texture_playback: dict | None = None
    portals: dict | None = None


@trace_class(info_methods=('enter', 'use_stair', 'floor'))
class DungeonJourney:
    """階層を遅延生成して保持し、階段で上下へ移動させる。

    fixed_floorsは{階層番号: maps内のファイル名(拡張子なし)}。固定階は最終階だけ指定できる。
    seedが整数なら階ごとにseed+階層番号で再現し、Noneなら毎回ランダム。
    """

    def __init__(self, dungeon_id: str, fixed_floors: dict[int, str], player_name: str, seed: int | None):
        if seed is not None and type(seed) is not int:
            raise ValueError('seedは整数またはnullにしてください')
        data = load_settings(f'dungeons/{dungeon_id}.yml')
        try:
            self.max_floor, self._ranges = data['max_floor'], data['ranges']
            self.defaults = data['defaults']
        except KeyError as error:
            raise ValueError(f'ダンジョン定義に{error}がありません') from error
        if type(self.max_floor) is not int or self.max_floor < 1 or not isinstance(self._ranges, list):
            raise ValueError('max_floorは正の整数、rangesは配列にしてください')
        if not isinstance(self.defaults, dict) or any(not isinstance(entry, dict) for entry in self._ranges):
            raise ValueError('defaultsとrangesの各要素はマッピングにしてください')
        self._ranges = [resolve_floor_range(self.defaults, entry) for entry in self._ranges]
        if any(type(f) is not int or not 1 <= f <= self.max_floor for f in fixed_floors):
            raise ValueError('固定階は1〜max_floorの整数で指定してください')
        if any(f != self.max_floor for f in fixed_floors):
            raise ValueError('固定階は最終階のみ対応しています（下り階段の行き先がないため）')
        self._check_ranges()
        self.dungeon_id, self.fixed_floors, self.seed = dungeon_id, dict(fixed_floors), seed
        self.player = Player(player_name)
        self._base = load_settings('setting.yml')['dungeon']
        self._floors: dict[int, JourneyFloor] = {}
        self.current: int | None = None

    # ---- 公開API ----
    def floor(self, number: int) -> JourneyFloor:
        """階層を返す。未生成なら生成して保持する。"""
        if type(number) is not int or not 1 <= number <= self.max_floor:
            raise ValueError(f'階層は1〜{self.max_floor}で指定してください')
        if number not in self._floors:
            fixed = self.fixed_floors.get(number)
            self._floors[number] = self._build_fixed(number, fixed) if fixed else self._build_generated(number)
        return self._floors[number]

    def weapon_rank(self, number: int) -> str:
        """階層の武器生成用ランク。固定階も含め、その階を含むrangesの指定を返す。"""
        if type(number) is not int or not 1 <= number <= self.max_floor:
            raise ValueError(f'階層は1〜{self.max_floor}で指定してください')
        return next(e for e in self._ranges if e['floors'][0] <= number <= e['floors'][1])['weapon_rank']

    def stair_map(self, number: int) -> dict[GridPoint, str]:
        """階段の座標マップ{(x, y): 'up'|'down'}のコピー。"""
        return dict(self.floor(number).stairs)

    def stair_at(self, number: int, position: GridPoint) -> str | None:
        return self.floor(number).stairs.get(tuple(position))

    def stair_position(self, number: int, kind: str) -> GridPoint | None:
        """階段の左上マス。複数マスの階段でも1か所だけ返す。"""
        return next((p for p, k in self.floor(number).stairs.items() if k == kind), None)

    def stair_cells(self, number: int, kind: str) -> list[GridPoint]:
        """階段が占有する全マス。"""
        return self._stair_cells(self.floor(number).stairs, kind)

    def arrival_position(self, number: int, arriving_by: str) -> GridPoint:
        """到着座標。descendは上から降りた到着先、ascendは下から上がった到着先。

        階段の上は避け、空いている最寄りの平らな床を返す。固定階の降下到着は開始位置を優先する。
        """
        floor = self.floor(number)
        if arriving_by not in ('descend', 'ascend'):
            raise ValueError('arriving_byはdescendまたはascendにしてください')
        stair = self.stair_position(number, UP if arriving_by == 'descend' else DOWN)
        if stair is None:
            raise ValueError(f'{number}Fには到着元の階段がありません')
        if arriving_by == 'descend' and floor.start is not None and self._is_safe(floor, floor.start):
            return floor.start
        return self._nearest_safe_cell(floor.dungeon, self._stair_cells(floor.stairs, UP if arriving_by == 'descend' else DOWN),
                                       floor.stairs, occupied=True)

    def enter(self, number: int = 1) -> JourneyMove:
        """村など外部から入る。上から降りた形で到着する。"""
        if self.current is not None:
            raise ValueError('すでにダンジョン内にいます')
        return self._arrive(number, 'enter', 'descend')

    def use_stair(self) -> JourneyMove | None:
        """主人公の足元の階段で移動する。階段でなければNone。"""
        if self.current is None:
            raise ValueError('ダンジョンに入っていません')
        floor = self.floor(self.current)
        kind = floor.stairs.get(floor.dungeon.player_position)
        if kind is None:
            return None
        if kind == DOWN or self.current > 1:
            next_floor = self.current + (1 if kind == DOWN else -1)
            self.floor(next_floor)  # 生成に失敗しても現在階の主人公を失わない。
            self.arrival_position(next_floor, 'descend' if kind == DOWN else 'ascend')
        floor.dungeon.remove_actor(self.player)
        if kind == UP:
            if self.current == 1:
                self.current = None
                return JourneyMove('leave', 0, None, None)
            return self._arrive(self.current - 1, 'ascend', 'ascend')
        return self._arrive(self.current + 1, 'descend', 'descend')

    # ---- 内部 ----
    def _arrive(self, number: int, kind: str, arriving_by: str) -> JourneyMove:
        floor = self.floor(number)
        position = self.arrival_position(number, arriving_by)
        floor.dungeon.place(self.player, *position)
        self.current = number
        return JourneyMove(kind, number, floor.dungeon, position)

    def _check_ranges(self) -> None:
        expected = 1
        for entry in self._ranges:
            try:
                first, last = entry['floors']
                entry['pattern'], entry['terrain'], entry['textures']
                missing = [key for key in _TERRAIN_KEYS if key not in entry['terrain']]
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError('rangesはfloors・pattern・terrain・texturesを持ってください') from error
            if entry.get('weapon_rank') not in load_settings('guild.yml')['ranks']:
                raise ValueError('weapon_rankはdefaultsまたはrangesでguild.ymlのranksから指定してください: '
                                 f'{entry.get("weapon_rank")}')
            if missing or first != expected or last < first:
                raise ValueError(f'rangesの階層が連続していないか、terrainの項目が不足しています: {missing}')
            expected = last + 1
        if expected != self.max_floor + 1:
            raise ValueError('rangesがmax_floorまでの全階層を覆っていません')

    def _world_for(self, entry: dict, seed: int | None) -> dict:
        """rangesの1件を既存のPatternDungeonGeneratorが読むworld設定へ展開する。"""
        world = floor_world(self._base, entry, seed)
        generation = world['generation']
        generation['level_stair'] = {**generation['level_stair'], 'enabled': False}  # 階段はここで配置する
        return world

    def _build_generated(self, number: int) -> JourneyFloor:
        entry = next(e for e in self._ranges if e['floors'][0] <= number <= e['floors'][1])
        level = self._base['generation']['level_stair']
        size = level['size']
        if type(size) is not int or size < 1:
            raise ValueError('level_stair.sizeは正の整数にしてください')
        attempts = self._base['generation']['layout_attempts']
        if type(attempts) is not int or attempts < 1:
            raise ValueError('layout_attemptsは正の整数にしてください')
        last_error = None
        for attempt in range(attempts):  # 階段を置けない地形だけ、設定済み上限まで区画配置から作り直す
            # 初回は従来のseed。再試行はseedから決まる別seedで、seed指定時も結果は再現できる。
            seed = None if self.seed is None else self.seed + number + attempt * 1_000_033
            world = self._world_for(entry, seed)
            generator = PatternDungeonGenerator(world, load_settings('dungeon_patterns.yml'))
            dungeon = generator.generate()
            random = Random(None if seed is None else seed + 1_000_003)
            try:
                up, down = self._choose_stairs(dungeon, generator.start, random, size,
                                               with_down=number < self.max_floor)
                break
            except StairSpaceError as error:
                last_error = error
        else:
            raise StairSpaceError(f'{attempts}回生成し直しても階段を置ける地形になりませんでした: {last_error}')
        directions = {'north': (0, -1), 'south': (0, 1), 'east': (1, 0), 'west': (-1, 0)}
        stairs = {}
        for origin, kind in ((up, UP), (down, DOWN)):
            if origin is None:
                continue
            dungeon.set_level_stair(*origin, directions[level['direction']], level['visible_treads'],
                                    kind=kind, size=size)
            stairs.update({cell: kind for cell in dungeon.level_stairs[origin[1]][origin[0]].cells})
        keep_free = set(stairs)
        # 階段と周囲は到着先として空けておく。
        excluded = tuple({(x + dx, y + dy) for x, y in keep_free for dx, dy in (*_STEPS, (0, 0))})
        enemy_settings = load_settings('enemies.yml')
        catalog = resolve_enemies(enemy_settings)
        enemy_ids = entry['enemies'] if 'enemies' in entry else self.defaults['enemies']
        spawn_config = entry['spawn'] if 'spawn' in entry else self.defaults['spawn']
        encounter = build_encounter(load_settings('enemy_common.yml'), spawn_config, enemy_ids, catalog)
        weights = validate_spawn_settings(spawn_config, enemy_ids)
        chosen_ids = random.choices(enemy_ids, weights=weights, k=spawn_config['initial_count'])
        enemies = [Enemy(catalog[enemy_id]['name'], enemy_id) for enemy_id in chosen_ids]
        items = []
        for item in self._base['items']:
            if type(item['count']) is not int or item['count'] < 0:
                raise ValueError('アイテム配置数は0以上の整数にしてください')
            items.extend([item['name']] * item['count'])
        allowed_items = filter_items_for_rank(items, entry['weapon_rank'])  # 指定リストのうち階層ランク外は置かない
        if len(allowed_items) < len(items):
            logger.warn1('階層ランク%s外のアイテムを初期配置から除外: %s個', entry['weapon_rank'],
                         len(items) - len(allowed_items))
        items = allowed_items
        weapon_settings = load_settings('weapon_generation.yml')
        chance = weapon_settings['floor_spawn_chance']
        if type(chance) not in (int, float) or not 0 <= chance <= 1:
            raise ValueError('floor_spawn_chanceは0以上1以下の数値にしてください')
        if random.random() < chance:
            from game.system.gameplay.weapon_generation import generate_weapon
            archetype = random.choice(list(weapon_settings['archetypes']))
            weapon_type = random.choice(list(weapon_settings['weapon_types']))
            weapon = generate_weapon(entry['weapon_rank'], archetype, weapon_type, random)
            items.append(Item('generated_weapon', weapon=weapon))
        start = self._nearest_safe_cell(dungeon, self._stair_cells(stairs, UP), stairs, occupied=False)
        spawn_floor(dungeon, start, random, self.player.name, items, enemies, excluded=excluded,
                    avoid_occupied=True, enemy_distance=enemy_spawn_range(encounter))
        placed = sum(isinstance(actor, Enemy) for row in dungeon.actors for actor in row)
        if placed < len(enemies):
            logger.warn1('初期敵の配置可能数が不足: 希望%s体、配置%s体', len(enemies), placed)
        dungeon.remove_actor(dungeon.actors[start[1]][start[0]])  # 主人公は到着時に置く
        bgm = entry['bgm'] if 'bgm' in entry else self.defaults['bgm']
        if bgm is not None and (not isinstance(bgm, str) or Path(bgm).name != bgm
                                or not (SETTINGS_DIR.parent / 'assets/music/bgm' / bgm).is_file()):
            raise ValueError('階層のbgmは存在するBGMファイル名またはnullにしてください')
        dungeon.bgm = bgm
        return JourneyFloor(number, dungeon, stairs, False, deepcopy(entry['textures']), encounter=encounter,
                            texture_playback=deepcopy(entry.get('texture_playback', {})))

    def _choose_stairs(self, dungeon: Dungeon, start: GridPoint, random: Random, size: int, *, with_down: bool):
        """歩いて届く同標高の平らなsize×size範囲から、上り・下り階段の左上マスを選ぶ。

        範囲を階段にしても残りの床へ階段を踏まずに到達でき、範囲の外に隣接する床がある場所だけ使う。
        下りは上りから遠い順に調べ、上りと重ならない（できれば1マス以上離れた）範囲を選ぶ。
        """
        terrain, blocks, levels = dungeon.terrain, dungeon.stair_blocks, dungeon.level_stairs
        elevations = dungeon.elevations
        flat = {(x, y) for y, row in enumerate(terrain) for x, tile in enumerate(row)
                if tile == Tile.FLOOR and blocks[y][x] is None and levels[y][x] is None}
        reachable = dungeon.reachable_from(start) & flat
        everything = dungeon.reachable_from(start)

        def footprint(origin):
            return {(origin[0] + dx, origin[1] + dy) for dy in range(size) for dx in range(size)}

        def valid(origin, taken=frozenset()):
            cells = footprint(origin)
            if (not cells <= reachable or start in cells or cells & taken
                    or len({elevations[y][x] for x, y in cells}) != 1):
                return False
            blocked = cells | taken
            rest = self._walk(dungeon, start, blocked)
            return rest == everything - blocked and any(
                (x + dx, y + dy) in rest and dungeon.can_step(x, y, x + dx, y + dy)
                for x, y in cells for dx, dy in _STEPS)

        candidates = sorted(c for c in reachable if footprint(c) <= reachable)
        random.shuffle(candidates)
        up = next((c for c in candidates if valid(c)), None)
        if up is None:
            raise StairSpaceError(f'階段を置ける平らな{size}×{size}の床が足りません')
        if not with_down:
            return up, None
        up_cells = footprint(up)
        distance = self._distances(dungeon, up, flat)
        ordered = sorted((c for c in candidates if c in distance), key=lambda c: -distance[c])
        spaced = {(x + dx, y + dy) for x, y in up_cells for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
        for taken in (spaced, up_cells):  # まず離れた配置、無理なら重ならない配置
            down = next((c for c in ordered if not footprint(c) & taken and valid(c, up_cells)), None)
            if down is not None:
                return up, down
        raise StairSpaceError('上りと重ならない下り階段の置き場所がありません')

    @staticmethod
    def _walk(dungeon, origin, blocked) -> set[GridPoint]:
        """blockedを通らずoriginから歩いて届くマス。"""
        seen, queue = {origin}, deque([origin])
        while queue:
            x, y = queue.popleft()
            for dx, dy in _STEPS:
                n = x + dx, y + dy
                if n not in seen and n not in blocked and dungeon.in_bounds(*n) and dungeon.can_step(x, y, *n):
                    seen.add(n)
                    queue.append(n)
        return seen

    @staticmethod
    def _stair_cells(stairs: dict, kind: str) -> list[GridPoint]:
        """種類ごとの全マス（左上が先頭）。"""
        return [cell for cell, k in stairs.items() if k == kind]

    @staticmethod
    def _distances(dungeon, origin, cells) -> dict[GridPoint, int]:
        seen, queue = {origin: 0}, deque([origin])
        while queue:
            x, y = queue.popleft()
            for dx, dy in _STEPS:
                n = x + dx, y + dy
                if n not in seen and n in cells and dungeon.can_step(x, y, *n):
                    seen[n] = seen[x, y] + 1
                    queue.append(n)
        return seen

    def _build_fixed(self, number: int, name: str) -> JourneyFloor:
        data = load_fixed_map(SETTINGS_DIR / 'maps' / f'{name}.yml')
        entries = data.get('level_stairs', [])
        if [entry['kind'] for entry in entries] != [UP]:
            raise ValueError(f'{name}の最終階には上り階段を1つ指定してください')
        dungeon = build_fixed_map(data, self.player.name)
        origin = tuple(entries[0]['position'])
        stairs = {cell: UP for cell in dungeon.level_stairs[origin[1]][origin[0]].cells}  # 左上が先頭
        start = tuple(data['player_start'])
        dungeon.remove_actor(dungeon.actors[start[1]][start[0]])
        if (any(tuple(p['position']) in stairs for p in data['portals'].values())
                or any(dungeon.actors[y][x] is not None or dungeon.items[y][x] is not None for x, y in stairs)):
            raise ValueError('階層階段の位置に別の配置があります')
        portals = {tuple(portal['position']): portal for portal in data['portals'].values()}
        return JourneyFloor(number, dungeon, stairs, True, None, start if start not in stairs else None,
                            portals=portals)

    # ---- 到着先 ----
    def _is_safe(self, floor: JourneyFloor, cell: GridPoint) -> bool:
        return self._safe_check(floor.dungeon, floor.stairs, occupied=True)(cell)

    @staticmethod
    def _safe_check(dungeon: Dungeon, stairs: dict, *, occupied: bool):
        """配列を1回だけ複製し、階段以外の平らな床（occupiedなら空きも）か判定する関数を返す。"""
        terrain, blocks, levels = dungeon.terrain, dungeon.stair_blocks, dungeon.level_stairs
        actors, items = dungeon.actors, dungeon.items

        def check(cell: GridPoint) -> bool:
            x, y = cell
            return (dungeon.in_bounds(x, y) and terrain[y][x] == Tile.FLOOR and cell not in stairs
                    and blocks[y][x] is None and levels[y][x] is None
                    and (not occupied or actors[y][x] is None and items[y][x] is None))
        return check

    def _nearest_safe_cell(self, dungeon: Dungeon, cells: list[GridPoint], stairs: dict, *, occupied: bool):
        """階段の全マスから歩いて届く最寄りの安全なマスを幅優先で探す。"""
        safe = self._safe_check(dungeon, stairs, occupied=occupied)
        seen, queue = set(cells), deque(cells)
        while queue:
            x, y = queue.popleft()
            for dx, dy in _STEPS:
                n = x + dx, y + dy
                if n in seen or not dungeon.in_bounds(*n) or not dungeon.can_step(x, y, *n):
                    continue
                seen.add(n)
                queue.append(n)
                if safe(n):
                    return n
        raise ValueError('階段の近くに安全な到着先がありません')
