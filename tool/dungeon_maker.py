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
from game.system.gameplay.dungeon.fixed_map import build_fixed_map, load_fixed_map
from game.system.gameplay.dungeon.generation import PatternDungeonGenerator
from game.system.gameplay.dungeon.journey import floor_world, resolve_floor_range
from game.system.gameplay.dungeon.spawn import validate_spawn_settings
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.logs.tracing import logger
from game.system.renderer import DungeonRenderer
from game.system.texture_sprite import load_texture_sprite

GAME_ROOT = SETTINGS_DIR.parent
ID_PATTERN = re.compile(r'^[a-z][a-z0-9_]*$')
TERRAIN_KEYS = ('width', 'height', 'section_count', 'section_sizes', 'adjacent_probability',
                'corridor_width', 'wall_thickness', 'elevation_candidates', 'corridor_elevation')
RANGE_KEYS = {'floors', 'pattern', 'terrain', 'textures'}
# 出現設定spawnの項目: (種類, 下限)。weightsは敵ID→重みの辞書で別扱い。
SPAWN_FIELDS = {'initial_count': ('int', 0), 'max_alive': ('int', 1), 'extra_per_depth': ('int', 0),
                'respawn': ('bool', None), 'interval_ms': ('int', 1), 'defeat_cooldown_ms': ('int', 0),
                'default_weight': ('int', 1)}
SPAWN_KEYS = set(SPAWN_FIELDS) | {'weights'}
AUDIO_SUFFIXES = {'.mp3', '.ogg', '.wav'}
PLAYBACK_MODES = ('first', 'animate')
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


def bgm_catalog() -> list[str]:
    """assets/music/bgm にある選択可能なBGMファイル名。"""
    root = GAME_ROOT / 'assets' / 'music' / 'bgm'
    return sorted(p.name for p in root.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES) if root.is_dir() else []


def enemy_catalog() -> list[str]:
    return list(resolve_enemies(load_settings('enemies.yml')))


def check_fixed_map(name: str) -> dict:
    """最終階の固定マップとして使えるか検証する（実ゲームの読み込みと同じ条件）。"""
    path = SETTINGS_DIR / 'maps' / f'{name}.yml'
    if not isinstance(name, str) or not ID_PATTERN.fullmatch(name) or not path.is_file():
        raise ValueError(f'固定マップがありません: {name}')
    data = load_fixed_map(path)
    kinds = [entry.get('kind') for entry in data.get('level_stairs', [])]
    if kinds != ['up']:
        raise ValueError(f'{name}は最終階用に上り階段を1つだけ持つ必要があります')
    return data


def fixed_map_catalog() -> list[tuple[str, str | None]]:
    """[(マップID, 使えない理由またはNone)]。"""
    root = SETTINGS_DIR / 'maps'
    out = []
    for path in sorted(root.glob('*.yml')) if root.is_dir() else []:
        if not ID_PATTERN.fullmatch(path.stem):
            continue
        try:
            check_fixed_map(path.stem)
            out.append((path.stem, None))
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
            out.append((path.stem, str(error)))
    return out


def texture_catalog(ui: dict) -> list[str]:
    """game/ からの相対パスで、選べる床・壁・階段用テクスチャを列挙する。"""
    root = GAME_ROOT / ui['texture_root']
    return sorted(p.relative_to(GAME_ROOT).as_posix() for p in root.rglob('*.sprite.png')
                  if 'asperite' not in p.relative_to(root).parts)


def _is_int(value) -> bool:
    return type(value) is int


def editable_floor_range(defaults: dict, entry: dict) -> dict:
    """地形と素材は展開し、再生方式と出現設定の明示指定は継承と区別する。"""
    resolved = resolve_floor_range(defaults, entry)
    for key in ('texture_playback', 'spawn'):
        if key in entry:
            resolved[key] = deepcopy(entry[key])
        else:
            resolved.pop(key, None)
    return resolved


class DungeonDocument:
    """1つのダンジョン定義。階層範囲は1〜max_floorを隙間・重なりなしで覆う。"""

    def __init__(self, dungeon_id: str, data: dict, *, path: Path | None = None, source_text: str | None = None,
                 ui: dict | None = None, definitions: dict | None = None, base: dict | None = None):
        self.ui = ui or load_settings('dungeon_maker.yml')
        self.definitions = definitions or load_settings('dungeon_patterns.yml')
        self.base = deepcopy(base or load_settings('setting.yml')['dungeon'])
        self.renderer_playback = dict(load_settings('renderer.yml')['texture_playback'])
        self.dungeon_id, self.path, self.source_text = dungeon_id, path, source_text
        if (not isinstance(data, dict) or not {'name', 'max_floor', 'ranges'} <= data.keys()
                or set(data) - {'name', 'max_floor', 'ranges', 'fixed_floors', 'defaults'}):
            raise ValueError('ダンジョン定義はname・max_floor・ranges・任意のfixed_floorsを指定してください')
        self.name, self.max_floor = data['name'], data['max_floor']
        self.fixed_floors = deepcopy(data.get('fixed_floors', {}))
        self.defaults = deepcopy(data.get('defaults', {}))
        if not isinstance(self.defaults, dict):
            raise ValueError('defaultsの共通設定が不正です')
        self.ranges = ([editable_floor_range(self.defaults, entry) if isinstance(entry, dict) else entry
                        for entry in data['ranges']] if isinstance(data['ranges'], list) else data['ranges'])
        # 柱指定が追加される前に保存した定義も読み込めるようにする。
        if isinstance(self.ranges, list):
            for entry in self.ranges:
                if isinstance(entry, dict) and isinstance(entry.get('textures'), dict):
                    entry['textures'].setdefault('pillar', [])
        self.check_structure()
        self.source_data = deepcopy(self.to_data()) if source_text is not None else None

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
        document.renderer_playback = dict(load_settings('renderer.yml')['texture_playback'])
        document.dungeon_id, document.path, document.source_text = dungeon_id, None, None
        document.source_data = None
        document.name, document.max_floor = dungeon_id, last
        document.fixed_floors = {}
        document.defaults = deepcopy(ui['defaults'])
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
        if (not isinstance(self.fixed_floors, dict) or any(
                not _is_int(floor) or floor != self.max_floor or not isinstance(name, str)
                or not ID_PATTERN.fullmatch(name) or not (SETTINGS_DIR / 'maps' / f'{name}.yml').is_file()
                for floor, name in self.fixed_floors.items())):
            raise ValueError('fixed_floorsは最終階と存在する固定マップIDを指定してください')
        if (not isinstance(self.defaults, dict)
                or set(self.defaults) - {'bgm', 'enemies', 'pattern', 'terrain', 'textures', 'texture_playback', 'spawn'}):
            raise ValueError('defaultsの共通設定が不正です')
        self._check_floor_content(self.defaults)
        if 'spawn' in self.defaults:
            self._check_spawn(self.defaults['spawn'], 'defaults.spawn')
        if not isinstance(self.ranges, list) or not self.ranges:
            raise ValueError('rangesは1件以上の配列にしてください')
        expected = 1
        for number, entry in enumerate(self.ranges, 1):
            if (not isinstance(entry, dict) or not RANGE_KEYS <= entry.keys()
                    or set(entry) - RANGE_KEYS - {'bgm', 'enemies', 'texture_playback', 'spawn'}):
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
            self._check_floor_content(entry)
            for key in ('bgm', 'enemies'):
                if key not in entry and key not in self.defaults:
                    raise ValueError(f'ranges[{number}]に{key}がなく、defaultsにも共通値がありません')
            self._check_spawn_effective(number, entry)
        if expected - 1 != self.max_floor:
            raise ValueError('階層範囲が1〜max_floorを隙間なく覆っていません')

    def _check_spawn(self, spawn, where: str = 'spawn') -> None:
        """spawnの部分上書き1件を検証する。未指定の項目は継承なので必須にしない。"""
        if not isinstance(spawn, dict) or set(spawn) - SPAWN_KEYS:
            raise ValueError(f'{where}は{", ".join(sorted(SPAWN_KEYS))}だけを持つ辞書にしてください')
        for key, (kind, low) in SPAWN_FIELDS.items():
            if key not in spawn:
                continue
            value = spawn[key]
            if kind == 'bool':
                if type(value) is not bool:
                    raise ValueError(f'{where}.{key}はtrueまたはfalseにしてください')
            elif not _is_int(value) or value < low:
                raise ValueError(f'{where}.{key}は{low}以上の整数にしてください')
        if 'weights' in spawn:
            weights = spawn['weights']
            if not isinstance(weights, dict):
                raise ValueError(f'{where}.weightsは敵ID→重みの辞書にしてください')
            catalog = resolve_enemies(load_settings('enemies.yml'))
            for enemy_id, weight in weights.items():
                if enemy_id not in catalog:
                    raise ValueError(f'{where}.weights: 不明な敵ID: {enemy_id}')
                if not _is_int(weight) or weight < 0:
                    raise ValueError(f'{where}.weights.{enemy_id}は0以上の整数にしてください')

    def merged_spawn(self, entry: dict | None) -> dict:
        """defaults.spawnを範囲のspawnで部分上書きした実効値。weightsは敵IDごとに重ねる。"""
        merged = deepcopy(self.defaults.get('spawn', {}))
        for key, value in (entry or {}).get('spawn', {}).items():
            if key == 'weights':
                merged['weights'] = {**merged.get('weights', {}), **deepcopy(value)}
            else:
                merged[key] = value
        return merged

    def _check_spawn_effective(self, number: int, entry: dict) -> None:
        if 'spawn' in entry:
            self._check_spawn(entry['spawn'], f'ranges[{number}].spawn')
        spawn = self.merged_spawn(entry)
        if not spawn:
            return
        enemies = entry.get('enemies', self.defaults.get('enemies', []))
        validate_spawn_settings(spawn, enemies)

    def _check_floor_content(self, entry: dict) -> None:
        if 'texture_playback' in entry:
            modes = entry['texture_playback']
            if (not isinstance(modes, dict) or set(modes) - {'floor', 'corridor', 'wall_upper', 'wall_lower', 'stairs', 'pillar'}
                    or any(value not in ('first', 'animate') for value in modes.values())):
                raise ValueError('texture_playbackは各地形にfirstまたはanimateを指定してください')
        if 'bgm' in entry:
            bgm = entry['bgm']
            if bgm is not None and (not isinstance(bgm, str) or Path(bgm).name != bgm
                                    or not (GAME_ROOT / 'assets' / 'music' / 'bgm' / bgm).is_file()):
                raise ValueError('bgmは存在する音楽ファイル名またはnullを指定してください')
        if 'enemies' in entry:
            ids = entry['enemies']
            catalog = resolve_enemies(load_settings('enemies.yml'))
            if (not isinstance(ids, list) or not ids
                    or any(not isinstance(enemy_id, str) or enemy_id not in catalog for enemy_id in ids)):
                raise ValueError('enemiesは存在する敵IDの空でない配列を指定してください')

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
            if kind == 'pillar' and len(paths) > 1:
                raise ValueError(f'ranges[{number}].textures.pillarは画像を1枚まで指定してください')
            for path in paths:
                full = (GAME_ROOT / path).resolve()
                if root not in full.parents or not full.is_file():
                    raise ValueError(f'ranges[{number}].textures.{kind}: {self.ui["texture_root"]}内に画像がありません: {path}')

    def world_for(self, index: int, seed: int | None) -> dict:
        """階層範囲の設定を、既存のPatternDungeonGeneratorが読むworld設定へ展開する。"""
        return floor_world(self.base, self.ranges[index], seed)

    def generator_for(self, index: int, seed: int | None) -> PatternDungeonGenerator:
        """既存生成器の検証を通す。不正な地形はValueError。"""
        return PatternDungeonGenerator(self.world_for(index, seed), self.definitions)

    def validate(self) -> None:
        self.check_structure()
        for name in self.fixed_floors.values():
            check_fixed_map(name)
        for index in range(len(self.ranges)):
            if self.is_fixed_only(index):  # 固定マップだけの範囲は生成しない
                continue
            try:
                self.generator_for(index, 0)
            except ValueError as error:
                raise ValueError(f'階層{self.ranges[index]["floors"][0]}〜{self.ranges[index]["floors"][1]}: {error}') from error

    # ---- 最終階の固定マップ ----
    @property
    def fixed_map(self) -> str | None:
        return self.fixed_floors.get(self.max_floor)

    def contains_fixed(self, index: int) -> bool:
        """範囲が固定階（最終階）を含むか。"""
        return self.fixed_map is not None and self.ranges[index]['floors'][1] == self.max_floor

    def is_fixed_only(self, index: int) -> bool:
        """範囲が固定階だけで、生成される階を1つも持たないか。"""
        return self.contains_fixed(index) and self.ranges[index]['floors'][0] == self.max_floor

    def set_fixed_map(self, name: str | None) -> None:
        """最終階の固定マップを選ぶ。Noneで解除して生成階に戻す。"""
        if name is None:
            self.fixed_floors = {}
            return
        check_fixed_map(name)
        self.fixed_floors = {self.max_floor: name}

    # ---- BGM・敵・再生方式（範囲に無ければdefaultsを継承） ----
    def effective(self, index: int, key: str):
        """範囲のbgm/enemiesを (値, 継承か) で返す。"""
        entry = self.ranges[index]
        return (entry[key], False) if key in entry else (self.defaults[key], True)

    def inherit(self, index: int, key: str) -> None:
        self.ranges[index].pop(key, None)

    def set_bgm(self, index: int, bgm: str | None) -> None:
        """bgm=Noneは無音。継承へ戻すときはinherit(index, 'bgm')。"""
        self._check_floor_content({'bgm': bgm})
        self.ranges[index]['bgm'] = bgm

    def toggle_enemy(self, index: int, enemy_id: str) -> bool:
        """敵IDを出現リストへ追加・除外する。最後の1体は除外できずFalse。"""
        ids = list(self.effective(index, 'enemies')[0])
        if enemy_id in ids:
            if len(ids) == 1:
                return False
            ids.remove(enemy_id)
        else:
            ids.append(enemy_id)
        self._check_floor_content({'enemies': ids})
        self.ranges[index]['enemies'] = ids
        return True

    def effective_playback(self, index: int) -> dict:
        """renderer.yml → defaults → 範囲の順で解決した全地形の再生方式。"""
        modes = dict(self.renderer_playback)
        modes.update(self.defaults.get('texture_playback', {}))
        modes.update(self.ranges[index].get('texture_playback', {}))
        return modes

    def playback_state(self, index: int, kind: str) -> tuple[str, str]:
        """(表示状態 'inherit'|'first'|'animate', 実効値)。範囲の値がdefaultsと同じなら継承扱い。"""
        explicit = self.ranges[index].get('texture_playback', {}).get(kind)
        if explicit is None:
            return 'inherit', self.effective_playback(index)[kind]
        return explicit, explicit

    def set_playback(self, index: int, kind: str, mode: str | None) -> None:
        """modeがNoneなら継承へ戻す。"""
        if kind not in self.ui['texture_kinds'] or (mode is not None and mode not in PLAYBACK_MODES):
            raise ValueError(f'texture_playbackの指定が不正です: {kind}={mode}')
        entry = self.ranges[index]
        modes = entry.setdefault('texture_playback', {})
        if mode is None:
            modes.pop(kind, None)
        else:
            modes[kind] = mode
        if not modes:
            del entry['texture_playback']

    def set_default_content(self, key: str, value) -> None:
        """共通値を変え、階層範囲に明示した差分を維持する。"""
        if key not in ('bgm', 'enemies', 'texture_playback'):
            raise ValueError(f'変更できない共通設定です: {key}')
        self._check_floor_content({key: value})
        data = self.to_data()
        data.setdefault('defaults', {})[key] = deepcopy(value)
        self.defaults = data['defaults']
        self.ranges = [editable_floor_range(self.defaults, entry) for entry in data['ranges']]

    # ---- 出現設定（defaults.spawn を範囲の spawn で部分上書き） ----
    def _spawn_owner(self, index: int | None) -> dict:
        return self.defaults if index is None else self.ranges[index]

    def spawn_state(self, index: int | None, key: str) -> tuple[str, object]:
        """(状態, 値)。own=ここで設定 / inherit=共通値を継承 / unset=どこにも無い。"""
        own = self._spawn_owner(index).get('spawn', {})
        if key in own:
            return 'own', own[key]
        if index is not None and key in self.defaults.get('spawn', {}):
            return 'inherit', self.defaults['spawn'][key]
        return 'unset', None

    def _store_spawn(self, index: int | None, mutate) -> None:
        """spawnの複製を変更し、全体を検証してから反映する。不正なら元へ戻す。"""
        owner = self._spawn_owner(index)
        before = deepcopy(owner)
        spawn = deepcopy(owner.get('spawn', {}))
        mutate(spawn)
        if not spawn.get('weights', True):
            del spawn['weights']
        if spawn:
            owner['spawn'] = spawn
        else:
            owner.pop('spawn', None)
        try:
            self.check_structure()
        except ValueError:
            owner.clear()
            owner.update(before)
            raise

    def set_spawn(self, index: int | None, key: str, value) -> None:
        """indexがNoneなら共通設定。valueがNoneなら項目を消す（範囲では継承、共通では未設定）。"""
        if key not in SPAWN_FIELDS:
            raise ValueError(f'不明な出現設定: {key}')
        if value is not None:
            self._check_spawn({key: value}, key)

        def mutate(spawn):
            if value is None:
                spawn.pop(key, None)
            else:
                spawn[key] = value
        self._store_spawn(index, mutate)

    def adjust_spawn(self, index: int | None, key: str, direction: int, multiplier: int = 1) -> None:
        """数値は下限以上で増減し、未設定からは下限値にする。boolは反転する。"""
        kind, low = SPAWN_FIELDS[key]
        state, value = self.spawn_state(index, key)
        if kind == 'bool':
            self.set_spawn(index, key, True if state == 'unset' else not value)
        elif state == 'unset':
            self.set_spawn(index, key, low)
        else:
            self.set_spawn(index, key, max(low, value + direction * self.ui['spawn_steps'][key] * multiplier))

    def weight_state(self, index: int | None, enemy_id: str) -> tuple[str, object]:
        """敵IDの重み。own / inherit / default（default_weightを使う）/ unset。"""
        own = self._spawn_owner(index).get('spawn', {}).get('weights', {})
        if enemy_id in own:
            return 'own', own[enemy_id]
        if index is not None and enemy_id in self.defaults.get('spawn', {}).get('weights', {}):
            return 'inherit', self.defaults['spawn']['weights'][enemy_id]
        fallback = self.merged_spawn(None if index is None else self.ranges[index]).get('default_weight')
        return ('default', fallback) if fallback is not None else ('unset', None)

    def set_spawn_weight(self, index: int | None, enemy_id: str, weight: int | None) -> None:
        """weightがNoneなら敵の指定を消す（継承またはdefault_weightへ戻る）。"""
        if weight is not None:
            self._check_spawn({'weights': {enemy_id: weight}}, 'weights')
        elif enemy_id not in resolve_enemies(load_settings('enemies.yml')):
            raise ValueError(f'不明な敵ID: {enemy_id}')

        def mutate(spawn):
            weights = spawn.setdefault('weights', {})
            if weight is None:
                weights.pop(enemy_id, None)
            else:
                weights[enemy_id] = weight
        self._store_spawn(index, mutate)

    def adjust_spawn_weight(self, index: int | None, enemy_id: str, direction: int, multiplier: int = 1) -> None:
        """継承値・default_weightがあればそこから、無ければ明示重み1から始め、0以上で増減する。"""
        _, value = self.weight_state(index, enemy_id)
        if value is None:
            self.set_spawn_weight(index, enemy_id, 1)
        else:
            self.set_spawn_weight(index, enemy_id, max(0, value + direction * self.ui['spawn_steps']['weight'] * multiplier))

    def set_default_playback(self, kind: str, mode: str | None) -> None:
        modes = dict(self.defaults.get('texture_playback', {}))
        if mode is None:
            modes.pop(kind, None)
        else:
            modes[kind] = mode
        self.set_default_content('texture_playback', modes)

    # ---- 階層範囲の編集（常に隙間・重なりなし） ----
    def range_for_floor(self, floor: int) -> int:
        return next(i for i, r in enumerate(self.ranges) if r['floors'][0] <= floor <= r['floors'][1])

    def set_max_floor(self, value: int) -> None:
        value = max(1, min(self.ui['max_floor_limit'], value))
        if self.fixed_floors:
            self.fixed_floors = {value: next(iter(self.fixed_floors.values()))}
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
        elif kind == 'pillar':
            paths[:] = [path]
        else:
            paths.append(path)

    def clear_textures(self, index: int, kind: str) -> None:
        self.ranges[index]['textures'][kind] = []

    # ---- 保存 ----
    def to_data(self) -> dict:
        ranges = deepcopy(self.ranges)
        for entry in ranges:
            for key in ('pattern', 'terrain', 'textures'):
                if key not in self.defaults or key not in entry:
                    continue
                base, value = self.defaults[key], entry[key]
                if isinstance(base, dict) and isinstance(value, dict):
                    entry[key] = {field: item for field, item in value.items()
                                  if field not in base or item != base[field]}
                    if not entry[key]:
                        del entry[key]
                elif value == base:
                    del entry[key]
        data = {'name': self.name, 'max_floor': self.max_floor, 'ranges': ranges}
        if self.fixed_floors:
            data['fixed_floors'] = deepcopy(self.fixed_floors)
        if self.defaults:
            data['defaults'] = deepcopy(self.defaults)
        return data

    def to_text(self) -> str:
        header = '# ダンジョンメーカー(tool/dungeon_maker.py)で作成。手編集も可（保存時にコメントは再生成される）。\n'
        return header + yaml.safe_dump(self.to_data(), allow_unicode=True, sort_keys=False, width=100)

    @property
    def modified(self) -> bool:
        return (self.source_data is None or self.to_data() != self.source_data
                or self.path is not None and self.dungeon_id != self.path.stem)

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
        self.source_data = deepcopy(self.to_data())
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

    TABS = ('Terrain', 'Textures', 'Playback', 'BGM/Enemy', 'Spawn', 'Final')
    SPAWN_LABELS = {'initial_count': 'Initial count', 'max_alive': 'Max alive', 'extra_per_depth': 'Extra / depth',
                    'respawn': 'Respawn', 'interval_ms': 'Interval ms', 'defeat_cooldown_ms': 'Defeat cooldown ms',
                    'default_weight': 'Default weight'}
    LIST_ROWS = 8
    SLOT_LABELS = {'floor': 'Floor', 'corridor': 'Corridor', 'wall_upper': 'Wall up',
                   'wall_lower': 'Wall low', 'stairs': 'Stairs', 'pillar': 'Pillar'}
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
        self.bgms, self.enemy_ids = bgm_catalog(), enemy_catalog()
        self.fixed_maps = fixed_map_catalog()
        self.enemy_scroll = self.fixed_scroll = 0
        self.spawn_enemy = 0  # 重みを編集する敵（enemy_idsの位置）
        self.edit_defaults = False
        self.preview_fixed = False  # 固定階を含む範囲で、生成プレビューの代わりに実マップを見る
        self.fixed_view = False  # 現在のプレビューが固定マップの実データか
        self.tab, self.slot, self.size_index, self.range_scroll = 'Terrain', 'floor', 0, 0
        self.id_edit = None
        self.file_picker_open = False
        self.file_scroll = 0
        self.pending = None
        self.seed = 0
        self.dungeon = self.start = self.overview = None
        self.preview_portals = {}
        self.preview_renderer = None
        self.preview_tick = None
        self.preview_animated = False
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
        confirmation = (action, self.document.dungeon_id, self.document.to_text())
        if not self.document.modified or self.pending == confirmation:
            self.pending = None
            return True
        self.pending = confirmation
        self.say('Unsaved changes. Click again to discard them.', False)
        return False

    def open_file(self, dungeon_id: str) -> None:
        try:
            self.document = DungeonDocument.load(dungeon_id, self.directory, ui=self.ui)
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.say(f'Open failed: {error}', False)
            return
        self.index = self.size_index = self.range_scroll = 0
        self.preview_fixed = False
        self.file_picker_open = False
        self.regenerate()
        self.say(f'Opened {dungeon_id}')

    def show_file_picker(self) -> None:
        """保存済みダンジョンを一覧し、外部で追加されたファイルも反映する。"""
        self.files = list_dungeons(self.ui, self.directory)
        self.file_scroll = 0
        self.pending = None
        self.file_picker_open = True

    def choose_file(self, dungeon_id: str) -> None:
        """未保存の編集がある場合は同じファイルの再選択で破棄を確定する。"""
        if self._guard(f'open:{dungeon_id}'):
            self.open_file(dungeon_id)

    def file_picker_controls(self) -> list[dict]:
        """既存ダンジョンの選択と一覧のスクロール操作。"""
        controls = [dict(label='Close', rect=pygame.Rect(840, 160, 100, 30),
                         action=lambda m: self.close_file_picker()),
                    dict(label='Up', rect=pygame.Rect(420, 580, 100, 30),
                         action=lambda m: self.scroll_files(-self.LIST_ROWS)),
                    dict(label='Down', rect=pygame.Rect(540, 580, 100, 30),
                         action=lambda m: self.scroll_files(self.LIST_ROWS))]
        for row, dungeon_id in enumerate(self.files[self.file_scroll:self.file_scroll + self.LIST_ROWS]):
            controls.append(dict(label=dungeon_id, kind='row', rect=pygame.Rect(380, 215 + row * 42, 560, 36),
                                 active=dungeon_id == self.document.dungeon_id,
                                 action=lambda m, name=dungeon_id: self.choose_file(name)))
        return controls

    def close_file_picker(self) -> None:
        self.file_picker_open = False
        self.pending = None

    def scroll_files(self, amount: int) -> None:
        self.file_scroll = max(0, min(max(0, len(self.files) - self.LIST_ROWS), self.file_scroll + amount))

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
        self.preview_fixed = False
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
        doc = self.document
        fixed = doc.contains_fixed(self.index) and (self.preview_fixed or doc.is_fixed_only(self.index))
        try:
            if fixed:
                data = check_fixed_map(doc.fixed_map)
                dungeon, start = build_fixed_map(data), tuple(data['player_start'])
                portals = {tuple(portal['position']): portal for portal in data['portals'].values()}
            else:
                generator = doc.generator_for(self.index, self.seed)
                dungeon = generator.generate()
                generator.populate(dungeon, 'Player', [], [])
                start = generator.start
                portals = {}
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as error:
            self.preview_error = str(error)
            self.say(f'{"Fixed map" if fixed else "Generation"} failed: {error}', False)
            self.stale = True
            return
        self.preview_error, self.stale, self.fixed_view = None, False, fixed
        self.dungeon, self.start = dungeon, start
        self.preview_portals = portals
        self.preview_renderer = None
        self.view_center = tuple(float(v) for v in start)
        self.overview = render_overview(dungeon, start, self.ui,
                                        (self.ui['preview']['size'][0], self.ui['preview']['overview_height']))
        self.render_view()
        floors = doc.ranges[self.index]['floors']
        if fixed:
            self.say(f'Showing the real fixed map "{doc.fixed_map}" (floor {doc.max_floor}); seed and range settings do not apply')
        else:
            last = floors[1] - 1 if doc.contains_fixed(self.index) else floors[1]
            self.say(f'Generated floors {floors[0]}-{last} with seed {self.seed}')

    def render_view(self) -> None:
        """現在の範囲のテクスチャで、実ゲームの描画クラスを使って表示範囲を描く。"""
        if self.dungeon is None:
            return
        if self.preview_renderer is None:
            renderer = DungeonRenderer(self.preview, zoom=self.ui['preview']['zoom'])
            self.preview_animated = False
            if not self.fixed_view:  # 固定マップは実ゲームと同じく自身の素材で描く
                textures = deepcopy(self.document.ranges[self.index]['textures'])
                try:
                    modes = self.document.effective_playback(self.index)
                    renderer.set_dungeon_textures(textures, playback=modes)
                    self.preview_animated = 'animate' in modes.values()
                except ValueError as error:
                    self.say(f'Texture error: {error}', False)
                    return
            self.preview_renderer = renderer
        now = pygame.time.get_ticks()
        self.preview_renderer.draw(self.dungeon, now, show_hud=False, view_center=self.view_center,
                                   portals=self.preview_portals)
        self.preview_tick = now // self.preview_renderer.textures.frame_duration_ms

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
        out = [dict(label='Load', rect=pygame.Rect(240, 16, 100, 28), action=lambda m: self.show_file_picker()),
               dict(label='<', rect=pygame.Rect(350, 56, 30, 28), action=lambda m: self.step_file(-1)),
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
            tag = f'   [fixed floor {doc.max_floor}: {doc.fixed_map}]' if doc.contains_fixed(number) else ''
            out.append(dict(label=f'{first}-{last}   {doc.ranges[number]["pattern"]}{tag}', kind='row',
                            rect=pygame.Rect(20, 150 + slot * 26, 540, 24), active=number == i,
                            action=lambda m, n=number: self.select_range(n)))
        floors = entry['floors']
        out += [dict(label='Split', rect=pygame.Rect(20, 288, 70, 28), action=lambda m: self.split_range()),
                dict(label='Merge', rect=pygame.Rect(95, 288, 70, 28), action=lambda m: self.merge_range()),
                dict(label='End -', rect=pygame.Rect(240, 288, 60, 28), action=lambda m: self.move_end(-m)),
                dict(label='End +', rect=pygame.Rect(305, 288, 60, 28), action=lambda m: self.move_end(m)),
                dict(label=f'End floor {floors[1]}', rect=pygame.Rect(370, 288, 190, 28), kind='value')]
        for n, tab in enumerate(self.TABS):
            out.append(dict(label=tab, rect=pygame.Rect(20 + n * 90, 330, 86, 28), active=tab == self.tab,
                            action=lambda m, t=tab: setattr(self, 'tab', t)))
        if doc.contains_fixed(i) and not doc.is_fixed_only(i):
            out.append(dict(label='Preview: Fixed map' if self.preview_fixed else 'Preview: Generated',
                            rect=pygame.Rect(1090, 26, 210, 28), active=self.preview_fixed,
                            action=lambda m: self._toggle_preview()))
        controls = {'Terrain': self._terrain_controls, 'Textures': self._texture_controls,
                    'Playback': self._playback_controls, 'BGM/Enemy': self._content_controls,
                    'Spawn': self._spawn_controls, 'Final': self._final_controls}
        out += controls[self.tab](entry)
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
            out.append(dict(label=label, rect=pygame.Rect(20 + n * 90, 372, 86, 28), active=kind == self.slot,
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

    def _scope_controls(self):
        return [dict(label='Shared defaults', rect=pygame.Rect(20, 370, 170, 28), active=self.edit_defaults,
                     action=lambda m: setattr(self, 'edit_defaults', True)),
                dict(label='Selected floors', rect=pygame.Rect(195, 370, 170, 28), active=not self.edit_defaults,
                     action=lambda m: setattr(self, 'edit_defaults', False))]

    def _playback_controls(self, entry):
        doc, i = self.document, self.index
        out = self._scope_controls()
        for n, (kind, label) in enumerate(self.SLOT_LABELS.items()):
            y = 405 + n * 34
            if self.edit_defaults:
                value = doc.defaults.get('texture_playback', {}).get(kind)
                state = value or 'inherit'
                value = value or doc.renderer_playback[kind]
            else:
                state, value = doc.playback_state(i, kind)
            out += [dict(label=label, rect=pygame.Rect(20, y, 150, 28), kind='label'),
                    dict(label=f'Inherit ({value})', rect=pygame.Rect(180, y, 160, 28), active=state == 'inherit',
                         action=lambda m, k=kind: self._set_playback(k, None)),
                    dict(label='First', rect=pygame.Rect(345, y, 90, 28), active=state == 'first',
                         action=lambda m, k=kind: self._set_playback(k, 'first')),
                    dict(label='Animate', rect=pygame.Rect(440, y, 100, 28), active=state == 'animate',
                         action=lambda m, k=kind: self._set_playback(k, 'animate'))]
        return out

    def _content_controls(self, entry):
        doc, i = self.document, self.index
        out = self._scope_controls()
        options = ([] if self.edit_defaults else ['inherit']) + ['silent', *self.bgms]
        value, inherited = ((doc.defaults.get('bgm'), False) if self.edit_defaults else
                            doc.effective(i, 'bgm') if ('bgm' in entry or 'bgm' in doc.defaults) else (None, True))
        position = (options.index('inherit') if inherited else options.index('silent') if value is None
                    else options.index(value) if value in options else options.index('silent'))

        def step(direction):
            self._set_bgm(options[(position + direction) % len(options)])

        shown = options[position]
        if shown == 'inherit':
            default = doc.defaults.get('bgm', 'not defined')
            shown = f'Shared: {"silent" if default is None else Path(default).stem}'
        elif shown == 'silent':
            shown = 'Silent'
        else:
            shown = Path(shown).stem
        out.append(dict(label='BGM', rect=pygame.Rect(20, 407, 215, 24), kind='label'))
        out += [dict(label='-', rect=pygame.Rect(240, 407, 30, 24), action=lambda m: step(-1)),
                dict(label=shown[:32], rect=pygame.Rect(275, 407, 260, 24), kind='value'),
                dict(label='+', rect=pygame.Rect(540, 407, 30, 24), action=lambda m: step(1))]
        enemies, inherited = ((doc.defaults.get('enemies', []), False) if self.edit_defaults else
                              doc.effective(i, 'enemies') if ('enemies' in entry or 'enemies' in doc.defaults)
                              else ([], True))
        out.append(dict(label='Enemies (first = encounter enemy)', rect=pygame.Rect(20, 451, 400, 24), kind='label'))
        default = ', '.join(doc.defaults.get('enemies', [])) or 'not defined'
        if not self.edit_defaults:
            out.append(dict(label=f'Inherit ({default})', kind='row', rect=pygame.Rect(20, 479, 370, 22),
                            active=inherited, action=lambda m: self._inherit_content('enemies')))
        for row in range(self.LIST_ROWS - 1):
            number = self.enemy_scroll + row
            if number >= len(self.enemy_ids):
                break
            enemy_id = self.enemy_ids[number]
            order = enemies.index(enemy_id) + 1 if enemy_id in enemies else 0
            out.append(dict(label=f'{enemy_id}' + (f'   #{order}' if order else ''), kind='row',
                            rect=pygame.Rect(20, 505 + row * 24, 370, 22), active=bool(order) and not inherited,
                            action=lambda m, e=enemy_id: self._toggle_enemy(e)))
        return out

    def _spawn_scope(self) -> int | None:
        """出現設定の編集対象。共通設定ならNone、選択階層なら範囲の位置。"""
        return None if self.edit_defaults else self.index

    @staticmethod
    def _spawn_text(state, value) -> str:
        shown = 'unset' if value is None else ('on' if value is True else 'off' if value is False else str(value))
        return {'own': shown, 'inherit': f'{shown} (shared)', 'default': f'{shown} (default)'}.get(state, shown)

    def _spawn_controls(self, entry):
        out = self._scope_controls()
        scope = self._spawn_scope()
        for n, (key, label) in enumerate(self.SPAWN_LABELS.items()):
            y = 404 + n * 26
            state, value = self.document.spawn_state(scope, key)
            out += [dict(label=label, rect=pygame.Rect(20, y, 170, 24), kind='label'),
                    dict(label='-', rect=pygame.Rect(195, y, 30, 24), action=lambda m, k=key: self._spawn_step(k, -m)),
                    dict(label=self._spawn_text(state, value), rect=pygame.Rect(230, y, 130, 24), kind='value',
                         enabled=state != 'unset'),
                    dict(label='+', rect=pygame.Rect(365, y, 30, 24), action=lambda m, k=key: self._spawn_step(k, m)),
                    dict(label='Inherit' if scope is not None else 'Unset', rect=pygame.Rect(400, y, 80, 24),
                         active=state == 'own', action=lambda m, k=key: self._spawn_clear(k))]
        if not self.enemy_ids:
            return out
        self.spawn_enemy %= len(self.enemy_ids)
        enemy_id = self.enemy_ids[self.spawn_enemy]
        state, value = self.document.weight_state(scope, enemy_id)
        y = 404 + len(self.SPAWN_LABELS) * 26 + 6
        out += [dict(label='Enemy', rect=pygame.Rect(20, y, 170, 24), kind='label'),
                dict(label='<', rect=pygame.Rect(195, y, 30, 24),
                     action=lambda m: setattr(self, 'spawn_enemy', (self.spawn_enemy - 1) % len(self.enemy_ids))),
                dict(label=enemy_id[:18], rect=pygame.Rect(230, y, 130, 24), kind='value'),
                dict(label='>', rect=pygame.Rect(365, y, 30, 24),
                     action=lambda m: setattr(self, 'spawn_enemy', (self.spawn_enemy + 1) % len(self.enemy_ids))),
                dict(label='Weight', rect=pygame.Rect(20, y + 28, 170, 24), kind='label'),
                dict(label='-', rect=pygame.Rect(195, y + 28, 30, 24), action=lambda m: self._weight_step(enemy_id, -m)),
                dict(label=self._spawn_text(state, value), rect=pygame.Rect(230, y + 28, 130, 24), kind='value',
                     enabled=state != 'unset'),
                dict(label='+', rect=pygame.Rect(365, y + 28, 30, 24), action=lambda m: self._weight_step(enemy_id, m)),
                dict(label='Inherit' if scope is not None else 'Unset', rect=pygame.Rect(400, y + 28, 80, 24),
                     active=state == 'own', action=lambda m: self._weight_clear(enemy_id))]
        return out

    def _spawn_edit(self, change) -> None:
        try:
            change()
        except ValueError as error:
            self.say(f'Spawn setting rejected: {error}', False)
            return
        self.pending = None
        self.say('Spawn edited (applies in game; the preview terrain is unchanged).')

    def _spawn_step(self, key, amount):
        self._spawn_edit(lambda: self.document.adjust_spawn(self._spawn_scope(), key, 1 if amount > 0 else -1,
                                                            abs(amount)))

    def _spawn_clear(self, key):
        self._spawn_edit(lambda: self.document.set_spawn(self._spawn_scope(), key, None))

    def _weight_step(self, enemy_id, amount):
        self._spawn_edit(lambda: self.document.adjust_spawn_weight(self._spawn_scope(), enemy_id,
                                                                   1 if amount > 0 else -1, abs(amount)))

    def _weight_clear(self, enemy_id):
        self._spawn_edit(lambda: self.document.set_spawn_weight(self._spawn_scope(), enemy_id, None))

    def _final_controls(self, entry):
        doc = self.document
        out = [dict(label=f'Final floor {doc.max_floor}: ' + (doc.fixed_map or 'generated like other floors'),
                    rect=pygame.Rect(20, 372, 540, 24), kind='label'),
               dict(label='None (generated)', kind='row', rect=pygame.Rect(20, 402, 370, 22),
                    active=doc.fixed_map is None, action=lambda m: self._set_fixed_map(None))]
        for row in range(self.LIST_ROWS):
            number = self.fixed_scroll + row
            if number >= len(self.fixed_maps):
                break
            name, problem = self.fixed_maps[number]
            out.append(dict(label=name + ('' if problem is None else '   (not usable)'), kind='row',
                            rect=pygame.Rect(20, 428 + row * 24, 370, 22), active=doc.fixed_map == name,
                            enabled=problem is None,
                            action=lambda m, n=name, p=problem: self._set_fixed_map(n) if p is None
                            else self.say(f'{n}: {p}', False)))
        return out

    # ---- 操作の実体 ----
    def _set_max(self, value):
        self.document.set_max_floor(value)
        self.index = min(self.index, len(self.document.ranges) - 1)
        if not self.document.contains_fixed(self.index):
            self.preview_fixed = False
        self.edit()

    def _toggle_preview(self):
        self.preview_fixed = not self.preview_fixed
        self.regenerate()

    def _set_fixed_map(self, name):
        try:
            self.document.set_fixed_map(name)
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
            self.say(f'Fixed map rejected: {error}', False)
            return
        self.preview_fixed = False
        self.edit()
        if name is not None:
            self.say(f'Floor {self.document.max_floor} is fixed map "{name}". Preview is stale: press Regenerate.')

    def _set_bgm(self, choice):
        try:
            if self.edit_defaults:
                self.document.set_default_content('bgm', None if choice == 'silent' else choice)
            elif choice == 'inherit':
                if 'bgm' not in self.document.defaults:
                    self.say('No shared BGM in defaults to inherit.', False)
                    return
                self.document.inherit(self.index, 'bgm')
            else:
                self.document.set_bgm(self.index, None if choice == 'silent' else choice)
        except ValueError as error:
            self.say(str(error), False)
            return
        self.edit()

    def _inherit_content(self, key):
        if key not in self.document.defaults:
            self.say(f'No shared {key} in defaults to inherit.', False)
            return
        self.document.inherit(self.index, key)
        self.edit()

    def _toggle_enemy(self, enemy_id):
        try:
            if self.edit_defaults:
                ids = list(self.document.defaults.get('enemies', []))
                if enemy_id in ids:
                    if len(ids) == 1:
                        self.say('At least one enemy is required.', False)
                        return
                    ids.remove(enemy_id)
                else:
                    ids.append(enemy_id)
                self.document.set_default_content('enemies', ids)
                changed = True
            else:
                changed = self.document.toggle_enemy(self.index, enemy_id)
        except (KeyError, ValueError) as error:
            self.say(f'Enemy list rejected: {error}', False)
            return
        if not changed:
            self.say('At least one enemy is required. Pick another first, or use Inherit.', False)
            return
        self.edit()

    def _set_playback(self, kind, mode):
        if self.edit_defaults:
            self.document.set_default_playback(kind, mode)
        else:
            self.document.set_playback(self.index, kind, mode)
        self.preview_renderer = None
        self.render_view()
        self.pending = None
        self.say(f'{self.SLOT_LABELS[kind]} playback: {mode or "inherit"}')

    def select_range(self, number):
        self.index, self.size_index = number, 0
        self.preview_fixed = False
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
        if self.file_picker_open:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self.close_file_picker()
            elif event.type == pygame.MOUSEWHEEL:
                self.scroll_files(-event.y)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for control in self.file_picker_controls():
                    if control['rect'].collidepoint(event.pos):
                        control['action'](1)
                        break
            return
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
        elif event.type == pygame.MOUSEWHEEL and self.tab == 'BGM/Enemy':
            limit = max(0, len(self.enemy_ids) - (self.LIST_ROWS - 1))
            self.enemy_scroll = max(0, min(limit, self.enemy_scroll - event.y))
        elif event.type == pygame.MOUSEWHEEL and self.tab == 'Final':
            limit = max(0, len(self.fixed_maps) - self.LIST_ROWS)
            self.fixed_scroll = max(0, min(limit, self.fixed_scroll - event.y))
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

    def _draw_fixed_notice(self):
        """固定階を含む範囲の注意。固定階だけの範囲は地形・素材設定が使われないと明示する。"""
        doc = self.document
        if doc.is_fixed_only(self.index) and self.tab in ('Terrain', 'Textures', 'Playback', 'Spawn'):
            self.text(f'This range is only floor {doc.max_floor} (fixed map "{doc.fixed_map}"): '
                      'terrain, textures and playback here are unused.', (20, 795), self.colors['error'])
        elif doc.contains_fixed(self.index):
            self.text(f'Floor {doc.max_floor} of this range is fixed map "{doc.fixed_map}"; '
                      'these settings apply to the other floors.', (20, 795), self.colors['muted'])

    def _draw_preview_banner(self):
        """プレビューが生成結果か固定マップの実データかを、常に見分けられるようにする。"""
        doc = self.document
        if self.dungeon is None:
            return
        if self.fixed_view:
            text, color = f'FIXED MAP "{doc.fixed_map}" - real data, not generated (seed unused)', self.colors['overview_start']
        elif doc.contains_fixed(self.index):
            text, color = (f'GENERATED preview (floor {doc.max_floor} is fixed: "{doc.fixed_map}")', self.colors['muted'])
        else:
            text, color = 'GENERATED preview', self.colors['muted']
        self.text(text, (590, 68), color)

    def draw(self):
        if (self.preview_renderer is not None and not self.stale and self.preview_animated
                and pygame.time.get_ticks() // self.preview_renderer.textures.frame_duration_ms != self.preview_tick):
            self.render_view()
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
                image = self.font.render(control['label'], True,
                                         colors['text'] if control.get('enabled', True) else colors['disabled'])
                self.screen.blit(image, (rect.x + 8, rect.y + 4) if kind == 'row' else image.get_rect(center=rect.center))
                if control.get('hover') and rect.collidepoint(hover):
                    self.thumb_path = control['hover']
        if self.tab == 'Textures':
            entry = self.document.ranges[self.index]['textures'][self.slot]
            self.text(f'{self.SLOT_LABELS[self.slot]}: {len(entry)} selected (empty = plain colors)', (20, 412), colors['muted'])
            if self.thumb_path and (image := self._thumbnail(self.thumb_path)) is not None:
                self.screen.blit(image, (420, 442))
        elif self.tab == 'Terrain':
            pattern = self.document.definitions['patterns'][self.document.ranges[self.index]['pattern']]
            self.text(pattern['name'] + ' / ' + pattern['layout'], (20, 372 + 11 * 28 + 4), colors['muted'])
        elif self.tab == 'Playback':
            self.text('Inherit = dungeon defaults, then renderer.yml. First = freeze frame 1, Animate = cycle frames.',
                      (20, 405 + 6 * 34 + 4), colors['muted'])
            self.text('Animated materials play in the preview.', (20, 405 + 6 * 34 + 26), colors['muted'])
        elif self.tab == 'BGM/Enemy':
            if self.document.fixed_map and self.document.contains_fixed(self.index):
                self.text(f"Floor {self.document.max_floor} uses the fixed map's BGM; random enemies are disabled.",
                          (20, 676), colors['error'])
        elif self.tab == 'Spawn':
            self.text('Selected floors override only the items you set; Inherit removes it.', (20, 652), colors['muted'])
            self.text('Unlisted enemies use Default weight. Shift-click: x10.', (20, 668), colors['muted'])
            if self.document.fixed_map and self.document.contains_fixed(self.index):
                self.text(f"Floor {self.document.max_floor} is a fixed map: spawn settings do not apply there.",
                          (20, 686), colors['error'])
        else:
            self.text('Only the final floor can be fixed. It uses the map BGM/textures and no random enemies.',
                      (20, 428 + self.LIST_ROWS * 24 + 4), colors['muted'])
        self._draw_fixed_notice()
        self.text(f'Seed {self.seed}   Preview is for the selected range. Arrows: pan  Ctrl/Cmd+S: save  Esc: close',
                  (20, 745), colors['muted'])
        self.text(self.status, (20, 775), colors['ok'] if self.status_ok else colors['error'])
        self.screen.blit(self.preview, (580, 60))
        pygame.draw.rect(self.screen, colors['button'], (580, 60, *self.preview.get_size()), 1)
        self._draw_preview_banner()
        if self.stale:
            self.text('PREVIEW STALE - press Regenerate', (590, 92), colors['error'])
        if self.overview is not None:
            self.screen.blit(self.overview, (580, 480))
            cell = self.overview.get_width() // self.dungeon.width
            x, y = self.view_center
            pygame.draw.rect(self.screen, colors['overview_view'],
                             (580 + int(x) * cell - 1, 480 + int(y) * cell - 1, cell + 2, cell + 2), 1)
        if self.file_picker_open:
            self._draw_file_picker()
        pygame.display.flip()

    def _draw_file_picker(self):
        """編集中の内容の上に保存済みダンジョンの一覧を表示する。"""
        colors = self.colors
        panel = pygame.Rect(360, 140, 600, 510)
        pygame.draw.rect(self.screen, colors['panel'], panel, border_radius=6)
        pygame.draw.rect(self.screen, colors['button'], panel, 2, border_radius=6)
        self.text('Load dungeon', (380, 165), title=True)
        if not self.files:
            self.text('No saved dungeons found.', (380, 230), colors['muted'])
        for control in self.file_picker_controls():
            rect = control['rect']
            pygame.draw.rect(self.screen, colors['active'] if control.get('active') else colors['button'],
                             rect, border_radius=4)
            image = self.font.render(control['label'], True, colors['text'])
            self.screen.blit(image, (rect.x + 8, rect.y + 9) if control.get('kind') == 'row'
                             else image.get_rect(center=rect.center))
        self.text(self.status, (380, 625), colors['ok'] if self.status_ok else colors['error'])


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
                                                 and maker.id_edit is None and not maker.file_picker_open):
                    running = False
                else:
                    maker.handle_event(event)
            maker.draw()
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_dungeon_maker()
