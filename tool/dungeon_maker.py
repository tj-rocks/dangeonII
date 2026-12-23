"""ダンジョンごとの階層範囲・地形・テクスチャをYAMLで作成し、既存の生成器でプレビューする。"""
import os
import re
from copy import deepcopy
from pathlib import Path
from random import Random
from tempfile import NamedTemporaryFile

import pygame
import yaml

from game.system.configuration import SETTINGS_DIR, load_settings
from game.system.gameplay.dungeon.dungeon import Tile
from game.system.gameplay.dungeon.generation import PatternDungeonGenerator
from game.system.logs.tracing import logger
from game.system.renderer import DungeonRenderer, TexturePalette
from game.system.texture_sprite import load_texture_sprite

GAME_ROOT = SETTINGS_DIR.parent
ID_PATTERN = re.compile(r'^[a-z][a-z0-9_]*$')
TERRAIN_KEYS = ('width', 'height', 'section_count', 'section_sizes', 'adjacent_probability',
                'corridor_width', 'wall_thickness', 'elevation_candidates', 'corridor_elevation')
RANGE_KEYS = {'floors', 'pattern', 'terrain', 'textures'}
_ROOMS = {'width', 'height', 'section_count', 'section_sizes', 'adjacent_probability',
          'corridor_width', 'wall_thickness'}
# 生成方式ごとに、PatternDungeonGeneratorが実際に参照する地形項目。
USED_TERRAIN = {
    'rooms': _ROOMS,
    'legacy': set(TERRAIN_KEYS),
    'outdoor': {'width', 'height'},
    'open': {'width', 'height', 'wall_thickness'},
    'terraces': {'width', 'height', 'wall_thickness', 'elevation_candidates'},
    'obstacles': {'width', 'height', 'wall_thickness', 'section_count', 'section_sizes'},
    'maze': {'width', 'height', 'wall_thickness'},
}


def used_terrain(pattern: dict) -> set[str]:
    """パターンが参照する地形項目。パターン側で固定された値は除く。"""
    used = set(USED_TERRAIN[pattern['generator']])
    if pattern['generator'] in ('rooms', 'legacy'):
        used -= {'corridor_width', 'adjacent_probability'} & set(pattern)
    return used


def dungeon_directory(ui: dict) -> Path:
    return SETTINGS_DIR / ui['directory']


def list_dungeons(ui: dict, directory: Path | None = None) -> list[str]:
    directory = directory or dungeon_directory(ui)
    return sorted(p.stem for p in directory.glob('*.yml') if ID_PATTERN.match(p.stem)) if directory.is_dir() else []


def texture_catalog(ui: dict) -> list[str]:
    """game/ からの相対パスで、選べる床・壁・階段用テクスチャを列挙する。"""
    root = GAME_ROOT / ui['texture_root']
    return sorted(p.relative_to(GAME_ROOT).as_posix() for p in root.rglob('*.sprite.png')
                  if 'asperite' not in p.relative_to(root).parts)


def _is_int(value) -> bool:
    return type(value) is int


class DungeonDocument:
    """1つのダンジョン定義。階層範囲は1〜max_floorを隙間・重なりなしで覆う。"""

    def __init__(self, dungeon_id: str, data: dict, *, path: Path | None = None, source_text: str | None = None,
                 ui: dict | None = None, definitions: dict | None = None, base: dict | None = None):
        self.ui = ui or load_settings('dungeon_maker.yml')
        self.definitions = definitions or load_settings('dungeon_patterns.yml')
        self.base = deepcopy(base or load_settings('setting.yml')['dungeon'])
        self.dungeon_id, self.path, self.source_text = dungeon_id, path, source_text
        if not isinstance(data, dict) or set(data) != {'name', 'max_floor', 'ranges'}:
            raise ValueError('ダンジョン定義はname・max_floor・rangesだけを持つマッピングにしてください')
        self.name, self.max_floor = data['name'], data['max_floor']
        self.ranges = deepcopy(data['ranges'])
        self.check_structure()

    # ---- 作成・読み込み ----
    @classmethod
    def new(cls, dungeon_id: str, **options) -> 'DungeonDocument':
        logger.info1('DungeonDocument.new')
        ui = options.get('ui') or load_settings('dungeon_maker.yml')
        options['ui'] = ui
        last = ui['new_dungeon_max_floor']
        document = cls.__new__(cls)
        document.ui = ui
        document.definitions = options.get('definitions') or load_settings('dungeon_patterns.yml')
        document.base = deepcopy(options.get('base') or load_settings('setting.yml')['dungeon'])
        document.dungeon_id, document.path, document.source_text = dungeon_id, None, None
        document.name, document.max_floor = dungeon_id, last
        document.ranges = [document._default_range(1, last)]
        document.check_structure()
        return document

    @classmethod
    def load(cls, dungeon_id: str, directory: Path | None = None, **options) -> 'DungeonDocument':
        logger.info1('DungeonDocument.load')
        ui = options.get('ui') or load_settings('dungeon_maker.yml')
        options['ui'] = ui
        path = (directory or dungeon_directory(ui)) / f'{dungeon_id}.yml'
        text = path.read_text(encoding='utf-8')
        data = yaml.safe_load(text)
        return cls(dungeon_id, data, path=path, source_text=text, **options)

    def _default_range(self, first: int, last: int) -> dict:
        generation = self.base['generation']
        return {'floors': [first, last], 'pattern': self.base['pattern'],
                'terrain': {'width': self.base['width'], 'height': self.base['height'],
                            'section_count': generation['section_count'],
                            'section_sizes': deepcopy(generation['section_sizes']),
                            'adjacent_probability': generation['adjacent_probability'],
                            'corridor_width': generation['corridor_width'],
                            'wall_thickness': generation['wall_thickness'],
                            'elevation_candidates': deepcopy(generation['section_elevations']),
                            'corridor_elevation': generation['corridor_elevation']},
                'textures': {kind: [] for kind in self.ui['texture_kinds']}}

    # ---- 検証 ----
    def check_structure(self) -> None:
        """YAMLの構造・型・範囲・テクスチャの存在を検証する。生成可否はvalidateで確認する。"""
        limit = self.ui['max_floor_limit']
        if not ID_PATTERN.match(str(self.dungeon_id)):
            raise ValueError('ダンジョンIDは小文字英字で始まる小文字・数字・_にしてください')
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError('nameは空でない文字列にしてください')
        if not _is_int(self.max_floor) or not 1 <= self.max_floor <= limit:
            raise ValueError(f'max_floorは1〜{limit}の整数にしてください')
        if not isinstance(self.ranges, list) or not self.ranges:
            raise ValueError('rangesは1件以上の配列にしてください')
        expected = 1
        for number, entry in enumerate(self.ranges, 1):
            if not isinstance(entry, dict) or set(entry) != RANGE_KEYS:
                raise ValueError(f'ranges[{number}]はfloors・pattern・terrain・texturesを持ってください')
            floors = entry['floors']
            if (not isinstance(floors, list) or len(floors) != 2 or not all(_is_int(v) for v in floors)
                    or floors[0] != expected or floors[1] < floors[0]):
                raise ValueError(f'ranges[{number}].floorsは{expected}から始まる[開始, 終了]にしてください')
            expected = floors[1] + 1
            if entry['pattern'] not in self.definitions['patterns']:
                raise ValueError(f'ranges[{number}]: 不明な生成パターン: {entry["pattern"]}')
            self._check_terrain(number, entry['terrain'])
            self._check_textures(number, entry['textures'])
        if expected - 1 != self.max_floor:
            raise ValueError('階層範囲が1〜max_floorを隙間なく覆っていません')

    def _check_terrain(self, number: int, terrain) -> None:
        if not isinstance(terrain, dict) or set(terrain) != set(TERRAIN_KEYS):
            raise ValueError(f'ranges[{number}].terrainは{", ".join(TERRAIN_KEYS)}を持ってください')
        limits = self.ui['limits']
        for key in ('width', 'height', 'section_count', 'wall_thickness', 'corridor_width', 'corridor_elevation'):
            low, high, _ = limits[key]
            if not _is_int(terrain[key]) or not low <= terrain[key] <= high:
                raise ValueError(f'ranges[{number}].terrain.{key}は{low}〜{high}の整数にしてください')
        low, high, _ = limits['adjacent_probability']
        if type(terrain['adjacent_probability']) not in (int, float) or not low <= terrain['adjacent_probability'] <= high:
            raise ValueError(f'ranges[{number}].terrain.adjacent_probabilityは{low}〜{high}にしてください')
        low, high, _ = limits['section_size']
        sizes = terrain['section_sizes']
        if (not isinstance(sizes, list) or not sizes or any(
                not isinstance(s, list) or len(s) != 2 or not all(_is_int(v) and low <= v <= high for v in s)
                for s in sizes)):
            raise ValueError(f'ranges[{number}].terrain.section_sizesは[幅, 高さ]({low}〜{high})の配列にしてください')
        levels = terrain['elevation_candidates']
        if (not isinstance(levels, list) or not levels or len(set(levels)) != len(levels) or any(
                not _is_int(v) or not 1 <= v <= limits['elevation_level_max'] for v in levels)):
            raise ValueError(f'ranges[{number}].terrain.elevation_candidatesは重複のない1〜'
                             f'{limits["elevation_level_max"]}の配列にしてください')

    def _check_textures(self, number: int, textures) -> None:
        kinds = tuple(self.ui['texture_kinds'])
        if not isinstance(textures, dict) or set(textures) != set(kinds):
            raise ValueError(f'ranges[{number}].texturesは{", ".join(kinds)}を持ってください')
        root = (GAME_ROOT / self.ui['texture_root']).resolve()
        for kind in kinds:
            paths = textures[kind]
            if not isinstance(paths, list) or any(not isinstance(p, str) or not p for p in paths):
                raise ValueError(f'ranges[{number}].textures.{kind}は画像パスの配列にしてください')
            for path in paths:
                full = (GAME_ROOT / path).resolve()
                if root not in full.parents or not full.is_file():
                    raise ValueError(f'ranges[{number}].textures.{kind}: {self.ui["texture_root"]}内に画像がありません: {path}')

    def world_for(self, index: int, seed: int | None) -> dict:
        """階層範囲の設定を、既存のPatternDungeonGeneratorが読むworld設定へ展開する。"""
        entry, terrain = self.ranges[index], self.ranges[index]['terrain']
        world = deepcopy(self.base)
        world['pattern'] = entry['pattern']
        world['width'], world['height'] = terrain['width'], terrain['height']
        world['generation_mode'] = 'classic'  # 立体迷宮でも、ここで指定した地形項目を使う
        generation = world['generation']
        generation.update(section_count=terrain['section_count'], section_sizes=deepcopy(terrain['section_sizes']),
                          adjacent_probability=terrain['adjacent_probability'],
                          corridor_width=terrain['corridor_width'], wall_thickness=terrain['wall_thickness'],
                          section_elevations=sorted(terrain['elevation_candidates']),
                          corridor_elevation=terrain['corridor_elevation'], seed=seed)
        return world

    def generator_for(self, index: int, seed: int | None) -> PatternDungeonGenerator:
        """既存生成器の検証を通す。不正な地形はValueError。"""
        return PatternDungeonGenerator(self.world_for(index, seed), self.definitions)

    def validate(self) -> None:
        self.check_structure()
        for index in range(len(self.ranges)):
            try:
                self.generator_for(index, 0)
            except ValueError as error:
                raise ValueError(f'階層{self.ranges[index]["floors"][0]}〜{self.ranges[index]["floors"][1]}: {error}') from error

    # ---- 階層範囲の編集（常に隙間・重なりなし） ----
    def range_for_floor(self, floor: int) -> int:
        return next(i for i, r in enumerate(self.ranges) if r['floors'][0] <= floor <= r['floors'][1])

    def set_max_floor(self, value: int) -> None:
        value = max(1, min(self.ui['max_floor_limit'], value))
        while self.ranges[-1]['floors'][0] > value:
            self.ranges.pop()
        self.ranges[-1]['floors'][1] = value
        self.max_floor = value

    def split(self, index: int) -> int:
        """範囲を半分に分け、後半を同じ設定の新しい範囲にする。分けられなければ-1。"""
        first, last = self.ranges[index]['floors']
        if first == last:
            return -1
        middle = (first + last) // 2
        self.ranges[index]['floors'][1] = middle
        added = deepcopy(self.ranges[index])
        added['floors'] = [middle + 1, last]
        self.ranges.insert(index + 1, added)
        return index + 1

    def merge(self, index: int) -> int:
        """選択範囲を前の範囲へ吸収する（先頭は次の範囲へ）。統合できなければ-1。"""
        if len(self.ranges) == 1:
            return -1
        first, last = self.ranges[index]['floors']
        del self.ranges[index]
        if index == 0:
            self.ranges[0]['floors'][0] = first
            return 0
        self.ranges[index - 1]['floors'][1] = last
        return index - 1

    def set_end(self, index: int, value: int) -> None:
        """範囲の終了階を、次の範囲の開始階とあわせて動かす。最後の範囲は固定。"""
        if index >= len(self.ranges) - 1:
            return
        value = max(self.ranges[index]['floors'][0], min(self.ranges[index + 1]['floors'][1] - 1, value))
        self.ranges[index]['floors'][1] = value
        self.ranges[index + 1]['floors'][0] = value + 1

    # ---- 地形・テクスチャの編集 ----
    def set_pattern(self, index: int, pattern: str) -> None:
        if pattern not in self.definitions['patterns']:
            raise ValueError(f'不明な生成パターン: {pattern}')
        self.ranges[index]['pattern'] = pattern

    def adjust(self, index: int, key: str, direction: int, multiplier: int = 1) -> None:
        low, high, step = self.ui['limits'][key]
        terrain = self.ranges[index]['terrain']
        value = terrain[key] + direction * step * multiplier
        if key == 'corridor_width':  # 中心線の両側を広げるため奇数のまま
            value = max(low, min(high, value))
        elif key == 'adjacent_probability':
            value = round(max(low, min(high, value)), 2)
        else:
            value = max(low, min(high, value))
        terrain[key] = value

    def set_section_size(self, index: int, size_index: int, axis: int, direction: int, multiplier: int = 1) -> None:
        low, high, step = self.ui['limits']['section_size']
        size = self.ranges[index]['terrain']['section_sizes'][size_index]
        size[axis] = max(low, min(high, size[axis] + direction * step * multiplier))

    def add_section_size(self, index: int) -> int:
        sizes = self.ranges[index]['terrain']['section_sizes']
        sizes.append(sizes[-1][:])
        return len(sizes) - 1

    def remove_section_size(self, index: int, size_index: int) -> int:
        sizes = self.ranges[index]['terrain']['section_sizes']
        if len(sizes) > 1:
            del sizes[size_index]
        return min(size_index, len(sizes) - 1)

    def toggle_elevation(self, index: int, level: int) -> None:
        levels = self.ranges[index]['terrain']['elevation_candidates']
        if level in levels:
            if len(levels) > 1:
                levels.remove(level)
        else:
            levels.append(level)
            levels.sort()

    def toggle_texture(self, index: int, kind: str, path: str) -> None:
        paths = self.ranges[index]['textures'][kind]
        if path in paths:
            paths.remove(path)
        else:
            paths.append(path)

    def clear_textures(self, index: int, kind: str) -> None:
        self.ranges[index]['textures'][kind] = []

    # ---- 保存 ----
    def to_data(self) -> dict:
        return {'name': self.name, 'max_floor': self.max_floor, 'ranges': deepcopy(self.ranges)}

    def to_text(self) -> str:
        header = '# ダンジョンメーカー(tool/dungeon_maker.py)で作成。手編集も可（保存時にコメントは再生成される）。\n'
        return header + yaml.safe_dump(self.to_data(), allow_unicode=True, sort_keys=False, width=100)

    @property
    def modified(self) -> bool:
        return self.source_text is None or self.to_text() != self.source_text

    def save(self, directory: Path | None = None) -> Path:
        """検証後に明示保存する。別IDの既存ファイルは上書きせず、外部変更も検出する。"""
        logger.info1('DungeonDocument.save')
        self.validate()
        directory = directory or dungeon_directory(self.ui)
        path = directory / f'{self.dungeon_id}.yml'
        if path.exists():
            if self.path is None or path.resolve() != self.path.resolve():
                raise ValueError(f'{path.name} は既に存在します。別のIDにしてください')
            if self.source_text is not None and path.read_text(encoding='utf-8') != self.source_text:
                raise ValueError('保存先がディスク上で変更されています。開き直してください')
        directory.mkdir(parents=True, exist_ok=True)
        text = self.to_text()
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        with NamedTemporaryFile(dir=directory, prefix='.dungeon-', delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(text.encode('utf-8'))
                stream.close()
                temporary.chmod(mode)
                os.replace(temporary, path)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        self.path, self.source_text = path, text
        return path


def render_overview(dungeon, start, ui: dict, size: tuple[int, int]) -> pygame.Surface:
    """標高・階段・壁・開始位置を示す全体マップ。1マスを整数ピクセルで描く。"""
    colors = {name: tuple(value) for name, value in ui['colors'].items()}
    terrain, elevations = dungeon.terrain, dungeon.elevations
    stairs, exits = dungeon.stair_blocks, dungeon.level_stairs
    cell = max(1, min(size[0] // dungeon.width, size[1] // dungeon.height))
    heights = [elevations[y][x] for y in range(dungeon.height) for x in range(dungeon.width)
               if terrain[y][x] == Tile.FLOOR]
    low, high = (min(heights), max(heights)) if heights else (0, 1)
    surface = pygame.Surface((dungeon.width * cell, dungeon.height * cell))
    surface.fill(colors['overview_void'])
    for y in range(dungeon.height):
        for x in range(dungeon.width):
            tile = terrain[y][x]
            if tile == Tile.WALL:
                color = colors['overview_wall']
            elif tile == Tile.FLOOR:
                if stairs[y][x] is not None:
                    color = colors['overview_stair']
                elif exits[y][x] is not None:
                    color = colors['overview_exit']
                else:
                    ratio = (elevations[y][x] - low) / (high - low) if high > low else 0
                    color = tuple(round(a + (b - a) * ratio) for a, b in
                                  zip(colors['overview_floor_low'], colors['overview_floor_high']))
            else:
                continue
            surface.fill(color, (x * cell, y * cell, cell, cell))
    if start is not None:
        surface.fill(colors['overview_start'], (start[0] * cell, start[1] * cell, cell, cell))
    return surface


class DungeonMaker:
    """ダンジョン定義の編集画面。プレビューは実ゲームの生成器とDungeonRendererを使う。"""

    TABS = ('Terrain', 'Textures')
    SLOT_LABELS = {'floor': 'Floor', 'corridor': 'Corridor', 'wall_upper': 'Wall up',
                   'wall_lower': 'Wall low', 'stairs': 'Stairs'}
    RANGE_ROWS, CATALOG_ROWS = 5, 10
    STEPPER_KEYS = (('Width', 'width'), ('Height', 'height'), ('Rooms', 'section_count'),
                    ('Spread', 'adjacent_probability'), ('Corridor width', 'corridor_width'),
                    ('Wall thickness', 'wall_thickness'), ('Corridor elev.', 'corridor_elevation'))

    def __init__(self, screen, *, directory: Path | None = None, dungeon_id: str | None = None):
        logger.info1('DungeonMaker.__init__')
        self.screen = screen
        self.ui = load_settings('dungeon_maker.yml')
        self.colors = {name: tuple(value) for name, value in self.ui['colors'].items()}
        self.directory = directory or dungeon_directory(self.ui)
        self.font = pygame.font.Font(None, 22)
        self.title = pygame.font.Font(None, 34)
        self.catalog = texture_catalog(self.ui)
        self.thumbnails = {}
        self.catalog_scroll = 0
        self.thumb_path = None
        self.tab, self.slot, self.size_index, self.range_scroll = 'Terrain', 'floor', 0, 0
        self.id_edit = None
        self.pending = None
        self.seed = 0
        self.dungeon = self.start = self.overview = None
        self.view_center = None
        self.preview = pygame.Surface(self.ui['preview']['size'])
        self.preview.fill(self.colors['panel'])
        self.preview_error, self.stale = None, False
        self.status, self.status_ok = '', True
        self.files = list_dungeons(self.ui, self.directory)
        self.index = 0
        ids = self.files
        chosen = dungeon_id or (ids[0] if ids else None)
        if chosen in ids:
            self.document = DungeonDocument.load(chosen, self.directory, ui=self.ui)
        else:
            self.document = DungeonDocument.new(chosen or self._free_id(), ui=self.ui)
        self.regenerate()

    # ---- 状態操作 ----
    def say(self, message: str, ok: bool = True) -> None:
        self.status, self.status_ok = message, ok

    def _free_id(self) -> str:
        number = 1
        while f'dungeon_{number}' in self.files:
            number += 1
        return f'dungeon_{number}'

    def _guard(self, action: str) -> bool:
        """未保存の変更を破棄する操作は、同じボタンの2回目の押下で実行する。"""
        if not self.document.modified or self.pending == action:
            self.pending = None
            return True
        self.pending = action
        self.say('Unsaved changes. Click again to discard them.', False)
        return False

    def open_file(self, dungeon_id: str) -> None:
        try:
            self.document = DungeonDocument.load(dungeon_id, self.directory, ui=self.ui)
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.say(f'Open failed: {error}', False)
            return
        self.index = self.size_index = self.range_scroll = 0
        self.regenerate()
        self.say(f'Opened {dungeon_id}')

    def step_file(self, direction: int) -> None:
        if not self.files or not self._guard('file'):
            return
        current = self.document.dungeon_id
        position = self.files.index(current) if current in self.files else -direction
        self.open_file(self.files[(position + direction) % len(self.files)])

    def new_document(self) -> None:
        if not self._guard('new'):
            return
        self.files = list_dungeons(self.ui, self.directory)
        self.document = DungeonDocument.new(self._free_id(), ui=self.ui)
        self.index = self.size_index = self.range_scroll = 0
        self.regenerate()
        self.say('New dungeon. Save explicitly to create the file.')

    def reload(self) -> None:
        if self.document.path is None:
            self.say('Nothing to reload: this dungeon has not been saved.', False)
        elif self._guard('reload'):
            self.open_file(self.document.path.stem)

    def save(self) -> None:
        try:
            path = self.document.save(self.directory)
        except (OSError, ValueError) as error:
            self.say(f'Save failed: {error}', False)
            return
        self.files = list_dungeons(self.ui, self.directory)
        self.say(f'Saved {path.name}')

    def edit(self) -> None:
        """設定変更後。プレビューは自動再生成せず、古い表示であることを示す。"""
        self.pending = None
        self.stale = True
        self.say('Edited. Preview is stale: press Regenerate.')

    # ---- プレビュー ----
    def regenerate(self, new_seed: bool = False) -> None:
        logger.info1('DungeonMaker.regenerate')
        if new_seed:
            self.seed = Random().randrange(2 ** 31)
        try:
            generator = self.document.generator_for(self.index, self.seed)
            dungeon = generator.generate()
            generator.populate(dungeon, 'Player', [], [])
        except ValueError as error:
            self.preview_error = str(error)
            self.say(f'Generation failed: {error}', False)
            self.stale = True
            return
        self.preview_error, self.stale = None, False
        self.dungeon, self.start = dungeon, generator.start
        self.view_center = tuple(float(v) for v in generator.start)
        self.overview = render_overview(dungeon, generator.start, self.ui,
                                        (self.ui['preview']['size'][0], self.ui['preview']['overview_height']))
        self.render_view()
        floors = self.document.ranges[self.index]['floors']
        self.say(f'Generated floors {floors[0]}-{floors[1]} with seed {self.seed}')

    def render_view(self) -> None:
        """現在の範囲のテクスチャで、実ゲームの描画クラスを使って表示範囲を描く。"""
        if self.dungeon is None:
            return
        renderer = DungeonRenderer(self.preview, zoom=self.ui['preview']['zoom'])
        textures = deepcopy(self.document.ranges[self.index]['textures'])
        renderer.config['textures'] = textures
        try:
            renderer.textures = TexturePalette(textures, GAME_ROOT, renderer.config['texture_cache_size'],
                                               renderer.config['texture_frame_duration_ms'])
        except ValueError as error:
            self.say(f'Texture error: {error}', False)
            return
        renderer.draw(self.dungeon, 0, show_hud=False, view_center=self.view_center)

    def pan(self, dx: int, dy: int) -> None:
        if self.dungeon is None:
            return
        step = self.ui['preview']['pan_step_tiles']
        x = max(0, min(self.dungeon.width - 1, self.view_center[0] + dx * step))
        y = max(0, min(self.dungeon.height - 1, self.view_center[1] + dy * step))
        self.view_center = (x, y)
        self.render_view()

    # ---- 画面の部品。描画とクリックで同じ一覧を使う ----
    def _stepper(self, y, label, text, minus, plus, enabled=True):
        yield dict(label=label, rect=pygame.Rect(20, y, 215, 24), kind='label', enabled=enabled)
        yield dict(label='-', rect=pygame.Rect(240, y, 30, 24), action=minus)
        yield dict(label=text, rect=pygame.Rect(275, y, 100, 24), kind='value', enabled=enabled)
        yield dict(label='+', rect=pygame.Rect(380, y, 30, 24), action=plus)

    def controls(self):
        doc, i = self.document, self.index
        entry = doc.ranges[i]
        out = [dict(label='<', rect=pygame.Rect(350, 56, 30, 28), action=lambda m: self.step_file(-1)),
               dict(label='>', rect=pygame.Rect(384, 56, 30, 28), action=lambda m: self.step_file(1)),
               dict(label='New', rect=pygame.Rect(418, 56, 56, 28), action=lambda m: self.new_document()),
               dict(label='Reload', rect=pygame.Rect(478, 56, 80, 28), action=lambda m: self.reload())]
        out += self._stepper(96, 'Max floor', str(doc.max_floor),
                             lambda m: self._set_max(doc.max_floor - m), lambda m: self._set_max(doc.max_floor + m))
        for slot in range(self.RANGE_ROWS):
            number = self.range_scroll + slot
            if number >= len(doc.ranges):
                break
            first, last = doc.ranges[number]['floors']
            out.append(dict(label=f'{first}-{last}   {doc.ranges[number]["pattern"]}', kind='row',
                            rect=pygame.Rect(20, 150 + slot * 26, 540, 24), active=number == i,
                            action=lambda m, n=number: self.select_range(n)))
        floors = entry['floors']
        out += [dict(label='Split', rect=pygame.Rect(20, 288, 70, 28), action=lambda m: self.split_range()),
                dict(label='Merge', rect=pygame.Rect(95, 288, 70, 28), action=lambda m: self.merge_range()),
                dict(label='End -', rect=pygame.Rect(240, 288, 60, 28), action=lambda m: self.move_end(-m)),
                dict(label='End +', rect=pygame.Rect(305, 288, 60, 28), action=lambda m: self.move_end(m)),
                dict(label=f'End floor {floors[1]}', rect=pygame.Rect(370, 288, 190, 28), kind='value')]
        for n, tab in enumerate(self.TABS):
            out.append(dict(label=tab, rect=pygame.Rect(20 + n * 110, 330, 105, 28), active=tab == self.tab,
                            action=lambda m, t=tab: setattr(self, 'tab', t)))
        out += self._terrain_controls(entry) if self.tab == 'Terrain' else self._texture_controls(entry)
        out += [dict(label='Regenerate', rect=pygame.Rect(20, 705, 110, 30), action=lambda m: self.regenerate()),
                dict(label='New seed', rect=pygame.Rect(135, 705, 90, 30), action=lambda m: self.regenerate(True)),
                dict(label='Seed -', rect=pygame.Rect(230, 705, 60, 30), action=lambda m: self._seed(-m)),
                dict(label='Seed +', rect=pygame.Rect(295, 705, 60, 30), action=lambda m: self._seed(m)),
                dict(label='Center', rect=pygame.Rect(360, 705, 70, 30), action=lambda m: self._center()),
                dict(label='Save', rect=pygame.Rect(450, 705, 110, 30), active=doc.modified,
                     action=lambda m: self.save())]
        return out

    def _terrain_controls(self, entry):
        doc, i, terrain = self.document, self.index, entry['terrain']
        pattern = doc.definitions['patterns'][entry['pattern']]
        used = used_terrain(pattern)
        names = list(doc.definitions['patterns'])

        def cycle(direction):
            doc.set_pattern(i, names[(names.index(entry['pattern']) + direction) % len(names)])
            self.edit()

        out = list(self._stepper(372, 'Pattern', entry['pattern'], lambda m: cycle(-1), lambda m: cycle(1)))
        out[2]['rect'] = pygame.Rect(275, 372, 130, 24)
        out[3]['rect'] = pygame.Rect(410, 372, 30, 24)
        for row, (label, key) in enumerate(self.STEPPER_KEYS, 1):
            value = terrain[key]
            text = f'{value:.2f}' if key == 'adjacent_probability' else str(value)
            out += self._stepper(372 + row * 28, label, text, lambda m, k=key: self._adjust(k, -m),
                                 lambda m, k=key: self._adjust(k, m), key in used)
        sizes = terrain['section_sizes']
        self.size_index = min(self.size_index, len(sizes) - 1)
        enabled = 'section_sizes' in used
        y = 372 + 8 * 28
        out += self._stepper(y, 'Room size', f'{self.size_index + 1}/{len(sizes)}',
                             lambda m: setattr(self, 'size_index', (self.size_index - 1) % len(sizes)),
                             lambda m: setattr(self, 'size_index', (self.size_index + 1) % len(sizes)), enabled)
        out += [dict(label='Add', rect=pygame.Rect(420, y, 50, 24), action=lambda m: self._size_add()),
                dict(label='Del', rect=pygame.Rect(475, y, 50, 24), action=lambda m: self._size_remove())]
        y += 28
        width, height = sizes[self.size_index]
        out += [dict(label='Room W / H', rect=pygame.Rect(20, y, 175, 24), kind='label', enabled=enabled),
                dict(label='-', rect=pygame.Rect(200, y, 30, 24), action=lambda m: self._size(0, -m)),
                dict(label=str(width), rect=pygame.Rect(235, y, 45, 24), kind='value', enabled=enabled),
                dict(label='+', rect=pygame.Rect(285, y, 30, 24), action=lambda m: self._size(0, m)),
                dict(label='-', rect=pygame.Rect(335, y, 30, 24), action=lambda m: self._size(1, -m)),
                dict(label=str(height), rect=pygame.Rect(370, y, 45, 24), kind='value', enabled=enabled),
                dict(label='+', rect=pygame.Rect(420, y, 30, 24), action=lambda m: self._size(1, m))]
        y += 28
        out.append(dict(label='Elevations', rect=pygame.Rect(20, y, 215, 24), kind='label',
                        enabled='elevation_candidates' in used))
        for level in range(1, self.ui['limits']['elevation_level_max'] + 1):
            out.append(dict(label=str(level), rect=pygame.Rect(240 + (level - 1) * 40, y, 36, 24),
                            active=level in terrain['elevation_candidates'],
                            action=lambda m, v=level: (doc.toggle_elevation(i, v), self.edit())))
        return out

    def _texture_controls(self, entry):
        doc, i = self.document, self.index
        out = []
        for n, (kind, label) in enumerate(self.SLOT_LABELS.items()):
            out.append(dict(label=label, rect=pygame.Rect(20 + n * 108, 372, 104, 28), active=kind == self.slot,
                            action=lambda m, k=kind: setattr(self, 'slot', k)))
        out.append(dict(label='Clear', rect=pygame.Rect(480, 408, 80, 26),
                        action=lambda m: (doc.clear_textures(i, self.slot), self.edit())))
        chosen = entry['textures'][self.slot]
        for row in range(self.CATALOG_ROWS):
            number = self.catalog_scroll + row
            if number >= len(self.catalog):
                break
            path = self.catalog[number]
            out.append(dict(label=path.removeprefix(self.ui['texture_root'] + '/'), kind='row', hover=path,
                            rect=pygame.Rect(20, 442 + row * 24, 370, 22), active=path in chosen,
                            action=lambda m, p=path: (doc.toggle_texture(i, self.slot, p), self.edit())))
        return out

    # ---- 操作の実体 ----
    def _set_max(self, value):
        self.document.set_max_floor(value)
        self.index = min(self.index, len(self.document.ranges) - 1)
        self.edit()

    def select_range(self, number):
        self.index, self.size_index = number, 0
        self.regenerate()

    def split_range(self):
        added = self.document.split(self.index)
        if added < 0:
            self.say('This range has one floor and cannot be split.', False)
            return
        self.edit()

    def merge_range(self):
        target = self.document.merge(self.index)
        if target < 0:
            self.say('At least one range is required.', False)
            return
        self.index = target
        self.edit()

    def move_end(self, amount):
        self.document.set_end(self.index, self.document.ranges[self.index]['floors'][1] + amount)
        self.edit()

    def _adjust(self, key, amount):
        self.document.adjust(self.index, key, 1 if amount > 0 else -1, abs(amount))
        self.edit()

    def _size(self, axis, amount):
        self.document.set_section_size(self.index, self.size_index, axis, 1 if amount > 0 else -1, abs(amount))
        self.edit()

    def _size_add(self):
        self.size_index = self.document.add_section_size(self.index)
        self.edit()

    def _size_remove(self):
        self.size_index = self.document.remove_section_size(self.index, self.size_index)
        self.edit()

    def _seed(self, amount):
        self.seed = max(0, self.seed + amount)
        self.regenerate()

    def _center(self):
        if self.start is not None:
            self.view_center = tuple(float(v) for v in self.start)
            self.render_view()

    def commit_id(self):
        text, self.id_edit = self.id_edit, None
        if not ID_PATTERN.match(text):
            self.say('ID must start with a lowercase letter and use a-z, 0-9, _', False)
        else:
            self.document.dungeon_id = text
            self.say('ID changed. Save writes a new file; existing files are never overwritten.')

    # ---- 入力 ----
    def handle_event(self, event):
        if event.type == pygame.KEYDOWN:
            if self.id_edit is not None:
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.commit_id()
                elif event.key == pygame.K_ESCAPE:
                    self.id_edit = None
                elif event.key == pygame.K_BACKSPACE:
                    self.id_edit = self.id_edit[:-1]
                elif event.unicode and (event.unicode.isascii() and (event.unicode.isalnum() or event.unicode == '_')):
                    self.id_edit += event.unicode.lower()
                return
            command = event.mod & (pygame.KMOD_CTRL | pygame.KMOD_GUI)
            if command and event.key == pygame.K_s:
                self.save()
            elif command and event.key == pygame.K_r:
                self.regenerate()
            else:
                move = {pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0), pygame.K_UP: (0, -1), pygame.K_DOWN: (0, 1)}
                if event.key in move:
                    self.pan(*move[event.key])
        elif event.type == pygame.MOUSEWHEEL and self.tab == 'Textures':
            limit = max(0, len(self.catalog) - self.CATALOG_ROWS)
            self.catalog_scroll = max(0, min(limit, self.catalog_scroll - event.y))
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._click(event.pos, 10 if pygame.key.get_mods() & pygame.KMOD_SHIFT else 1)

    def _click(self, position, multiplier):
        if self.id_edit is not None:
            self.commit_id()
        if pygame.Rect(110, 56, 230, 28).collidepoint(position):
            self.id_edit = self.document.dungeon_id
            return
        for control in self.controls():
            if control.get('action') and control['rect'].collidepoint(position):
                control['action'](multiplier)
                return
        if self.overview is not None:
            area = self.overview.get_rect(topleft=(580, 480))
            if area.collidepoint(position) and self.dungeon is not None:
                cell = self.overview.get_width() // self.dungeon.width
                self.view_center = ((position[0] - area.x) // cell, (position[1] - area.y) // cell)
                self.render_view()

    # ---- 描画 ----
    def text(self, value, position, color=None, *, title=False):
        font = self.title if title else self.font
        self.screen.blit(font.render(value, True, color or self.colors['text']), position)

    def _thumbnail(self, path):
        if path not in self.thumbnails:
            try:
                frame = load_texture_sprite(GAME_ROOT / path, first_frame_only=True)[0]
                self.thumbnails[path] = pygame.transform.scale(frame, (128, 128))
            except (OSError, ValueError, pygame.error):
                self.thumbnails[path] = None
        return self.thumbnails[path]

    def draw(self):
        colors = self.colors
        self.screen.fill(colors['background'])
        self.text('Dungeon maker', (20, 16), title=True)
        self.text('ID', (20, 63))
        field = pygame.Rect(110, 56, 230, 28)
        pygame.draw.rect(self.screen, colors['panel'], field, border_radius=4)
        pygame.draw.rect(self.screen, colors['active'] if self.id_edit is not None else colors['button'], field, 2, border_radius=4)
        shown = self.id_edit + '_' if self.id_edit is not None else self.document.dungeon_id
        self.text(shown, (field.x + 8, field.y + 6))
        self.text('Floor ranges' + ('  (modified)' if self.document.modified else ''), (20, 130), colors['muted'])
        hover = pygame.mouse.get_pos()
        for control in self.controls():
            rect, kind = control['rect'], control.get('kind')
            if kind == 'label':
                self.text(control['label'] + ('' if control.get('enabled', True) else '  (unused)'), (rect.x, rect.y + 4),
                          colors['text'] if control.get('enabled', True) else colors['disabled'])
            elif kind == 'value':
                self.text(control['label'], (rect.x + 4, rect.y + 4),
                          colors['text'] if control.get('enabled', True) else colors['disabled'])
            else:
                active = control.get('active')
                pygame.draw.rect(self.screen, colors['active'] if active else colors['button'], rect, border_radius=4)
                image = self.font.render(control['label'], True, colors['text'])
                self.screen.blit(image, (rect.x + 8, rect.y + 4) if kind == 'row' else image.get_rect(center=rect.center))
                if control.get('hover') and rect.collidepoint(hover):
                    self.thumb_path = control['hover']
        if self.tab == 'Textures':
            entry = self.document.ranges[self.index]['textures'][self.slot]
            self.text(f'{self.SLOT_LABELS[self.slot]}: {len(entry)} selected (empty = plain colors)', (20, 412), colors['muted'])
            if self.thumb_path and (image := self._thumbnail(self.thumb_path)) is not None:
                self.screen.blit(image, (420, 442))
        else:
            pattern = self.document.definitions['patterns'][self.document.ranges[self.index]['pattern']]
            self.text(pattern['name'] + ' / ' + pattern['layout'], (20, 372 + 11 * 28 + 4), colors['muted'])
        self.text(f'Seed {self.seed}   Preview is for the selected range. Arrows: pan  Ctrl/Cmd+S: save  Esc: close',
                  (20, 745), colors['muted'])
        self.text(self.status, (20, 775), colors['ok'] if self.status_ok else colors['error'])
        self.screen.blit(self.preview, (580, 60))
        pygame.draw.rect(self.screen, colors['button'], (580, 60, *self.preview.get_size()), 1)
        if self.stale:
            self.text('PREVIEW STALE - press Regenerate', (590, 68), colors['error'])
        if self.overview is not None:
            self.screen.blit(self.overview, (580, 480))
            cell = self.overview.get_width() // self.dungeon.width
            x, y = self.view_center
            pygame.draw.rect(self.screen, colors['overview_view'],
                             (580 + int(x) * cell - 1, 480 + int(y) * cell - 1, cell + 2, cell + 2), 1)
        pygame.display.flip()


def run_dungeon_maker(dungeon_id: str | None = None):
    logger.info1('DungeonMaker.run_dungeon_maker')
    pygame.init()
    try:
        ui = load_settings('dungeon_maker.yml')
        pygame.display.set_caption('Dungeon maker')
        maker = DungeonMaker(pygame.display.set_mode(ui['window']), dungeon_id=dungeon_id)
        clock = pygame.time.Clock()
        running = True
        while running:
            clock.tick(ui['fps'])
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
                                                 and maker.id_edit is None):
                    running = False
                else:
                    maker.handle_event(event)
            maker.draw()
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_dungeon_maker()
