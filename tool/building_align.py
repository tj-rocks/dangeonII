"""建物の基礎の3点を指定し、村のひし形グリッドへ合わせる。"""

import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops, PngImagePlugin
from shutil import which
from tempfile import TemporaryDirectory

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.system.texture_export import MAC_ASEPRITE, _export_sprite
from game.system.texture_sprite import FRAME_COUNT_KEY


FORMATS = ((256, 256, 4), (256, 512, 4), (512, 512, 8))


def read_frames(path):
    """通常画像と、ゲーム用の横並びスプライトを1コマずつ読み込む。"""
    with Image.open(path) as image:
        count = int(image.info.get(FRAME_COUNT_KEY, 1))
        if count < 1 or image.width % count:
            raise ValueError('画像のコマ数が正しくありません')
        width = image.width // count
        image = image.convert('RGBA')
        return [image.crop((i * width, 0, (i + 1) * width, image.height)) for i in range(count)]


def inverse_transform(points, format_spec):
    """垂直方向を保ち、左右の基礎辺をひし形へ合わせる逆変換。"""
    if len(points) != 3:
        raise ValueError('基礎の左・手前・右の3点を選んでください')
    width, height, tiles = format_spec
    left, front, right = points
    # 出力座標から元画像への逆変換を直接求める。
    half_width, half_height = tiles * 32, tiles * 16
    center_x, center_y = width / 2, height - 1
    horizontal = (right[0] - left[0]) / (2 * half_width)
    vertical_tilt = (right[1] - left[1]) / (2 * half_width)
    vertical_scale = (2 * front[1] - left[1] - right[1]) / (2 * half_height)
    if horizontal <= 0 or vertical_scale <= 1e-5:
        raise ValueError('3点が直線上です。基礎の角を指定してください')
    middle_x = (left[0] + right[0]) / 2
    return (horizontal, 0, middle_x - horizontal * center_x,
            vertical_tilt, vertical_scale,
            front[1] - vertical_tilt * center_x - vertical_scale * center_y)


def aligned_image(image, points, format_spec):
    """建物の垂直線を保ちつつ、基礎の左右の角度を調整する。"""
    width, height, _ = format_spec
    return image.transform((width, height), Image.Transform.AFFINE, inverse_transform(points, format_spec),
                           resample=Image.Resampling.NEAREST)


def save_frames(frames, path, grid=None):
    """フレーム付きPNGを保存し、ゲームとエディタでアニメーションを維持する。"""
    width, height = frames[0].size
    sheet = Image.new('RGBA', (width * len(frames), height))
    for index, frame in enumerate(frames):
        sheet.paste(frame, (width * index, 0))
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text(FRAME_COUNT_KEY, str(len(frames)))
    if grid is not None:
        metadata.add_text('building_grid', json.dumps(grid))
    sheet.save(path, pnginfo=metadata)


def image_exceeds_canvas(image, points, format_spec):
    """変換後の不透明領域が出力キャンバスを越えるか調べる。"""
    alpha = image.getchannel('A')
    bounds = alpha.getbbox()
    if bounds is None:
        return False
    width, height, _ = format_spec
    ax, bx, offset_x, ay, by, offset_y = inverse_transform(points, format_spec)
    determinant = ax * by - bx * ay
    if abs(determinant) < 1e-5:
        raise ValueError('3点が直線上です')
    for y in range(bounds[1], bounds[3]):
        for x in range(bounds[0], bounds[2]):
            if alpha.getpixel((x, y)) < 128:
                continue
            dx, dy = x - offset_x, y - offset_y
            out_x = (dx * by - dy * bx) / determinant
            out_y = (dy * ax - dx * ay) / determinant
            if out_x < -1 or out_x > width + 1 or out_y < -1 or out_y > height + 1:
                return True
    return False


def estimate_base_points(frames):
    """透明背景の建物の輪郭から、基礎の左・手前・右を推定する。"""
    alpha = frames[0].getchannel('A')
    for frame in frames[1:]:
        alpha = ImageChops.lighter(alpha, frame.getchannel('A'))
    alpha = alpha.point(lambda value: 255 if value >= 128 else 0)
    bounds = alpha.getbbox()
    if bounds is None or alpha.getextrema()[0] == 255:
        raise ValueError('透明な背景と建物本体が必要です')
    left, top, right, bottom = bounds
    scan_y = max(top, min(bottom - 1, round(bottom - 0.27 * (bottom - top))))
    xs = [x for x in range(left, right) if alpha.getpixel((x, scan_y)) >= 128]
    if len(xs) < 2:
        raise ValueError('基礎の左右を推定できません')
    def lowest(x):
        return max(y for y in range(scan_y, bottom) if alpha.getpixel((x, y)) >= 128)
    bottom_xs = [x for x in range(left, right) if alpha.getpixel((x, bottom - 1)) >= 128]
    if not bottom_xs:
        raise ValueError('基礎の手前を推定できません')
    return ((xs[0], lowest(xs[0])),
            (sum(bottom_xs) / len(bottom_xs), bottom - 1),
            (xs[-1], lowest(xs[-1])))


def read_source(path):
    """Asepriteも原本を変えず一時的に展開する。"""
    if path.suffix.lower() == '.png':
        return read_frames(path)
    executable = which('aseprite') or (str(MAC_ASEPRITE) if MAC_ASEPRITE.is_file() else None)
    if executable is None:
        raise ValueError('Aseprite CLIが見つかりません')
    with TemporaryDirectory() as temp:
        exported = Path(temp) / 'sprite.png'
        _export_sprite(path, exported, executable)
        return read_frames(exported)


def default_format(frame):
    width, height = frame.size
    return FORMATS[2] if width >= 400 else FORMATS[1] if height >= 400 else FORMATS[0]


def process_directory(input_dir, output_dir, selected_format=None):
    """入力フォルダの画像を一括補正し、別フォルダに保存する。"""
    input_dir, output_dir = Path(input_dir).resolve(), Path(output_dir).resolve()
    if not input_dir.is_dir():
        raise ValueError(f'入力フォルダがありません: {input_dir}')
    if input_dir == output_dir:
        raise ValueError('入力と出力は別フォルダにしてください')
    files = sorted(path for path in input_dir.iterdir()
                   if path.is_file() and path.suffix.lower() in ('.png', '.ase', '.aseprite'))
    output_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for source in files:
        stem = source.name.removesuffix('.sprite.png').removesuffix(source.suffix)
        target = output_dir / f'{stem}_aligned.png'
        if target.exists():
            print(f'スキップ（出力済み）: {target.name}')
            continue
        try:
            frames = read_source(source)
            points = estimate_base_points(frames)
            output_format = selected_format or default_format(frames[0])
            width, height, tiles = output_format
            if any(image_exceeds_canvas(frame, points, output_format) for frame in frames):
                output_format = (width * 2, height * 2, tiles)
            if any(image_exceeds_canvas(frame, points, output_format) for frame in frames):
                raise ValueError('画像の全体を収められません。基礎の推定位置を確認してください')
            corrected = [aligned_image(frame, points, output_format) for frame in frames]
            width, height, tiles = output_format
            grid = {'canvas': [width, height], 'footprint_tiles': tiles,
                    'tile_pixels': [64, 32], 'front_corner': [width // 2, height - 1]}
            save_frames(corrected, target, grid)
            print(f'{source.name} → {target.name}  基礎: {points}  '
                  f'画像: {width}x{height} / {tiles}x{tiles}マス')
        except (OSError, ValueError, KeyError) as error:
            failures += 1
            print(f'補正できません: {source.name}: {error}', file=sys.stderr)
    if not files:
        print(f'画像がありません: {input_dir}')
    return failures


def main():
    parser = argparse.ArgumentParser(description='入力フォルダの建物画像をひし形グリッドへ一括補正する')
    base = Path(__file__).resolve().parents[1] / 'tmp_sprites' / 'building_align'
    parser.add_argument('--input', type=Path, default=base / 'input', help='入力フォルダ')
    parser.add_argument('--output', type=Path, default=base / 'output', help='出力フォルダ')
    parser.add_argument('--size', choices=('256x256', '256x512', '512x512'),
                        help='出力サイズ（省略時は入力から選択）')
    args = parser.parse_args()
    sizes = dict(zip(('256x256', '256x512', '512x512'), FORMATS))
    try:
        return 1 if process_directory(args.input, args.output, sizes.get(args.size)) else 0
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    raise SystemExit(main())
