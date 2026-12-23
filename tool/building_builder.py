"""ブロックを積み、自動の切妻屋根を付けて建物PNGを書き出す。"""

from dataclasses import dataclass, field, replace
from pathlib import Path
import json
import math
import re
import sys
from random import choice
from shutil import which
from subprocess import run, CalledProcessError
from tempfile import TemporaryDirectory

import pygame
from PIL import Image, PngImagePlugin
import yaml

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.system.configuration import load_settings
from game.system.gameplay.dungeon.fixed_map import BUILDING_ROOT, TEXTURE_ROOT, split_texture_ref
from game.system.renderer import TexturePalette
from game.system.texture_export import MAC_ASEPRITE, export_texture_sprites
from game.system.texture_sprite import editor_texture_paths, load_texture_sprite

PROJECT = Path(__file__).resolve().parents[1] / 'tmp_sprites' / 'building_builder' / 'project.yml'
PROJECTS_DIR = PROJECT.parent / 'projects'


@dataclass(frozen=True)
class SurfaceDecoration:
    """面に画像を投影する装飾の共通処理。"""
    texture: str

    def project(self, palette, target, kind, vertices):
        palette.draw(target, kind, self.texture, vertices)


@dataclass(frozen=True)
class LineDecoration(SurfaceDecoration):
    """半マスの線に同じ画像を繰り返して置く。"""
    @staticmethod
    def cells(start, end):
        x0, y0 = start
        x1, y1 = end
        if abs(x1-x0) >= abs(y1-y0):
            return ((x, y0) for x in range(min(x0,x1), max(x0,x1)+1))
        return ((x0, y) for y in range(min(y0,y1), max(y0,y1)+1))


@dataclass(frozen=True)
class ExteriorDecoration(SurfaceDecoration):
    """壁面の矩形に画像１枚を置くドア・窓などの装飾。"""
    surface: str
    u0: int
    v0: int
    u1: int
    v1: int

    def to_data(self):
        return {'texture': self.texture, 'surface': self.surface,
                'u0': self.u0, 'v0': self.v0, 'u1': self.u1, 'v1': self.v1}


@dataclass
class BuildingModel:
    """(x, y, 高さ)ごとのブロックと自動屋根の設定。"""
    size: int
    max_height: int
    max_size: int
    roof_rise: int
    max_roof_rise: int
    materials: tuple[str, ...]
    depth: int | None = None
    blocks: dict[tuple[int, int, float], str] = field(default_factory=dict)
    block_heights: dict[tuple[int, int, float], float] = field(default_factory=dict)
    wall_surfaces: dict[tuple[str, int, int, float], str] = field(default_factory=dict)
    wall_geometry_material: str = ''
    garden_blocks: dict[tuple[int, int, float], str] = field(default_factory=dict)
    garden_heights: dict[tuple[int, int, float], float] = field(default_factory=dict)
    wall_height: int = 3
    roof_enabled: bool = True
    roof_axis: str = 'y'
    roof_texture: str | None = None
    roof_texture_rotation: int = 0
    wall_texture: str | None = None
    wall_texture_rotation: int = 0
    wall_top_texture_rotation: int = 0
    fascia_texture: str | None = None
    wall_edge_texture: str | None = None
    roof_thickness: float = 0.5
    roof_thickness_default: float = 0.5
    roof_thickness_options: tuple[float, ...] = ()
    gable_texture: str | None = None
    floor_texture: str | None = None
    floor_texture_rotation: int = 0
    ridge_texture: str | None = None
    ridge_height: float = 0
    ridge_height_options: tuple[float, ...] = ()
    roof_overhang: float | None = None
    overhang_options: tuple[float, ...] = ()
    overlay_subdivisions: int = 2
    overlays: dict[tuple[str, int, int], str] = field(default_factory=dict)
    overlay_crops: dict[tuple[str, int, int], tuple[int, int]] = field(default_factory=dict)
    exteriors: list[ExteriorDecoration] = field(default_factory=list)
    recessed: dict[tuple[str, int, int], float] = field(default_factory=dict)
    recess_depth: float | None = None
    recess_depth_options: tuple[float, ...] = ()
    sunlight: dict[str, int] = field(default_factory=dict)
    sunlight_defaults: dict[str, int] = field(default_factory=dict)
    legacy_sunlight: dict[str, int] = field(default_factory=dict)
    sunlight_bounds: tuple[int, int] = (0, 150)
    chimneys: list[dict] = field(default_factory=list)
    chimney_height: float = 1.0
    chimney_height_options: tuple[float, ...] = ()

    def __post_init__(self):
        if self.depth is None:
            self.depth = self.size

    def has_texture(self, texture):
        if not isinstance(texture, str):
            return False
        try:
            base, _ = split_texture_ref(texture)
        except ValueError:
            return False
        return f'texture:{base}' in self.materials

    def set_block(self, x, y, z, material, height=1):
        if (type(x) is not int or type(y) is not int or isinstance(z, bool)
                or not isinstance(z, (int, float)) or z*2 != int(z*2)
                or height not in (0.5, 1) or not (0 <= x < self.size and 0 <= y < self.depth)
                or not 0 <= z < self.max_height or (material is not None and z+height > self.max_height)):
            raise ValueError('ブロックは建物の範囲内に置いてください')
        key = (x, y, z)
        if material is None:
            self.blocks.pop(key, None)
            self.block_heights.pop(key, None)
            self.wall_surfaces = {face: texture for face, texture in self.wall_surfaces.items() if face[1:] != key}
        elif material in self.materials or (isinstance(material, str) and material.startswith('texture:')
                                            and self.has_texture(material.removeprefix('texture:'))):
            for other in (math.floor(z)-0.5, math.floor(z), math.floor(z)+0.5, math.floor(z)+1):
                other_key = (x,y,other)
                if other_key != key and other_key in self.blocks:
                    other_height = self.block_heights.get(other_key, 1)
                    if z < other+other_height and other < z+height:
                        raise ValueError('ブロックが重なっています')
            self.blocks[key] = material
            if height == 0.5:
                self.block_heights[key] = 0.5
            else:
                self.block_heights.pop(key, None)
        else:
            raise ValueError('不明な素材です')

    def block_at(self, x, y, z):
        """指定した高さを占めるブロックの座標を返す。"""
        for bottom in (math.floor(z)-0.5, math.floor(z), math.floor(z)+0.5):
            key = (x,y,bottom)
            if key in self.blocks and bottom <= z < bottom+self.block_heights.get(key, 1):
                return key
        return None

    def material_at(self, x, y, z):
        """指定した高さを占めるブロックの素材を返す。"""
        key = self.block_at(x, y, z)
        return self.blocks[key] if key is not None else None

    def wall_material_at(self, x, y, z, side):
        """壁面の個別指定と壁全体の素材を解決する。"""
        key = self.block_at(x, y, z)
        if key is None:
            return None
        texture = self.wall_surfaces.get((side, *key), self.wall_texture)
        return f'texture:{texture}' if texture is not None else self.blocks[key]

    def top_block(self, x, y):
        """指定マスの最上段の底面の高さと素材を返す。"""
        for half in range(self.max_height*2-1, -1, -1):
            z = half//2 if half % 2 == 0 else half/2
            if (x,y,z) in self.blocks:
                return z, self.blocks[x,y,z]
        return None

    def column_height(self, x, y):
        top = self.top_block(x, y)
        return 0 if top is None else top[0]+self.block_heights.get((x,y,top[0]), 1)

    def add_block_on_top(self, x, y, material, height=1):
        z = self.column_height(x, y)
        if z+height > self.max_height:
            raise ValueError('これ以上高く積めません')
        self.set_block(x, y, z, material, height)

    def remove_top_block(self, x, y):
        top = self.top_block(x, y)
        if top is not None:
            self.set_block(x, y, top[0], None, self.block_heights.get((x,y,top[0]), 1))

    def set_wall_height(self, height):
        """壁の各列の上端を揃え、既存の下段の開口は残す。"""
        if type(height) is not int or not 1 <= height <= self.max_height:
            raise ValueError('壁の高さが範囲外です')
        columns = {(x,y) for x,y,_ in self.blocks}
        for x,y in columns:
            top, material = self.top_block(x,y)
            for key in list(self.blocks):
                if key[:2] != (x,y):
                    continue
                z = key[2]
                h = self.block_heights.get(key, 1)
                if z >= height:
                    self.blocks.pop(key)
                    self.block_heights.pop(key, None)
                    self.wall_surfaces = {face: texture for face, texture in self.wall_surfaces.items() if face[1:] != key}
                elif z+h > height:
                    self.block_heights[key] = height-z
            while self.column_height(x,y) < height:
                remaining = height-self.column_height(x,y)
                self.add_block_on_top(x,y,material,1 if remaining >= 1 else 0.5)
        self.wall_height = height

    def paint_wall_area(self, first, last, material):
        """矩形の各マスに、共通の高さの壁を作る。"""
        x0, x1 = sorted((first[0], last[0]))
        y0, y1 = sorted((first[1], last[1]))
        if not (0 <= x0 <= x1 < self.size and 0 <= y0 <= y1 < self.depth):
            raise ValueError('壁の範囲が建物の外です')
        for y in range(y0, y1+1):
            for x in range(x0, x1+1):
                value = material() if callable(material) else material
                for key in [key for key in self.blocks if key[:2] == (x,y)]:
                    self.blocks.pop(key)
                    self.block_heights.pop(key, None)
                    self.wall_surfaces = {face: texture for face, texture in self.wall_surfaces.items() if face[1:] != key}
                for z in range(self.wall_height):
                    self.set_block(x, y, z, value)
                for z in range(self.wall_height, self.max_height):
                    self.blocks.pop((x,y,z), None)

    def clear_area(self, first, last):
        """指定矩形内のブロックを全ての高さから削除する。"""
        x0, x1 = sorted((first[0], last[0]))
        y0, y1 = sorted((first[1], last[1]))
        if not (0 <= x0 <= x1 < self.size and 0 <= y0 <= y1 < self.depth):
            raise ValueError('選択範囲が建物の外です')
        self.blocks = {position: material for position, material in self.blocks.items()
                       if not (x0 <= position[0] <= x1 and y0 <= position[1] <= y1)}
        self.block_heights = {key: height for key, height in self.block_heights.items() if key in self.blocks}
        self.wall_surfaces = {face: texture for face, texture in self.wall_surfaces.items() if face[1:] in self.blocks}

    def add_area_on_top(self, first, last, material, height=1):
        """全マスに積める場合だけ、選択範囲へ一段ずつ追加する。"""
        x0, x1 = sorted((first[0], last[0]))
        y0, y1 = sorted((first[1], last[1]))
        if not (0 <= x0 <= x1 < self.size and 0 <= y0 <= y1 < self.depth):
            raise ValueError('選択範囲が建物の外です')
        if not callable(material) and material not in self.materials and not (
                isinstance(material, str) and material.startswith('texture:')
                and self.has_texture(material.removeprefix('texture:'))):
            raise ValueError('テクスチャを選んでください')
        cells = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
        if any(self.column_height(x, y) + height > self.max_height for x, y in cells):
            raise ValueError('高さの上限のマスがあるため積めません')
        values = [material() if callable(material) else material for _ in cells]
        for (x, y), value in zip(cells, values):
            self.add_block_on_top(x, y, value, height)

    def remove_area_top(self, first, last):
        """選択範囲の各マスで最上段だけを削除する。"""
        x0, x1 = sorted((first[0], last[0]))
        y0, y1 = sorted((first[1], last[1]))
        if not (0 <= x0 <= x1 < self.size and 0 <= y0 <= y1 < self.depth):
            raise ValueError('選択範囲が建物の外です')
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.remove_top_block(x, y)

    def resize(self, size, depth=None):
        """範囲外にブロックが残る縮小を拒否し、幅と奥行きを変更する。"""
        depth = size if depth is None else depth
        if not 1 <= size <= self.max_size or not 1 <= depth <= self.max_size:
            return False
        if any(x >= size or y >= depth for x, y, _ in (*self.blocks, *self.garden_blocks)):
            return False
        if any(item['x1'] >= size or item['y1'] >= depth for item in self.chimneys):
            return False
        self.size, self.depth = size, depth
        return True

    def roof_geometry(self):
        """最高段のブロックが占める範囲を屋根の基準にする。"""
        if not self.blocks or not self.roof_enabled:
            return None
        highest = max(z+self.block_heights.get((x,y,z), 1) for x,y,z in self.blocks)
        positions = [(x,y) for x,y,z in self.blocks if z+self.block_heights.get((x,y,z), 1) == highest]
        xs, ys = zip(*positions)
        return min(xs), min(ys), max(xs) + 1, max(ys) + 1, highest

    def l_roof_sections(self):
        """ブロックの位置・高さが変わったときだけ屋根区画を計算する。"""
        signature = (self.roof_enabled, frozenset(self.blocks), frozenset(self.block_heights.items()))
        if signature != getattr(self, '_l_roof_signature', None):
            self._l_roof_signature = signature
            self._l_roof_cache = self._compute_l_roof_sections()
        return self._l_roof_cache

    def _compute_l_roof_sections(self):
        """閉じた外壁の行幅から、交差する２つの矩形屋根を検出する。"""
        if not self.roof_enabled or not self.blocks:
            return ()
        rows = {}
        highest = max(z+self.block_heights.get((x,y,z), 1) for x,y,z in self.blocks)
        for x, y, z in self.blocks:
            if z+self.block_heights.get((x,y,z), 1) == highest:
                rows.setdefault(y, set()).add(x)
        if len(rows) < 2 or sorted(rows) != list(range(min(rows), max(rows)+1)):
            return ()
        spans = {y: (min(xs), max(xs)+1) for y, xs in rows.items()}
        if len(set(spans.values())) == 1:
            return ()
        rectangles = set()
        for y0 in sorted(spans):
            left, right = spans[y0]
            for y1 in range(y0, max(spans)+1):
                left = max(left, spans[y1][0])
                right = min(right, spans[y1][1])
                if right <= left:
                    break
                rectangles.add((left, y0, right, y1+1))
        maximal = [rect for rect in rectangles if not any(
            rect != other and other[0] <= rect[0] and other[1] <= rect[1]
            and other[2] >= rect[2] and other[3] >= rect[3] for other in rectangles)]
        if len(maximal) != 2:
            return ()
        a, b = maximal
        if not (max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])):
            return ()
        return tuple(sorted(maximal))

    def l_roof_height(self, x, y, sections, margin=0):
        """交差する切妻屋根の上側を取り、接合部の標高と採光側を返す。"""
        z = self.roof_geometry()[4]
        candidates = []
        covering = [section for section in sections if section[0]-margin <= x <= section[2]+margin
                    and section[1]-margin <= y <= section[3]+margin]
        for left, top, right, bottom in covering or sections:
            along_y = (bottom-top > right-left or
                       (bottom-top == right-left and self.roof_axis == 'y'))
            cross = x if along_y else y
            low, high = (left, right) if along_y else (top, bottom)
            center, half = (low+high)/2, (high-low)/2
            candidates.append((z+self.roof_rise-self.roof_rise*abs(cross-center)/half, cross >= center))
        return max(candidates, key=lambda entry: entry[0])

    def place_chimney(self, first, last, texture):
        """平面図の矩形を煙突として記録する。"""
        x0, x1 = sorted((first[0], last[0]))
        y0, y1 = sorted((first[1], last[1]))
        if not (0 <= x0 <= x1 < self.size and 0 <= y0 <= y1 < self.depth):
            raise ValueError('煙突の範囲が建物の外です')
        roof = self.roof_geometry()
        if roof is None or not (roof[0] <= x0 <= x1 < roof[2] and roof[1] <= y0 <= y1 < roof[3]):
            raise ValueError('煙突は屋根の範囲に配置してください')
        if not self.has_texture(texture):
            raise ValueError('煙突のテクスチャを選んでください')
        self.chimneys.append({'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1,
                              'texture': texture, 'height': self.chimney_height})

    def chimney_rectangles(self):
        """同じ高さ・素材で隣接する煙突を描画用の矩形にまとめる。"""
        areas = {}
        for item in self.chimneys:
            cells = areas.setdefault((item['texture'], item['height']), set())
            cells.update((x, y) for y in range(item['y0'], item['y1']+1)
                         for x in range(item['x0'], item['x1']+1))
        rectangles = []
        for (texture, height), cells in areas.items():
            while cells:
                x0, y0 = min(cells, key=lambda cell: (cell[1], cell[0]))
                x1 = x0
                while (x1+1, y0) in cells:
                    x1 += 1
                y1 = y0
                while all((x, y1+1) in cells for x in range(x0, x1+1)):
                    y1 += 1
                cells.difference_update((x, y) for y in range(y0, y1+1) for x in range(x0, x1+1))
                rectangles.append({'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1,
                                   'texture': texture, 'height': height})
        return sorted(rectangles, key=lambda item: (item['x0']+item['y0'], item['y0'], item['x0']))

    def half_segments(self):
        """ブロックを描画・面判定用の高さ0.5の区間に展開する。"""
        signature = (frozenset(self.blocks.items()), frozenset(self.block_heights.items()))
        if signature != getattr(self, '_segments_signature', None):
            self._segments_signature = signature
            self._segments_cache = {(x,y,z+i*0.5): material
                                    for (x,y,z), material in self.blocks.items()
                                    for i in range(round(self.block_heights.get((x,y,z), 1)*2))}
        return self._segments_cache

    def overlay_faces(self):
        """表示できる面を形状別に列挙し、L字の各面には独立したIDを付ける。"""
        sections = self.l_roof_sections()
        if not sections:
            return [('wall_south', '壁・南'), ('wall_east', '壁・東'),
                    ('roof_left', '屋根・左'), ('roof_right', '屋根・右'), ('gable', '三角壁')]
        faces = []
        segments = self.half_segments()
        for side in ('south', 'east'):
            planes = sorted({(y+1 if side == 'south' else x+1) for x,y,z in segments
                             if ((x,y+1,z) if side == 'south' else (x+1,y,z)) not in segments})
            faces.extend((f'wall_{side}_{plane}', f"壁・{'南' if side == 'south' else '東'} {plane}") for plane in planes)
        for i in range(len(sections)):
            faces.extend([(f'roof_section_{i}_0', f'屋根{i+1}・左'),
                          (f'roof_section_{i}_1', f'屋根{i+1}・右'),
                          (f'gable_section_{i}', f'三角壁{i+1}')])
        return faces

    def wall_face_span(self, surface):
        """壁面の実際の左右端を返す。接して見えないブロックは除く。"""
        parts = surface.split('_')
        south = parts[1] == 'south'
        plane = int(parts[2]) if len(parts) == 3 else max(
            (y+1 if south else x+1) for x,y,_ in self.blocks)
        segments = self.half_segments()
        positions = [(x if south else y) for x,y,z in segments
                     if (y+1 if south else x+1) == plane
                     and ((x,y+1,z) if south else (x+1,y,z)) not in segments]
        return (min(positions), max(positions)+1) if positions else None

    def overlay_texture_at(self, surface, cell):
        """面固有の装飾を優先し、旧形式の装飾も対応する面に表示する。"""
        key = self.overlay_cell_key(surface, cell)
        if key in self.overlays:
            return self.overlays[key]
        if surface in ('wall_south', 'wall_east'):
            south = surface == 'wall_south'
            outer = max((y+1 if south else x+1) for x,y,_ in self.blocks)
            return self.overlays.get((f'{surface}_{outer}', key[1], key[2]))
        if surface.startswith(('wall_south_', 'wall_east_')):
            south = surface.startswith('wall_south_')
            plane = int(surface.rsplit('_', 1)[1])
            outer = max((y+1 if south else x+1) for x,y,_ in self.blocks)
            if plane == outer:
                return self.overlays.get(('wall_south' if south else 'wall_east', key[1], key[2]))
        if surface.startswith('gable_section_'):
            return self.overlays.get(('gable', key[1], key[2]))
        if surface.startswith('roof_section_'):
            _, _, section_no, high_no = surface.split('_')
            left, top, right, bottom = self.l_roof_sections()[int(section_no)]
            unit = self.overlay_subdivisions
            along_y = bottom-top > right-left or (bottom-top == right-left and self.roof_axis == 'y')
            high = bool(int(high_no))
            x = (left + (right-left)/2*high if along_y else left) + cell[0]/unit
            y = (top if along_y else top + (bottom-top)/2*high) + cell[1]/unit
            x0,y0,x1,y1,_ = self.roof_geometry()
            midpoint = (x0+x1)/2 if self.roof_axis == 'y' else (y0+y1)/2
            cross = x if self.roof_axis == 'y' else y
            legacy = 'roof_right' if cross >= midpoint else 'roof_left'
            origin_x = midpoint if self.roof_axis == 'y' and legacy == 'roof_right' else x0
            origin_y = midpoint if self.roof_axis == 'x' and legacy == 'roof_right' else y0
            return self.overlays.get((legacy, round((x-origin_x)*unit), round((y-origin_y)*unit)))
        return None

    def overlay_bounds(self, surface):
        """選んだ壁・屋根面の半マス方眼の寸法を返す。"""
        if not self.blocks:
            return None
        xs, ys, zs = zip(*self.blocks)
        x0, y0, x1, y1 = min(xs), min(ys), max(xs)+1, max(ys)+1
        unit = self.overlay_subdivisions
        height = max(z+self.block_heights.get((x,y,z), 1) for x,y,z in self.blocks)
        if surface.startswith(('wall_south_', 'wall_east_')):
            span = self.wall_face_span(surface)
            return ((span[1]-span[0])*unit, round(height*unit)) if span else None
        if surface.startswith(('roof_section_', 'gable_section_')):
            parts = surface.split('_')
            sections = self.l_roof_sections()
            index = int(parts[2])
            if index >= len(sections):
                return None
            left, top, right, bottom = sections[index]
            along_y = bottom-top > right-left or (bottom-top == right-left and self.roof_axis == 'y')
            if surface.startswith('gable_'):
                return ((right-left if along_y else bottom-top)*unit, self.roof_rise*unit)
            return (((right-left)*unit//2, (bottom-top)*unit) if along_y
                    else ((right-left)*unit, (bottom-top)*unit//2))
        if surface == 'wall_south':
            return ((x1 - x0) * unit, round(height * unit))
        if surface == 'wall_east':
            return ((y1 - y0) * unit, round(height * unit))
        if surface not in ('roof_left', 'roof_right', 'gable'):
            raise ValueError('不明なオーバーレイ面です')
        roof = self.roof_geometry()
        if roof is None:
            return None
        x0, y0, x1, y1, _ = roof
        if surface == 'gable':
            width = (x1 - x0) if self.roof_axis == 'y' else (y1 - y0)
            return (width * unit, self.roof_rise * unit)
        if self.roof_axis == 'y':
            return ((x1 - x0) * unit // 2, (y1 - y0) * unit)
        return ((x1 - x0) * unit, (y1 - y0) * unit // 2)

    def paint_overlay_line(self, surface, start, end, texture, *, cell_size=1, area=False):
        """半マス・1マスの画像を、線または矩形の範囲に繰り返す。"""
        bounds = self.overlay_bounds(surface)
        example = texture() if callable(texture) else texture
        if bounds is None or not self.has_texture(example):
            raise ValueError('建物とテクスチャを用意してください')
        if cell_size not in (1, self.overlay_subdivisions):
            raise ValueError('装飾のマス幅が不正です')
        columns, rows = (math.ceil(n / cell_size) for n in bounds)
        if any(not (0 <= p[0] < columns and 0 <= p[1] < rows) for p in (start, end)):
            raise ValueError('線が面の範囲外です')
        if area:
            x0, x1 = sorted((start[0], end[0]))
            y0, y1 = sorted((start[1], end[1]))
            selection = ((x, y) for y in range(y0, y1+1) for x in range(x0, x1+1))
        else:
            selection = LineDecoration.cells(start, end)
        groups = [[(x * cell_size + dx, y * cell_size + dy, dx, dy)
                   for dy in range(cell_size) for dx in range(cell_size)
                   if x * cell_size + dx < bounds[0] and y * cell_size + dy < bounds[1]
                   and (not surface.startswith('gable') or self.gable_cell_visible(x * cell_size + dx, y * cell_size + dy, surface))]
                  for x, y in selection]
        for index, group in enumerate(groups):
            chosen = example if index == 0 else texture() if callable(texture) else texture
            for x, y, dx, dy in group:
                key = self.overlay_cell_key(surface, (x, y))
                self.overlays[key] = chosen
                if cell_size == 1:
                    self.overlay_crops.pop(key, None)
                else:
                    self.overlay_crops[key] = (dx, dy)

    def place_exterior(self, surface, start, end, texture):
        """壁・三角壁・屋根の範囲に画像を１枚配置する。"""
        if not surface.startswith(('wall_south', 'wall_east', 'gable', 'roof_left', 'roof_right', 'roof_section_')):
            raise ValueError('画像を貼る面を選んでください')
        bounds = self.overlay_bounds(surface)
        name, _ = split_texture_ref(texture)
        if not self.has_texture(texture):
            raise ValueError('エクステリア画像を選んでください')
        if bounds is None or any(not (0 <= x < bounds[0] and 0 <= y < bounds[1]) for x,y in (start,end)):
            raise ValueError('装飾の範囲が壁の外です')
        x0,x1 = sorted((start[0],end[0]))
        y0,y1 = sorted((start[1],end[1]))
        if surface.startswith('roof_'):
            self.exteriors.append(ExteriorDecoration(texture, surface, x0, y0, x1, y1))
            return
        if surface.startswith('gable'):
            if not any(self.gable_cell_visible(x, y, surface)
                       for x in range(x0,x1+1) for y in range(y0,y1+1)):
                raise ValueError('三角壁のある範囲を選んでください')
            self.exteriors.append(ExteriorDecoration(texture, surface, x0, y0, x1, y1))
            return
        a, b = self.overlay_cell_key(surface, start), self.overlay_cell_key(surface, end)
        u0,u1 = sorted((a[1],b[1]))
        v0,v1 = sorted((a[2],b[2]))
        unit = self.overlay_subdivisions
        south = surface.startswith('wall_south')
        parts = surface.split('_')
        plane = int(parts[2]) if len(parts) == 3 else max((y+1 if south else x+1) for x,y,_ in self.blocks)
        for u in range(u0,u1+1):
            for v in range(v0,v1+1):
                x,y,z = ((u//unit,plane-1,(v+0.5)/unit) if south else (plane-1,u//unit,(v+0.5)/unit))
                neighbor = (x,y+1,z) if south else (x+1,y,z)
                if self.material_at(x,y,z) is None or self.material_at(*neighbor) is not None:
                    raise ValueError('壁のある範囲を選んでください')
        self.exteriors.append(ExteriorDecoration(texture, surface, u0, v0, u1, v1))

    def exterior_matches(self, item, surface):
        """旧形式の外壁面も、対応するL字の外周面として扱う。"""
        if item.surface == surface:
            return True
        for base in ('wall_south', 'wall_east'):
            if ((item.surface == base and surface.startswith(base+'_')) or
                    (surface == base and item.surface.startswith(base+'_'))):
                outer = max((y+1 if base == 'wall_south' else x+1) for x,y,_ in self.blocks)
                return (surface if item.surface == base else item.surface) == f'{base}_{outer}'
        return False

    def erase_exterior(self, surface, cell):
        """選択マスに重なる最後の画像装飾を取り除く。"""
        _, u, v = self.overlay_cell_key(surface, cell)
        for index in range(len(self.exteriors)-1, -1, -1):
            item = self.exteriors[index]
            if self.exterior_matches(item, surface) and item.u0 <= u <= item.u1 and item.v0 <= v <= item.v1:
                self.exteriors.pop(index)
                return True
        return False

    def gable_cell_visible(self, u, v, surface='gable'):
        bounds = self.overlay_bounds(surface)
        if bounds is None:
            return False
        columns, rows = bounds
        center = columns / 2
        nearest = max(u, min(u + 1, center))
        peak = rows * (1 - abs(nearest - center) / center)
        return rows - (v + 1) < peak

    def overlay_cell_key(self, surface, cell):
        """壁の装飾は高さとワールド座標に固定し、増築してもずらさない。"""
        u, v = cell
        if surface.startswith(('wall_south', 'wall_east')):
            _, rows = self.overlay_bounds(surface)
            origin = (self.wall_face_span(surface)[0] if surface.count('_') == 2 else
                      min(x if surface.startswith('wall_south') else y for x, y, _ in self.blocks))
            return surface, origin * self.overlay_subdivisions + u, rows - 1 - v
        return surface, u, v

    def erase_overlay(self, surface, cell):
        if self.overlay_bounds(surface) is not None:
            key = self.overlay_cell_key(surface, cell)
            self.overlays.pop(key, None)
            self.overlay_crops.pop(key, None)
            if surface.startswith(('wall_south_', 'wall_east_')):
                south = surface.startswith('wall_south_')
                outer = max((y+1 if south else x+1) for x,y,_ in self.blocks)
                if int(surface.rsplit('_', 1)[1]) == outer:
                    self.overlays.pop(('wall_south' if south else 'wall_east', key[1], key[2]), None)
                    self.overlay_crops.pop(('wall_south' if south else 'wall_east', key[1], key[2]), None)

    def set_recess_area(self, surface, start, end, enabled=True, depth=None):
        """壁面の選択範囲を指定した深さだけ削る。"""
        if surface not in ('wall_south', 'wall_east', 'gable'):
            raise ValueError('削る操作は壁面または三角壁を選んでください')
        bounds = self.overlay_bounds(surface)
        if bounds is None or any(not (0 <= p[0] < bounds[0] and 0 <= p[1] < bounds[1]) for p in (start, end)):
            raise ValueError('削る範囲が壁の外です')
        depth = self.recess_depth if depth is None else depth
        if enabled and depth not in self.recess_depth_options:
            raise ValueError('削る深さが不正です')
        x0, y0 = start
        x1, y1 = end
        cells = ((x, y) for y in range(min(y0, y1), max(y0, y1) + 1)
                 for x in range(min(x0, x1), max(x0, x1) + 1))
        for cell in cells:
            if surface == 'gable' and not self.gable_cell_visible(*cell):
                continue
            key = self.overlay_cell_key(surface, cell)
            if enabled:
                self.recessed[key] = depth
            else:
                self.recessed.pop(key, None)

    def recess_at(self, surface, u, v):
        """面固有の装飾から対応する削り深さを取得する。"""
        key = (surface, u, v)
        if key in self.recessed:
            return self.recessed[key]
        if surface.startswith(('wall_south_', 'wall_east_')) and self.blocks:
            south = surface.startswith('wall_south_')
            outer = max((y + 1 if south else x + 1) for x, y, _ in self.blocks)
            if int(surface.rsplit('_', 1)[1]) == outer:
                return self.recessed.get(('wall_south' if south else 'wall_east', u, v), 0)
        if surface.startswith('gable_section_'):
            return self.recessed.get(('gable', u, v), 0)
        return 0

    def to_data(self):
        return {'size': self.size, 'depth': self.depth, 'roof_enabled': self.roof_enabled, 'roof_axis': self.roof_axis,
                'roof_texture': self.roof_texture,
                'roof_texture_rotation': self.roof_texture_rotation,
                'wall_texture': self.wall_texture,
                'wall_texture_rotation': self.wall_texture_rotation,
                'wall_top_texture_rotation': self.wall_top_texture_rotation,
                'wall_surfaces': [{'side': side, 'x': x, 'y': y, 'z': z, 'texture': texture}
                                  for (side, x, y, z), texture in sorted(self.wall_surfaces.items())
                                  if (x, y, z) in self.blocks],
                'fascia_texture': self.fascia_texture,
                'wall_edge_texture': self.wall_edge_texture,
                'roof_thickness': self.roof_thickness,
                'gable_texture': self.gable_texture,
                'floor_texture': self.floor_texture,
                'floor_texture_rotation': self.floor_texture_rotation,
                'ridge_texture': self.ridge_texture,
                'ridge_height': self.ridge_height,
                'roof_overhang': self.roof_overhang,
                'roof_rise': self.roof_rise,
                'wall_height': self.wall_height,
                'overlays': [dict({'surface': surface, 'u': u, 'v': v, 'texture': texture},
                                  **({'crop': list(self.overlay_crops[surface, u, v])}
                                     if (surface, u, v) in self.overlay_crops else {}))
                             for (surface, u, v), texture in sorted(self.overlays.items())],
                'exteriors': [item.to_data() for item in self.exteriors],
                'recess_depth': self.recess_depth,
                'sunlight': dict(self.sunlight),
                'sunlight_direction': 'southeast',
                'chimney_height': self.chimney_height,
                'chimneys': [dict(chimney) for chimney in self.chimneys],
                'recessed': [{'surface': surface, 'u': u, 'v': v, 'depth': depth}
                             for (surface, u, v), depth in sorted(self.recessed.items())],
                'blocks': [dict({'x': x, 'y': y, 'z': z},
                                **({'height': self.block_heights[(x,y,z)]} if (x,y,z) in self.block_heights else {}))
                           for (x, y, z), material in sorted(self.blocks.items())],
                'garden_blocks': [dict({'x': x, 'y': y, 'z': z, 'material': material},
                                       **({'height': self.garden_heights[(x,y,z)]} if (x,y,z) in self.garden_heights else {}))
                                  for (x,y,z), material in sorted(self.garden_blocks.items())]}

    def garden_model(self):
        """庭専用のブロック配列で既存の積み上げ処理を使う。"""
        return replace(self, blocks=self.garden_blocks, block_heights=self.garden_heights, wall_surfaces={})

    def load_data(self, data):
        size, rise = data['size'], data['roof_rise']
        map_depth = data.get('depth', size)
        if (type(size) is not int or not 1 <= size <= self.max_size
                or type(map_depth) is not int or not 1 <= map_depth <= self.max_size
                or type(rise) is not int or not 1 <= rise <= self.max_roof_rise
                or type(data['roof_enabled']) is not bool or data['roof_axis'] not in ('x', 'y')):
            raise ValueError('建物サイズまたは屋根設定が不正です')
        candidate = BuildingModel(size, self.max_height, self.max_size, rise,
                                  self.max_roof_rise, self.materials,
                                  depth=map_depth,
                                  wall_geometry_material=self.wall_geometry_material,
                                  roof_overhang=self.roof_overhang, overhang_options=self.overhang_options,
                                  overlay_subdivisions=self.overlay_subdivisions,
                                  recess_depth=self.recess_depth, recess_depth_options=self.recess_depth_options)
        overhang = data.get('roof_overhang', self.roof_overhang)
        if overhang not in self.overhang_options:
            raise ValueError('軒の長さが不正です')
        roof_texture = data.get('roof_texture')
        if roof_texture is not None and not self.has_texture(roof_texture):
            raise ValueError('屋根のテクスチャが見つかりません')
        roof_texture_rotation = data.get('roof_texture_rotation', 0)
        if type(roof_texture_rotation) is not int or roof_texture_rotation not in (0,90,180,270):
            raise ValueError('屋根テクスチャの回転が不正です')
        rotations = {}
        for key in ('wall_texture_rotation', 'wall_top_texture_rotation', 'floor_texture_rotation'):
            value = data.get(key, 0)
            if type(value) is not int or value not in (0, 90, 180, 270):
                raise ValueError(f'{key}: テクスチャの回転が不正です')
            rotations[key] = value
        wall_texture = data.get('wall_texture')
        if wall_texture is not None and not self.has_texture(wall_texture):
            raise ValueError('壁のテクスチャが見つかりません')
        fascia_texture = data.get('fascia_texture')
        if fascia_texture is not None and not self.has_texture(fascia_texture):
            raise ValueError('屋根の厚みのテクスチャが見つかりません')
        wall_edge_texture = data.get('wall_edge_texture')
        if wall_edge_texture is not None and not self.has_texture(wall_edge_texture):
            raise ValueError('壁の切り口のテクスチャが見つかりません')
        roof_thickness = data.get('roof_thickness', self.roof_thickness_default)
        if roof_thickness not in self.roof_thickness_options:
            raise ValueError('屋根の厚さが不正です')
        gable_texture = data.get('gable_texture')
        if gable_texture is not None and not self.has_texture(gable_texture):
            raise ValueError('三角壁のテクスチャが見つかりません')
        floor_texture = data.get('floor_texture')
        if floor_texture is not None and not self.has_texture(floor_texture):
            raise ValueError('床のテクスチャが見つかりません')
        ridge_texture = data.get('ridge_texture')
        if ridge_texture is not None and not self.has_texture(ridge_texture):
            raise ValueError('棟のテクスチャが見つかりません')
        ridge_height = data.get('ridge_height', self.ridge_height)
        if ridge_height not in self.ridge_height_options:
            raise ValueError('棟の高さが不正です')
        for block in data['blocks']:
            x, y, z = (block[k] for k in ('x', 'y', 'z'))
            if type(x) is not int or type(y) is not int or type(z) not in (int,float) or (x, y, z) in candidate.blocks:
                raise ValueError('ブロックの座標が不正です')
            candidate.set_block(x, y, z, self.wall_geometry_material, block.get('height', 1))
        for entry in data.get('wall_surfaces', []):
            if not isinstance(entry, dict):
                raise ValueError('壁面素材の設定が不正です')
            side, x, y, z, texture = (entry.get(key) for key in ('side', 'x', 'y', 'z', 'texture'))
            if (side not in ('south', 'east') or type(x) is not int or type(y) is not int
                    or type(z) not in (int, float) or (x, y, z) not in candidate.blocks
                    or not self.has_texture(texture) or (side, x, y, z) in candidate.wall_surfaces):
                raise ValueError('壁面素材の設定が不正です')
            candidate.wall_surfaces[side, x, y, z] = texture
        garden = candidate.garden_model()
        for block in data.get('garden_blocks', []):
            x, y, z, material = (block[k] for k in ('x', 'y', 'z', 'material'))
            if type(x) is not int or type(y) is not int or type(z) not in (int, float) or (x, y, z) in garden.blocks:
                raise ValueError('庭のブロック座標が不正です')
            garden.set_block(x, y, z, material, block.get('height', 1))
        wall_height = data.get('wall_height', math.ceil(max((candidate.column_height(x,y) for x,y,_ in candidate.blocks), default=self.wall_height)))
        if type(wall_height) is not int or not 1 <= wall_height <= self.max_height:
            raise ValueError('壁の高さが不正です')
        for overlay in data.get('overlays', []):
            surface, u, v, texture = (overlay[key] for key in ('surface', 'u', 'v', 'texture'))
            if ((surface not in ('wall_south', 'wall_east', 'roof_left', 'roof_right', 'gable') and not (isinstance(surface, str) and re.fullmatch(r'(?:wall_(?:south|east)_\d+|roof_section_[01]_[01]|gable_section_[01])', surface)))
                    or type(u) is not int or type(v) is not int
                    or not (0 <= u < self.max_size * self.overlay_subdivisions)
                    or not (0 <= v < max(self.max_size, self.max_height) * self.overlay_subdivisions)
                    or not self.has_texture(texture)
                    or (surface, u, v) in candidate.overlays):
                raise ValueError('オーバーレイの設定が不正です')
            candidate.overlays[surface, u, v] = texture
            crop = overlay.get('crop')
            if crop is not None:
                if (not isinstance(crop, list) or len(crop) != 2
                        or any(type(value) is not int or value not in (0, 1) for value in crop)):
                    raise ValueError('オーバーレイの切り取り位置が不正です')
                candidate.overlay_crops[surface, u, v] = tuple(crop)
        for entry in data.get('exteriors', []):
            texture, surface = entry['texture'], entry['surface']
            coords = [entry[key] for key in ('u0', 'v0', 'u1', 'v1')]
            if (not isinstance(surface, str) or not re.fullmatch(r'(?:wall_(?:south|east)(?:_\d+)?|gable(?:_section_[01])?|roof_(?:left|right|section_[01]_[01]))', surface)
                    or any(type(value) is not int for value in coords)
                    or not (0 <= coords[0] <= coords[2] < self.max_size*self.overlay_subdivisions)
                    or not (0 <= coords[1] <= coords[3] < (max(self.max_size, self.max_height) if surface.startswith('roof_') else self.max_height)*self.overlay_subdivisions)
                    or not self.has_texture(texture)):
                raise ValueError('エクステリア装飾の設定が不正です')
            candidate.exteriors.append(ExteriorDecoration(texture, surface, *coords))
        for entry in data.get('recessed', []):
            surface, u, v = (entry[key] for key in ('surface', 'u', 'v'))
            depth = entry.get('depth', 0.5)  # 旧データの削り深さは半マス
            if (surface not in ('wall_south', 'wall_east', 'gable') or type(u) is not int or type(v) is not int
                    or not 0 <= u < self.max_size * self.overlay_subdivisions
                    or not 0 <= v < self.max_height * self.overlay_subdivisions
                    or depth not in self.recess_depth_options
                    or (surface, u, v) in candidate.recessed):
                raise ValueError('削った壁面の設定が不正です')
            candidate.recessed[surface, u, v] = depth
        selected_depth = data.get('recess_depth', self.recess_depth)
        if selected_depth not in self.recess_depth_options:
            raise ValueError('削る深さが不正です')
        chimney_height = data.get('chimney_height', self.chimney_height)
        if chimney_height not in self.chimney_height_options:
            raise ValueError('煙突の高さが不正です')
        chimneys = []
        for item in data.get('chimneys', []):
            x0, y0, x1, y1 = (item[key] for key in ('x0', 'y0', 'x1', 'y1'))
            if (any(type(v) is not int for v in (x0, y0, x1, y1))
                    or not (0 <= x0 <= x1 < size and 0 <= y0 <= y1 < map_depth)
                    or item['height'] not in self.chimney_height_options or not self.has_texture(item['texture'])):
                raise ValueError('煙突の設定が不正です')
            chimneys.append(dict(item))
        sunlight = data.get('sunlight', self.sunlight)
        if data.get('sunlight_direction') is None and sunlight == self.legacy_sunlight:
            sunlight = self.sunlight_defaults
        if (not isinstance(sunlight, dict) or set(sunlight) != set(self.sunlight)
                or any(type(value) is not int or not self.sunlight_bounds[0] <= value <= self.sunlight_bounds[1]
                       for value in sunlight.values())):
            raise ValueError('太陽光の設定が不正です')
        self.size, self.depth, self.roof_rise = size, map_depth, rise
        self.roof_enabled, self.roof_axis = data['roof_enabled'], data['roof_axis']
        self.roof_texture = roof_texture
        self.roof_texture_rotation = roof_texture_rotation
        self.wall_texture = wall_texture
        self.wall_texture_rotation = rotations['wall_texture_rotation']
        self.wall_top_texture_rotation = rotations['wall_top_texture_rotation']
        self.fascia_texture = fascia_texture
        self.wall_edge_texture = wall_edge_texture
        self.roof_thickness = roof_thickness
        self.gable_texture = gable_texture
        self.floor_texture = floor_texture
        self.floor_texture_rotation = rotations['floor_texture_rotation']
        self.ridge_texture = ridge_texture
        self.ridge_height = ridge_height
        self.roof_overhang = overhang
        self.blocks = candidate.blocks
        self.block_heights = candidate.block_heights
        self.wall_surfaces = candidate.wall_surfaces
        self.garden_blocks, self.garden_heights = garden.blocks, garden.block_heights
        self.wall_height = wall_height
        self.overlays = candidate.overlays
        self.overlay_crops = candidate.overlay_crops
        self.exteriors = candidate.exteriors
        self.recessed = candidate.recessed
        self.recess_depth = selected_depth
        self.sunlight = dict(sunlight)
        self.chimneys = chimneys
        self.chimney_height = chimney_height

    @classmethod
    def sample(cls, settings, textures=()):
        if settings['wall_geometry_material'] not in settings['materials']:
            raise ValueError('wall_geometry_material must name a configured material')
        model = cls(settings['grid_size'], settings['max_height'], settings['max_grid_size'],
                    settings['roof_rise'], settings['max_roof_rise'],
                    (*settings['materials'], *(f'texture:{name}' for name in textures)),
                    wall_geometry_material=settings['wall_geometry_material'],
                    wall_height=settings['initial_wall_height'],
                    roof_overhang=settings['roof']['overhang_tiles'],
                    roof_thickness=settings['roof']['thickness_tiles'],
                    roof_thickness_default=settings['roof']['thickness_tiles'],
                    roof_thickness_options=tuple(settings['roof']['thickness_options']),
                    overhang_options=tuple(settings['roof']['overhang_options']),
                    overlay_subdivisions=settings['overlay_subdivisions'],
                    recess_depth=settings['recess_depth'],
                    recess_depth_options=tuple(settings['recess_depth_options']),
                    sunlight={key: settings['sunlight'][key] for key in ('south', 'east', 'roof_bright', 'roof_dark')},
                    sunlight_defaults={key: settings['sunlight'][key] for key in ('south', 'east', 'roof_bright', 'roof_dark')},
                    legacy_sunlight=dict(settings['sunlight']['legacy_southwest_defaults']),
                    sunlight_bounds=(settings['sunlight']['min'], settings['sunlight']['max']),
                    ridge_height=settings['roof']['ridge']['height_tiles'],
                    ridge_height_options=tuple(settings['roof']['ridge']['height_options']),
                    chimney_height=settings['chimney_height'],
                    chimney_height_options=tuple(settings['chimney_height_options']))
        n = model.size
        for z in range(settings['initial_wall_height']):
            for y in range(n):
                for x in range(n):
                    if x in (0, n-1) or y in (0, n-1):
                        if y == n-1 and x == n//2 and z < 2:
                            continue
                        model.set_block(x, y, z, model.wall_geometry_material)
        return model


class BuildingPainter:
    """マス座標を村と同じ2:1の投影にして建物と屋根を描く。"""
    def __init__(self, settings, tile_width, tile_height):
        self.settings = settings
        self.tile_width, self.tile_height = tile_width, tile_height
        render = load_settings('renderer.yml')
        self.textures = TexturePalette(render['textures'], Path(__file__).resolve().parents[1] / 'game',
                                       render['texture_cache_size'], render['texture_frame_duration_ms'])

    def render(self, model, *, separate_layers=False):
        if not model.blocks:
            if not model.garden_blocks:
                raise ValueError('ブロックがありません')
            garden = replace(model, blocks=model.garden_blocks, block_heights=model.garden_heights,
                             garden_blocks={}, garden_heights={}, roof_enabled=False, wall_texture=None,
                             overlays={}, exteriors=[], recessed={}, chimneys=[])
            return self.render(garden, separate_layers=separate_layers)
        n, model_depth = model.size, model.depth
        roof_style = self.settings['roof']
        overhang = model.roof_overhang if model.roof_enabled else 0
        thickness = model.roof_thickness if model.roof_enabled else 0
        cap_style = self.settings['chimney_cap']
        canvas_overhang = max(overhang, cap_style['overhang_tiles'] if model.chimneys and model.roof_enabled else 0)
        w = max(256, math.ceil((((n + model_depth) / 2 + 2 * canvas_overhang) * self.tile_width + 2) / 64) * 64)
        top = max([z+model.block_heights.get((x,y,z), 1) for x,y,z in model.blocks]
                  + [z+model.garden_heights.get((x,y,z), 1) for x,y,z in model.garden_blocks])
        extra = model.roof_rise + max([model.ridge_height if model.ridge_texture else 0,
                                       *(item['height'] + cap_style['thickness_tiles'] for item in model.chimneys)]) if model.roof_enabled else 0
        h = max(256, math.ceil((((n + model_depth) / 2 + 2 * overhang + top + extra + thickness)
                               * self.tile_height + 4) / 64) * 64)
        surface = pygame.Surface((w, h), pygame.SRCALPHA)
        overlay_layer = pygame.Surface((w, h), pygame.SRCALPHA)
        roof_hit = pygame.Surface((w, h), pygame.SRCALPHA)
        face_pick = pygame.Surface((w, h), pygame.SRCALPHA)
        face_ids = [key for key, _ in model.overlay_faces()]
        l_sections = model.l_roof_sections()
        def pick_face(key, polygon):
            if key in face_ids:
                pygame.draw.polygon(face_pick, (face_ids.index(key)+1, 0, 0), polygon)
        front = (round(w / 2 + (n - model_depth) * self.tile_width / 4), h - 2)
        def lit(image, percent):
            if percent == 100:
                return image
            bounds = image.get_bounding_rect()
            if not bounds:
                return image
            crop = image.subsurface(bounds)
            pixels = Image.frombytes('RGBA', bounds.size, pygame.image.tobytes(crop, 'RGBA'))
            lut = [min(255, round(value * percent / 100)) for value in range(256)]
            pixels = pixels.point(lut * 3 + list(range(256)))
            result = pygame.Surface(image.get_size(), pygame.SRCALPHA)
            result.blit(pygame.image.frombytes(pixels.tobytes(), bounds.size, 'RGBA'), bounds.topleft)
            return result
        def lit_draw(percent, draw, *args):
            nonlocal surface
            if percent == 100:
                draw(*args)
                return
            destination = surface
            surface = pygame.Surface(destination.get_size(), pygame.SRCALPHA)
            try:
                draw(*args)
                if draw is wall_block:
                    x, y, z = args[:3]
                    corners = [point(x+dx, y+dy, z+dz)
                               for dx in (0, 1) for dy in (0, 1) for dz in (0, 1)]
                    left, right = min(p[0] for p in corners), max(p[0] for p in corners)
                    upper, lower = min(p[1] for p in corners), max(p[1] for p in corners)
                    margin = self.tile_width
                    bounds = pygame.Rect(left-margin, upper-margin,
                                         right-left+2*margin+1, lower-upper+2*margin+1).clip(surface.get_rect())
                    if bounds:
                        destination.blit(lit(surface.subsurface(bounds), percent), bounds.topleft)
                else:
                    result = lit(surface, percent)
                    bounds = result.get_bounding_rect()
                    if bounds:
                        destination.blit(result, bounds.topleft, bounds)
            finally:
                surface = destination
        def lit_texture(target, kind, texture, vertices, percent, crop=None):
            xs, ys = zip(*vertices)
            bounds = pygame.Rect(min(xs), min(ys), max(xs)-min(xs)+1, max(ys)-min(ys)+1)
            image = pygame.Surface(bounds.size, pygame.SRCALPHA)
            local = [(x-bounds.x,y-bounds.y) for x,y in vertices]
            if crop is None:
                LineDecoration(texture).project(self.textures, image, kind, local)
            else:
                a, b, _, d = (pygame.Vector2(p) for p in local)
                u, v = b - a, d - a
                origin = a - crop[0] * u - crop[1] * v
                reference = [origin, origin + 2*u, origin + 2*u + 2*v, origin + 2*v]
                self.textures.draw(image, kind, texture, reference, outline=local)
            target.blit(lit(image, percent), bounds.topleft)
        def point(x, y, z):
            return (round(front[0] + (x-y-n+model_depth) * self.tile_width/2),
                    round(front[1] + (x+y-n-model_depth)*self.tile_height/2-z*self.tile_height))
        def face(vertices, color, outline=True, texture=None, top=False, rotation=0):
            polygon = [point(*v) for v in vertices]
            pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), polygon)
            pygame.draw.polygon(surface, color, polygon)
            if texture is not None:
                ordered = polygon if top else [polygon[i] for i in (3, 2, 1, 0)]
                self.textures.draw(surface, 'fixed_floor' if top else 'fixed_wall', texture, ordered, rotation=rotation)
            if outline:
                pygame.draw.polygon(surface, self.settings['outline'], polygon, 1)
        def roof_tile(texture, vertices, clipped):
            """屋根の各マスに素材を投影する。"""
            if texture is not None and len(clipped) >= 3:
                self.textures.draw(surface, 'fixed_floor', texture,
                                   [point(*vertex) for vertex in vertices],
                                   outline=[point(*vertex) for vertex in clipped],
                                   rotation=model.roof_texture_rotation)
        def gable(triangle, rectangle, texture, color, roof_boundary, face_id='gable'):
            polygon = [point(*vertex) for vertex in triangle]
            pick_face(face_id, polygon)
            gable_layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            pygame.draw.polygon(gable_layer, color, polygon)
            if texture is not None:
                start, end, lower = rectangle[0], rectangle[1], rectangle[3]
                axis = 0 if start[0] != end[0] else 1
                for tile in range(math.floor(start[axis]), math.ceil(end[axis])):
                    for height in range(math.floor(lower[2]), math.ceil(start[2])):
                        def vertex(position, z):
                            xy = list(start[:2])
                            xy[axis] = position
                            return point(*xy, z)
                        quad = (vertex(tile, height+1), vertex(tile+1, height+1),
                                vertex(tile+1, height), vertex(tile, height))
                        self.textures.draw(gable_layer, 'fixed_wall', texture, quad, outline=polygon)
            start, end = rectangle[0], rectangle[1]
            axis = 0 if start[0] != end[0] else 1
            inward = 1 - axis
            step = 1 / model.overlay_subdivisions
            columns, rows = model.overlay_bounds(face_id)
            def vertex(position, height, depth=0):
                xy = list(start[:2])
                xy[axis] = position
                xy[inward] -= depth
                return (xy[0], xy[1], height)
            def cell_quad(left, top, depth=0):
                return (vertex(left, top, depth), vertex(left+step, top, depth),
                        vertex(left+step, top-step, depth), vertex(left, top-step, depth))
            cuts = {(u, v): depth for (side, u, v), depth in model.recessed.items()
                    if side == 'gable' and u < columns and v < rows and model.gable_cell_visible(u, v, face_id)}
            for (u, v), depth in cuts.items():
                left, top = start[axis] + u*step, start[2] - v*step
                pygame.draw.polygon(gable_layer, (0, 0, 0, 0),
                                    [point(*p) for p in cell_quad(left, top)])
            for (u, v), depth in cuts.items():
                left, top = start[axis] + u*step, start[2] - v*step
                patch = [point(*p) for p in cell_quad(left, top, depth)]
                pygame.draw.polygon(gable_layer, color, patch)
                if texture is not None:
                    tile = math.floor(left)
                    height = math.ceil(top)
                    whole = (vertex(tile, height, depth), vertex(tile+1, height, depth),
                             vertex(tile+1, height-1, depth), vertex(tile, height-1, depth))
                    self.textures.draw(gable_layer, 'fixed_wall', texture,
                                       [point(*p) for p in whole], outline=patch)
                for du, dv, edge in ((-1, 0, 'left'), (1, 0, 'right'),
                                     (0, -1, 'top'), (0, 1, 'bottom')):
                    neighbor = cuts.get((u+du, v+dv), 0)
                    if neighbor >= depth:
                        continue
                    if edge in ('left', 'right'):
                        pos = left + (step if edge == 'right' else 0)
                        reveal = (vertex(pos, top, neighbor), vertex(pos, top, depth),
                                  vertex(pos, top-step, depth), vertex(pos, top-step, neighbor))
                    else:
                        height = top - (step if edge == 'bottom' else 0)
                        reveal = (vertex(left, height, neighbor), vertex(left+step, height, neighbor),
                                  vertex(left+step, height, depth), vertex(left, height, depth))
                    shape = [point(*p) for p in reveal]
                    pygame.draw.polygon(gable_layer, color, shape)
                    reveal_texture = model.wall_edge_texture or model.overlays.get(('gable', u+du, v+dv), texture)
                    if reveal_texture is not None:
                        tile, upper = math.floor(left), math.ceil(top)
                        if du:
                            phase = pos - tile
                            reference = (vertex(pos, upper, -phase), vertex(pos, upper, 1-phase),
                                         vertex(pos, upper-1, 1-phase), vertex(pos, upper-1, -phase))
                        else:
                            phase = upper - height
                            reference = (vertex(tile, height, -phase), vertex(tile+1, height, -phase),
                                         vertex(tile+1, height, 1-phase), vertex(tile, height, 1-phase))
                        self.textures.draw(gable_layer, 'fixed_wall' if du else 'fixed_floor',
                                           reveal_texture, [point(*p) for p in reference], outline=shape)
                    shadow = self.settings['recess_shadow']
                    tint = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                    pygame.draw.polygon(tint, (*shadow['color'], shadow['alpha']), shape)
                    gable_layer.blit(tint, (0, 0))
            # 壁と三角壁の境界には輪郭線を重ねない。
            mask = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            pygame.draw.polygon(mask, 'white', polygon)
            gable_layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            mask.fill((0, 0, 0, 0))
            pygame.draw.polygon(mask, 'white', [point(*vertex) for vertex in roof_boundary])
            gable_layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            clear = pygame.mask.from_surface(gable_layer).to_surface(
                setcolor=(0, 0, 0, 255), unsetcolor=(0, 0, 0, 0))
            overlay_layer.blit(clear, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
            surface.blit(gable_layer, (0, 0))
            if any(side in ('gable', face_id) for side, _, _ in model.overlays):
                gable_overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                start, end = rectangle[0], rectangle[1]
                axis = 0 if start[0] != end[0] else 1
                columns, rows = model.overlay_bounds(face_id)
                step = 1 / model.overlay_subdivisions
                for (side, u, v), overlay_texture in model.overlays.items():
                    if side not in ('gable', face_id) or u >= columns or v >= rows:
                        continue
                    left = start[axis] + u * step
                    top = start[2] - v * step
                    depth = cuts.get((u, v), 0)
                    def overlay_vertex(position, height):
                        xy = list(start[:2])
                        xy[axis] = position
                        xy[inward] -= depth
                        return point(*xy, height)
                    quad = (overlay_vertex(left, top), overlay_vertex(left+step, top),
                            overlay_vertex(left+step, top-step), overlay_vertex(left, top-step))
                    lit_texture(gable_overlay, 'fixed_wall', overlay_texture, quad,
                                model.sunlight['south' if axis == 0 else 'east'], model.overlay_crops.get((side, u, v)))
                visible = pygame.mask.from_surface(gable_layer).to_surface(
                    setcolor=(255, 255, 255, 255), unsetcolor=(0, 0, 0, 0))
                gable_overlay.blit(visible, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                overlay_layer.blit(gable_overlay, (0, 0))
            for item in model.exteriors:
                if item.surface != face_id:
                    continue
                left = start[axis] + item.u0*step
                right = start[axis] + (item.u1+1)*step
                upper = start[2] - item.v0*step
                lower = start[2] - (item.v1+1)*step
                layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                cells_by_depth = {}
                for u in range(item.u0, item.u1+1):
                    for v in range(item.v0, item.v1+1):
                        if u < columns and v < rows and model.gable_cell_visible(u, v, face_id):
                            cells_by_depth.setdefault(cuts.get((u, v), 0), []).append((u, v))
                for depth, cells in sorted(cells_by_depth.items(), reverse=True):
                    vertices = (vertex(left,upper,depth), vertex(right,upper,depth),
                                vertex(right,lower,depth), vertex(left,lower,depth))
                    piece = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                    item.project(self.textures, piece, 'fixed_wall', [point(*p) for p in vertices])
                    mask = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                    for u, v in cells:
                        x = start[axis] + u*step
                        z = start[2] - v*step
                        pygame.draw.polygon(mask, 'white', [point(*p) for p in cell_quad(x, z, depth)])
                    piece.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                    layer.blit(piece, (0, 0))
                visible = pygame.mask.from_surface(gable_layer).to_surface(
                    setcolor=(255,255,255,255), unsetcolor=(0,0,0,0))
                layer.blit(visible, (0,0), special_flags=pygame.BLEND_RGBA_MULT)
                overlay_layer.blit(lit(layer, model.sunlight['south' if axis == 0 else 'east']), (0,0))

        def roof_surface(xa, xb, ya, yb, roof_z, color, texture, overlay_surface):
            """斜面の各マスを別々に投影し、端の半マスは切り取る。"""
            def quad(left, right, top, bottom):
                return [(left, top, roof_z(left, top)), (right, top, roof_z(right, top)),
                        (right, bottom, roof_z(right, bottom)), (left, bottom, roof_z(left, bottom))]
            outline = [point(*vertex) for vertex in quad(xa, xb, ya, yb)]
            pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), outline)
            pygame.draw.polygon(roof_hit, 'white', outline)
            pick_face(overlay_surface, outline)
            pygame.draw.polygon(surface, color, outline)
            if texture is not None:
                for tile_x in range(math.floor(xa), math.ceil(xb)):
                    for tile_y in range(math.floor(ya), math.ceil(yb)):
                        full = quad(tile_x, tile_x + 1, tile_y, tile_y + 1)
                        clipped = quad(max(xa, tile_x), min(xb, tile_x + 1),
                                       max(ya, tile_y), min(yb, tile_y + 1))
                        roof_tile(texture, full, clipped)
            gx0, gy0, gx1, gy1, _ = model.roof_geometry()
            if model.roof_axis == 'y':
                boundary = (gx0 + gx1) / 2
                left, right = (gx0, boundary) if overlay_surface == 'roof_left' else (boundary, gx1)
                top, bottom = gy0, gy1
            else:
                boundary = (gy0 + gy1) / 2
                top, bottom = (gy0, boundary) if overlay_surface == 'roof_left' else (boundary, gy1)
                left, right = gx0, gx1
            step = 1 / model.overlay_subdivisions
            for (side, u, v), overlay_texture in model.overlays.items():
                if side != overlay_surface:
                    continue
                x, y = left + u * step, top + v * step
                if x + step > right or y + step > bottom:
                    continue
                lit_texture(overlay_layer, 'fixed_floor', overlay_texture,
                            [point(*vertex) for vertex in quad(x, x+step, y, y+step)],
                            model.sunlight['roof_bright' if overlay_surface == 'roof_right' else 'roof_dark'],
                            model.overlay_crops.get((side, u, v)))
            for item in model.exteriors:
                if item.surface != overlay_surface:
                    continue
                image_left, image_right = left + item.u0 * step, left + (item.u1 + 1) * step
                image_top, image_bottom = top + item.v0 * step, top + (item.v1 + 1) * step
                layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                lit_texture(layer, 'fixed_floor', item.texture,
                            [point(*vertex) for vertex in quad(image_left, image_right, image_top, image_bottom)],
                            model.sunlight['roof_bright' if overlay_surface == 'roof_right' else 'roof_dark'])
                mask = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                pygame.draw.polygon(mask, 'white', [point(*vertex) for vertex in quad(left, right, top, bottom)])
                layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                overlay_layer.blit(layer, (0, 0))
            pygame.draw.polygon(surface, self.settings['outline'], outline, 1)
            pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), outline, 1)
        xs, ys, zs = zip(*model.blocks)
        wall_x0, wall_y0, wall_x1, wall_y1 = min(xs), min(ys), max(xs)+1, max(ys)+1
        wall_top = max(z+model.block_heights.get((x,y,z), 1) for x,y,z in model.blocks)
        floor_reveals = []

        def wall_block(x, y, z, side, color, texture, height=1, texture_base=None):
            """壁の選択された半マスだけを奥へ下げ、切り口を描く。"""
            unit = model.overlay_subdivisions
            step = 1 / unit
            origin = x if side == 'wall_south' else y
            z_base, z_cell = (math.floor(z) if texture_base is None else texture_base), round(z * unit)
            levels = round(height * unit)
            outer = y + 1 if side == 'wall_south' else x + 1
            is_outer = (outer == wall_y1 if side == 'wall_south' else outer == wall_x1)
            def quad(lo, hi, bottom, top, depth):
                if side == 'wall_south':
                    return ((lo,outer-depth,top),(hi,outer-depth,top),
                            (hi,outer-depth,bottom),(lo,outer-depth,bottom))
                return ((outer-depth,lo,top),(outer-depth,hi,top),
                        (outer-depth,hi,bottom),(outer-depth,lo,bottom))

            pick_face(f'{side}_{outer}' if l_sections else side,
                      [point(*vertex) for vertex in quad(origin, origin+1, z, z+height, 0)])

            def shaded_reveal(vertices, reference, kind, neighbor_u, neighbor_v):
                """残っている隣の面の素材を切り口に投影する。"""
                if kind == 'fixed_floor' and neighbor_v < 0 and model.floor_texture is not None:
                    floor_reveals.append((vertices, ((x,y,0),(x+1,y,0),(x+1,y+1,0),(x,y+1,0))))
                    return
                polygon = [point(*vertex) for vertex in vertices]
                position = ((neighbor_u//unit, y, neighbor_v//unit) if side == 'wall_south'
                            else (x, neighbor_u//unit, neighbor_v//unit))
                material = model.wall_material_at(position[0], position[1], (neighbor_v+0.5)/unit,
                                                  'south' if side == 'wall_south' else 'east')
                neighbor_color, neighbor_texture = color, texture
                if material is not None:
                    neighbor_texture = material.removeprefix('texture:') if material.startswith('texture:') else None
                    neighbor_color = self.settings['materials']['stone' if neighbor_texture else material][
                        'south' if side == 'wall_south' else 'east']
                neighbor_texture = (model.wall_edge_texture or
                                    model.overlays.get((side, neighbor_u, neighbor_v), neighbor_texture))
                face(vertices, neighbor_color, False)
                if neighbor_texture is not None:
                    self.textures.draw(surface, kind, neighbor_texture,
                                       [point(*vertex) for vertex in reference], outline=polygon,
                                       rotation=model.floor_texture_rotation if kind == 'fixed_floor'
                                       else model.wall_texture_rotation)
                bounds = pygame.Rect(min(px for px, _ in polygon), min(py for _, py in polygon),
                                     max(px for px, _ in polygon)-min(px for px, _ in polygon)+1,
                                     max(py for _, py in polygon)-min(py for _, py in polygon)+1)
                shadow = self.settings['recess_shadow']
                tint = pygame.Surface(bounds.size, pygame.SRCALPHA)
                pygame.draw.polygon(tint, (*shadow['color'], shadow['alpha']),
                                    [(px-bounds.x, py-bounds.y) for px, py in polygon])
                surface.blit(tint, bounds.topleft)
            keys = {(side, origin*unit+i, z_cell+j) for i in range(unit) for j in range(levels)} if is_outer else set()
            if not keys.intersection(model.recessed):
                vertices = quad(origin, origin+1, z, z+height, 0)
                if height == 1:
                    face(tuple(reversed(vertices)), color, False, texture=texture, rotation=model.wall_texture_rotation)
                else:
                    face(tuple(reversed(vertices)), color, False)
                    if texture is not None:
                        whole = [point(*v) for v in quad(origin, origin+1, z_base, z_base+1, 0)]
                        self.textures.draw(surface, 'fixed_wall', texture, whole,
                                           outline=[point(*v) for v in vertices], rotation=model.wall_texture_rotation)
                return
            for i in range(unit):
                for j in range(levels):
                    key = side, origin*unit+i, z_cell+j
                    depth = model.recessed.get(key, 0)
                    lo, bottom = origin+i*step, z+j*step
                    patch = [point(*v) for v in quad(lo, lo+step, bottom, bottom+step, depth)]
                    pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), patch)
                    pygame.draw.polygon(surface, color, patch)
                    if texture is not None:
                        whole = [point(*v) for v in quad(origin, origin+1, z_base, z_base+1, depth)]
                        self.textures.draw(surface, 'fixed_wall', texture, whole, outline=patch,
                                           rotation=model.wall_texture_rotation)
            for i in range(unit):
                for j in range(levels):
                    u, v = origin*unit+i, z_cell+j
                    if (side, u, v) not in model.recessed:
                        continue
                    depth = model.recessed[side, u, v]
                    lo, bottom = origin+i*step, z+j*step
                    for du, edge in ((-1, lo), (1, lo+step)):
                        neighbor_depth = model.recessed.get((side, u+du, v), 0)
                        if neighbor_depth >= depth:
                            continue
                        if side == 'wall_south':
                            reveal = ((edge,outer-neighbor_depth,bottom),(edge,outer-depth,bottom),
                                      (edge,outer-depth,bottom+step),(edge,outer-neighbor_depth,bottom+step))
                            reference = ((edge,outer,z_base+1),(edge,outer-1,z_base+1),
                                         (edge,outer-1,z_base),(edge,outer,z_base))
                        else:
                            reveal = ((outer-neighbor_depth,edge,bottom),(outer-depth,edge,bottom),
                                      (outer-depth,edge,bottom+step),(outer-neighbor_depth,edge,bottom+step))
                            reference = ((outer,edge,z_base+1),(outer-1,edge,z_base+1),
                                         (outer-1,edge,z_base),(outer,edge,z_base))
                        shaded_reveal(reveal, reference, 'fixed_wall', u+du, v)
                    for dv, edge in ((-1, bottom), (1, bottom+step)):
                        neighbor_depth = model.recessed.get((side, u, v+dv), 0)
                        if neighbor_depth >= depth:
                            continue
                        if side == 'wall_south':
                            reveal = ((lo,outer-neighbor_depth,edge),(lo+step,outer-neighbor_depth,edge),
                                      (lo+step,outer-depth,edge),(lo,outer-depth,edge))
                            reference = ((origin,outer,edge),(origin+1,outer,edge),
                                         (origin+1,outer-1,edge),(origin,outer-1,edge))
                        else:
                            reveal = ((outer-neighbor_depth,lo,edge),(outer-neighbor_depth,lo+step,edge),
                                      (outer-depth,lo+step,edge),(outer-depth,lo,edge))
                            reference = ((outer,origin,edge),(outer,origin+1,edge),
                                         (outer-1,origin+1,edge),(outer-1,origin,edge))
                        shaded_reveal(reveal, reference, 'fixed_floor', u, v+dv)

        roof = model.roof_geometry()
        l_sections = model.l_roof_sections()
        if roof is not None and not l_sections:
            x0, y0, x1, y1, z = roof
            rise = model.roof_rise
            ox0, ox1, oy0, oy1 = x0-overhang, x1+overhang, y0-overhang, y1+overhang
            underside = roof_style['underside']
            if model.roof_axis == 'y':
                mid = (x0+x1)/2
                eave = z - rise * overhang / ((x1-x0)/2)
                face(((ox0,oy0,eave),(mid,oy0,z+rise),(mid,oy1,z+rise),(ox0,oy1,eave)), underside)
                face(((mid,oy0,z+rise),(ox1,oy0,eave),(ox1,oy1,eave),(mid,oy1,z+rise)), underside)
            else:
                mid = (y0+y1)/2
                eave = z - rise * overhang / ((y1-y0)/2)
                face(((ox0,oy0,eave),(ox1,oy0,eave),(ox1,mid,z+rise),(ox0,mid,z+rise)), underside)
                face(((ox0,mid,z+rise),(ox1,mid,z+rise),(ox1,oy1,eave),(ox0,oy1,eave)), underside)
        if model.floor_texture is not None:
            for y in range(model_depth):
                for x in range(n):
                    vertices = ((x,y,0),(x+1,y,0),(x+1,y+1,0),(x,y+1,0))
                    face(vertices, (255, 255, 255), False, texture=model.floor_texture, top=True,
                         rotation=model.floor_texture_rotation)

        def draw_floor_reveals():
            for vertices, reference in floor_reveals:
                self.textures.draw(surface, 'fixed_floor', model.floor_texture,
                                   [point(*v) for v in reference], outline=[point(*v) for v in vertices],
                                   rotation=model.floor_texture_rotation)
            floor_reveals.clear()

        has_halves = bool(model.garden_blocks or model.block_heights) or any(z*2 != int(z)*2 for _,_,z in model.blocks)
        render_blocks = model.half_segments() if has_halves else model.blocks
        segment_height = 0.5 if has_halves else 1
        garden = model.garden_model()
        garden_segments = garden.half_segments()
        occupied = set(render_blocks) | set(garden_segments)
        blocks_to_draw = [(key, material, False) for key, material in render_blocks.items()]
        blocks_to_draw += [(key, material, True) for key, material in garden_segments.items()
                           if key not in render_blocks]
        for (x,y,z), material, is_garden in sorted(blocks_to_draw, key=lambda item: (item[0][0] + item[0][1], item[0][2])):
            texture = material.removeprefix('texture:') if material.startswith('texture:') else None
            colors = self.settings['materials']['stone' if texture else material]
            if is_garden:
                height = 0.5
                if (x+1,y,z) not in occupied:
                    face(((x+1,y,z),(x+1,y+1,z),(x+1,y+1,z+height),(x+1,y,z+height)), colors['east'], False, texture=texture)
                if (x,y+1,z) not in occupied:
                    face(((x,y+1,z),(x+1,y+1,z),(x+1,y+1,z+height),(x,y+1,z+height)), colors['south'], False, texture=texture)
                if (x,y,z+height) not in occupied:
                    face(((x,y,z+height),(x+1,y,z+height),(x+1,y+1,z+height),(x,y+1,z+height)), colors['top'], False, texture=texture, top=True)
                continue
            owner = model.block_at(x,y,z+segment_height/2) if has_halves else (x,y,z)
            east_material = model.wall_material_at(x, y, z + segment_height/2, 'east')
            south_material = model.wall_material_at(x, y, z + segment_height/2, 'south')
            east_texture = east_material.removeprefix('texture:') if east_material.startswith('texture:') else None
            south_texture = south_material.removeprefix('texture:') if south_material.startswith('texture:') else None
            source_base = (owner[2]-0.5 if model.block_heights.get(owner, 1) == 0.5 else owner[2])
            if (x+1,y,z) not in occupied:
                lit_draw(model.sunlight['east'], wall_block, x, y, z, 'wall_east', colors['east'], east_texture, segment_height, source_base)
                draw_floor_reveals()
            if (x,y+1,z) not in occupied:
                lit_draw(model.sunlight['south'], wall_block, x, y, z, 'wall_south', colors['south'], south_texture, segment_height, source_base)
                draw_floor_reveals()
            if (x,y,z+segment_height) not in occupied:
                top_z = z+segment_height
                vertices = ((x,y,top_z),(x+1,y,top_z),(x+1,y+1,top_z),(x,y+1,top_z))
                face(vertices, colors['top'], False, texture=model.wall_texture, top=True,
                     rotation=model.wall_top_texture_rotation)
                for index, (dx, dy) in enumerate(((0,-1),(1,0),(0,1),(-1,0))):
                    if (x+dx,y+dy,z) not in occupied:
                        pygame.draw.line(surface, self.settings['outline'],
                                         point(*vertices[index]), point(*vertices[(index + 1) % 4]), 1)
        step = 1 / model.overlay_subdivisions
        for (side, u, v), overlay_texture in model.overlays.items():
            if not side.startswith(('wall_south', 'wall_east')):
                continue
            is_south = side.startswith('wall_south')
            parts = side.split('_')
            wall_plane = int(parts[2]) if len(parts) == 3 else (wall_y1 if is_south else wall_x1)
            z = v * step
            if z >= wall_top:
                continue
            if is_south:
                x = u * step
                if (x < wall_x0 or x + step > wall_x1
                        or model.material_at(math.floor(x), wall_plane-1, z+step/2) is None
                        or model.material_at(math.floor(x), wall_plane, z+step/2) is not None):
                    continue
                plane = wall_plane - model.recess_at(side, u, v)
                vertices = ((x,plane,z+step),(x+step,plane,z+step),
                            (x+step,plane,z),(x,plane,z))
            else:
                y = u * step
                if (y < wall_y0 or y + step > wall_y1
                        or model.material_at(wall_plane-1, math.floor(y), z+step/2) is None
                        or model.material_at(wall_plane, math.floor(y), z+step/2) is not None):
                    continue
                plane = wall_plane - model.recess_at(side, u, v)
                vertices = ((plane,y,z+step),(plane,y+step,z+step),
                            (plane,y+step,z),(plane,y,z))
            lit_texture(overlay_layer, 'fixed_wall', overlay_texture, [point(*vertex) for vertex in vertices],
                        model.sunlight['south' if is_south else 'east'], model.overlay_crops.get((side, u, v)))
        for item in model.exteriors:
            if not item.surface.startswith(('wall_south', 'wall_east')):
                continue
            south = item.surface.startswith('wall_south')
            parts = item.surface.split('_')
            wall_plane = int(parts[2]) if len(parts) == 3 else (wall_y1 if south else wall_x1)
            left, right = item.u0*step, (item.u1+1)*step
            bottom, top = item.v0*step, (item.v1+1)*step
            layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            cells_by_depth = {}
            for u in range(item.u0,item.u1+1):
                for v in range(item.v0,item.v1+1):
                    x,y,z = ((u//model.overlay_subdivisions,wall_plane-1,(v+0.5)/model.overlay_subdivisions)
                             if south else (wall_plane-1,u//model.overlay_subdivisions,(v+0.5)/model.overlay_subdivisions))
                    neighbor = (x,y+1,z) if south else (x+1,y,z)
                    if model.material_at(x,y,z) is None or model.material_at(*neighbor) is not None:
                        continue
                    cells_by_depth.setdefault(model.recess_at(item.surface, u, v), []).append((u, v))
            for depth, cells in sorted(cells_by_depth.items(), reverse=True):
                plane = wall_plane - depth
                vertices = (((left,plane,top),(right,plane,top),
                             (right,plane,bottom),(left,plane,bottom)) if south else
                            ((plane,left,top),(plane,right,top),
                             (plane,right,bottom),(plane,left,bottom)))
                piece = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                item.project(self.textures, piece, 'fixed_wall', [point(*vertex) for vertex in vertices])
                mask = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                for u, v in cells:
                    a,b = u*step,v*step
                    cell = (((a,plane,b+step),(a+step,plane,b+step),
                             (a+step,plane,b),(a,plane,b)) if south else
                            ((plane,a,b+step),(plane,a+step,b+step),
                             (plane,a+step,b),(plane,a,b)))
                    pygame.draw.polygon(mask, 'white', [point(*vertex) for vertex in cell])
                piece.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                layer.blit(piece, (0, 0))
            overlay_layer.blit(lit(layer, model.sunlight['south' if south else 'east']), (0,0))
        roof = model.roof_geometry()
        if roof is not None and not l_sections:
            x0,y0,x1,y1,z = roof
            rise = model.roof_rise
            colors = self.settings['roof']
            def roof_edge(a, b):
                ax, ay, az = a
                bx, by, bz = b
                edge_points = [point(*vertex) for vertex in
                               (a, b, (bx, by, bz + thickness), (ax, ay, az + thickness))]
                pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), edge_points)
                # 画像の各マスを貼る前に、屋根面と共通の頂点から厚みの範囲を作る。
                edge_layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                edge_mask = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                pygame.draw.polygon(edge_layer, colors['fascia'], edge_points)
                pygame.draw.polygon(edge_mask, 'white', edge_points)
                if model.fascia_texture is not None:
                    axis = 0 if ax != bx else 1
                    start, end = a[axis], b[axis]
                    def edge_point(position, top):
                        t = (position - start) / (end - start)
                        return (ax + (bx-ax)*t, ay + (by-ay)*t, az + (bz-az)*t + top)
                    for tile in range(math.floor(start), math.ceil(end)):
                        # 屋根の厚みはブロック画像の一部を切り取る。
                        quad = [point(*edge_point(position, height)) for position, height in
                                ((tile, thickness), (tile+1, thickness),
                                 (tile+1, thickness-1), (tile, thickness-1))]
                        low, high = max(start, tile), min(end, tile+1)
                        clip = [point(*edge_point(position, height)) for position, height in
                                ((low, thickness), (high, thickness), (high, 0), (low, 0))]
                        self.textures.draw(edge_layer, 'fixed_wall', model.fascia_texture, quad, outline=clip)
                edge_layer.blit(edge_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                surface.blit(edge_layer, (0, 0))
                pygame.draw.line(surface, colors['underside'], point(*a), point(*b), 1)
            if model.roof_axis == 'y':
                mid = (x0+x1)/2
                eave = z - rise * overhang / ((x1-x0)/2)
                ox0, ox1, oy0, oy1 = x0-overhang, x1+overhang, y0-overhang, y1+overhang
                lit_draw(model.sunlight['roof_dark'], roof_surface, ox0, mid, oy0, oy1,
                             lambda x, y: z + rise + thickness + rise * (x-mid)/((x1-x0)/2),
                             colors['left'], model.roof_texture, 'roof_left')
                lit_draw(model.sunlight['roof_bright'], roof_surface, mid, ox1, oy0, oy1,
                             lambda x, y: z + rise + thickness - rise * (x-mid)/((x1-x0)/2),
                             colors['right'], model.roof_texture, 'roof_right')
                lit_draw(model.sunlight['south'], gable, ((x0,y1,z),(x1,y1,z),(mid,y1,z+rise)),
                      ((x0,y1,z+rise),(x1,y1,z+rise),(x1,y1,z),(x0,y1,z)),
                      model.gable_texture, colors['gable'],
                      ((ox0,oy1,eave),(ox1,oy1,eave),(mid,oy1,z+rise)))
                roof_edge((ox0,oy1,eave), (mid,oy1,z+rise))
                roof_edge((mid,oy1,z+rise), (ox1,oy1,eave))
                roof_edge((ox1,oy0,eave), (ox1,oy1,eave))
            else:
                mid = (y0+y1)/2
                eave = z - rise * overhang / ((y1-y0)/2)
                ox0, ox1, oy0, oy1 = x0-overhang, x1+overhang, y0-overhang, y1+overhang
                lit_draw(model.sunlight['roof_dark'], roof_surface, ox0, ox1, oy0, mid,
                             lambda x, y: z + rise + thickness + rise * (y-mid)/((y1-y0)/2),
                             colors['left'], model.roof_texture, 'roof_left')
                lit_draw(model.sunlight['roof_bright'], roof_surface, ox0, ox1, mid, oy1,
                             lambda x, y: z + rise + thickness - rise * (y-mid)/((y1-y0)/2),
                             colors['right'], model.roof_texture, 'roof_right')
                lit_draw(model.sunlight['east'], gable, ((x1,y0,z),(x1,y1,z),(x1,mid,z+rise)),
                      ((x1,y0,z+rise),(x1,y1,z+rise),(x1,y1,z),(x1,y0,z)),
                      model.gable_texture, colors['gable'],
                      ((ox1,oy0,eave),(ox1,oy1,eave),(ox1,mid,z+rise)))
                roof_edge((ox1,oy0,eave), (ox1,mid,z+rise))
                roof_edge((ox1,mid,z+rise), (ox1,oy1,eave))
                roof_edge((ox0,oy1,eave), (ox1,oy1,eave))
            if model.ridge_texture is not None:
                ridge = roof_style['ridge']
                width, segments = ridge['width_tiles'], ridge['curve_segments']
                peak = z + rise + thickness
                center = (x0+x1)/2 if model.roof_axis == 'y' else (y0+y1)/2
                begin, end = (oy0, oy1) if model.roof_axis == 'y' else (ox0, ox1)
                def ridge_vertex(across, along, height):
                    return ((center+across, along, peak+height) if model.roof_axis == 'y'
                            else (along, center+across, peak+height))
                def curve(across):
                    return model.ridge_height * math.sqrt(max(0, 1 - (2*across/width)**2))
                for part in range(segments):
                    a = -width/2 + width*part/segments
                    b = -width/2 + width*(part+1)/segments
                    za, zb = curve(a), curve(b)
                    slope = (zb-za)/(b-a)
                    full_a = za + (-width/2-a)*slope
                    full_b = za + (width/2-a)*slope
                    for tile in range(math.floor(begin), math.ceil(end)):
                        low, high = max(begin, tile), min(end, tile+1)
                        whole = (ridge_vertex(-width/2, tile, full_a), ridge_vertex(width/2, tile, full_b),
                                 ridge_vertex(width/2, tile+1, full_b), ridge_vertex(-width/2, tile+1, full_a))
                        clip = (ridge_vertex(a, low, za), ridge_vertex(b, low, zb),
                                ridge_vertex(b, high, zb), ridge_vertex(a, high, za))
                        piece = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                        self.textures.draw(piece, 'fixed_floor', model.ridge_texture,
                                           [point(*v) for v in whole], outline=[point(*v) for v in clip])
                        bright = part >= segments/2
                        overlay_layer.blit(lit(piece, model.sunlight['roof_bright' if bright else 'roof_dark']), (0, 0))
                if model.ridge_height > 0:
                    arc = [ridge_vertex(-width/2 + width*i/segments, end,
                                        curve(-width/2 + width*i/segments)) for i in range(segments+1)]
                    cap = [point(*v) for v in arc]
                    reference = [point(*v) for v in
                                 (ridge_vertex(-width/2,end,model.ridge_height),
                                  ridge_vertex(width/2,end,model.ridge_height),
                                  ridge_vertex(width/2,end,0), ridge_vertex(-width/2,end,0))]
                    self.textures.draw(overlay_layer, 'fixed_wall', model.ridge_texture, reference, outline=cap)
        if l_sections:
            x0, y0, x1, y1, z = roof
            def l_roof_height(x, y):
                return model.l_roof_height(x, y, l_sections, overhang)
            def in_l_roof(x, y, margin=0):
                return any(left-margin <= x < right+margin and top-margin <= y < bottom+margin
                           for left, top, right, bottom in l_sections)
            def clip_polygon(poly, distance):
                result = []
                if not poly:
                    return result
                for a,b in zip(poly, poly[1:]+poly[:1]):
                    da,db = distance(*a),distance(*b)
                    if da >= -1e-9:
                        result.append(a)
                    if (da < -1e-9 and db > 1e-9) or (db < -1e-9 and da > 1e-9):
                        t = da/(da-db)
                        result.append((a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1])))
                return result
            def section_axis(section):
                left,top,right,bottom = section
                return ('y' if bottom-top > right-left or
                        (bottom-top == right-left and model.roof_axis == 'y') else 'x')
            def plane(section, high, x, y):
                left,top,right,bottom = section
                axis = section_axis(section)
                cross,low,limit = (x,left,right) if axis == 'y' else (y,top,bottom)
                center,half = (low+limit)/2,(limit-low)/2
                return z + model.roof_rise - model.roof_rise*(cross-center if high else center-cross)/half
            def branch(section, high, x, y):
                left,top,right,bottom = section
                if section_axis(section) == 'y':
                    delta = x-(left+right)/2
                else:
                    delta = y-(top+bottom)/2
                return delta if high else -delta
            vertical = next((section for section in l_sections if section_axis(section) == 'y'), None)
            horizontal = next((section for section in l_sections if section_axis(section) == 'x'), None)
            junction = ((vertical[0]+vertical[2])/2, (horizontal[1]+horizontal[3])/2) if vertical and horizontal else None
            ix0,iy0=max(s[0] for s in l_sections),max(s[1] for s in l_sections)
            ix1,iy1=min(s[2] for s in l_sections),min(s[3] for s in l_sections)
            trim_rear = bool(junction and sum(in_l_roof(ix1+dx,iy1+dy)
                                              for dx,dy in ((-.01,-.01),(.01,-.01),(-.01,.01),(.01,.01))) == 3)
            def front_arm(index, x, y):
                section = l_sections[index]
                if section_axis(section) == 'y':
                    return y >= junction[1] if section[3] > iy1 else y <= junction[1]
                return x >= junction[0] if section[2] > ix1 else x <= junction[0]
            expanded = [(a-overhang,b-overhang,c+overhang,d+overhang) for a,b,c,d in l_sections]
            x_edges = sorted({v for rect in expanded for v in (rect[0],rect[2])} | ({junction[0]} if trim_rear else set()))
            y_edges = sorted({v for rect in expanded for v in (rect[1],rect[3])} | ({junction[1]} if trim_rear else set()))
            pieces = []
            for left,right in zip(x_edges,x_edges[1:]):
                for top,bottom in zip(y_edges,y_edges[1:]):
                    mx,my=(left+right)/2,(top+bottom)/2
                    covering = [i for i,(a,b,c,d) in enumerate(expanded) if a <= mx < c and b <= my < d]
                    if trim_rear:
                        covering = [i for i in covering if front_arm(i,mx,my)]
                    if not covering:
                        continue
                    for tx in range(math.floor(left), math.ceil(right)):
                        for ty in range(math.floor(top), math.ceil(bottom)):
                            xa,xb=max(tx,left),min(tx+1,right)
                            ya,yb=max(ty,top),min(ty+1,bottom)
                            tile = [(xa,ya),(xb,ya),(xb,yb),(xa,yb)]
                            for i in covering:
                                other = next((j for j in covering if j != i), None)
                                for high in (False,True):
                                    base = clip_polygon(tile, lambda x,y: branch(l_sections[i],high,x,y))
                                    if len(base) < 3:
                                        continue
                                    for other_high in ((False,True) if other is not None else (False,)):
                                        poly = base
                                        if other is not None:
                                            poly = clip_polygon(poly, lambda x,y: branch(l_sections[other],other_high,x,y))
                                            poly = clip_polygon(poly, lambda x,y: plane(l_sections[i],high,x,y)-plane(l_sections[other],other_high,x,y))
                                        area = abs(sum(a[0]*b[1]-b[0]*a[1]
                                                       for a,b in zip(poly,poly[1:]+poly[:1])))
                                        if len(poly) >= 3 and area > 1e-9:
                                            pieces.append((sum(x+y for x,y in poly)/len(poly),tx,ty,i,high,poly))
            for _,tx,ty,i,high,poly in sorted(pieces, key=lambda entry: entry[0]):
                polygon = [point(x,y,plane(l_sections[i],high,x,y)+thickness) for x,y in poly]
                shade = model.sunlight['roof_bright' if high else 'roof_dark']/100
                color = tuple(min(255,round(channel*shade)) for channel in roof_style['right'])
                # 屋根より先に描いた壁の装飾は、この斜面の下に隠す。
                pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), polygon)
                pygame.draw.polygon(surface, color, polygon)
                pygame.draw.polygon(roof_hit, 'white', polygon)
                pick_face(f'roof_section_{i}_{int(high)}', polygon)
                if model.roof_texture is not None:
                    ref = [(tx,ty),(tx+1,ty),(tx+1,ty+1),(tx,ty+1)]
                    # 瓦の方向を棟に揃える。L字のもう一方の屋根は棟が直交する。
                    if section_axis(l_sections[i]) == 'x':
                        ref = [ref[1], ref[2], ref[3], ref[0]]
                    reference = [point(x,y,plane(l_sections[i],high,x,y)+thickness) for x,y in ref]
                    self.textures.draw(surface, 'fixed_floor', model.roof_texture, reference,
                                       brightness=shade, outline=polygon, rotation=model.roof_texture_rotation)
            # 切妻面は外側に面した端だけ描く。
            for section_index, (left,top,right,bottom) in enumerate(l_sections):
                if section_axis((left,top,right,bottom)) == 'y':
                    mid=(left+right)/2
                    if in_l_roof(mid,bottom+0.001):
                        continue
                    eave=z-model.roof_rise*overhang/((right-left)/2)
                    triangle=((left,bottom,z),(right,bottom,z),(mid,bottom,z+model.roof_rise))
                    rectangle=((left,bottom,z+model.roof_rise),(right,bottom,z+model.roof_rise),
                               (right,bottom,z),(left,bottom,z))
                    boundary=((left-overhang,bottom+overhang,eave),(right+overhang,bottom+overhang,eave),
                              (mid,bottom+overhang,z+model.roof_rise))
                    lit_draw(model.sunlight['south'],gable,triangle,rectangle,model.gable_texture,roof_style['gable'],boundary,f'gable_section_{section_index}')
                else:
                    mid=(top+bottom)/2
                    if in_l_roof(right+0.001,mid):
                        continue
                    eave=z-model.roof_rise*overhang/((bottom-top)/2)
                    triangle=((right,top,z),(right,bottom,z),(right,mid,z+model.roof_rise))
                    rectangle=((right,top,z+model.roof_rise),(right,bottom,z+model.roof_rise),
                               (right,bottom,z),(right,top,z))
                    boundary=((right+overhang,top-overhang,eave),(right+overhang,bottom+overhang,eave),
                              (right+overhang,mid,z+model.roof_rise))
                    lit_draw(model.sunlight['east'],gable,triangle,rectangle,model.gable_texture,roof_style['gable'],boundary,f'gable_section_{section_index}')
            # 各外周の手前側に、屋根と同じ頂点から厚みを付ける。
            def l_fascia(a, b):
                za,zb=l_roof_height(*a)[0],l_roof_height(*b)[0]
                vertices=((*a,za),(*b,zb),(*b,zb+thickness),(*a,za+thickness))
                face(vertices, roof_style['fascia'], False, model.fascia_texture)
            x_breaks=sorted(set(x_edges+[float(i) for i in range(math.floor(x_edges[0]),math.ceil(x_edges[-1])+1)]
                                +[(s[0]+s[2])/2 for s in l_sections]))
            y_breaks=sorted(set(y_edges+[float(i) for i in range(math.floor(y_edges[0]),math.ceil(y_edges[-1])+1)]
                                +[(s[1]+s[3])/2 for s in l_sections]))
            for boundary in y_edges:
                for left,right in zip(x_breaks,x_breaks[1:]):
                    mid=(left+right)/2
                    if in_l_roof(mid,boundary-1e-6,overhang) and not in_l_roof(mid,boundary+1e-6,overhang):
                        l_fascia((left,boundary),(right,boundary))
            for boundary in x_edges:
                for top,bottom in zip(y_breaks,y_breaks[1:]):
                    mid=(top+bottom)/2
                    if in_l_roof(boundary-1e-6,mid,overhang) and not in_l_roof(boundary+1e-6,mid,overhang):
                        l_fascia((boundary,top),(boundary,bottom))
            # 交差屋根の谷は凹角から棟の交点まで１本の線にする。
            first,second=l_sections
            ix0,iy0=max(first[0],second[0]),max(first[1],second[1])
            ix1,iy1=min(first[2],second[2]),min(first[3],second[3])
            for vx,vy in ((ix0,iy0),(ix1,iy0),(ix0,iy1),(ix1,iy1)):
                inside=sum(in_l_roof(vx+dx,vy+dy) for dx,dy in ((-.01,-.01),(.01,-.01),(-.01,.01),(.01,.01)))
                if inside == 3:
                    vert = next((s for s in l_sections if section_axis(s) == 'y'), None)
                    horiz = next((s for s in l_sections if section_axis(s) == 'x'), None)
                    if vert is not None and horiz is not None:
                        rx,ry=(vert[0]+vert[2])/2,(horiz[1]+horiz[3])/2
                        pygame.draw.line(surface, self.settings['outline'],
                                         point(vx,vy,l_roof_height(vx,vy)[0]+thickness),
                                         point(rx,ry,l_roof_height(rx,ry)[0]+thickness),1)
            roof_decor = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            section_decor = {}
            ridge_decor = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            step = 1 / model.overlay_subdivisions
            for (side, u, v), texture in model.overlays.items():
                if side.startswith('roof_section_'):
                    _, _, section_no, high_no = side.split('_')
                    i, high = int(section_no), bool(int(high_no))
                    if i >= len(l_sections):
                        continue
                    left, upper, right, lower = l_sections[i]
                    if section_axis(l_sections[i]) == 'y':
                        tx = (left+right)/2 if high else left
                        tx += u*step
                        ty = upper+v*step
                    else:
                        tx = left+u*step
                        ty = ((upper+lower)/2 if high else upper) + v*step
                    cx, cy = tx+step/2, ty+step/2
                    if not in_l_roof(cx, cy) or (trim_rear and not front_arm(i,cx,cy)):
                        continue
                    if abs(plane(l_sections[i],high,cx,cy)-l_roof_height(cx,cy)[0]) > 1e-7:
                        continue
                    corners = ((tx,ty),(tx+step,ty),(tx+step,ty+step),(tx,ty+step))
                    vertices = [point(x,y,plane(l_sections[i],high,x,y)+thickness) for x,y in corners]
                    if side not in section_decor:
                        section_decor[side] = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                    target = section_decor[side]
                    lit_texture(target, 'fixed_floor', texture, vertices,
                                model.sunlight['roof_bright' if high else 'roof_dark'], model.overlay_crops.get((side, u, v)))
                    continue
                if side not in ('roof_left', 'roof_right'):
                    continue
                if model.roof_axis == 'y':
                    left = x0 if side == 'roof_left' else (x0+x1)/2
                    tx, ty = left+u*step, y0+v*step
                else:
                    top = y0 if side == 'roof_left' else (y0+y1)/2
                    tx, ty = x0+u*step, top+v*step
                if not in_l_roof(tx+step/2, ty+step/2):
                    continue
                corners = ((tx,ty),(tx+step,ty),(tx+step,ty+step),(tx,ty+step))
                vertices = [point(x,y,l_roof_height(x,y)[0]+thickness) for x,y in corners]
                _, is_bright = l_roof_height(tx+step/2, ty+step/2)
                lit_texture(roof_decor, 'fixed_floor', texture, vertices,
                            model.sunlight['roof_bright' if is_bright else 'roof_dark'], model.overlay_crops.get((side, u, v)))
            for item in model.exteriors:
                if not item.surface.startswith('roof_section_'):
                    continue
                _, _, section_no, high_no = item.surface.split('_')
                index, high = int(section_no), bool(int(high_no))
                if index >= len(l_sections):
                    continue
                left, upper, right, lower = l_sections[index]
                base_x = (left + right)/2 if section_axis(l_sections[index]) == 'y' and high else left
                base_y = (upper + lower)/2 if section_axis(l_sections[index]) == 'x' and high else upper
                xa, xb = base_x + item.u0*step, base_x + (item.u1+1)*step
                ya, yb = base_y + item.v0*step, base_y + (item.v1+1)*step
                corners = ((xa, ya), (xb, ya), (xb, yb), (xa, yb))
                vertices = [point(x, y, plane(l_sections[index], high, x, y)+thickness) for x, y in corners]
                if item.surface not in section_decor:
                    section_decor[item.surface] = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
                lit_texture(section_decor[item.surface], 'fixed_floor', item.texture, vertices,
                            model.sunlight['roof_bright' if high else 'roof_dark'])
            for side, image in section_decor.items():
                color = (face_ids.index(side)+1, 0, 0, 255)
                mask = pygame.mask.from_threshold(face_pick, color, (1, 1, 1, 1)).to_surface(
                    setcolor=(255,255,255,255), unsetcolor=(0,0,0,0))
                image.blit(mask, (0,0), special_flags=pygame.BLEND_RGBA_MULT)
                roof_decor.blit(image, (0,0))
            if model.ridge_texture is not None:
                ridge = roof_style['ridge']
                width, count = ridge['width_tiles'], ridge['curve_segments']
                for left, top, right, bottom in l_sections:
                    along_y = (bottom-top > right-left or
                               (bottom-top == right-left and model.roof_axis == 'y'))
                    center = (left+right)/2 if along_y else (top+bottom)/2
                    begin, end = (top-overhang, bottom+overhang) if along_y else (left-overhang, right+overhang)
                    if trim_rear:
                        if along_y:
                            if bottom > iy1:
                                begin = max(begin, junction[1])
                            else:
                                end = min(end, junction[1])
                        elif right > ix1:
                            begin = max(begin, junction[0])
                        else:
                            end = min(end, junction[0])
                    def ridge_vertex(across, along):
                        x,y = (center+across,along) if along_y else (along,center+across)
                        bump = model.ridge_height*math.sqrt(max(0, 1-(2*across/width)**2))
                        return (x,y,l_roof_height(x,y)[0]+thickness+bump)
                    for part in range(count):
                        a,b = -width/2+width*part/count, -width/2+width*(part+1)/count
                        for tile in range(math.floor(begin), math.ceil(end)):
                            low,high = max(begin,tile), min(end,tile+1)
                            shape = [point(*v) for v in (ridge_vertex(a,low), ridge_vertex(b,low),
                                                         ridge_vertex(b,high), ridge_vertex(a,high))]
                            lit_texture(ridge_decor, 'fixed_floor', model.ridge_texture, shape,
                                        model.sunlight['roof_bright' if part >= count/2 else 'roof_dark'])
            if trim_rear:
                visible = pygame.mask.from_surface(roof_hit).to_surface(
                    setcolor=(255,255,255,255), unsetcolor=(0,0,0,0))
                roof_decor.blit(visible, (0,0), special_flags=pygame.BLEND_RGBA_MULT)
            overlay_layer.blit(roof_decor, (0,0))
            overlay_layer.blit(ridge_decor, (0,0))
        if roof is not None:
            x0, y0, x1, y1, z = roof
            mid = (x0+x1)/2 if model.roof_axis == 'y' else (y0+y1)/2
            half = (x1-x0)/2 if model.roof_axis == 'y' else (y1-y0)/2
            def roof_height(x, y):
                if l_sections:
                    return l_roof_height(x, y)[0] + thickness
                cross = x if model.roof_axis == 'y' else y
                return z + model.roof_rise + thickness - model.roof_rise*abs(cross-mid)/half
            for chimney in model.chimney_rectangles():
                xa, ya, xb, yb = chimney['x0'], chimney['y0'], chimney['x1']+1, chimney['y1']+1
                if not (x0 <= xa < xb <= x1 and y0 <= ya < yb <= y1):
                    continue
                chimney_top = z + model.roof_rise + thickness + chimney['height']
                texture = chimney['texture']
                def chimney_face(vertices, reference, color):
                    polygon = [point(*v) for v in vertices]
                    pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), polygon)
                    pygame.draw.polygon(surface, color, polygon)
                    self.textures.draw(surface, 'fixed_wall', texture,
                                       [point(*v) for v in reference], outline=polygon)
                def chimney_side(start, end, percent, color):
                    """各段を屋根の斜面で正確に切って、根元をつなぐ。"""
                    dx, dy = end[0]-start[0], end[1]-start[1]
                    crossing = ((mid-start[0])/dx if model.roof_axis == 'y' and dx else
                                (mid-start[1])/dy if model.roof_axis == 'x' and dy else None)
                    cuts = [0.0, *([crossing] if crossing is not None and 0 < crossing < 1 else []), 1.0]
                    def at(t, height):
                        return (start[0]+dx*t, start[1]+dy*t, height)
                    for low, high in zip(cuts, cuts[1:]):
                        floor_low = roof_height(*at(low, 0)[:2])
                        floor_high = roof_height(*at(high, 0)[:2])
                        def gap(vertex):
                            t, height = vertex
                            ground = floor_low + (floor_high-floor_low)*(t-low)/(high-low)
                            return height-ground
                        for level in range(math.floor(min(floor_low, floor_high)), math.ceil(chimney_top)):
                            upper = min(level+1, chimney_top)
                            polygon = [(low,level), (high,level), (high,upper), (low,upper)]
                            clipped = []
                            for current, following in zip(polygon, polygon[1:]+polygon[:1]):
                                a, b = gap(current), gap(following)
                                if a >= 0:
                                    clipped.append(current)
                                if (a < 0 < b) or (b < 0 < a):
                                    t = a/(a-b)
                                    clipped.append((current[0]+t*(following[0]-current[0]),
                                                    current[1]+t*(following[1]-current[1])))
                            if len(clipped) < 3:
                                continue
                            vertices = tuple(at(t, height) for t, height in clipped)
                            reference = (at(0,level+1), at(1,level+1), at(1,level), at(0,level))
                            lit_draw(percent, chimney_face, vertices, reference, color)
                for x in range(xa, xb):
                    chimney_side((x,yb), (x+1,yb), model.sunlight['south'],
                                 self.settings['materials']['stone']['south'])
                for y in range(ya, yb):
                    chimney_side((xb,y), (xb,y+1), model.sunlight['east'],
                                 self.settings['materials']['stone']['east'])
                lip = cap_style['overhang_tiles']
                rim = cap_style['rim_tiles']
                height = cap_style['thickness_tiles']
                cx0, cy0, cx1, cy1 = xa-lip, ya-lip, xb+lip, yb+lip
                ix0, iy0, ix1, iy1 = xa+rim, ya+rim, xb-rim, yb-rim
                if ix0 >= ix1 or iy0 >= iy1:
                    raise ValueError('煙突の笠石の幅が大きすぎます')
                top = chimney_top + height
                for tile in range(math.floor(cx0), math.ceil(cx1)):
                    low, high = max(tile,cx0), min(tile+1,cx1)
                    vertices = ((low,cy1,chimney_top),(high,cy1,chimney_top),
                                (high,cy1,top),(low,cy1,top))
                    reference = ((tile,cy1,chimney_top+1),(tile+1,cy1,chimney_top+1),
                                 (tile+1,cy1,chimney_top),(tile,cy1,chimney_top))
                    lit_draw(model.sunlight['south'], chimney_face, vertices, reference,
                             self.settings['materials']['stone']['south'])
                for tile in range(math.floor(cy0), math.ceil(cy1)):
                    low, high = max(tile,cy0), min(tile+1,cy1)
                    vertices = ((cx1,low,chimney_top),(cx1,high,chimney_top),
                                (cx1,high,top),(cx1,low,top))
                    reference = ((cx1,tile,chimney_top+1),(cx1,tile+1,chimney_top+1),
                                 (cx1,tile+1,chimney_top),(cx1,tile,chimney_top))
                    lit_draw(model.sunlight['east'], chimney_face, vertices, reference,
                             self.settings['materials']['stone']['east'])
                hole = ((ix0,iy0,top),(ix1,iy0,top),(ix1,iy1,top),(ix0,iy1,top))
                face(hole, cap_style['hole_color'], False, top=True)
                for left, right, upper, lower in ((cx0,cx1,cy0,iy0), (cx0,cx1,iy1,cy1),
                                                  (cx0,ix0,iy0,iy1), (ix1,cx1,iy0,iy1)):
                    vertices = ((left,upper,top),(right,upper,top),(right,lower,top),(left,lower,top))
                    polygon = [point(*v) for v in vertices]
                    pygame.draw.polygon(overlay_layer, (0, 0, 0, 0), polygon)
                    pygame.draw.polygon(surface, self.settings['materials']['stone']['top'], polygon)
                    for x in range(math.floor(left), math.ceil(right)):
                        for y in range(math.floor(upper), math.ceil(lower)):
                            reference = ((x,y,top),(x+1,y,top),(x+1,y+1,top),(x,y+1,top))
                            clip = ((max(x,left),max(y,upper),top),(min(x+1,right),max(y,upper),top),
                                    (min(x+1,right),min(y+1,lower),top),(max(x,left),min(y+1,lower),top))
                            self.textures.draw(surface, 'fixed_floor', texture, [point(*v) for v in reference],
                                               outline=[point(*v) for v in clip])
        self.roof_hit = pygame.mask.from_surface(roof_hit)
        self.face_pick, self.face_ids = face_pick, face_ids
        grid = {'canvas': [w,h], 'footprint_tiles': n if n == model_depth else [n, model_depth],
                'tile_pixels': [self.tile_width,self.tile_height], 'front_corner': list(front),
                'ground_cells': [list(cell) for cell in sorted({(x, y) for x, y, z in model.blocks if z == 0})],
                'shadow_height_tiles': top + extra + thickness}
        if separate_layers:
            return surface, overlay_layer, grid
        surface.blit(overlay_layer, (0, 0))
        return surface, grid

    def export(self, model, path):
        surface, grid = self.render(model)
        image = Image.frombytes('RGBA', surface.get_size(), pygame.image.tobytes(surface, 'RGBA'))
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text('texture_frame_count', '1')
        metadata.add_text('building_grid', json.dumps(grid))
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, pnginfo=metadata)

    def sunlight_layers(self, model):
        """本体と装飾を無照明で描き、照明差分を合成用レイヤーに分ける。"""
        neutral = replace(model, sunlight={key: 100 for key in model.sunlight})
        base, overlay, grid = self.render(neutral, separate_layers=True)
        flat = base.copy()
        flat.blit(overlay, (0, 0))
        illuminated, _ = self.render(model)
        light = pygame.Surface(base.get_size(), pygame.SRCALPHA)
        for y in range(base.get_height()):
            for x in range(base.get_width()):
                original = flat.get_at((x, y))
                result = illuminated.get_at((x, y))
                if original == result:
                    continue
                if original.a != 255 or result.a != 255:
                    base.set_at((x, y), result)
                    overlay.set_at((x, y), (0, 0, 0, 0))
                    continue
                alpha = 0
                for source, target in zip(original[:3], result[:3]):
                    if target > source:
                        alpha = max(alpha, math.ceil(255 * (target-source) / (255-source)))
                    elif target < source:
                        alpha = max(alpha, math.ceil(255 * (source-target) / source))
                channels = [max(0, min(255, round((target*255-source*(255-alpha))/alpha)))
                            for source, target in zip(original[:3], result[:3])]
                light.set_at((x, y), (*channels, alpha))
        return base, overlay, light, grid

    def export_aseprite(self, model, path):
        """建物本体・装飾・日光を別レイヤーにしたAsepriteを作る。"""
        executable = which('aseprite') or (str(MAC_ASEPRITE) if MAC_ASEPRITE.is_file() else None)
        if executable is None:
            raise ValueError('Aseprite CLIが見つかりません')
        base, overlay, light, grid = self.sunlight_layers(model)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            base_path, overlay_path, light_path = root / 'base.png', root / 'overlay.png', root / 'light.png'
            sprite_path, script_path = root / 'building.aseprite', root / 'build.lua'
            pygame.image.save(base, base_path)
            pygame.image.save(overlay, overlay_path)
            pygame.image.save(light, light_path)
            script_path.write_text(
                f'local s = Sprite({base.get_width()}, {base.get_height()}, ColorMode.RGB)\n'
                "s.layers[1].name = '建物本体'\n"
                f's:newCel(s.layers[1], 1, Image{{fromFile={json.dumps(str(base_path))}}}, Point(0,0))\n'
                "local layer = s:newLayer()\nlayer.name = 'オーバーレイ'\n"
                f's:newCel(layer, 1, Image{{fromFile={json.dumps(str(overlay_path))}}}, Point(0,0))\n'
                "local sunlight = s:newLayer()\nsunlight.name = '日光'\n"
                f's:newCel(sunlight, 1, Image{{fromFile={json.dumps(str(light_path))}}}, Point(0,0))\n'
                f's:saveAs({json.dumps(str(sprite_path))})\n', encoding='utf-8')
            try:
                run([executable, '-b', '--script', str(script_path)], check=True, capture_output=True)
            except (OSError, CalledProcessError) as error:
                raise ValueError(f'Asepriteの出力に失敗しました: {error}') from error
            if not sprite_path.is_file():
                raise ValueError('Asepriteファイルを作成できませんでした')
            path.write_bytes(sprite_path.read_bytes())
        path.with_suffix('.building.yml').write_text(yaml.safe_dump(grid, allow_unicode=True), encoding='utf-8')
        png_path = (BUILDING_ROOT / path.with_suffix('.sprite.png').name
                    if path.parent == BUILDING_ROOT / 'aseprite' else path.with_suffix('.sprite.png'))
        self.export(model, png_path)


class BuildingBuilder:
    """平面図でブロックを積み、透過PNGを保存する。"""
    OVERLAY_SURFACES = (('wall_south', '壁・南'), ('wall_east', '壁・東'),
                        ('roof_left', '屋根・左'), ('roof_right', '屋根・右'), ('gable', '三角壁'))
    def __init__(self, screen):
        self.screen = screen
        self.settings = load_settings('building_builder.yml')
        sizes = self.settings['overlay_grid_sizes']
        self.overlay_grid_size = self.settings['overlay_grid_size']
        if (not isinstance(sizes, list) or sizes != [0.5, 1.0] or self.overlay_grid_size not in sizes
                or self.settings['overlay_subdivisions'] != 2):
            raise ValueError('オーバーレイの方眼設定は半マス・1マスにしてください')
        render = load_settings('renderer.yml')
        self.font = pygame.font.Font(render['battle']['font_path'], 20)
        self.small = pygame.font.Font(render['battle']['font_path'], 16)
        self.all_texture_names = self.find_textures()
        self.texture_names = list(self.all_texture_names)
        self.exterior_mode = False
        self.texture_category = None
        self.texture_index = 0
        self.texture_scroll = 0
        self.texture_signature = None
        self.texture_refresh_at = pygame.time.get_ticks() + self.settings['texture_refresh_interval_ms']
        self.model = BuildingModel.sample(self.settings, self.all_texture_names)
        self.painter = BuildingPainter(self.settings, render['tile_width'], render['tile_height'])
        self.material = f'texture:{self.texture_names[0]}' if self.texture_names else None
        self.flip_mode = 'none'
        self.block_height = self.settings['block_height']
        self.status = 'クリックで１段積む、ドラッグで範囲選択'
        self.grid = pygame.Rect(20, 125, 400, 400)
        self.selection = None
        self.drag_start = None
        self.drag_current = None
        self.preview_rect = None
        self.preview_original_size = None
        self.preview_model = None
        self.preview_image = None
        self.grid_cache = None
        self.grid_cache_key = None
        self.preview_size = None
        self.preview_roof_hit = None
        self.overlay_mode = False
        self.carve_mode = False
        self.light_mode = False
        self.component_mode = None
        self.side_axis = 'south'
        self.side_slice = 0
        self.selected_chimneys = []
        self.overlay_surface_index = 0
        self.OVERLAY_SURFACES = list(type(self).OVERLAY_SURFACES)
        self.preview_face_pick = None
        self.preview_face_ids = []
        self._faces_signature = None
        self._faces_cache = None
        self.project_name = ''
        self.dialog = None
        self.dialog_text = ''
        self.dialog_pending = ''
        self.dialog_composition = ''
        self.dialog_files = []
        self.dialog_index = 0
        self.dialog_overwrite = False
        self.panel_x = self.screen.get_width() - 340
        self.texture_area = pygame.Rect(20, 665, max(80, self.panel_x-40),
                                        max(70, self.screen.get_height()-750))
        self.texture_category_button = pygame.Rect(max(20, self.texture_area.right - 220), 632, 220, 28)
        self.buttons = []
        self._update_buttons()
        self.restore_last_project()

    def sync_overlay_faces(self):
        """建物の面構成に合わせて選択肢を更新する。削る操作は従来の面を使う。"""
        selected = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
        signature = (self.model.roof_enabled, self.model.roof_axis, frozenset(self.model.blocks), frozenset(self.model.block_heights.items()))
        if signature != self._faces_signature:
            self._faces_signature = signature
            self._faces_cache = self.model.overlay_faces()
        faces = list(type(self).OVERLAY_SURFACES) if self.carve_mode else self._faces_cache
        if faces != self.OVERLAY_SURFACES:
            self.OVERLAY_SURFACES = faces
            self.overlay_surface_index = next((i for i, (key, _) in enumerate(faces) if key == selected), 0)

    def _update_buttons(self):
        self.sync_overlay_faces()
        self.buttons = []
        def add(label, action, x, y, width=50):
            self.buttons.append((pygame.Rect(x,y,width,32), label, action))
        add('−', 'size_down', 20, 55, 40); add('＋', 'size_up', 110, 55, 40)
        add('−', 'depth_down', 160, 55, 40); add('＋', 'depth_up', 250, 55, 40)
        if self.component_mode == 'garden':
            add(f'積む高さ: {self.block_height:g}', 'block_height', 20, 545, 145)
        add('範囲を全て消す', 'clear_selection', 300, 55, 155)
        add('Reload sprites', 'texture_reload', self.texture_category_button.left - 145, 632, 135)
        labels = {'none': 'なし', 'horizontal': '左右', 'vertical': '上下', 'random': 'ランダム'}
        add(f'素材の反転: {labels[self.flip_mode]}', 'texture_flip', 70, 595, 190)
        panel = self.panel_x
        add('選択した画像を貼る', 'texture_wall', panel, 140, 155)
        add('画像を解除', 'texture_wall_clear', panel+165, 140, 160)
        add('選択した画像を貼る', 'texture_roof', panel, 223, 155)
        add('画像を解除', 'texture_roof_clear', panel+165, 223, 160)
        roof_flip = split_texture_ref(self.model.roof_texture)[1] if self.model.roof_texture else None
        flip_label = {None: 'なし', 'horizontal': '左右', 'vertical': '上下'}[roof_flip]
        add(f'回転 {self.model.roof_texture_rotation}°', 'roof_texture_rotate', panel, 261, 155)
        add(f'反転 {flip_label}', 'roof_texture_flip', panel+165, 261, 160)
        add('−', 'roof_thickness_down', panel+105, 299, 40)
        add('＋', 'roof_thickness_up', panel+150, 299, 40)
        add('厚みに画像を貼る', 'texture_fascia', panel, 337, 155)
        add('厚みの画像を解除', 'texture_fascia_clear', panel+165, 337, 160)
        add('−', 'roof_down', panel+105, 375, 40)
        add('＋', 'roof_up', panel+150, 375, 40)
        add('−', 'overhang_down', panel+105, 413, 40)
        add('＋', 'overhang_up', panel+150, 413, 40)
        add('選択した画像を貼る', 'texture_gable', panel, 486, 155)
        add('画像を解除', 'texture_gable_clear', panel+165, 486, 160)
        add('選択した画像を貼る', 'texture_ridge', panel, 555, 155)
        add('梁を消す', 'texture_ridge_clear', panel+165, 555, 160)
        add('−', 'ridge_height_down', panel+105, 593, 40)
        add('＋', 'ridge_height_up', panel+150, 593, 40)
        add('選択した画像を貼る', 'texture_floor', panel, 665, 155)
        add('画像を解除', 'texture_floor_clear', panel+165, 665, 160)
        add(f'壁 {self.model.wall_texture_rotation}°', 'wall_texture_rotate', panel, 703, 104)
        add(f'天面 {self.model.wall_top_texture_rotation}°', 'wall_top_texture_rotate', panel+108, 703, 104)
        add(f'床 {self.model.floor_texture_rotation}°', 'floor_texture_rotate', panel+216, 703, 104)
        add('建築', 'mode_build', 20, 15, 75)
        add('オーバーレイ', 'mode_overlay', 100, 15, 115)
        add('煙突', 'mode_chimney', 220, 15, 75)
        add('削る', 'mode_carve', 300, 15, 75)
        add('太陽光', 'mode_light', 380, 15, 95)
        add('庭', 'mode_garden', 480, 15, 65)
        if self.overlay_mode:
            add(self.OVERLAY_SURFACES[self.overlay_surface_index][1], 'overlay_surface', 235, 90, 155)
            if self.carve_mode:
                add(f'削る深さ: {self.model.recess_depth:g}マス', 'recess_depth', 445, 90, 175)
            else:
                add('貼り方: 1枚' if self.exterior_mode else '貼り方: 繰返し', 'overlay_paste_mode', 400, 90, 125)
                add(f'方眼: {self.overlay_grid_size:g}マス', 'overlay_grid_size', 530, 90, 135)
        if self.light_mode:
            for i, key in enumerate(('south', 'east', 'roof_bright', 'roof_dark')):
                add('−', f'light_{key}_down', 225, 145+i*65, 45)
                add('＋', f'light_{key}_up', 330, 145+i*65, 45)
        add('屋根あり' if self.model.roof_enabled else '屋根なし', 'roof', panel+205, 187, 120)
        add(f'向き: {self.model.roof_axis.upper()}', 'axis', panel+100, 187, 100)
        add('建築・横', 'mode_side', 700, 55, 125)
        if self.component_mode == 'side':
            add('向き: 南' if self.side_axis == 'south' else '向き: 東', 'side_axis', 235, 90, 125)
            add('−', 'side_slice_down', 370, 90, 38)
            add(f'列: {self.side_slice + 1}', 'side_slice_label', 413, 90, 85)
            add('＋', 'side_slice_up', 503, 90, 38)
        add('保存', 'save_menu', 935, 55, 120)
        add('読込', 'load', 1060, 55, 120)
        if self.component_mode == 'chimney':
            add('−', 'chimney_height_down', panel+105, 735, 40)
            add('＋', 'chimney_height_up', panel+150, 735, 40)

    @staticmethod
    def find_textures():
        """テクスチャフォルダのPNGを選択肢として列挙する。"""
        return [path.relative_to(TEXTURE_ROOT).as_posix()
                for path in editor_texture_paths(TEXTURE_ROOT, 'building')]

    def reload_textures(self):
        errors = []
        export_texture_sprites(TEXTURE_ROOT, on_error=errors.append)
        old = self.texture_names[self.texture_index] if self.texture_names else None
        self.all_texture_names = self.find_textures()
        self.texture_names = [name for name in self.all_texture_names
                              if self.texture_category is None or name.startswith(self.texture_category + '/')]
        self.texture_index = self.texture_names.index(old) if old in self.texture_names else 0
        self.material = f'texture:{self.texture_names[self.texture_index]}' if self.texture_names else None
        preserved = {f'texture:{split_texture_ref(value.removeprefix("texture:"))[0]}'
                     for value in self.model.blocks.values() if value.startswith('texture:')}
        preserved.update(f'texture:{split_texture_ref(value.removeprefix("texture:"))[0]}'
                         for value in self.model.garden_blocks.values() if value.startswith('texture:'))
        preserved.update(f'texture:{split_texture_ref(texture)[0]}' for texture in self.model.wall_surfaces.values())
        preserved.update(f'texture:{split_texture_ref(texture)[0]}' for texture in self.model.overlays.values())
        preserved.update(f'texture:{split_texture_ref(item.texture)[0]}' for item in self.model.exteriors)
        if self.model.roof_texture is not None:
            preserved.add(f'texture:{split_texture_ref(self.model.roof_texture)[0]}')
        if self.model.wall_texture is not None:
            preserved.add(f'texture:{split_texture_ref(self.model.wall_texture)[0]}')
        if self.model.fascia_texture is not None:
            preserved.add(f'texture:{split_texture_ref(self.model.fascia_texture)[0]}')
        if self.model.wall_edge_texture is not None:
            preserved.add(f'texture:{split_texture_ref(self.model.wall_edge_texture)[0]}')
        if self.model.gable_texture is not None:
            preserved.add(f'texture:{split_texture_ref(self.model.gable_texture)[0]}')
        if self.model.floor_texture is not None:
            preserved.add(f'texture:{split_texture_ref(self.model.floor_texture)[0]}')
        if self.model.ridge_texture is not None:
            preserved.add(f'texture:{split_texture_ref(self.model.ridge_texture)[0]}')
        preserved.update(f'texture:{split_texture_ref(item["texture"])[0]}' for item in self.model.chimneys)
        self.model.materials = tuple(dict.fromkeys((*self.settings['materials'],
                                      *(f'texture:{name}' for name in self.all_texture_names), *sorted(preserved))))
        self.painter.textures.fixed_images.clear()
        self.painter.textures.cache.clear()
        self.preview_model = None
        self.grid_cache_key = None
        if errors:
            self.status = f'テクスチャの更新に失敗: {len(errors)}件'
        return not errors

    def refresh_texture_changes(self):
        """テクスチャの追加・変更を検出し、スプライトと一覧を更新する。"""
        now = pygame.time.get_ticks()
        if now < self.texture_refresh_at:
            return
        self.texture_refresh_at = now + self.settings['texture_refresh_interval_ms']
        signature = tuple(sorted((p.as_posix(), p.stat().st_mtime_ns, p.stat().st_size)
                                 for p in TEXTURE_ROOT.rglob('*')
                                 if p.is_file() and p.suffix.lower() in ('.png', '.ase', '.aseprite')))
        if signature != self.texture_signature:
            self.reload_textures()
            self.texture_signature = tuple(sorted((p.as_posix(), p.stat().st_mtime_ns, p.stat().st_size)
                                                 for p in TEXTURE_ROOT.rglob('*')
                                                 if p.is_file() and p.suffix.lower() in ('.png', '.ase', '.aseprite')))

    def select_texture_group(self, exterior):
        """編集モードを切り替え、共通の素材一覧を表示する。"""
        self.exterior_mode = exterior
        self.texture_category = None
        self.texture_names = list(self.all_texture_names)
        self.texture_index = self.texture_scroll = 0
        self.material = f'texture:{self.texture_names[0]}' if self.texture_names else None

    def cycle_texture_category(self):
        """素材フォルダを全種類・各種類の順に切り替える。"""
        categories = [None, *sorted({name.rsplit('/', 1)[0] for name in self.all_texture_names if '/' in name})]
        index = categories.index(self.texture_category) if self.texture_category in categories else 0
        self.texture_category = categories[(index + 1) % len(categories)]
        self.texture_names = [name for name in self.all_texture_names
                              if self.texture_category is None or name.startswith(self.texture_category + '/')]
        self.texture_index = self.texture_scroll = 0
        self.material = f'texture:{self.texture_names[0]}' if self.texture_names else None

    def select_texture(self, index):
        if self.texture_names:
            self.texture_index = max(0, min(len(self.texture_names)-1, index))
            self.material = f'texture:{self.texture_names[self.texture_index]}'

    def texture_layout(self):
        columns = max(1, self.texture_area.width // 72)
        rows = max(1, self.texture_area.height // 72)
        max_scroll = max(0, math.ceil(len(self.texture_names)/columns)-rows)
        self.texture_scroll = max(0, min(self.texture_scroll, max_scroll))
        return columns, rows, max_scroll

    @staticmethod
    def valid_name(name):
        if not isinstance(name, str):
            raise ValueError('名前を入力してください')
        name = name.strip()
        if not name or name in ('.', '..') or any(ch in name for ch in '/\\:\x00') or name.startswith('.'):
            raise ValueError('名前を入力してください（/ や : は使えません）')
        return name

    @staticmethod
    def project_paths(name):
        """同じ名前で保存する編集データと画像のパスを返す。"""
        return (PROJECTS_DIR / f'{name}.yml', BUILDING_ROOT / 'aseprite' / f'{name}.aseprite',
                BUILDING_ROOT / 'aseprite' / f'{name}.building.yml',
                BUILDING_ROOT / f'{name}.sprite.png', BUILDING_ROOT / f'{name}.png')

    def save(self, name):
        name = self.valid_name(name)
        if not self.model.blocks and not self.model.garden_blocks:
            raise ValueError('ブロックを置いてください')
        PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        BUILDING_ROOT.mkdir(parents=True, exist_ok=True)
        (BUILDING_ROOT / 'aseprite').mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=BUILDING_ROOT) as temp:
            root = Path(temp)
            sprite = root / f'{name}.aseprite'
            self.painter.export_aseprite(self.model, sprite)
            data = root / f'{name}.yml'
            data.write_text(yaml.safe_dump(self.model.to_data(), allow_unicode=True), encoding='utf-8')
            sprite.replace(BUILDING_ROOT / 'aseprite' / sprite.name)
            sprite.with_suffix('.building.yml').replace(BUILDING_ROOT / 'aseprite' / f'{name}.building.yml')
            sprite.with_suffix('.sprite.png').replace(BUILDING_ROOT / f'{name}.sprite.png')
            data.replace(PROJECTS_DIR / data.name)
        self.project_name = name
        self.status = f'保存: {name}.aseprite（編集データ・配置用画像を含む）'
        self.remember_project(name)

    def remember_project(self, name):
        """次回起動時に同じ建物を開けるよう、最後の保存先を記録する。"""
        try:
            PROJECT.parent.mkdir(parents=True, exist_ok=True)
            (PROJECT.parent / 'last_opened.yml').write_text(
                yaml.safe_dump({'project': name}, allow_unicode=True), encoding='utf-8')
        except OSError:
            self.status += '（次回の保存先を記録できませんでした）'

    def restore_last_project(self):
        """最後に保存・読込した建物を復元する。"""
        session = PROJECT.parent / 'last_opened.yml'
        if not session.is_file():
            return
        try:
            data = yaml.safe_load(session.read_text(encoding='utf-8'))
            name = self.valid_name(data['project'])
            path = PROJECTS_DIR / f'{name}.yml'
            if not path.is_file():
                self.status = f'前回の建築データが見つかりません: {name}.yml'
                return
            self.model.load_data(yaml.safe_load(path.read_text(encoding='utf-8')))
            self.project_name = name
            self.status = f'前回の建物を読込: {name}'
        except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as error:
            self.status = f'前回の建物を復元できません: {error}'

    def load(self, path):
        self.model.load_data(yaml.safe_load(path.read_text(encoding='utf-8')))
        self.selected_chimneys = []
        if path == PROJECT:
            name = path.stem
            if any(candidate.exists() for candidate in self.project_paths(name)):
                name = 'project_legacy'
                index = 1
                while any(candidate.exists() for candidate in self.project_paths(name)):
                    name = f'project_legacy_{index}'
                    index += 1
            self.project_name = name
        else:
            self.project_name = path.stem
            self.remember_project(self.project_name)
        self.selection = None
        self._update_buttons()
        self.status = f'読込: {path.name}'

    def open_dialog(self, kind):
        self.dialog = kind
        self.dialog_text = self.project_name
        self.dialog_pending = ''
        self.dialog_composition = ''
        self.dialog_overwrite = False
        self.status = ''
        self.dialog_index = 0
        self.dialog_files = []
        if kind == 'load':
            self.dialog_files = sorted(PROJECTS_DIR.glob('*.yml'), key=lambda p: p.name.casefold())
            if PROJECT.is_file():
                self.dialog_files.insert(0, PROJECT)
        if kind == 'save':
            pygame.key.start_text_input()

    def close_dialog(self):
        pygame.key.stop_text_input()
        self.dialog = None

    def new_project(self):
        """現在の編集内容を空の建物に切り替え、次の保存先を未指定にする。"""
        self.select_texture_group(False)
        self.model = BuildingModel.sample(self.settings, self.all_texture_names)
        self.model.blocks.clear()
        self.project_name = ''
        self.selection = self.drag_start = self.drag_current = None
        self.selected_chimneys = []
        self.component_mode = None
        self.overlay_mode = self.carve_mode = self.light_mode = False
        self.block_height = self.settings['block_height']
        self.overlay_surface_index = 0
        self._faces_signature = None
        self.preview_model = self.grid_cache_key = None
        self._update_buttons()
        self.status = '新しい建物を作成しました'

    def confirm_dialog(self):
        if self.dialog == 'save_menu':
            if self.dialog_index == 0:
                self.open_dialog('save')
            else:
                self.close_dialog()
                self.action('save_current')
            return
        if self.dialog == 'new_confirm':
            self.close_dialog()
            self.new_project()
            return
        if self.dialog == 'delete_confirm':
            path = self.dialog_files[self.dialog_index]
            path.unlink()
            if path != PROJECT and self.project_name == path.stem:
                self.project_name = ''
            session = PROJECT.parent / 'last_opened.yml'
            if path != PROJECT and session.is_file():
                try:
                    saved = yaml.safe_load(session.read_text(encoding='utf-8'))
                    if isinstance(saved, dict) and saved.get('project') == path.stem:
                        session.unlink()
                except (OSError, yaml.YAMLError):
                    pass
            self.open_dialog('load')
            self.status = f'削除: {path.name}'
            return
        if self.dialog == 'save':
            if self.dialog_composition:
                return
            self.dialog_text += self.dialog_pending
            self.dialog_pending = ''
        if self.dialog == 'load':
            if not self.dialog_files:
                self.status = '読み込める建築データがありません'
                return
            self.load(self.dialog_files[self.dialog_index])
        elif self.dialog == 'save':
            name = self.valid_name(self.dialog_text)
            if any(path.exists() for path in self.project_paths(name)) and not self.dialog_overwrite:
                self.dialog_overwrite = True
                self.status = '同名のデータがあります。もう一度決定すると上書きします'
                return
            self.save(name)
        self.close_dialog()

    def action(self, action):
        if action == 'mode_side':
            self.select_texture_group(False)
            self.component_mode = 'side'
            self.overlay_mode = self.carve_mode = self.light_mode = False
            self.side_slice = (self.model.depth if self.side_axis == 'south' else self.model.size) - 1
            self.selection = self.drag_start = self.drag_current = None
            self.status = '横からブロックを選んで素材を塗り替えます'
            self._update_buttons()
        elif action == 'side_axis':
            self.side_axis = 'east' if self.side_axis == 'south' else 'south'
            self.side_slice = min(self.side_slice, (self.model.depth if self.side_axis == 'south' else self.model.size) - 1)
            self._update_buttons()
        elif action in ('side_slice_down', 'side_slice_up'):
            delta = -1 if action.endswith('down') else 1
            limit = self.model.depth if self.side_axis == 'south' else self.model.size
            self.side_slice = max(0, min(limit - 1, self.side_slice + delta))
            self._update_buttons()
        elif action == 'mode_garden':
            self.select_texture_group(False)
            self.component_mode = 'garden'
            self.overlay_mode = self.carve_mode = self.light_mode = False
            self.block_height = self.settings['block_height']
            self.selection = self.drag_start = self.drag_current = None
            self.status = '庭の平面図でブロックを積みます'
            self._update_buttons()
        elif action == 'mode_chimney':
            self.select_texture_group(False)
            self.component_mode = 'chimney'
            self.overlay_mode = self.carve_mode = self.light_mode = False
            self.selection = self.drag_start = self.drag_current = None
            self.status = '平面図をドラッグして煙突を配置。右クリックで消去'
            self._update_buttons()
        elif action in ('chimney_height_down', 'chimney_height_up'):
            options = self.model.chimney_height_options
            delta = -1 if action.endswith('down') else 1
            if self.selected_chimneys:
                for index in self.selected_chimneys:
                    item = self.model.chimneys[index]
                    i = options.index(item['height']) + delta
                    item['height'] = options[max(0, min(len(options)-1, i))]
                self.model.chimney_height = self.model.chimneys[self.selected_chimneys[0]]['height']
            else:
                i = options.index(self.model.chimney_height) + delta
                self.model.chimney_height = options[max(0, min(len(options)-1, i))]
            self.status = f'煙突の高さ: 屋根の頂点＋{self.model.chimney_height:g}マス'
        elif action in ('mode_build', 'mode_overlay', 'mode_exterior', 'mode_carve', 'mode_light'):
            self.select_texture_group(action == 'mode_exterior')
            self.component_mode = None
            self.block_height = self.settings['block_height']
            self.selected_chimneys = []
            self.overlay_mode = action in ('mode_overlay', 'mode_exterior', 'mode_carve')
            self.carve_mode = action == 'mode_carve'
            self.light_mode = action == 'mode_light'
            self.selection = self.drag_start = self.drag_current = None
            self.status = {'mode_build': '積み上げモード', 'mode_overlay': '面と貼り方を選び、範囲をドラッグします',
                           'mode_exterior': '面を選び、画像を貼る範囲をドラッグします',
                           'mode_carve': '面を選びドラッグで削る。右クリックで戻します',
                           'mode_light': '各面の太陽光を調整します'}[action]
            self._update_buttons()
        elif action.startswith('light_'):
            key, direction = action[6:].rsplit('_', 1)
            settings = self.settings['sunlight']
            delta = settings['step'] if direction == 'up' else -settings['step']
            self.model.sunlight[key] = min(settings['max'], max(settings['min'], self.model.sunlight[key] + delta))
            self.status = '太陽光を調整しました。保存すると建物ごとに記録されます'
        elif action in ('texture_prev', 'texture_next'):
            if self.texture_names:
                self.select_texture((self.texture_index + (-1 if action == 'texture_prev' else 1)) % len(self.texture_names))
                self.status = '選んだ画像でブロックを積み、屋根をクリックすると屋根に貼ります'
        elif action == 'clear_selection':
            if self.selection is None:
                self.status = '先に平面図をドラッグして範囲を選んでください'
            else:
                if self.component_mode == 'garden':
                    garden = self.model.garden_model()
                    garden.clear_area(*self.selection)
                    self.model.garden_blocks, self.model.garden_heights = garden.blocks, garden.block_heights
                else:
                    self.model.clear_area(*self.selection)
                self.selection = None
                self.status = '選んだ範囲のブロックを全て消しました'
        elif action == 'block_height':
            if self.component_mode != 'garden':
                self.status = '半マスは庭モードで使えます'
                return
            options = self.settings['block_height_options']
            self.block_height = options[(options.index(self.block_height)+1) % len(options)]
            self.status = f'積むブロックの高さ: {self.block_height:g}マス'
            self._update_buttons()
        elif action in ('overhang', 'overhang_down', 'overhang_up'):
            options = self.model.overhang_options
            current = options.index(self.model.roof_overhang)
            if action == 'overhang':
                index = (current + 1) % len(options)
            else:
                index = max(0, min(len(options)-1, current + (1 if action.endswith('up') else -1)))
            self.model.roof_overhang = options[index]
            self.status = f'軒の長さ: {self.model.roof_overhang:g}マス'
            self._update_buttons()
        elif action == 'texture_flip':
            modes = ('none', 'horizontal', 'vertical', 'random')
            self.flip_mode = modes[(modes.index(self.flip_mode) + 1) % len(modes)]
            self._update_buttons()
        elif action == 'overlay_grid_size':
            sizes = self.settings['overlay_grid_sizes']
            self.overlay_grid_size = sizes[(sizes.index(self.overlay_grid_size) + 1) % len(sizes)]
            self.drag_start = self.drag_current = None
            self.grid_cache_key = None
            self.status = f'方眼: {self.overlay_grid_size:g}マス'
            self._update_buttons()
        elif action == 'overlay_paste_mode':
            self.exterior_mode = not self.exterior_mode
            self.selection = self.drag_start = self.drag_current = None
            self.grid_cache_key = None
            self.status = ('範囲に画像を1枚貼ります' if self.exterior_mode else '範囲に画像を繰り返します')
            self._update_buttons()
        elif action == 'overlay_mode':
            self.overlay_mode = not self.overlay_mode
            self.carve_mode = False
            self.light_mode = False
            self.selection = self.drag_start = self.drag_current = None
            self.status = ('面を選び、線幅を切り替えて線を引きます' if self.overlay_mode
                           else '壁の配置モードに戻りました')
            self._update_buttons()
        elif action == 'carve_mode':
            self.carve_mode = not self.carve_mode
            self.overlay_mode = True
            self.light_mode = False
            self.drag_start = self.drag_current = None
            self.status = ('壁・三角壁をドラッグして削る。右上の削る深さで調整、右クリックで戻す' if self.carve_mode
                           else '線のオーバーレイに戻りました')
            self._update_buttons()
        elif action == 'recess_depth':
            options = self.model.recess_depth_options
            index = (options.index(self.model.recess_depth) + 1) % len(options)
            self.model.recess_depth = options[index]
            self.status = f'削る深さを{self.model.recess_depth:g}マスに変更しました（クリックで切替）'
            self._update_buttons()
        elif action in ('ridge_height', 'ridge_height_down', 'ridge_height_up'):
            options = self.model.ridge_height_options
            index = options.index(self.model.ridge_height)
            index = ((index + 1) % len(options) if action == 'ridge_height' else
                     max(0, min(len(options)-1, index + (-1 if action.endswith('down') else 1))))
            self.model.ridge_height = options[index]
            self.status = f'梁の厚さを{self.model.ridge_height:g}マスに変更しました（0で平ら）'
            self._update_buttons()
        elif action == 'overlay_surface':
            self.overlay_surface_index = (self.overlay_surface_index + 1) % len(self.OVERLAY_SURFACES)
            self.drag_start = self.drag_current = None
            self._update_buttons()
        elif action in ('roof_thickness_down', 'roof_thickness_up', 'roof_thickness_reset'):
            options = self.model.roof_thickness_options
            if action == 'roof_thickness_reset':
                self.model.roof_thickness = self.model.roof_thickness_default
            else:
                index = options.index(self.model.roof_thickness)
                index += -1 if action.endswith('down') else 1
                self.model.roof_thickness = options[max(0, min(len(options)-1, index))]
            self.status = f'屋根の厚さ: {self.model.roof_thickness:g}マス'
        elif action == 'texture_wall':
            if self.texture_names:
                self.model.wall_texture = self.selected_texture()
                self.model.wall_surfaces.clear()
                self.status = '選んだテクスチャを壁に貼りました'
        elif action == 'texture_wall_clear':
            self.model.wall_texture = None
            self.model.wall_surfaces.clear()
            self.status = '壁のテクスチャをデフォルトに戻しました'
        elif action in ('wall_texture_rotate', 'wall_top_texture_rotate', 'floor_texture_rotate'):
            field, label = {
                'wall_texture_rotate': ('wall_texture_rotation', '壁'),
                'wall_top_texture_rotate': ('wall_top_texture_rotation', '壁の天面'),
                'floor_texture_rotate': ('floor_texture_rotation', '床'),
            }[action]
            setattr(self.model, field, (getattr(self.model, field) + 90) % 360)
            self._update_buttons()
            self.status = f'{label}のテクスチャを{getattr(self.model, field)}度回転'
        elif action == 'texture_wall_edge':
            if self.texture_names:
                self.model.wall_edge_texture = self.selected_texture()
                self.status = '選んだ画像を壁の切り口に使います'
        elif action == 'texture_wall_edge_clear':
            self.model.wall_edge_texture = None
            self.status = '壁の切り口を隣の素材に戻しました'
        elif action == 'texture_roof':
            if self.texture_names:
                self.model.roof_texture = self.selected_texture()
                self._update_buttons()
                self.status = '選んだ画像を屋根に使います'
        elif action == 'texture_roof_clear':
            self.model.roof_texture = None
            self.model.roof_texture_rotation = 0
            self._update_buttons()
            self.status = '屋根を元の色に戻しました'
        elif action == 'roof_texture_rotate':
            self.model.roof_texture_rotation = (self.model.roof_texture_rotation + 90) % 360
            self._update_buttons()
            self.status = f'屋根テクスチャを{self.model.roof_texture_rotation}度回転'
        elif action == 'roof_texture_flip':
            if self.model.roof_texture is None:
                self.status = '先に屋根のテクスチャを選んでください'
            else:
                name, direction = split_texture_ref(self.model.roof_texture)
                choices = (None, 'horizontal', 'vertical')
                direction = choices[(choices.index(direction)+1) % len(choices)]
                self.model.roof_texture = f'{direction}:{name}' if direction else name
                self._update_buttons()
                self.status = '屋根テクスチャの反転を変更しました'
        elif action == 'texture_fascia':
            if self.texture_names:
                self.model.fascia_texture = self.selected_texture()
                self.status = '選んだ画像を屋根の厚みに使います'
        elif action == 'texture_fascia_clear':
            self.model.fascia_texture = None
            self.status = '屋根の厚み部分を元の色に戻しました'
        elif action == 'texture_gable':
            if self.texture_names:
                self.model.gable_texture = self.selected_texture()
                self.status = '選んだ画像を三角壁に使います'
        elif action == 'texture_gable_clear':
            self.model.gable_texture = None
            self.status = '三角壁を元の色に戻しました'
        elif action == 'texture_floor':
            if self.texture_names:
                self.model.floor_texture = self.selected_texture()
                self.status = '選んだ画像を建物の床全体に使います'
            else:
                self.status = 'texture フォルダに画像を入れて再読込してください'
        elif action == 'texture_floor_clear':
            self.model.floor_texture = None
            self.status = '床を消しました'
        elif action == 'texture_ridge':
            if self.texture_names:
                self.model.ridge_texture = self.selected_texture()
                self.status = '選んだ画像を屋根の棟に使います'
            else:
                self.status = 'texture フォルダに画像を入れて再読込してください'
        elif action == 'texture_ridge_clear':
            self.model.ridge_texture = None
            self.status = '棟を消しました'
        elif action == 'texture_reload':
            if self.reload_textures():
                self.status = 'スプライトを再読込しました'
        elif action.startswith(('size_', 'depth_')):
            delta = -1 if action.endswith('down') else 1
            width = self.model.size + delta if action.startswith('size_') else self.model.size
            depth = self.model.depth + delta if action.startswith('depth_') else self.model.depth
            if self.model.resize(width, depth):
                self.selection = None
                self.side_slice = min(self.side_slice, (depth if self.side_axis == 'south' else width) - 1)
            else:
                self.status = '範囲外のブロックを消すと縮小できます'
        elif action == 'roof':
            self.model.roof_enabled = not self.model.roof_enabled
            self._update_buttons()
        elif action == 'axis':
            self.model.roof_axis = 'x' if self.model.roof_axis == 'y' else 'y'
            self._update_buttons()
        elif action == 'roof_down': self.model.roof_rise = max(1, self.model.roof_rise - 1)
        elif action == 'roof_up': self.model.roof_rise = min(self.model.max_roof_rise, self.model.roof_rise + 1)
        elif action == 'save_current':
            if self.project_name:
                self.save(self.project_name)
            else:
                index = 1
                while True:
                    name = f'building_{index:03d}'
                    if not any(path.exists() for path in self.project_paths(name)):
                        break
                    index += 1
                self.save(name)
        elif action in ('save_menu', 'save', 'load'): self.open_dialog(action)

    def grid_cell(self, position):
        """ドラッグが枠外に出た場合も、端のマスまでを選択する。"""
        x = min(self.grid.right - 1, max(self.grid.left, position[0]))
        y = min(self.grid.bottom - 1, max(self.grid.top, position[1]))
        columns, rows = self.grid_dimensions()
        return ((x - self.grid.x) * columns // self.grid.width,
                (y - self.grid.top) * rows // self.grid.height)

    def selected_texture(self):
        if not self.texture_names:
            raise ValueError('テクスチャがありません')
        direction = choice(('none', 'horizontal', 'vertical')) if self.flip_mode == 'random' else self.flip_mode
        name = self.texture_names[self.texture_index]
        return name if direction == 'none' else f'{direction}:{name}'

    def selected_material(self):
        if self.material and not self.material.startswith('texture:'):
            return self.material
        return f'texture:{self.selected_texture()}'

    def grid_dimensions(self):
        if self.component_mode == 'side':
            return (self.model.size if self.side_axis == 'south' else self.model.depth), self.model.max_height * 2
        if self.overlay_mode:
            surface = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
            bounds = self.model.overlay_bounds(surface)
            if bounds is None:
                return 1, 1
            factor = self.overlay_cell_scale()
            return tuple(math.ceil(size / factor) for size in bounds)
        return self.model.size, self.model.depth

    def overlay_cell_scale(self):
        """オーバーレイの方眼を内部の半マス数に変換する。"""
        return (round(self.overlay_grid_size * self.model.overlay_subdivisions)
                if self.overlay_mode and not self.carve_mode else 1)

    def side_block(self, column, row):
        """指定した断面の半マス方眼から、塗り替え対象のブロックを返す。"""
        height = (self.model.max_height * 2 - 1 - row) / 2 + 0.25
        x, y = (column, self.side_slice) if self.side_axis == 'south' else (self.side_slice, column)
        return self.model.block_at(x, y, height)

    def paint_side(self, start, end):
        """断面の矩形内にある既存ブロックだけを塗り替える。"""
        if self.material is None:
            raise ValueError('テクスチャを選んでください')
        x0, x1 = sorted((start[0], end[0]))
        y0, y1 = sorted((start[1], end[1]))
        blocks = {key for row in range(y0, y1 + 1) for column in range(x0, x1 + 1)
                  if (key := self.side_block(column, row)) is not None}
        for key in sorted(blocks):
            self.model.wall_surfaces[self.side_axis, *key] = self.selected_texture()
        self.status = f'{len(blocks)}個の壁面を塗り替えました' if blocks else 'そこにブロックはありません'

    def preview_pick(self, pos, surface):
        """完成イメージの座標を描画時の選択画像へ変換する。"""
        if surface is None or self.preview_rect is None or not self.preview_rect.collidepoint(pos):
            return None
        width, height = self.preview_original_size
        x = (pos[0] - self.preview_rect.x) * width // self.preview_rect.width
        y = (pos[1] - self.preview_rect.y) * height // self.preview_rect.height
        color = surface.get_at((x, y))
        return color if color.a else None

    def event(self, event):
        try:
            if self.dialog is not None:
                if event.type == pygame.TEXTINPUT and self.dialog == 'save':
                    if self.dialog_composition:
                        self.dialog_pending = ''
                    elif self.dialog_pending.endswith(event.text):
                        self.dialog_text += self.dialog_pending[:-len(event.text)] if event.text else self.dialog_pending
                        self.dialog_pending = ''
                    else:
                        self.dialog_pending = ''
                    self.dialog_composition = ''
                    self.dialog_text += event.text
                    self.dialog_overwrite = False
                elif event.type == pygame.TEXTEDITING and self.dialog == 'save':
                    self.dialog_composition = event.text
                    if event.text:
                        self.dialog_pending = ''
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        if self.dialog == 'delete_confirm':
                            self.dialog = 'load'
                        else:
                            self.close_dialog()
                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        self.confirm_dialog()
                    elif event.key == pygame.K_BACKSPACE and self.dialog != 'load':
                        if self.dialog_pending:
                            self.dialog_pending = self.dialog_pending[:-1]
                        elif not self.dialog_composition:
                            self.dialog_text = self.dialog_text[:-1]
                        self.dialog_overwrite = False
                    elif event.key in (pygame.K_UP, pygame.K_DOWN) and self.dialog in ('load', 'save_menu'):
                        count = len(self.dialog_files) if self.dialog == 'load' else 2
                        if count:
                            step = -1 if event.key == pygame.K_UP else 1
                            self.dialog_index = (self.dialog_index + step) % count
                    elif self.dialog == 'save' and not self.dialog_composition:
                        mods = getattr(event, 'mod', 0)
                        char = getattr(event, 'unicode', '')
                        if not (mods & (pygame.KMOD_CTRL | pygame.KMOD_META | pygame.KMOD_ALT)):
                            if char and char.isascii() and char.isprintable():
                                self.dialog_pending += char
                            elif not char and pygame.K_a <= event.key <= pygame.K_z:
                                letter = chr(event.key)
                                self.dialog_pending += letter.upper() if mods & pygame.KMOD_SHIFT else letter
                            elif not char and pygame.K_0 <= event.key <= pygame.K_9:
                                self.dialog_pending += chr(event.key)
                            self.dialog_overwrite = False
                elif event.type == pygame.MOUSEWHEEL and self.dialog == 'load' and self.dialog_files:
                    self.dialog_index = min(len(self.dialog_files)-1, max(0, self.dialog_index-event.y))
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if self.dialog == 'load' and pygame.Rect(250, 585, 180, 38).collidepoint(event.pos):
                        self.open_dialog('new_confirm')
                    elif self.dialog == 'load' and pygame.Rect(450, 585, 160, 38).collidepoint(event.pos):
                        if self.dialog_files:
                            self.dialog = 'delete_confirm'
                    elif self.dialog == 'save_menu' and 250 <= event.pos[0] < 700 and 220 <= event.pos[1] < 320:
                        self.dialog_index = (event.pos[1]-220)//50
                        self.confirm_dialog()
                    elif pygame.Rect(650, 585, 130, 38).collidepoint(event.pos):
                        self.confirm_dialog()
                    elif pygame.Rect(800, 585, 130, 38).collidepoint(event.pos):
                        if self.dialog == 'delete_confirm':
                            self.dialog = 'load'
                        else:
                            self.close_dialog()
                    elif self.dialog == 'load' and 250 <= event.pos[0] < 850 and 210 <= event.pos[1] < 530:
                        first = self.dialog_index // 8 * 8
                        index = first + (event.pos[1]-210)//40
                        if index < len(self.dialog_files):
                            self.dialog_index = index
                return
            if event.type == pygame.MOUSEWHEEL:
                pos = getattr(event, 'pos', pygame.mouse.get_pos())
                if self.texture_area.collidepoint(pos):
                    _, _, limit = self.texture_layout()
                    self.texture_scroll = max(0, min(limit, self.texture_scroll-event.y))
                    return
                if self.selection is None and self.texture_names:
                    self.select_texture(self.texture_index-event.y)
                    columns, rows, _ = self.texture_layout()
                    row = self.texture_index // columns
                    if row < self.texture_scroll:
                        self.texture_scroll = row
                    elif row >= self.texture_scroll+rows:
                        self.texture_scroll = row-rows+1
                    return
            if event.type == pygame.MOUSEWHEEL and self.selection is not None and not self.overlay_mode and not self.light_mode:
                layer = self.model.garden_model() if self.component_mode == 'garden' else self.model
                if event.y > 0:
                    height = self.block_height if self.component_mode == 'garden' else self.settings['block_height']
                    material = self.selected_material if self.component_mode == 'garden' else self.model.wall_geometry_material
                    layer.add_area_on_top(*self.selection, material, height)
                    self.status = '選択範囲に１段積みました'
                elif event.y < 0:
                    layer.remove_area_top(*self.selection)
                    self.status = '選択範囲の最上段を１段消しました'
                return
            if event.type == pygame.MOUSEMOTION and self.drag_start is not None:
                self.drag_current = self.grid_cell(event.pos)
                return
            if event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self.drag_start is not None:
                end = self.grid_cell(event.pos)
                start = self.drag_start
                self.drag_start = self.drag_current = None
                if self.overlay_mode:
                    if self.carve_mode:
                        surface = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
                        self.model.set_recess_area(surface, start, end)
                        self.status = f'選択面を{self.model.recess_depth:g}マス削りました。右クリックで戻せます'
                    elif self.material is None:
                        self.status = 'texture フォルダに画像を入れて再読込してください'
                    elif self.exterior_mode:
                        surface = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
                        factor = self.overlay_cell_scale()
                        bounds = self.model.overlay_bounds(surface)
                        if bounds is None:
                            raise ValueError('画像を貼る面がありません')
                        first = (start[0]*factor, start[1]*factor)
                        last = (min(bounds[0]-1, (end[0]+1)*factor-1),
                                min(bounds[1]-1, (end[1]+1)*factor-1))
                        if end[0] < start[0]:
                            first = ((start[0]+1)*factor-1, first[1])
                            last = (end[0]*factor, last[1])
                        if end[1] < start[1]:
                            first = (first[0], (start[1]+1)*factor-1)
                            last = (last[0], end[1]*factor)
                        first = (min(first[0], bounds[0]-1), min(first[1], bounds[1]-1))
                        self.model.place_exterior(surface, first, last, self.selected_texture())
                        self.status = '画像装飾を配置しました。右クリックで消せます'
                    else:
                        surface = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
                        self.model.paint_overlay_line(surface, start, end, self.selected_texture,
                                                      cell_size=self.overlay_cell_scale(), area=True)
                        self.status = '範囲に画像を繰り返しました。右クリックで消せます'
                elif self.component_mode == 'side':
                    self.paint_side(start, end)
                elif self.component_mode == 'chimney':
                    x0, x1 = sorted((start[0], end[0]))
                    y0, y1 = sorted((start[1], end[1]))
                    selected = [i for i, item in enumerate(self.model.chimneys)
                                if item['x0'] <= x1 and item['x1'] >= x0
                                and item['y0'] <= y1 and item['y1'] >= y0]
                    if not selected:
                        self.model.place_chimney(start, end, self.selected_texture())
                        selected = [len(self.model.chimneys)-1]
                    elif start == end:
                        selected = selected[-1:]
                    self.selected_chimneys = selected
                    self.model.chimney_height = self.model.chimneys[selected[0]]['height']
                    self.status = f'煙突を{len(selected)}個選択しました。＋・−で高さを調整'
                elif start == end:
                    if self.component_mode == 'garden' and self.material is None:
                        self.status = 'texture フォルダに画像を入れて再読込してください'
                    else:
                        layer = self.model.garden_model() if self.component_mode == 'garden' else self.model
                        height = self.block_height if self.component_mode == 'garden' else self.settings['block_height']
                        material = self.selected_material() if self.component_mode == 'garden' else self.model.wall_geometry_material
                        layer.add_block_on_top(*start, material, height)
                        self.status = '１段積みました'
                else:
                    self.selection = (start, end)
                    self.status = 'ホイール前で１段積む・後ろで１段消す、クリックで選択解除'
                return
            if event.type != pygame.MOUSEBUTTONDOWN or event.button not in (1, 2, 3):
                return
            if event.button == 1:
                if self.texture_category_button.collidepoint(event.pos):
                    self.cycle_texture_category()
                    return
                if self.texture_area.collidepoint(event.pos):
                    columns, _, _ = self.texture_layout()
                    col = (event.pos[0]-self.texture_area.x)//72
                    row = (event.pos[1]-self.texture_area.y)//72 + self.texture_scroll
                    index = row*columns + col
                    if col < columns and index < len(self.texture_names):
                        self.select_texture(index)
                    return
                for rect, _, action in self.buttons:
                    if rect.collidepoint(event.pos):
                        self.action(action)
                        return
            if self.light_mode:
                return
            if self.selection is not None:
                self.selection = None
                self.status = '範囲選択を解除しました'
                return
            if self.overlay_mode and not self.carve_mode and event.button == 1:
                face = self.preview_pick(event.pos, self.preview_face_pick)
                if face and 0 < face.r <= len(self.preview_face_ids):
                    key = self.preview_face_ids[face.r-1]
                    index = next((i for i, (name, _) in enumerate(self.OVERLAY_SURFACES) if name == key), None)
                    if index is not None:
                        self.overlay_surface_index = index
                        self.drag_start = self.drag_current = None
                        self.status = f'{self.OVERLAY_SURFACES[index][1]}を選択しました'
                        self._update_buttons()
                    return
            if self.grid.collidepoint(event.pos):
                cell = self.grid_cell(event.pos)
                if event.button == 1:
                    self.drag_start = self.drag_current = cell
                elif event.button == 3 and self.overlay_mode:
                    surface = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
                    if self.carve_mode:
                        self.model.set_recess_area(surface, cell, cell, False)
                    elif self.exterior_mode:
                        factor = self.overlay_cell_scale()
                        bounds = self.model.overlay_bounds(surface)
                        if bounds is not None:
                            for dy in range(factor):
                                for dx in range(factor):
                                    half = (cell[0]*factor+dx, cell[1]*factor+dy)
                                    if half[0] < bounds[0] and half[1] < bounds[1] and self.model.erase_exterior(surface, half):
                                        break
                                else:
                                    continue
                                break
                    else:
                        factor = self.overlay_cell_scale()
                        bounds = self.model.overlay_bounds(surface)
                        if bounds is not None:
                            for dy in range(factor):
                                for dx in range(factor):
                                    half = (cell[0] * factor + dx, cell[1] * factor + dy)
                                    if half[0] < bounds[0] and half[1] < bounds[1]:
                                        self.model.erase_overlay(surface, half)
                elif event.button == 3 and self.component_mode == 'chimney':
                    for index in range(len(self.model.chimneys)-1, -1, -1):
                        item = self.model.chimneys[index]
                        if item['x0'] <= cell[0] <= item['x1'] and item['y0'] <= cell[1] <= item['y1']:
                            self.model.chimneys.pop(index)
                            self.selected_chimneys = []
                            self.status = '煙突を削除しました'
                            break
                elif event.button == 3 and self.component_mode != 'side':
                    layer = self.model.garden_model() if self.component_mode == 'garden' else self.model
                    layer.remove_top_block(*cell)
                    self.status = '最上段を１段消しました'
            elif (not self.overlay_mode and self.component_mode != 'side' and event.button == 1 and self.preview_rect is not None
                  and self.preview_rect.collidepoint(event.pos) and self.material is not None):
                width, height = self.preview_original_size
                x = (event.pos[0] - self.preview_rect.x) * width // self.preview_rect.width
                y = (event.pos[1] - self.preview_rect.y) * height // self.preview_rect.height
                if self.preview_roof_hit is not None and self.preview_roof_hit.get_at((x, y)):
                    self.model.roof_texture = self.selected_texture()
                    self._update_buttons()
                    self.status = '選んだ画像を屋根に貼りました'
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
            self.status = str(error)

    def text(self, value, xy, small=False):
        self.screen.blit((self.small if small else self.font).render(value, True, '#e9eff4'), xy)

    def grid_texture(self, texture, rect, rotation=0, crop=None):
        texture, flip = split_texture_ref(texture)
        if texture not in self.painter.textures.fixed_images:
            try:
                self.painter.textures.fixed_images[texture] = load_texture_sprite(TEXTURE_ROOT / texture)
            except (OSError, ValueError, pygame.error):
                self.painter.textures.fixed_images[texture] = None
        frames = self.painter.textures.fixed_images[texture]
        if frames:
            image = pygame.transform.rotate(frames[0], -rotation) if rotation else frames[0]
            if flip:
                image = pygame.transform.flip(image, flip == 'horizontal', flip == 'vertical')
            if crop is not None:
                x0, x1 = crop[0]*image.get_width()//2, (crop[0]+1)*image.get_width()//2
                y0, y1 = crop[1]*image.get_height()//2, (crop[1]+1)*image.get_height()//2
                if x1 > x0 and y1 > y0:
                    image = image.subsurface((x0, y0, x1-x0, y1-y0))
            self.screen.blit(pygame.transform.scale(image, rect.size), rect)

    def overlay_background(self, surface, u, v):
        """方眼に、装飾の下にある壁や屋根を表示する。"""
        if not self.model.blocks or self.model.overlay_bounds(surface) is None:
            return None, '#202b38'
        if surface.startswith('gable'):
            if not self.model.gable_cell_visible(u, v, surface):
                return None, '#202b38'
            return self.model.gable_texture, self.settings['roof']['gable']
        if surface.startswith('roof_'):
            return self.model.roof_texture, self.settings['roof']['left' if surface in ('roof_left',) or surface.endswith('_0') else 'right']
        xs, ys, zs = zip(*self.model.blocks)
        x0, y0, x1, y1 = min(xs), min(ys), max(xs)+1, max(ys)+1
        unit = self.model.overlay_subdivisions
        rows = self.model.overlay_bounds(surface)[1]
        height = (rows-v-0.5)/unit
        parts = surface.split('_')
        is_south = surface.startswith('wall_south')
        plane = int(parts[2]) if len(parts) == 3 else (y1 if is_south else x1)
        span = self.model.wall_face_span(surface) if len(parts) == 3 else None
        origin = span[0] if span else (x0 if is_south else y0)
        position = ((origin + u // unit, plane - 1, height) if is_south
                    else (plane - 1, origin + u // unit, height))
        neighbor = ((position[0], plane, height) if is_south else (plane, position[1], height))
        material = self.model.wall_material_at(*position, 'south' if is_south else 'east')
        if material is None or self.model.material_at(*neighbor) is not None:
            return None, '#202b38'
        if material.startswith('texture:'):
            return material.removeprefix('texture:'), '#202b38'
        return None, self.settings['materials'][material]['south' if is_south else 'east']

    def draw(self):
        old_faces = self.OVERLAY_SURFACES
        self.sync_overlay_faces()
        if old_faces != self.OVERLAY_SURFACES:
            self._update_buttons()
        try:
            self.refresh_texture_changes()
        except OSError as error:
            self.status = f'テクスチャの更新に失敗: {error}'
        self.screen.fill('#161d28')
        self.text(f'{self.model.size}×{self.model.depth}  /  屋根 {self.model.roof_axis.upper()}  高さ {self.model.roof_rise}', (660, 20), True)
        title = ('太陽光（南東から）' if self.light_mode else
                 ('建築：横断面' if self.component_mode == 'side' else '庭：平面図' if self.component_mode == 'garden' else '削る：方眼' if self.carve_mode else
                  'オーバーレイ：1枚' if self.overlay_mode and self.exterior_mode else
                  'オーバーレイ：繰返し' if self.overlay_mode else '平面図（数字は高さ）'))
        self.text(title, (20, 94))
        hint = ('クリック・ドラッグで壁面を塗る' if self.component_mode == 'side' else
                'ドラッグ: 範囲に貼る　右: 消す' if self.overlay_mode else
                '左: 積む　右: 最上段を消す')
        self.text(hint, (175, 552), True)
        self.text('完成イメージ', (675 if self.overlay_mode else 445, 94))
        self.text(f'幅 {self.model.size}', (62, 62), True)
        self.text(f'奥 {self.model.depth}', (202, 62), True)
        panel = self.panel_x
        for top, height in ((109, 74), (188, 260), (454, 66), (525, 101), (632, 67)):
            pygame.draw.rect(self.screen, '#202c3b', (panel-10, top, 340, height), border_radius=6)
        pygame.draw.rect(self.screen, '#202c3b', (panel-10, 699, 340, 73), border_radius=6)
        for rect, label, action in self.buttons:
            active = ((action == 'mode_build' and not self.overlay_mode and not self.light_mode and self.component_mode is None)
                      or (action == 'mode_overlay' and self.overlay_mode and not self.carve_mode)
                      or (action == 'mode_carve' and self.carve_mode)
                      or (action == 'mode_light' and self.light_mode)
                      or (action == 'mode_garden' and self.component_mode == 'garden')
                      or (action == 'mode_side' and self.component_mode == 'side')
                      or (action == 'mode_chimney' and self.component_mode == 'chimney'))
            pygame.draw.rect(self.screen, '#297d68' if active else '#344256', rect, border_radius=4)
            self.text(label, (rect.x+7, rect.y+4), True)
        columns, rows = self.grid_dimensions()
        active_surface = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
        data = self.model.to_data()
        grid_key = (data, self.overlay_mode, self.carve_mode, self.light_mode, self.exterior_mode,
                    self.component_mode, self.side_axis, self.side_slice, self.overlay_grid_size,
                    active_surface, tuple(self.selected_chimneys))
        if grid_key != self.grid_cache_key or self.grid_cache is None:
            target_screen = self.screen
            self.screen = pygame.Surface(target_screen.get_size(), pygame.SRCALPHA)
            for y in range(0 if self.light_mode else rows):
                for x in range(columns):
                    x0 = self.grid.x + x*self.grid.width//columns; x1 = self.grid.x + (x+1)*self.grid.width//columns
                    y0 = self.grid.y + y*self.grid.height//rows; y1 = self.grid.y + (y+1)*self.grid.height//rows
                    rect = pygame.Rect(x0,y0,x1-x0,y1-y0)
                    if self.overlay_mode and not self.carve_mode:
                        factor = self.overlay_cell_scale()
                        bounds = self.model.overlay_bounds(active_surface)
                        pygame.draw.rect(self.screen, '#202b38', rect)
                        if bounds is not None:
                            for dy in range(factor):
                                for dx in range(factor):
                                    cell = x*factor+dx, y*factor+dy
                                    if cell[0] >= bounds[0] or cell[1] >= bounds[1]:
                                        continue
                                    sub = pygame.Rect(x0+dx*rect.width//factor, y0+dy*rect.height//factor,
                                                      (dx+1)*rect.width//factor-dx*rect.width//factor,
                                                      (dy+1)*rect.height//factor-dy*rect.height//factor)
                                    texture, color = self.overlay_background(active_surface, *cell)
                                    pygame.draw.rect(self.screen, color, sub)
                                    if texture is not None:
                                        rotation = self.model.roof_texture_rotation if active_surface.startswith('roof_') else 0
                                        self.grid_texture(texture, sub, rotation)
                                    overlay = self.model.overlay_texture_at(active_surface, cell)
                                    if overlay is not None:
                                        key = self.model.overlay_cell_key(active_surface, cell)
                                        self.grid_texture(overlay, sub, crop=self.model.overlay_crops.get(key))
                        pygame.draw.rect(self.screen, '#647789', rect, 1)
                        continue
                    layer = self.model.garden_model() if self.component_mode == 'garden' else self.model
                    side_key = self.side_block(x, y) if self.component_mode == 'side' else None
                    top = None if self.overlay_mode or self.component_mode == 'side' else layer.top_block(x, y)
                    if self.overlay_mode:
                        texture, color = self.overlay_background(active_surface, x, y)
                    elif self.component_mode == 'side':
                        material = (self.model.wall_material_at(side_key[0], side_key[1], side_key[2] + 0.25, self.side_axis)
                                    if side_key is not None else None)
                        texture = material.removeprefix('texture:') if material and material.startswith('texture:') else None
                        color = self.settings['materials'][material]['top'] if material and texture is None else '#202b38'
                    else:
                        texture = (top[1].removeprefix('texture:') if top and top[1].startswith('texture:')
                                   else self.model.floor_texture if top is None else None)
                        color = self.settings['materials'][top[1]]['top'] if top and texture is None else '#202b38'
                    pygame.draw.rect(self.screen, color, rect)
                    if texture is not None:
                        if self.overlay_mode:
                            rotation = self.model.roof_texture_rotation if active_surface.startswith('roof_') else 0
                        elif self.component_mode == 'side':
                            rotation = self.model.wall_texture_rotation
                        elif top is None:
                            rotation = self.model.floor_texture_rotation
                        else:
                            rotation = 0
                        self.grid_texture(texture, rect, rotation)
                    overlay = (self.model.overlay_texture_at(active_surface, (x, y))
                               if self.overlay_mode and self.model.overlay_bounds(active_surface) is not None else None)
                    if overlay is not None:
                        self.grid_texture(overlay, rect)
                    if self.carve_mode and self.model.overlay_bounds(active_surface) is not None:
                        key = self.model.overlay_cell_key(active_surface, (x, y))
                        if key in self.model.recessed:
                            shade = pygame.Surface(rect.size, pygame.SRCALPHA)
                            shade.fill((0, 0, 0, 120))
                            self.screen.blit(shade, rect)
                    pygame.draw.rect(self.screen, '#647789', rect, 1)
                    if self.component_mode == 'chimney':
                        selected = any(i in self.selected_chimneys and item['x0'] <= x <= item['x1']
                                       and item['y0'] <= y <= item['y1']
                                       for i, item in enumerate(self.model.chimneys))
                        occupied = any(item['x0'] <= x <= item['x1'] and item['y0'] <= y <= item['y1']
                                       for item in self.model.chimneys)
                        if occupied:
                            pygame.draw.rect(self.screen, '#65e7aa' if selected else '#f5c86c', rect, 3)
                    if top is not None:
                        label = self.font.render(f'{layer.column_height(x,y):g}', True, '#202b38')
                        self.screen.blit(label, label.get_rect(center=rect.center))
            if self.overlay_mode and not self.carve_mode and self.model.blocks:
                is_gable = active_surface.startswith('gable')
                direct_coords = is_gable or active_surface.startswith('roof_')
                factor = self.overlay_cell_scale()
                _, origin, top_v = self.model.overlay_cell_key(active_surface, (0, 0))
                old_clip = self.screen.get_clip()
                self.screen.set_clip(self.grid)
                for item in self.model.exteriors:
                    if not self.model.exterior_matches(item, active_surface):
                        continue
                    x0 = self.grid.left + (item.u0-(0 if direct_coords else origin))*self.grid.width//(columns*factor)
                    x1 = self.grid.left + (item.u1-(0 if direct_coords else origin)+1)*self.grid.width//(columns*factor)
                    y0 = self.grid.top + (item.v0 if direct_coords else top_v-item.v1)*self.grid.height//(rows*factor)
                    y1 = self.grid.top + (item.v1+1 if direct_coords else top_v-item.v0+1)*self.grid.height//(rows*factor)
                    rect = pygame.Rect(x0,y0,x1-x0,y1-y0)
                    if is_gable:
                        target = self.screen
                        self.screen = pygame.Surface(target.get_size(), pygame.SRCALPHA)
                        self.grid_texture(item.texture, rect)
                        preview = self.screen.subsurface(self.grid).copy()
                        self.screen = target
                        mask = pygame.Surface(self.grid.size, pygame.SRCALPHA)
                        pygame.draw.polygon(mask, 'white', ((self.grid.width//2, 0),
                                                           (self.grid.width-1,self.grid.height-1),
                                                           (0,self.grid.height-1)))
                        preview.blit(mask, (0,0), special_flags=pygame.BLEND_RGBA_MULT)
                        self.screen.blit(preview, self.grid.topleft)
                    else:
                        self.grid_texture(item.texture, rect)
                    pygame.draw.rect(self.screen, '#65e7aa', rect, 2)
                self.screen.set_clip(old_clip)
            self.grid_cache = self.screen.subsurface(self.grid).copy()
            self.grid_cache_key = grid_key
            self.screen = target_screen
        self.screen.blit(self.grid_cache, self.grid.topleft)
        if self.light_mode:
            for i, (key, label) in enumerate((('south', '南面'), ('east', '東面'),
                                              ('roof_bright', '屋根・明'), ('roof_dark', '屋根・暗'))):
                self.text(label, (30, 150+i*65), True)
                self.text(f'{self.model.sunlight[key]}%', (275, 150+i*65), True)
        selection = ((self.drag_start, self.drag_current)
                     if self.drag_start is not None and self.drag_current != self.drag_start else self.selection)
        if selection is not None:
            first, last = selection
            x0, x1 = sorted((first[0], last[0]))
            y0, y1 = sorted((first[1], last[1]))
            left = self.grid.left + x0 * self.grid.width // columns
            top = self.grid.top + y0 * self.grid.height // rows
            right = self.grid.left + (x1 + 1) * self.grid.width // columns
            bottom = self.grid.top + (y1 + 1) * self.grid.height // rows
            highlight = pygame.Surface((right-left, bottom-top), pygame.SRCALPHA)
            highlight.fill((60, 220, 150, 65))
            self.screen.blit(highlight, (left, top))
            pygame.draw.rect(self.screen, '#65e7aa', (left, top, right-left, bottom-top), 3)
        if self.component_mode == 'side':
            for height in range(self.model.max_height):
                row = rows - 2 * height - 1
                y = self.grid.y + row * self.grid.height // rows
                self.text(str(height), (self.grid.right + 5, y), True)
        preview = pygame.Rect(445, 125, max(1, self.panel_x - 460), 500)
        pygame.draw.rect(self.screen, '#263342', preview)
        self.preview_rect = self.preview_original_size = None
        if self.model.blocks or self.model.garden_blocks:
            if data != self.preview_model or preview.size != self.preview_size:
                image, _ = self.painter.render(self.model)
                self.preview_model = data
                self.preview_size = preview.size
                self.preview_original_size = image.get_size()
                self.preview_roof_hit = self.painter.roof_hit.copy()
                self.preview_face_pick = self.painter.face_pick.copy()
                self.preview_face_ids = self.painter.face_ids[:]
                factor = min(preview.width/image.get_width(), preview.height/image.get_height())
                size = (max(1,round(image.get_width()*factor)),max(1,round(image.get_height()*factor)))
                self.preview_image = pygame.transform.scale(image, size)
            else:
                self.preview_original_size = self.preview_roof_hit.get_size()
            self.preview_rect = self.preview_image.get_rect(center=preview.center)
            self.screen.blit(self.preview_image, self.preview_rect)
            if self.overlay_mode and not self.carve_mode and self.preview_face_pick is not None:
                selected = self.OVERLAY_SURFACES[self.overlay_surface_index][0]
                if selected in self.preview_face_ids:
                    value = self.preview_face_ids.index(selected) + 1
                    mask = pygame.mask.from_threshold(self.preview_face_pick, (value, 0, 0, 255), (1, 1, 1, 1))
                    outline = mask.outline()
                    if len(outline) > 1:
                        width, height = self.preview_original_size
                        points = [(self.preview_rect.x + x*self.preview_rect.width//width,
                                   self.preview_rect.y + y*self.preview_rect.height//height) for x,y in outline]
                        pygame.draw.lines(self.screen, '#65e7aa', True, points, 2)
        else:
            self.preview_model = None
            self.preview_image = self.preview_roof_hit = None
            self.preview_face_pick = None
        panel = self.panel_x
        self.text('壁 / 全体', (panel, 116), True)
        self.text('屋根', (panel, 195), True)
        self.text('厚さ', (panel, 306), True)
        self.text(f'{self.model.roof_thickness:g} マス', (panel+205, 306), True)
        self.text('高さ', (panel, 382), True)
        self.text(f'{self.model.roof_rise} マス', (panel+205, 382), True)
        self.text('軒の長さ', (panel, 420), True)
        self.text(f'{self.model.roof_overhang:g} マス', (panel+205, 420), True)
        self.text('三角壁', (panel, 462), True)
        self.text('棟・梁', (panel, 532), True)
        self.text('高さ', (panel, 600), True)
        self.text(f'{self.model.ridge_height:g} マス', (panel+205, 600), True)
        self.text('床', (panel, 642), True)
        if self.component_mode == 'chimney':
            self.text('煙突 / 屋根頂点からの高さ', (panel, 711), True)
            self.text(f'{self.model.chimney_height:g} マス', (panel+205, 742), True)
        if self.texture_names:
            texture = self.texture_names[self.texture_index]
            preview_texture = (f'{self.flip_mode}:{texture}' if self.flip_mode in ('horizontal', 'vertical')
                               else texture)
            self.grid_texture(preview_texture, pygame.Rect(20, 592, 40, 40))
            self.text(f'テクスチャ: {texture}', (20, 640), True)
        else:
            self.text('texture フォルダに画像がありません', (20, 640), True)
        pygame.draw.rect(self.screen, '#344256', self.texture_category_button, border_radius=4)
        self.text(f'種類: {self.texture_category or "すべて"}  ▶',
                  (self.texture_category_button.x + 8, self.texture_category_button.y + 5), True)
        pygame.draw.rect(self.screen, '#202b38', self.texture_area)
        columns, rows, max_scroll = self.texture_layout()
        for row in range(rows):
            for column in range(columns):
                index = (self.texture_scroll+row)*columns+column
                if index >= len(self.texture_names):
                    break
                rect = pygame.Rect(self.texture_area.x+column*72+3, self.texture_area.y+row*72+3, 64, 64)
                self.grid_texture(self.texture_names[index], rect)
                pygame.draw.rect(self.screen, '#65e7aa' if index == self.texture_index else '#647789',
                                 rect, 3 if index == self.texture_index else 1)
        if max_scroll:
            bar_height = max(16, self.texture_area.height * rows // (rows + max_scroll))
            bar_y = self.texture_area.y + (self.texture_area.height-bar_height)*self.texture_scroll//max_scroll
            pygame.draw.rect(self.screen, '#92a6b8', (self.texture_area.right-5, bar_y, 4, bar_height), border_radius=2)
        self.text(self.status, (20, self.screen.get_height()-35), True)
        instructions = ('横断面をクリック・ドラッグして既存ブロックを塗り替えます' if self.component_mode == 'side' else '＋／−で明るさを調整。建物の保存時に記録されます' if self.light_mode else (('ドラッグ: 指定した深さに削る  右クリック: 元に戻す' if self.carve_mode else
                         'ドラッグ: 範囲に1枚  右クリック: 画像を消す' if self.exterior_mode else
                         'ドラッグ: 範囲に繰返し  右クリック: 方眼を消す') if self.overlay_mode else
                        'クリック: １段積む  右クリック: １段消す  範囲選択中: ホイールで増減'))
        self.text(instructions, (20, self.screen.get_height()-65), True)
        if self.dialog is not None:
            dim = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
            dim.fill((0, 0, 0, 175))
            self.screen.blit(dim, (0, 0))
            pygame.draw.rect(self.screen, '#263342', (200, 150, 750, 500), border_radius=8)
            title = {'save_menu': '保存方法を選ぶ', 'save': '名前を付けて保存',
                     'load': '建築データを読み込む', 'new_confirm': '新規作成',
                     'delete_confirm': '建築データを削除'}[self.dialog]
            self.text(title, (235, 165))
            if self.dialog == 'load':
                first = self.dialog_index // 8 * 8
                for row, path in enumerate(self.dialog_files[first:first+8]):
                    rect = pygame.Rect(250, 210+row*40, 600, 36)
                    pygame.draw.rect(self.screen, '#297d68' if first+row == self.dialog_index else '#344256', rect, border_radius=4)
                    label = '以前の project.yml' if path == PROJECT else path.name
                    self.text(label, (rect.x+8, rect.y+6), True)
                if not self.dialog_files:
                    self.text('保存された建築データはありません', (250, 220), True)
                self.text('上下キー・ホイールで選択', (250, 550), True)
                rect = pygame.Rect(250, 585, 180, 38)
                pygame.draw.rect(self.screen, '#344256', rect, border_radius=4)
                self.text('新規作成', (rect.x+10, rect.y+7), True)
                rect = pygame.Rect(450, 585, 160, 38)
                pygame.draw.rect(self.screen, '#773e45' if self.dialog_files else '#344256', rect, border_radius=4)
                self.text('選択を削除', (rect.x+10, rect.y+7), True)
            elif self.dialog == 'save_menu':
                for index, label in enumerate(('名前を付けて保存', '上書き保存')):
                    rect = pygame.Rect(250, 220+index*50, 450, 40)
                    pygame.draw.rect(self.screen, '#297d68' if index == self.dialog_index else '#344256', rect, border_radius=4)
                    self.text(label, (rect.x+10, rect.y+7), True)
            elif self.dialog == 'new_confirm':
                self.text('現在の編集内容を閉じて、新規作成しますか？', (250, 230), True)
                self.text('未保存の変更は失われます', (250, 270), True)
            elif self.dialog == 'delete_confirm':
                self.text(f'{self.dialog_files[self.dialog_index].name} を削除しますか？', (250, 230), True)
                self.text('編集用YAMLのみ削除します。PNGとAsepriteは残ります', (250, 270), True)
            else:
                pygame.draw.rect(self.screen, '#141d27', (250, 220, 600, 44), border_radius=4)
                self.text(self.dialog_text + self.dialog_pending + self.dialog_composition + '｜', (260, 228))
                self.text('名前を入力して Enter。Escでキャンセル', (250, 280), True)
            self.text(self.status, (235, 545), True)
            for rect, label in ((pygame.Rect(650, 585, 130, 38), '決定'),
                                (pygame.Rect(800, 585, 130, 38), 'キャンセル')):
                pygame.draw.rect(self.screen, '#344256', rect, border_radius=4)
                self.text(label, (rect.x+10, rect.y+7), True)
        pygame.display.flip()


def main():
    pygame.init()
    try:
        screen = pygame.display.set_mode((1400, 900))
        pygame.display.set_caption('建築ツール')
        app = BuildingBuilder(screen)
        clock = pygame.time.Clock()
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE and app.dialog is None):
                    running = False
                else:
                    app.event(event)
            app.draw()
            clock.tick(30)
    finally:
        pygame.quit()


if __name__ == '__main__':
    main()
