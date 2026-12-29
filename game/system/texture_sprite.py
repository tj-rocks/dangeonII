"""保存されたテクスチャスプライトを表示用のコマへ展開する。"""

from pathlib import Path
import json
from math import isfinite

from PIL import Image
import pygame


FRAME_COUNT_KEY = 'texture_frame_count'


def validate_frame_choice(config) -> dict:
    """コマ数ごとの重みと、未指定時の均等抽選を検証する（村の配置とダンジョンのランダム配置で共用）。"""
    if not isinstance(config, dict) or config.get('default') != 'uniform':
        raise ValueError('texture_frame_choice.default must be uniform.')
    weights = config.get('weights_by_frame_count')
    if not isinstance(weights, dict):
        raise ValueError('texture_frame_choice.weights_by_frame_count must be a mapping.')
    for count, values in weights.items():
        if (type(count) is not int or count < 2 or not isinstance(values, list) or len(values) != count
                or any(type(value) not in (int, float) or not isfinite(value) or value < 0 for value in values)
                or sum(values) <= 0):
            raise ValueError(f'Invalid texture frame weights for {count!r}.')
    return weights


def building_footprint(grid: dict) -> tuple[int, int]:
    """旧形式の正方形と新形式の幅・奥行きを共通の組にする。"""
    value = grid['footprint_tiles']
    if type(value) is int and value > 0:
        return value, value
    if isinstance(value, list) and len(value) == 2 and all(type(v) is int and v > 0 for v in value):
        return tuple(value)
    raise ValueError('不正な建物のマス数です')


def editor_texture_paths(root: Path, editor: str) -> tuple[Path, ...]:
    """各エディタが使う素材PNGだけを、原稿フォルダを除いて列挙する。

    rootはテクスチャのルート（game/assets/texture）。村用素材はその下のvillage/にあり、
    村エディタはcommon・nature・water、建築エディタはcommon・buildingだけを使う。
    """
    groups = {'village': {'common', 'nature', 'water'}, 'building': {'common', 'building'}}
    if editor not in groups:
        raise ValueError(f'Unknown texture editor: {editor}')
    paths = []
    for path in root.rglob('*'):
        relative = path.relative_to(root)
        if (not path.is_file() or path.suffix.lower() != '.png' or 'asperite' in relative.parts
                or len(relative.parts) < 3 or relative.parts[0] != 'village'
                or relative.parts[1] not in groups[editor]):
            continue
        if not path.name.endswith('.sprite.png') and path.with_name(path.stem + '.sprite.png').is_file():
            continue
        paths.append(path)
    return tuple(sorted(paths))


def load_building_grid(path: Path):
    """補正ツールがPNGに記録した基礎情報を読む。"""
    with Image.open(path) as image:
        value = image.info.get('building_grid')
        if value is None:
            return None
        try:
            grid = json.loads(value)
            canvas, tile, front = (grid[key] for key in ('canvas', 'tile_pixels', 'front_corner'))
            width, depth = building_footprint(grid)
            frames = int(image.info.get(FRAME_COUNT_KEY, 1))
            if (not isinstance(canvas, list) or len(canvas) != 2
                    or not isinstance(tile, list) or len(tile) != 2
                    or not isinstance(front, list) or len(front) != 2
                    or any(type(v) is not int or v <= 0 for v in (*canvas, *tile))
                    or any(type(v) is not int or v < 0 for v in front)
                    or frames <= 0
                    or image.size != (canvas[0] * frames, canvas[1])
                    or front[0] >= canvas[0] or front[1] >= canvas[1]):
                raise ValueError('不正な基礎設定です')
            cells = grid.get('ground_cells')
            if cells is not None and (not isinstance(cells, list) or any(
                not isinstance(cell, list) or len(cell) != 2 or
                type(cell[0]) is not int or type(cell[1]) is not int or
                not 0 <= cell[0] < width or not 0 <= cell[1] < depth for cell in cells
            ) or len({tuple(cell) for cell in cells}) != len(cells)):
                raise ValueError('不正な接地面です')
            height = grid.get('shadow_height_tiles')
            if height is not None and (type(height) not in (int, float) or not isfinite(height) or height <= 0):
                raise ValueError('不正な影の高さです')
            return grid
        except (ValueError, TypeError, KeyError) as error:
            raise ValueError(f'建物の基礎情報が不正です: {path}') from error


def load_texture_sprite(path: Path, *, first_frame_only=False) -> tuple[pygame.Surface, ...]:
    """通常のPNG、書き出した横並びスプライト、アニメーションPNGを読む。"""
    with Image.open(path) as image:
        count = int(image.info.get(FRAME_COUNT_KEY, 1))
        if count < 1 or image.width % count:
            raise ValueError(f'Invalid texture sprite frame count: {path}')
        if count > 1:
            width = image.width // count
            strip = image.convert('RGBA')
            frames = []
            for x in range(0, width if first_frame_only else image.width, width):
                frame = strip.crop((x, 0, x + width, image.height))
                frames.append(pygame.image.frombytes(frame.tobytes(), frame.size, 'RGBA'))
            return tuple(frames)
        frames = []
        count = 1 if first_frame_only else getattr(image, 'n_frames', 1)
        for index in range(count):
            image.seek(index)
            frame = image.convert('RGBA')
            frames.append(pygame.image.frombytes(frame.tobytes(), frame.size, 'RGBA'))
        return tuple(frames)
