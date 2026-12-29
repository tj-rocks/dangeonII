"""ダンジョンごとの階層範囲・地形・テクスチャをYAMLで作成し、既存の生成器でプレビューする。"""
import math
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
from game.system.renderer import PILLAR_PLAYBACK_MODES, TEXTURE_PLAYBACK_MODES, DungeonRenderer
from game.system.texture_export import export_texture_sprites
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
PLAYBACK_MODES = TEXTURE_PLAYBACK_MODES  # 柱だけはPILLAR_PLAYBACK_MODES（マスごとの選択がない）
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


# 画面表示用の日本語名。地形項目は`terrain.<項目>`、その他は範囲・共通設定のキー。
TERRAIN_LABELS = {'width': '幅', 'height': '高さ', 'section_count': '部屋数', 'section_sizes': '部屋サイズ',
                  'adjacent_probability': '広がり', 'corridor_width': '通路幅', 'wall_thickness': '壁の間隔',
                  'elevation_candidates': '標高候補', 'corridor_elevation': '通路の標高'}
SLOT_LABELS = {'floor': '床', 'corridor': '通路', 'wall_upper': '壁上段', 'wall_lower': '壁下段',
               'wall_base': '壁の下', 'stairs': '階段', 'pillar': '柱'}
CHANGE_LABELS = {**{f'terrain.{key}': label for key, label in TERRAIN_LABELS.items()},
                 **{f'textures.{key}': f'素材（{label}）' for key, label in SLOT_LABELS.items()},
                 'floors': '階層範囲', 'pattern': '生成パターン', 'terrain': '地形', 'textures': '素材',
                 'bgm': 'BGM', 'enemies': '敵', 'texture_playback': '再生方式', 'spawn': '出現設定',
                 'weapon_rank': '武器ランク'}


def initial_window_size(ui: dict, desktop: tuple[int, int]) -> tuple[int, int]:
    """論理画面を縦横比そのままで、ディスプレイの`screen_fraction`までに収めた起動時のウィンドウ寸法。"""
    width, height = ui['window']
    fraction = ui['window_zoom']['screen_fraction']
    scale = min(1.0, desktop[0] * fraction / width, desktop[1] * fraction / height)
    return max(1, int(width * scale)), max(1, int(height * scale))


def zoomed_window_size(ui: dict, current: tuple[int, int], direction: int, desktop: tuple[int, int]) -> tuple[int, int]:
    """Ctrl/Cmd+「+/-」用。縦横比を保ち、`min_scale`〜ディスプレイいっぱいの範囲に収める。"""
    width, height = ui['window']
    zoom = ui['window_zoom']
    scale = current[0] / width * zoom['step'] ** direction
    scale = max(zoom['min_scale'], min(scale, desktop[0] / width, desktop[1] / height))
    return max(1, round(width * scale)), max(1, round(height * scale))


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


def refresh_texture_sources(ui: dict) -> list[str]:
    """素材フォルダのAseprite原稿（.aseprite）を、一覧に出る.sprite.pngへ書き出す。失敗した原稿の理由を返す。"""
    errors = []
    export_texture_sprites(GAME_ROOT / ui['texture_root'], on_error=errors.append)
    return errors


def texture_catalog(ui: dict) -> list[str]:
    """game/ からの相対パスで、選べる床・壁・階段用テクスチャを列挙する。"""
    root = GAME_ROOT / ui['texture_root']
    return sorted(p.relative_to(GAME_ROOT).as_posix() for p in root.rglob('*.sprite.png')
                  if 'asperite' not in p.relative_to(root).parts)


def _is_int(value) -> bool:
    return type(value) is int


def editable_floor_range(defaults: dict, entry: dict) -> dict:
    """地形と素材は展開し、再生方式・出現設定・武器ランクの明示指定は継承と区別する。"""
    resolved = resolve_floor_range(defaults, entry)
    for key in ('texture_playback', 'spawn', 'weapon_rank'):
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
                    entry['textures'].setdefault('wall_base', [])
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
                or set(self.defaults) - {'bgm', 'enemies', 'pattern', 'terrain', 'textures', 'texture_playback', 'spawn',
                                      'weapon_rank'}):
            raise ValueError('defaultsの共通設定が不正です')
        self._check_floor_content(self.defaults)
        if 'spawn' in self.defaults:
            self._check_spawn(self.defaults['spawn'], 'defaults.spawn')
        if not isinstance(self.ranges, list) or not self.ranges:
            raise ValueError('rangesは1件以上の配列にしてください')
        expected = 1
        for number, entry in enumerate(self.ranges, 1):
            if (not isinstance(entry, dict) or not RANGE_KEYS <= entry.keys()
                    or set(entry) - RANGE_KEYS - {'bgm', 'enemies', 'texture_playback', 'spawn', 'weapon_rank'}):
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
            for key in ('bgm', 'enemies', 'weapon_rank'):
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
        if 'weapon_rank' in entry and entry['weapon_rank'] not in load_settings('guild.yml')['ranks']:
            raise ValueError(f'weapon_rankはguild.ymlのranksから指定してください: {entry["weapon_rank"]}')
        if 'texture_playback' in entry:
            modes = entry['texture_playback']
            if (not isinstance(modes, dict) or set(modes) - {'floor', 'corridor', 'wall_upper', 'wall_lower', 'wall_base', 'stairs', 'pillar'}
                    or any(value not in (PILLAR_PLAYBACK_MODES if kind == 'pillar' else PLAYBACK_MODES)
                           for kind, value in modes.items())):
                raise ValueError(f'texture_playbackは各地形に{"・".join(PLAYBACK_MODES)}のいずれかを指定してください'
                                 f'（柱は{"・".join(PILLAR_PLAYBACK_MODES)}のみ）')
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
        """範囲のbgm/enemies/weapon_rankを (値, 継承か) で返す。"""
        entry = self.ranges[index]
        return (entry[key], False) if key in entry else (self.defaults[key], True)

    def inherit(self, index: int, key: str) -> None:
        self.ranges[index].pop(key, None)

    def set_bgm(self, index: int, bgm: str | None) -> None:
        """bgm=Noneは無音。継承へ戻すときはinherit(index, 'bgm')。"""
        self._check_floor_content({'bgm': bgm})
        self.ranges[index]['bgm'] = bgm

    def set_weapon_rank(self, index: int, rank: str) -> None:
        """階層範囲の武器ランクを明示する。共通値へ戻すときはinherit(index, 'weapon_rank')。"""
        self._check_floor_content({'weapon_rank': rank})
        self.ranges[index]['weapon_rank'] = rank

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
        allowed = PILLAR_PLAYBACK_MODES if kind == 'pillar' else PLAYBACK_MODES
        if kind not in self.ui['texture_kinds'] or (mode is not None and mode not in allowed):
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
        if key not in ('bgm', 'enemies', 'texture_playback', 'weapon_rank'):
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

    # ---- 保存済みとの差分（画面の「変更箇所」表示用。保存内容は変えない） ----
    def _saved_ranges(self) -> list[dict] | None:
        if self.source_data is None:
            return None
        return [editable_floor_range(self.source_data.get('defaults', {}), deepcopy(entry))
                for entry in self.source_data['ranges']]

    def changed_keys(self, index: int) -> set[str]:
        """範囲indexの、保存済みからの変更項目。`terrain.width`・`textures.floor`・`bgm`など。
        同じ階層範囲が保存済みに無ければ{'floors'}。新規（未保存）は空。"""
        saved = self._saved_ranges()
        if saved is None:
            return set()
        entry = self.ranges[index]
        old = next((item for item in saved if item['floors'] == entry['floors']), None)
        if old is None:
            return {'floors'}
        keys = set()
        for key in set(entry) | set(old):
            if key in ('terrain', 'textures'):
                keys |= {f'{key}.{field}' for field in set(entry[key]) | set(old[key])
                         if entry[key].get(field) != old[key].get(field)}
            elif entry.get(key) != old.get(key):
                keys.add(key)
        return keys

    def changed_defaults(self) -> set[str]:
        """共通設定（defaults）の、保存済みからの変更項目。"""
        if self.source_data is None:
            return set()
        old = self.source_data.get('defaults', {})
        return {key for key in set(self.defaults) | set(old) if self.defaults.get(key) != old.get(key)}

    def change_summary(self) -> list[str]:
        """保存済みからの変更箇所を短い日本語にする。変更が無ければ空、新規は['新規（未保存）']。"""
        if self.source_data is None:
            return ['新規（未保存）']
        out = []
        if self.path is not None and self.dungeon_id != self.path.stem:
            out.append(f'ID（{self.path.stem}→{self.dungeon_id}・別名保存）')
        if self.max_floor != self.source_data['max_floor']:
            out.append('最大階層')
        if self.fixed_floors != self.source_data.get('fixed_floors', {}):
            out.append('最終階の固定マップ')
        shared = self.changed_defaults()
        if shared:
            out.append('共通設定: ' + '・'.join(sorted(CHANGE_LABELS.get(key, key) for key in shared)))
        for index, entry in enumerate(self.ranges):
            keys = self.changed_keys(index)
            if keys:
                names = sorted({CHANGE_LABELS.get(key, CHANGE_LABELS.get(key.split('.')[0], key)) for key in keys})
                out.append(f'階層{entry["floors"][0]}〜{entry["floors"][1]}: ' + '・'.join(names))
        return out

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
    """ダンジョン定義の編集画面。プレビューは実ゲームの生成器とDungeonRendererを使う。

    描画は固定の論理画面（`dungeon_maker.yml`の`window`）に行い、実ウィンドウへ拡大縮小して表示する。
    小さいディスプレイでも、ウィンドウを広げても、部品の座標とクリック判定は同じになる。
    """

    TABS = ('Terrain', 'Textures', 'Playback', 'BGM/Enemy', 'Spawn', 'Final')
    TAB_LABELS = {'Terrain': '地形', 'Textures': '素材', 'Playback': '再生', 'BGM/Enemy': 'BGM・敵',
                  'Spawn': '出現', 'Final': '最終階'}
    TAB_HELP = {'Terrain': 'マップの大きさ・部屋数・高低差。変更後は「再生成」で確認',
                'Textures': '床・壁などの画像を選択（クリックで選択/解除、未選択=単色）',
                'Playback': '複数コマ素材の使い方（固定・アニメ・ランダム・交互）を選択。プレビューに即反映',
                'BGM/Enemy': '階層ごとのBGM・武器ランク・敵。「継承」は共通設定を使用',
                'Spawn': '敵の数・再出現・重み。ゲーム内で反映（地形は変わらない）',
                'Final': '最終階だけ固定マップに差し替えられます'}
    SPAWN_LABELS = {'initial_count': '初期配置数', 'max_alive': '同時出現の上限', 'extra_per_depth': '深さ毎の上限増加',
                    'respawn': '再出現', 'interval_ms': '再出現間隔(ms)', 'defeat_cooldown_ms': '撃破後の待ち(ms)',
                    'default_weight': '標準の重み'}
    SLOT_LABELS = SLOT_LABELS
    LIST_ROWS = 8
    RANGE_ROWS, CATALOG_ROWS = 5, 10
    TAB_SHIFT = 20  # タブ内の部品は旧基準の座標で組み、この分だけ下げて配置する
    ID_RECT = pygame.Rect(60, 54, 250, 32)
    RANGE_LIST = pygame.Rect(20, 152, 550, 130)
    BAR_Y = 738
    PANEL = pygame.Rect(12, 800, 1456, 132)
    PICKER = pygame.Rect(440, 150, 600, 520)
    PLAYBACK_NAMES = {'first': '固定', 'animate': 'アニメ', 'random': 'ランダム', 'alternate': '交互'}
    PLAYBACK_TIPS = {'first': '素材の1コマ目で止めます', 'animate': '素材のコマを順に再生します',
                     'random': 'マスごとにコマをランダムに選びます（村の配置と同じ重み。位置ごとに固定）',
                     'alternate': 'マスごとにコマを交互に並べます（2コマなら市松模様）'}
    STEPPER_KEYS = (('幅', 'width', 'マップの横幅（マス）。大きいほど生成に時間がかかります'),
                    ('高さ', 'height', 'マップの縦幅（マス）。大きいほど生成に時間がかかります'),
                    ('部屋数', 'section_count', '床区画（部屋）の数。入りきらない数はエラーになります'),
                    ('広がり', 'adjacent_probability', '部屋同士を隣り合わせに置く確率（0=離す、1=ほぼ隣接）'),
                    ('通路幅', 'corridor_width', '通路の幅（奇数）。部屋の最小辺以下にしてください'),
                    ('壁の間隔', 'wall_thickness', '外周と、離れた部屋どうしの最小の壁マス数'),
                    ('通路の標高', 'corridor_elevation', '通路の標高（高低差のある生成パターンで使われます）'))

    def __init__(self, screen, *, directory: Path | None = None, dungeon_id: str | None = None, window=None):
        logger.info1('DungeonMaker.__init__')
        self.screen = screen
        self.window = window  # 実ウィンドウ。Noneなら screen をそのまま表示する
        self.ui = load_settings('dungeon_maker.yml')
        self.colors = {name: tuple(value) for name, value in self.ui['colors'].items()}
        self.directory = directory or dungeon_directory(self.ui)
        font_path = load_settings('renderer.yml')['battle']['font_path']
        sizes = self.ui['font']
        self.font = pygame.font.Font(font_path, sizes['size'])
        self.small_font = pygame.font.Font(font_path, sizes['small_size'])
        self.title = pygame.font.Font(font_path, sizes['title_size'])
        self.preview_pos = tuple(self.ui['preview']['position'])
        self.overview_pos = (self.preview_pos[0], self.preview_pos[1] + self.ui['preview']['size'][1] + 32)
        self.source_errors = refresh_texture_sources(self.ui)  # Aseprite原稿の新規・更新を取り込む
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
        self.hover_tip = ''
        self._changed, self._changed_shared = set(), set()
        self.files = list_dungeons(self.ui, self.directory)
        self.index = 0
        ids = self.files
        chosen = dungeon_id or (ids[0] if ids else None)
        if chosen in ids:
            self.document = DungeonDocument.load(chosen, self.directory, ui=self.ui)
        else:
            self.document = DungeonDocument.new(chosen or self._free_id(), ui=self.ui)
        self.regenerate()
        self._report_source_errors()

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
        self.say('未保存の変更があります。破棄してよければ、同じ操作をもう一度押してください。', False)
        return False

    def request_quit(self) -> bool:
        """終了してよいか。未保存の変更があれば1回目は警告だけして続行する（2回目で終了）。"""
        if self._guard('quit'):
            return True
        self.say('未保存の変更があります。終了するなら、もう一度Escを押してください（保存はCtrl/Cmd+S）。', False)
        return False

    def open_file(self, dungeon_id: str) -> None:
        try:
            self.document = DungeonDocument.load(dungeon_id, self.directory, ui=self.ui)
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.say(f'開けませんでした: {error}', False)
            return
        self.index = self.size_index = self.range_scroll = 0
        self.preview_fixed = False
        self.file_picker_open = False
        self.regenerate()
        self.say(f'{dungeon_id} を開きました')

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
        panel = self.PICKER
        controls = [dict(label='閉じる', rect=pygame.Rect(panel.right - 120, panel.y + 16, 100, 32),
                         action=lambda m: self.close_file_picker()),
                    dict(label='↑', rect=pygame.Rect(panel.x + 20, panel.bottom - 80, 100, 32),
                         action=lambda m: self.scroll_files(-self.LIST_ROWS)),
                    dict(label='↓', rect=pygame.Rect(panel.x + 140, panel.bottom - 80, 100, 32),
                         action=lambda m: self.scroll_files(self.LIST_ROWS))]
        for row, dungeon_id in enumerate(self.files[self.file_scroll:self.file_scroll + self.LIST_ROWS]):
            controls.append(dict(label=dungeon_id, kind='row', data=True,
                                 rect=pygame.Rect(panel.x + 20, panel.y + 70 + row * 42, 560, 36),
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
        self.say('新しいダンジョンです。「保存」を押すまでファイルは作られません。')

    def _report_source_errors(self) -> None:
        if self.source_errors:
            self.say('素材（Aseprite）の書き出しに失敗: ' + ' / '.join(self.source_errors), False)

    def refresh_textures(self) -> None:
        """素材フォルダのAseprite原稿を書き出し直し、素材一覧を更新する。"""
        self.source_errors = refresh_texture_sources(self.ui)
        self.catalog = texture_catalog(self.ui)
        self.thumbnails = {}

    def reload(self) -> None:
        self.refresh_textures()
        if self.document.path is None:
            self.say('再読込できません。このダンジョンはまだ保存されていません。', False)
        elif self._guard('reload'):
            self.open_file(self.document.path.stem)
        self._report_source_errors()

    def save(self) -> None:
        try:
            path = self.document.save(self.directory)
        except (OSError, ValueError) as error:
            self.say(f'保存に失敗: {error}', False)
            return
        self.files = list_dungeons(self.ui, self.directory)
        self.pending = None
        self.say(f'{path.name} に保存しました' + ('（プレビューは古いままです。必要なら再生成）' if self.stale else ''))

    def edit(self) -> None:
        """設定変更後。プレビューは自動再生成せず、古い表示であることを示す。"""
        self.pending = None
        self.stale = True
        self.say('設定を変更しました。プレビューは古い状態です →「再生成」(Ctrl/Cmd+R)で更新できます。')

    def state_report(self) -> dict:
        """画面下部に出す、保存状態・プレビュー状態・次に押す操作・変更箇所。"""
        doc = self.document
        changes = doc.change_summary() if doc.modified else []
        if doc.source_data is None:
            save = ('未保存（新規。まだファイルがありません）', 'warn')
        elif doc.modified:
            save = (f'未保存の変更あり（{len(changes)}か所）', 'warn')
        else:
            save = ('保存済み（変更なし）', 'ok')
        if self.preview_error:
            preview = ('生成に失敗（表示は直前の結果）', 'error')
        elif self.stale:
            preview = ('古い（設定を変えたあと未更新）', 'warn')
        else:
            preview = ('最新', 'ok')
        if self.preview_error:
            step = '地形設定を見直して（原因は下のメッセージ）、「再生成」を押してください'
        elif self.stale and doc.modified:
            step = '「再生成」(Ctrl/Cmd+R)で結果を確認 → 問題なければ「保存」(Ctrl/Cmd+S)'
        elif self.stale:
            step = '「再生成」(Ctrl/Cmd+R)でプレビューを更新します'
        elif doc.modified:
            step = '「保存」(Ctrl/Cmd+S)でYAMLファイルへ書き込みます'
        else:
            step = '保存済みです。設定を編集するか、「新シード」で別の生成結果を確認できます'
        return dict(save=save, preview=preview, next=step, changes=changes)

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
            self.say(f'{"固定マップの読み込み" if fixed else "生成"}に失敗: {error}', False)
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
            self.say(f'固定マップ「{doc.fixed_map}」（{doc.max_floor}階）の実データを表示中。シードや範囲の設定は使われません')
        else:
            last = floors[1] - 1 if doc.contains_fixed(self.index) else floors[1]
            self.say(f'階層{floors[0]}〜{last}をシード{self.seed}で生成しました')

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
                    self.say(f'素材のエラー: {error}', False)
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

    # ---- 実ウィンドウとの座標変換 ----
    def view_transform(self) -> tuple[float, tuple[float, float]]:
        """論理画面→実ウィンドウの(倍率, 左上のずれ)。縦横比を保って中央に置く。"""
        if self.window is None:
            return 1.0, (0.0, 0.0)
        width, height = self.window.get_size()
        logical_width, logical_height = self.screen.get_size()
        scale = min(width / logical_width, height / logical_height)
        return scale, ((width - logical_width * scale) / 2, (height - logical_height * scale) / 2)

    def to_logical(self, position) -> tuple[int, int]:
        """実ウィンドウ上のマウス位置を論理画面の位置へ直す。"""
        scale, (dx, dy) = self.view_transform()
        return math.floor((position[0] - dx) / scale), math.floor((position[1] - dy) / scale)

    def present(self) -> None:
        """論理画面を実ウィンドウへ拡大縮小して表示する。"""
        if self.window is not None:
            scale, (dx, dy) = self.view_transform()
            size = (max(1, round(self.screen.get_width() * scale)), max(1, round(self.screen.get_height() * scale)))
            self.window.fill(self.colors['overview_void'])
            self.window.blit(pygame.transform.smoothscale(self.screen, size), (round(dx), round(dy)))
        pygame.display.flip()

    # ---- 画面の部品。描画とクリックで同じ一覧を使う ----
    def _stepper(self, y, label, text, minus, plus, enabled=True, *, changed=False, tip='', note='', value_width=100):
        yield dict(label=label, rect=pygame.Rect(20, y, 215, 24), kind='label', enabled=enabled, changed=changed, tip=tip)
        yield dict(label='-', rect=pygame.Rect(240, y, 30, 24), action=minus, tip=tip)
        yield dict(label=text, rect=pygame.Rect(275, y, value_width, 24), kind='value', enabled=enabled,
                   changed=changed, tip=tip)
        x = 275 + value_width + 5
        yield dict(label='+', rect=pygame.Rect(x, y, 30, 24), action=plus, tip=tip)
        if note:
            yield dict(label=note, rect=pygame.Rect(x + 36, y, 570 - x - 36, 24), kind='note')

    def _shift(self, items):
        for item in items:
            item['rect'] = item['rect'].move(0, self.TAB_SHIFT)
        return items

    def _ty(self, y: int) -> int:
        """タブ内の旧基準のy座標を、実際の配置位置へ直す。"""
        return y + self.TAB_SHIFT

    def _changed_in(self, key: str) -> bool:
        return key in (self._changed_shared if self.edit_defaults else self._changed)

    def _reveal(self, number: int) -> None:
        """選択中の範囲が一覧に見えるようにスクロールする。"""
        last = max(0, len(self.document.ranges) - self.RANGE_ROWS)
        self.range_scroll = max(0, min(last, number, max(self.range_scroll, number - self.RANGE_ROWS + 1)))

    def controls(self):
        doc, i = self.document, self.index
        entry = doc.ranges[i]
        self._changed, self._changed_shared = doc.changed_keys(i), doc.changed_defaults()
        max_changed = doc.source_data is not None and doc.max_floor != doc.source_data['max_floor']
        out = [dict(label='開く', rect=pygame.Rect(300, 10, 90, 34), action=lambda m: self.show_file_picker(),
                    tip='保存済みのダンジョンを一覧から開きます'),
               dict(label='新規', rect=pygame.Rect(394, 10, 70, 34), action=lambda m: self.new_document(),
                    tip='新しいダンジョンを作ります（「保存」するまでファイルは作られません）'),
               dict(label='再読込', rect=pygame.Rect(468, 10, 90, 34), action=lambda m: self.reload(),
                    tip='ディスク上の保存内容を読み直します（編集中の変更は破棄）'),
               dict(label='<', rect=pygame.Rect(318, 54, 34, 32), action=lambda m: self.step_file(-1),
                    tip='前のダンジョンファイルへ切り替えます'),
               dict(label='>', rect=pygame.Rect(356, 54, 34, 32), action=lambda m: self.step_file(1),
                    tip='次のダンジョンファイルへ切り替えます'),
               dict(label='ID', rect=pygame.Rect(20, 54, 36, 32), kind='label',
                    tip='右の欄をクリックして入力、Enterで確定。変えて保存すると別名保存になります'),
               dict(label='階層範囲', rect=pygame.Rect(20, 96, 120, 24), kind='label',
                    changed='floors' in self._changed or max_changed)]
        total = len(doc.ranges)
        if total > self.RANGE_ROWS:
            first = self.range_scroll + 1
            out.append(dict(label=f'{first}〜{min(total, first + self.RANGE_ROWS - 1)} / {total}範囲（ホイールで移動）',
                            rect=pygame.Rect(150, 96, 420, 24), kind='note'))
        out += self._stepper(120, '最大階層', str(doc.max_floor),
                             lambda m: self._set_max(doc.max_floor - m), lambda m: self._set_max(doc.max_floor + m),
                             changed=max_changed,
                             tip='ダンジョンの最下層の階数。減らすと後ろの範囲が削られます（Shift+クリックで10ずつ）',
                             note=f'1〜{self.ui["max_floor_limit"]}')
        for slot in range(self.RANGE_ROWS):
            number = self.range_scroll + slot
            if number >= total:
                break
            first, last = doc.ranges[number]['floors']
            tag = f'　【{doc.max_floor}階は固定: {doc.fixed_map}】' if doc.contains_fixed(number) else ''
            mark = '● ' if doc.changed_keys(number) else ''
            name = doc.definitions['patterns'][doc.ranges[number]['pattern']]['name']
            out.append(dict(label=f'{mark}階層 {first}〜{last}　{name}{tag}', kind='row', data=True,
                            rect=pygame.Rect(20, 152 + slot * 26, 550, 24), active=number == i,
                            tip='この範囲の設定を編集し、プレビューを生成します（● は保存済みからの変更）',
                            action=lambda m, n=number: self.select_range(n)))
        floors = entry['floors']
        out += [dict(label='分割', rect=pygame.Rect(20, 290, 70, 30), action=lambda m: self.split_range(),
                     tip='選んだ範囲を半分の階数で2つに分けます（同じ設定が複製されます）'),
                dict(label='統合', rect=pygame.Rect(95, 290, 70, 30), action=lambda m: self.merge_range(),
                     tip='選んだ範囲を前の範囲へ統合します（先頭は次の範囲へ）'),
                dict(label='終了階 -', rect=pygame.Rect(240, 290, 96, 30), action=lambda m: self.move_end(-m),
                     tip='この範囲の終了階を1つ前へ（次の範囲の開始階も動きます。Shiftで10ずつ）'),
                dict(label='終了階 +', rect=pygame.Rect(340, 290, 96, 30), action=lambda m: self.move_end(m),
                     tip='この範囲の終了階を1つ後ろへ（最後の範囲は最大階層に固定）'),
                dict(label=f'終了: {floors[1]}階', rect=pygame.Rect(445, 290, 125, 30), kind='value')]
        x = 20
        for tab in self.TABS:
            width = 110 if tab == 'BGM/Enemy' else 86  # 「BGM・敵」だけ文字数が多い
            out.append(dict(label=self.TAB_LABELS[tab], rect=pygame.Rect(x, 332, width, 30),
                            active=tab == self.tab, action=lambda m, t=tab: setattr(self, 'tab', t)))
            x += width + 2
        if doc.contains_fixed(i) and not doc.is_fixed_only(i):
            out.append(dict(label='表示: 固定マップ' if self.preview_fixed else '表示: 生成階',
                            rect=pygame.Rect(self.preview_pos[0] + 620, 10, 220, 34), active=self.preview_fixed,
                            tip='最終階の固定マップと、生成される階のプレビューを切り替えます',
                            action=lambda m: self._toggle_preview()))
        controls = {'Terrain': self._terrain_controls, 'Textures': self._texture_controls,
                    'Playback': self._playback_controls, 'BGM/Enemy': self._content_controls,
                    'Spawn': self._spawn_controls, 'Final': self._final_controls}
        out += self._shift(controls[self.tab](entry))
        bar = self.BAR_Y
        out += [dict(label='再生成', rect=pygame.Rect(20, bar, 100, 34), action=lambda m: self.regenerate(),
                     active=self.stale and not self.preview_error,
                     tip='現在の設定とシードでマップを作り直し、プレビューを更新します（Ctrl/Cmd+R）'),
                dict(label='新シード', rect=pygame.Rect(124, bar, 94, 34), action=lambda m: self.regenerate(True),
                     tip='別の乱数で生成し直します（同じ設定でも違うマップを確認できます）'),
                dict(label='シード -', rect=pygame.Rect(222, bar, 88, 34), action=lambda m: self._seed(-m),
                     tip='シードを減らして再生成します（Shiftで10ずつ）'),
                dict(label='シード +', rect=pygame.Rect(314, bar, 88, 34), action=lambda m: self._seed(m),
                     tip='シードを増やして再生成します（Shiftで10ずつ）'),
                dict(label='中央へ', rect=pygame.Rect(406, bar, 76, 34), action=lambda m: self._center(),
                     tip='プレビューの表示位置を開始地点へ戻します'),
                dict(label='保存', rect=pygame.Rect(486, bar, 84, 34), active=doc.modified,
                     tip='全範囲を検証してYAMLファイルへ書き込みます（Ctrl/Cmd+S）。緑のときは未保存の変更があります',
                     action=lambda m: self.save())]
        return out

    def _terrain_controls(self, entry):
        doc, i, terrain = self.document, self.index, entry['terrain']
        pattern = doc.definitions['patterns'][entry['pattern']]
        used = used_terrain(pattern)
        names = list(doc.definitions['patterns'])
        limits = self.ui['limits']

        def cycle(direction):
            doc.set_pattern(i, names[(names.index(entry['pattern']) + direction) % len(names)])
            self.edit()

        out = list(self._stepper(372, 'パターン', pattern['name'], lambda m: cycle(-1), lambda m: cycle(1),
                                 changed='pattern' in self._changed, value_width=180,
                                 tip='生成方式。部屋と通路・屋外・迷路などから選びます（使われない項目は「未使用」と表示）'))
        for row, (label, key, tip) in enumerate(self.STEPPER_KEYS, 1):
            value = terrain[key]
            text = f'{value:.2f}' if key == 'adjacent_probability' else str(value)
            low, high, _ = limits[key]
            note = f'{low:g}〜{high:g}' + ('（奇数）' if key == 'corridor_width' else '')
            out += self._stepper(372 + row * 28, label, text, lambda m, k=key: self._adjust(k, -m),
                                 lambda m, k=key: self._adjust(k, m), key in used,
                                 changed=f'terrain.{key}' in self._changed, tip=tip, note=note)
        sizes = terrain['section_sizes']
        self.size_index = min(self.size_index, len(sizes) - 1)
        enabled = 'section_sizes' in used
        changed = 'terrain.section_sizes' in self._changed
        y = 372 + 8 * 28
        out += self._stepper(y, '部屋サイズ', f'{self.size_index + 1}/{len(sizes)}',
                             lambda m: setattr(self, 'size_index', (self.size_index - 1) % len(sizes)),
                             lambda m: setattr(self, 'size_index', (self.size_index + 1) % len(sizes)), enabled,
                             changed=changed, tip='部屋の大きさの候補を切り替えます。候補が複数あると生成時にランダムに選ばれます')
        out += [dict(label='追加', rect=pygame.Rect(420, y, 56, 24), action=lambda m: self._size_add(),
                     tip='表示中の部屋サイズを複製して候補に加えます'),
                dict(label='削除', rect=pygame.Rect(482, y, 56, 24), action=lambda m: self._size_remove(),
                     tip='表示中の部屋サイズを候補から外します（最低1つは残ります）')]
        y += 28
        width, height = sizes[self.size_index]
        low, high, _ = limits['section_size']
        out += [dict(label='幅 / 高さ', rect=pygame.Rect(20, y, 175, 24), kind='label', enabled=enabled,
                     changed=changed, tip=f'表示中の部屋サイズの幅・高さ（マス、{low}〜{high}）'),
                dict(label='-', rect=pygame.Rect(200, y, 30, 24), action=lambda m: self._size(0, -m)),
                dict(label=str(width), rect=pygame.Rect(235, y, 45, 24), kind='value', enabled=enabled, changed=changed),
                dict(label='+', rect=pygame.Rect(285, y, 30, 24), action=lambda m: self._size(0, m)),
                dict(label='-', rect=pygame.Rect(335, y, 30, 24), action=lambda m: self._size(1, -m)),
                dict(label=str(height), rect=pygame.Rect(370, y, 45, 24), kind='value', enabled=enabled, changed=changed),
                dict(label='+', rect=pygame.Rect(420, y, 30, 24), action=lambda m: self._size(1, m)),
                dict(label=f'{low}〜{high}', rect=pygame.Rect(456, y, 114, 24), kind='note')]
        y += 28
        out.append(dict(label='標高候補', rect=pygame.Rect(20, y, 215, 24), kind='label',
                        enabled='elevation_candidates' in used, changed='terrain.elevation_candidates' in self._changed,
                        tip='床区画に使う標高の候補（光っている数字）。複数選ぶと高低差ができます'))
        for level in range(1, limits['elevation_level_max'] + 1):
            out.append(dict(label=str(level), rect=pygame.Rect(240 + (level - 1) * 40, y, 36, 24),
                            active=level in terrain['elevation_candidates'],
                            tip='クリックで標高候補に加える／外す（最低1つは残ります）',
                            action=lambda m, v=level: (doc.toggle_elevation(i, v), self.edit())))
        return out

    def _texture_controls(self, entry):
        doc, i = self.document, self.index
        out = []
        for n, (kind, label) in enumerate(self.SLOT_LABELS.items()):
            mark = '●' if f'textures.{kind}' in self._changed else ''
            out.append(dict(label=mark + label, rect=pygame.Rect(20 + n * 81, 372, 78, 28), active=kind == self.slot,
                            tip='素材を選ぶ部位（● は保存済みから変更あり）',
                            action=lambda m, k=kind: setattr(self, 'slot', k)))
        out.append(dict(label='全解除', rect=pygame.Rect(480, 408, 90, 26), tip='この部位の素材をすべて外し、単色にします',
                        action=lambda m: (doc.clear_textures(i, self.slot), self.edit())))
        chosen = entry['textures'][self.slot]
        for row in range(self.CATALOG_ROWS):
            number = self.catalog_scroll + row
            if number >= len(self.catalog):
                break
            path = self.catalog[number]
            out.append(dict(label=path.removeprefix(self.ui['texture_root'] + '/'), kind='row', hover=path, data=True,
                            rect=pygame.Rect(20, 442 + row * 24, 370, 22), active=path in chosen,
                            tip='クリックで選択/解除（柱は1枚まで、他は複数選べます）',
                            action=lambda m, p=path: (doc.toggle_texture(i, self.slot, p), self.edit())))
        return out

    def _scope_controls(self):
        floors = self.document.ranges[self.index]['floors']
        target = '対象: 全範囲' if self.edit_defaults else f'対象: 階層{floors[0]}〜{floors[1]}'
        return [dict(label='共通設定（全範囲）', rect=pygame.Rect(20, 370, 190, 28), active=self.edit_defaults,
                     tip='全範囲に共通の値を編集します。範囲ごとに上書きした値は変わりません',
                     action=lambda m: setattr(self, 'edit_defaults', True)),
                dict(label='選択中の範囲', rect=pygame.Rect(215, 370, 150, 28), active=not self.edit_defaults,
                     tip='選んでいる階層範囲だけを上書きします。「継承」で共通設定に戻せます',
                     action=lambda m: setattr(self, 'edit_defaults', False)),
                dict(label=target, rect=pygame.Rect(372, 370, 198, 28), kind='note')]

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
            out += [dict(label=label, rect=pygame.Rect(20, y, 90, 28), kind='label'),
                    dict(label=f'継承（{self.PLAYBACK_NAMES[value]}）', rect=pygame.Rect(115, y, 170, 28),
                         active=state == 'inherit', tip='共通設定（なければrenderer.yml）の値を使います',
                         action=lambda m, k=kind: self._set_playback(k, None))]
            modes = PILLAR_PLAYBACK_MODES if kind == 'pillar' else PLAYBACK_MODES
            x = 290
            for mode in modes:
                width = self.font.size(self.PLAYBACK_NAMES[mode])[0] + 20  # 文字幅に余白（左右の見切れ防止を含む）
                out.append(dict(label=self.PLAYBACK_NAMES[mode], rect=pygame.Rect(x, y, width, 28),
                                active=state == mode, tip=self.PLAYBACK_TIPS[mode],
                                action=lambda m, k=kind, v=mode: self._set_playback(k, v)))
                x += width + 5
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
            default = doc.defaults.get('bgm', '未定義')
            shown = f'共通: {"無音" if default is None else Path(default).stem}'
        elif shown == 'silent':
            shown = '無音'
        else:
            shown = Path(shown).stem
        out.append(dict(label='BGM', rect=pygame.Rect(20, 407, 215, 24), kind='label', changed=self._changed_in('bgm')))
        out += [dict(label='-', rect=pygame.Rect(240, 407, 30, 24), action=lambda m: step(-1), tip='前のBGMへ'),
                dict(label=shown, rect=pygame.Rect(275, 407, 260, 24), kind='value', data=True,
                     changed=self._changed_in('bgm')),
                dict(label='+', rect=pygame.Rect(540, 407, 30, 24), action=lambda m: step(1), tip='次のBGMへ')]
        ranks = load_settings('guild.yml')['ranks']
        rank_options = ([] if self.edit_defaults else ['inherit']) + list(ranks)
        rank, rank_inherited = ((doc.defaults.get('weapon_rank'), False) if self.edit_defaults else
                                doc.effective(i, 'weapon_rank') if ('weapon_rank' in entry or 'weapon_rank' in doc.defaults)
                                else (None, True))
        rank_position = rank_options.index('inherit' if rank_inherited else rank) if (
            rank_inherited or rank in rank_options) else 0

        def step_rank(direction):
            self._set_weapon_rank(rank_options[(rank_position + direction) % len(rank_options)])

        shown_rank = (f'共通: {doc.defaults.get("weapon_rank", "未定義")}' if rank_options[rank_position] == 'inherit'
                      else rank_options[rank_position])
        out.append(dict(label='武器ランク', rect=pygame.Rect(20, 435, 215, 24), kind='label',
                        changed=self._changed_in('weapon_rank'), tip='将来の武器生成用のランク（現在は参照のみ）'))
        out += [dict(label='-', rect=pygame.Rect(240, 435, 30, 24), action=lambda m: step_rank(-1)),
                dict(label=shown_rank, rect=pygame.Rect(275, 435, 260, 24), kind='value',
                     changed=self._changed_in('weapon_rank')),
                dict(label='+', rect=pygame.Rect(540, 435, 30, 24), action=lambda m: step_rank(1))]
        enemies, inherited = ((doc.defaults.get('enemies', []), False) if self.edit_defaults else
                              doc.effective(i, 'enemies') if ('enemies' in entry or 'enemies' in doc.defaults)
                              else ([], True))
        out.append(dict(label='出現する敵（先頭＝遭遇戦の敵）', rect=pygame.Rect(20, 467, 400, 24), kind='label',
                        changed=self._changed_in('enemies'), tip='クリックで追加/除外（最低1体）。番号は選んだ順です'))
        default = ', '.join(doc.defaults.get('enemies', [])) or '未定義'
        if not self.edit_defaults:
            out.append(dict(label=f'継承（{default}）', kind='row', data=True, rect=pygame.Rect(20, 495, 370, 22),
                            active=inherited, tip='共通設定の敵リストを使います',
                            action=lambda m: self._inherit_content('enemies')))
        for row in range(self.LIST_ROWS - 2):
            number = self.enemy_scroll + row
            if number >= len(self.enemy_ids):
                break
            enemy_id = self.enemy_ids[number]
            order = enemies.index(enemy_id) + 1 if enemy_id in enemies else 0
            out.append(dict(label=f'{enemy_id}' + (f'   #{order}' if order else ''), kind='row', data=True,
                            rect=pygame.Rect(20, 521 + row * 24, 370, 22), active=bool(order) and not inherited,
                            tip='クリックで出現リストへ追加/除外',
                            action=lambda m, e=enemy_id: self._toggle_enemy(e)))
        return out

    def _spawn_scope(self) -> int | None:
        """出現設定の編集対象。共通設定ならNone、選択階層なら範囲の位置。"""
        return None if self.edit_defaults else self.index

    @staticmethod
    def _spawn_text(state, value) -> str:
        shown = '未設定' if value is None else ('あり' if value is True else 'なし' if value is False else str(value))
        return {'own': shown, 'inherit': f'{shown}（共通）', 'default': f'{shown}（標準）'}.get(state, shown)

    def _spawn_controls(self, entry):
        out = self._scope_controls()
        scope = self._spawn_scope()
        clear = '継承' if scope is not None else '解除'
        changed = self._changed_in('spawn')
        for n, (key, label) in enumerate(self.SPAWN_LABELS.items()):
            y = 404 + n * 26
            state, value = self.document.spawn_state(scope, key)
            out += [dict(label=label, rect=pygame.Rect(20, y, 170, 24), kind='label', changed=changed and state == 'own'),
                    dict(label='-', rect=pygame.Rect(195, y, 30, 24), action=lambda m, k=key: self._spawn_step(k, -m)),
                    dict(label=self._spawn_text(state, value), rect=pygame.Rect(230, y, 130, 24), kind='value',
                         enabled=state != 'unset'),
                    dict(label='+', rect=pygame.Rect(365, y, 30, 24), action=lambda m, k=key: self._spawn_step(k, m)),
                    dict(label=clear, rect=pygame.Rect(400, y, 80, 24), active=state == 'own',
                         tip='この項目の指定を外します（範囲では共通設定を継承）',
                         action=lambda m, k=key: self._spawn_clear(k))]
        if not self.enemy_ids:
            return out
        self.spawn_enemy %= len(self.enemy_ids)
        enemy_id = self.enemy_ids[self.spawn_enemy]
        state, value = self.document.weight_state(scope, enemy_id)
        y = 404 + len(self.SPAWN_LABELS) * 26 + 6
        out += [dict(label='敵', rect=pygame.Rect(20, y, 170, 24), kind='label'),
                dict(label='<', rect=pygame.Rect(195, y, 30, 24),
                     action=lambda m: setattr(self, 'spawn_enemy', (self.spawn_enemy - 1) % len(self.enemy_ids))),
                dict(label=enemy_id, rect=pygame.Rect(230, y, 130, 24), kind='value', data=True),
                dict(label='>', rect=pygame.Rect(365, y, 30, 24),
                     action=lambda m: setattr(self, 'spawn_enemy', (self.spawn_enemy + 1) % len(self.enemy_ids))),
                dict(label='重み', rect=pygame.Rect(20, y + 28, 170, 24), kind='label',
                     tip='抽選の相対的な重み。0はその敵を出しません'),
                dict(label='-', rect=pygame.Rect(195, y + 28, 30, 24), action=lambda m: self._weight_step(enemy_id, -m)),
                dict(label=self._spawn_text(state, value), rect=pygame.Rect(230, y + 28, 130, 24), kind='value',
                     enabled=state != 'unset'),
                dict(label='+', rect=pygame.Rect(365, y + 28, 30, 24), action=lambda m: self._weight_step(enemy_id, m)),
                dict(label=clear, rect=pygame.Rect(400, y + 28, 80, 24), active=state == 'own',
                     action=lambda m: self._weight_clear(enemy_id))]
        return out

    def _spawn_edit(self, change) -> None:
        try:
            change()
        except ValueError as error:
            self.say(f'出現設定を受け付けられません: {error}', False)
            return
        self.pending = None
        self.say('出現設定を変更しました（ゲーム内で反映。プレビューの地形は変わりません）。')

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
        out = [dict(label=f'{doc.max_floor}階: ' + (doc.fixed_map or '他の階と同じく生成'),
                    rect=pygame.Rect(20, 372, 550, 24), kind='label', data=True),
               dict(label='生成する（固定マップなし）', kind='row', rect=pygame.Rect(20, 402, 370, 22),
                    active=doc.fixed_map is None, action=lambda m: self._set_fixed_map(None))]
        for row in range(self.LIST_ROWS):
            number = self.fixed_scroll + row
            if number >= len(self.fixed_maps):
                break
            name, problem = self.fixed_maps[number]
            out.append(dict(label=name + ('' if problem is None else '　（使用不可）'), kind='row', data=True,
                            rect=pygame.Rect(20, 428 + row * 24, 370, 22), active=doc.fixed_map == name,
                            enabled=problem is None,
                            action=lambda m, n=name, p=problem: self._set_fixed_map(n) if p is None
                            else self.say(f'{n}: {p}', False)))
        return out

    # ---- 操作の実体 ----
    def _set_max(self, value):
        self.document.set_max_floor(value)
        self.index = min(self.index, len(self.document.ranges) - 1)
        self._reveal(self.index)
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
            self.say(f'固定マップを選べません: {error}', False)
            return
        self.preview_fixed = False
        self.edit()
        if name is not None:
            self.say(f'{self.document.max_floor}階を固定マップ「{name}」にしました。プレビューは古い状態です →「再生成」を押してください。')

    def _set_bgm(self, choice):
        try:
            if self.edit_defaults:
                self.document.set_default_content('bgm', None if choice == 'silent' else choice)
            elif choice == 'inherit':
                if 'bgm' not in self.document.defaults:
                    self.say('共通設定にBGMがないため、継承できません。', False)
                    return
                self.document.inherit(self.index, 'bgm')
            else:
                self.document.set_bgm(self.index, None if choice == 'silent' else choice)
        except ValueError as error:
            self.say(str(error), False)
            return
        self.edit()

    def _set_weapon_rank(self, choice):
        try:
            if self.edit_defaults:
                self.document.set_default_content('weapon_rank', choice)
            elif choice == 'inherit':
                self.document.inherit(self.index, 'weapon_rank')
            else:
                self.document.set_weapon_rank(self.index, choice)
        except ValueError as error:
            self.say(str(error), False)
            return
        self.edit()

    def _inherit_content(self, key):
        if key not in self.document.defaults:
            self.say(f'共通設定に{key}がないため、継承できません。', False)
            return
        self.document.inherit(self.index, key)
        self.edit()

    def _toggle_enemy(self, enemy_id):
        try:
            if self.edit_defaults:
                ids = list(self.document.defaults.get('enemies', []))
                if enemy_id in ids:
                    if len(ids) == 1:
                        self.say('敵は最低1体必要です。', False)
                        return
                    ids.remove(enemy_id)
                else:
                    ids.append(enemy_id)
                self.document.set_default_content('enemies', ids)
                changed = True
            else:
                changed = self.document.toggle_enemy(self.index, enemy_id)
        except (KeyError, ValueError) as error:
            self.say(f'敵リストを受け付けられません: {error}', False)
            return
        if not changed:
            self.say('敵は最低1体必要です。先に別の敵を選ぶか、「継承」を使ってください。', False)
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
        self.say(f'{self.SLOT_LABELS[kind]}の再生方式: {self.PLAYBACK_NAMES.get(mode, "継承")}（プレビューに反映済み。保存で確定）')

    def select_range(self, number):
        self.index, self.size_index = number, 0
        self.preview_fixed = False
        self._reveal(number)
        self.regenerate()

    def split_range(self):
        added = self.document.split(self.index)
        if added < 0:
            self.say('この範囲は1階だけなので分割できません。', False)
            return
        self.edit()

    def merge_range(self):
        target = self.document.merge(self.index)
        if target < 0:
            self.say('範囲は最低1つ必要なので統合できません。', False)
            return
        self.index = target
        self._reveal(target)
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
            self.say('IDは小文字の英字で始め、半角の小文字・数字・_だけにしてください。', False)
        else:
            self.document.dungeon_id = text
            self.say('IDを変更しました。「保存」すると新しいファイルになります（既存ファイルは上書きしません）。')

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
        elif event.type == pygame.MOUSEWHEEL and self.RANGE_LIST.collidepoint(self.to_logical(pygame.mouse.get_pos())):
            limit = max(0, len(self.document.ranges) - self.RANGE_ROWS)
            self.range_scroll = max(0, min(limit, self.range_scroll - event.y))
        elif event.type == pygame.MOUSEWHEEL and self.tab == 'Textures':
            limit = max(0, len(self.catalog) - self.CATALOG_ROWS)
            self.catalog_scroll = max(0, min(limit, self.catalog_scroll - event.y))
        elif event.type == pygame.MOUSEWHEEL and self.tab == 'BGM/Enemy':
            limit = max(0, len(self.enemy_ids) - (self.LIST_ROWS - 2))
            self.enemy_scroll = max(0, min(limit, self.enemy_scroll - event.y))
        elif event.type == pygame.MOUSEWHEEL and self.tab == 'Final':
            limit = max(0, len(self.fixed_maps) - self.LIST_ROWS)
            self.fixed_scroll = max(0, min(limit, self.fixed_scroll - event.y))
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._click(event.pos, 10 if pygame.key.get_mods() & pygame.KMOD_SHIFT else 1)

    def _click(self, position, multiplier):
        if self.id_edit is not None:
            self.commit_id()
        if self.ID_RECT.collidepoint(position):
            self.id_edit = self.document.dungeon_id
            return
        for control in self.controls():
            if control.get('action') and control['rect'].collidepoint(position):
                control['action'](multiplier)
                return
        if self.overview is not None:
            area = self.overview.get_rect(topleft=self.overview_pos)
            if area.collidepoint(position) and self.dungeon is not None:
                cell = self.overview.get_width() // self.dungeon.width
                self.view_center = ((position[0] - area.x) // cell, (position[1] - area.y) // cell)
                self.render_view()

    # ---- レイアウト検証（テスト・調整用。問題が無ければ空） ----
    @staticmethod
    def display_label(control: dict) -> str:
        label = control['label']
        if control.get('changed') and control.get('kind') in ('label', 'value') and control.get('enabled', True):
            label = '● ' + label
        if control.get('kind') == 'label' and not control.get('enabled', True):
            label += '（未使用）'
        return label

    def control_font(self, control: dict):
        return self.small_font if control.get('kind') == 'note' else self.font

    def layout_issues(self) -> list[str]:
        """表示中の部品が画面外・重なり・文字の見切れを起こしていないか調べる。"""
        bounds = self.screen.get_rect()
        items = self.file_picker_controls() if self.file_picker_open else self.controls()
        issues = []
        for control in items:
            rect, label = control['rect'], control['label']
            if not bounds.contains(rect):
                issues.append(f'画面外: {label}')
            padding = 16 if control.get('kind') in (None, 'row') else 0
            if not control.get('data') and self.control_font(control).size(self.display_label(control))[0] > rect.width - padding:
                issues.append(f'文字が収まらない: {label}')
        actions = [control for control in items if control.get('action')]
        for number, first in enumerate(actions):
            for second in actions[number + 1:]:
                if first['rect'].colliderect(second['rect']):
                    issues.append(f'重なり: {first["label"]} / {second["label"]}')
        if not self.file_picker_open:
            if not bounds.contains(pygame.Rect(self.preview_pos, self.preview.get_size())):
                issues.append('プレビューが画面外')
            if self.overview is not None and self.overview_pos[1] + self.overview.get_height() > self.PANEL.top:
                issues.append('全体マップが状態欄に重なる')
        return issues

    # ---- 描画 ----
    def fit(self, value: str, width: int, font=None) -> str:
        """幅に収まらない文字列を末尾「…」で省略する。"""
        font = font or self.font
        if font.size(value)[0] <= width:
            return value
        while value and font.size(value + '…')[0] > width:
            value = value[:-1]
        return value + '…'

    def text(self, value, position, color=None, *, title=False, small=False, width=None):
        font = self.title if title else self.small_font if small else self.font
        if width is not None:
            value = self.fit(value, width, font)
        self.screen.blit(font.render(value, True, color or self.colors['text']), position)

    def paragraph(self, value, x, y, width, color=None, *, small=True) -> int:
        """文字単位で折り返して描き、次の行のyを返す。"""
        font = self.small_font if small else self.font
        line = ''
        for char in value:
            if font.size(line + char)[0] > width:
                self.text(line, (x, y), color, small=small)
                y, line = y + font.get_height() + 2, ''
            line += char
        if line:
            self.text(line, (x, y), color, small=small)
            y += font.get_height() + 2
        return y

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
        y = self.BAR_Y + 38
        if doc.is_fixed_only(self.index) and self.tab in ('Terrain', 'Textures', 'Playback', 'Spawn'):
            self.text(f'この範囲は{doc.max_floor}階（固定マップ「{doc.fixed_map}」）だけです。地形・素材・再生・出現の設定は使われません。',
                      (20, y), self.colors['error'], small=True, width=550)
        elif doc.contains_fixed(self.index):
            self.text(f'この範囲の{doc.max_floor}階は固定マップ「{doc.fixed_map}」です。ここの設定は他の階に適用されます。',
                      (20, y), self.colors['muted'], small=True, width=550)

    def _draw_preview_banner(self):
        """プレビューが生成結果か固定マップの実データかを、常に見分けられるようにする。"""
        doc = self.document
        floors = doc.ranges[self.index]['floors']
        x, y = self.preview_pos
        self.text(f'3Dプレビュー　階層{floors[0]}〜{floors[1]}の範囲　シード {self.seed}', (x, 12))
        if self.dungeon is None:
            return
        if self.fixed_view:
            text, color = f'固定マップ「{doc.fixed_map}」の実データ（生成ではありません・シードは使われません）', self.colors['overview_start']
        elif doc.contains_fixed(self.index):
            text, color = f'生成プレビュー（{doc.max_floor}階は固定マップ「{doc.fixed_map}」）', self.colors['muted']
        else:
            text, color = '生成プレビュー', self.colors['muted']
        self.text(text, (x, y - 24), color, small=True, width=self.preview.get_width() - 230)

    def _draw_preview(self):
        colors, (x, y) = self.colors, self.preview_pos
        self.screen.blit(self.preview, (x, y))
        rect = pygame.Rect(x, y, *self.preview.get_size())
        if self.preview_error:
            border, message = colors['error'], '生成に失敗しました。直前のプレビューを表示中です（原因は下のメッセージ）'
        elif self.stale:
            border, message = colors['warn'], 'プレビューが古い状態です。「再生成」(Ctrl/Cmd+R)で最新の設定を反映します'
        else:
            border, message = colors['ok'], None
        pygame.draw.rect(self.screen, border, rect, 3 if message else 1)
        if message:
            band = pygame.Surface((rect.width - 6, 30), pygame.SRCALPHA)
            band.fill((*colors['overlay'], 215))
            self.screen.blit(band, (rect.x + 3, rect.y + 3))
            self.text(message, (rect.x + 12, rect.y + 8), border, width=rect.width - 24)

    def legend_items(self) -> list[tuple[tuple, str]]:
        c = self.colors
        return [(c['overview_start'], '開始'), (c['overview_exit'], '階層階段'), (c['overview_stair'], '階段'),
                (c['overview_wall'], '壁'), (c['overview_floor_high'], '床（明るいほど高い）'),
                (c['overview_view'], '表示位置')]

    def _draw_overview(self):
        colors = self.colors
        x, y = self.preview_pos[0], self.overview_pos[1] - 24
        heading = '全体マップ（クリックで表示位置を移動）'
        self.text(heading, (x, y), small=True)
        x += self.small_font.size(heading)[0] + 24
        for color, label in self.legend_items():
            pygame.draw.rect(self.screen, color, (x, y + 3, 12, 12))
            self.text(label, (x + 16, y), colors['muted'], small=True)
            x += 16 + self.small_font.size(label)[0] + 14
        if self.overview is None:
            return
        self.screen.blit(self.overview, self.overview_pos)
        cell = self.overview.get_width() // self.dungeon.width
        vx, vy = self.view_center
        pygame.draw.rect(self.screen, colors['overview_view'],
                         (self.overview_pos[0] + int(vx) * cell - 1, self.overview_pos[1] + int(vy) * cell - 1,
                          cell + 2, cell + 2), 1)

    def _draw_status_panel(self):
        colors, panel = self.colors, self.PANEL
        pygame.draw.rect(self.screen, colors['panel'], panel, border_radius=6)
        report = self.state_report()
        x, width = panel.x + 14, panel.width - 28
        y = panel.y + 6
        save_text, save_color = report['save']
        preview_text, preview_color = report['preview']
        self.text('保存:', (x, y), colors['muted'])
        self.text('● ' + save_text, (x + 50, y), colors[save_color])
        self.text('プレビュー:', (x + 560, y), colors['muted'])
        self.text('● ' + preview_text, (x + 660, y), colors[preview_color], width=width - 660)
        self.text('次の操作:', (x, y + 25), colors['muted'])
        self.text(report['next'], (x + 90, y + 25), colors['accent'], width=width - 90)
        self.text('変更箇所:', (x, y + 50), colors['muted'])
        changes = '　／　'.join(report['changes']) if report['changes'] else '（なし）'
        self.text(changes, (x + 90, y + 50), colors['changed'] if report['changes'] else colors['muted'], width=width - 90)
        self.text('メッセージ:', (x, y + 75), colors['muted'])
        self.text(self.status, (x + 100, y + 75), colors['ok'] if self.status_ok else colors['error'], width=width - 100)
        help_text = self.hover_tip or ('Shift+クリック: 10倍　矢印キー: プレビュー移動　Ctrl/Cmd+S: 保存　Ctrl/Cmd+R: 再生成　'
                                      'Ctrl/Cmd+「+」「-」: 画面の拡大縮小　F11: 全画面　Esc: 終了')
        self.text(help_text, (x, y + 102), colors['muted'], small=True, width=width)

    def draw(self):
        if (self.preview_renderer is not None and not self.stale and self.preview_animated
                and pygame.time.get_ticks() // self.preview_renderer.textures.frame_duration_ms != self.preview_tick):
            self.render_view()
        colors = self.colors
        self.screen.fill(colors['background'])
        self.text('ダンジョンメーカー', (20, 8), title=True)
        field = self.ID_RECT
        pygame.draw.rect(self.screen, colors['panel'], field, border_radius=4)
        pygame.draw.rect(self.screen, colors['active'] if self.id_edit is not None else colors['button'], field, 2, border_radius=4)
        shown = self.id_edit + '_' if self.id_edit is not None else self.document.dungeon_id
        renamed = self.document.path is not None and self.document.dungeon_id != self.document.path.stem
        self.text(shown, (field.x + 8, field.y + 5), colors['changed'] if renamed else None, width=field.width - 16)
        if self.id_edit is not None:
            self.text('半角の英小文字・数字・_ / Enterで確定 / Escで取消', (field.x, field.bottom + 2), colors['muted'], small=True)
        hover = self.to_logical(pygame.mouse.get_pos())
        self.hover_tip = ''
        for control in self.controls():
            self._draw_control(control, hover)
        if self.tab == 'Textures':
            chosen = self.document.ranges[self.index]['textures'][self.slot]
            self.text(f'{self.SLOT_LABELS[self.slot]}: {len(chosen)}枚選択（0枚＝単色）', (20, self._ty(414)), colors['muted'], small=True)
            first = self.catalog_scroll + 1
            self.text(f'一覧 {min(first, len(self.catalog))}〜{min(len(self.catalog), first + self.CATALOG_ROWS - 1)} / '
                      f'{len(self.catalog)}（ホイールでスクロール）', (20, self._ty(684)), colors['muted'], small=True)
            if self.thumb_path and (image := self._thumbnail(self.thumb_path)) is not None:
                self.screen.blit(image, (420, self._ty(442)))
        elif self.tab == 'Terrain':
            pattern = self.document.definitions['patterns'][self.document.ranges[self.index]['pattern']]
            self.paragraph(f'{pattern["name"]}：{pattern["layout"]}', 20, self._ty(372 + 11 * 28 + 4), 550, colors['muted'])
        elif self.tab == 'Playback':
            self.paragraph('継承＝共通設定（なければrenderer.yml）の値。固定＝1コマ目、アニメ＝順に再生、ランダム＝マスごとに抽選（重みは村と共通）、交互＝マスごとに交互（2コマは市松）。柱は固定・アニメのみ。',
                           20, self._ty(405 + 6 * 34 + 4), 550, colors['muted'])
        elif self.tab == 'BGM/Enemy':
            if self.document.fixed_map and self.document.contains_fixed(self.index):
                self.text(f'{self.document.max_floor}階は固定マップのBGMを使い、ランダムな敵は出ません。',
                          (20, self._ty(684)), colors['error'], small=True, width=550)
        elif self.tab == 'Spawn':
            self.paragraph('選択中の範囲は、指定した項目だけ共通設定を上書きします（「継承」で戻す）。'
                           '一覧にない敵は標準の重みを使います。Shift+クリックで増減が10倍。',
                           20, self._ty(404 + 7 * 26 + 6 + 28 + 32), 550, colors['muted'])
        elif self.tab == 'Final':
            self.paragraph('固定マップにできるのは最終階だけです。固定マップのBGM・素材が使われ、ランダムな敵は出ません。',
                           20, self._ty(428 + self.LIST_ROWS * 24 + 4), 550, colors['muted'])
        self.text(self.TAB_HELP[self.tab], (20, 368), colors['muted'], small=True, width=550)
        self._draw_fixed_notice()
        self._draw_preview_banner()
        self._draw_preview()
        self._draw_overview()
        self._draw_status_panel()
        if self.file_picker_open:
            self._draw_file_picker()
        self.present()

    def _draw_control(self, control, hover):
        colors = self.colors
        rect, kind = control['rect'], control.get('kind')
        enabled = control.get('enabled', True)
        font = self.control_font(control)
        label = self.display_label(control)
        color = colors['text'] if enabled else colors['disabled']
        if control.get('changed') and enabled:
            color = colors['changed']
        if kind in ('label', 'value', 'note'):
            if kind == 'note':
                color = colors['muted']
            self.screen.blit(font.render(self.fit(label, rect.width, font), True, color),
                             (rect.x + (4 if kind == 'value' else 0), rect.y + (rect.height - font.get_height()) // 2))
            if control.get('tip') and rect.collidepoint(hover):
                self.hover_tip = control['tip']
            return
        pygame.draw.rect(self.screen, colors['active'] if control.get('active') else colors['button'], rect, border_radius=4)
        if rect.collidepoint(hover):
            pygame.draw.rect(self.screen, colors['text'], rect, 1, border_radius=4)
            self.hover_tip = control.get('tip', '')
            if control.get('hover'):
                self.thumb_path = control['hover']
        image = font.render(self.fit(label, rect.width - 14, font), True, colors['text'] if enabled else colors['disabled'])
        if kind == 'row':
            self.screen.blit(image, (rect.x + 8, rect.y + (rect.height - image.get_height()) // 2))
        else:
            self.screen.blit(image, image.get_rect(center=rect.center))

    def _draw_file_picker(self):
        """編集中の内容の上に保存済みダンジョンの一覧を表示する。"""
        colors, panel = self.colors, self.PICKER
        shade = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
        shade.fill((*colors['overlay'], 170))
        self.screen.blit(shade, (0, 0))
        pygame.draw.rect(self.screen, colors['panel'], panel, border_radius=6)
        pygame.draw.rect(self.screen, colors['button'], panel, 2, border_radius=6)
        self.text('ダンジョンを開く', (panel.x + 20, panel.y + 14), title=True)
        if not self.files:
            self.text('保存済みのダンジョンがありません。', (panel.x + 20, panel.y + 80), colors['muted'])
        hover = self.to_logical(pygame.mouse.get_pos())
        for control in self.file_picker_controls():
            rect = control['rect']
            pygame.draw.rect(self.screen, colors['active'] if control.get('active') else colors['button'],
                             rect, border_radius=4)
            if rect.collidepoint(hover):
                pygame.draw.rect(self.screen, colors['text'], rect, 1, border_radius=4)
            label = control['label'] + ('　（編集中）' if control.get('active') else '')
            image = self.font.render(self.fit(label, rect.width - 16), True, colors['text'])
            self.screen.blit(image, (rect.x + 8, rect.y + (rect.height - image.get_height()) // 2)
                             if control.get('kind') == 'row' else image.get_rect(center=rect.center))
        self.paragraph('行をクリックして開きます。未保存の変更があるときは、同じ行をもう一度クリックすると変更を破棄して開きます。',
                       panel.x + 20, panel.bottom - 36, panel.width - 40, colors['muted'])
        self.text(self.status, (panel.x + 260, panel.bottom - 74), colors['ok'] if self.status_ok else colors['error'],
                  small=True, width=panel.width - 280)


def resize_window(ui: dict, direction: int):
    """Ctrl/Cmd+「+/-」でウィンドウを拡大縮小する。縦横比は論理画面のまま。"""
    desktop = pygame.display.get_desktop_sizes()[0]
    size = zoomed_window_size(ui, pygame.display.get_surface().get_size(), direction, desktop)
    return pygame.display.set_mode(size, pygame.RESIZABLE)


def run_dungeon_maker(dungeon_id: str | None = None):
    logger.info1('DungeonMaker.run_dungeon_maker')
    pygame.init()
    try:
        ui = load_settings('dungeon_maker.yml')
        pygame.display.set_caption('ダンジョンメーカー')
        window = pygame.display.set_mode(initial_window_size(ui, pygame.display.get_desktop_sizes()[0]), pygame.RESIZABLE)
        maker = DungeonMaker(pygame.Surface(ui['window']), dungeon_id=dungeon_id, window=window)
        clock = pygame.time.Clock()
        running = True
        while running:
            clock.tick(ui['fps'])
            maker.window = pygame.display.get_surface()
            for event in pygame.event.get():
                command = pygame.key.get_mods() & (pygame.KMOD_CTRL | pygame.KMOD_GUI)
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
                                                 and maker.id_edit is None and not maker.file_picker_open):
                    if maker.request_quit():
                        running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
                    pygame.display.toggle_fullscreen()
                elif event.type == pygame.KEYDOWN and command and event.key in (
                        pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS, pygame.K_MINUS, pygame.K_KP_MINUS):
                    resize_window(ui, -1 if event.key in (pygame.K_MINUS, pygame.K_KP_MINUS) else 1)
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    maker.handle_event(pygame.event.Event(event.type, button=event.button, pos=maker.to_logical(event.pos)))
                else:
                    maker.handle_event(event)
            maker.draw()
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_dungeon_maker()
