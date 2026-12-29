"""武器パーツ（剣・槍・斧棍棒・杖・短剣）の下書きを、武器種ごとのAseprite（パーツ別レイヤー、1パターン1フレーム）へ書き出す。

下書きは手直し前提。基準画像（34×17px）に描いた形を4倍へ拡大して書き出す。
"""
import json
from pathlib import Path
from shutil import which
from subprocess import CalledProcessError, run
from tempfile import TemporaryDirectory

from PIL import Image

from game.system.configuration import load_settings
from tool import weapon_parts_patterns

MAC_ASEPRITE = Path('/Applications/Aseprite.app/Contents/MacOS/aseprite')
ROOT = Path(__file__).resolve().parents[1]
PARTS = ('blade', 'guard', 'hilt')


def part_name(config: dict, weapon: str, kind: str) -> str:
    """武器種ごとのパーツ名（Asepriteのレイヤー名）。"""
    return config['weapon_types'][weapon]['parts'][kind]['name']


def colors_key(config: dict, weapon: str, kind: str) -> str:
    """パーツが使う色セット（palette・colorsのキー）。"""
    return config['weapon_types'][weapon]['parts'][kind]['colors']


class PartCanvas:
    """基準解像度のパーツ画像。行の位置（上辺・中央・下辺）で3階調に塗る。"""

    def __init__(self, config: dict, colors: str) -> None:
        self.config = config
        self.size = tuple(config['base_size'])
        self.image = Image.new('RGBA', self.size, (0, 0, 0, 0))
        self.palette = {tone: tuple(color) for tone, color in config['palette'][colors].items()}

    def put(self, x: int, y: int, tone: str) -> None:
        if 0 <= x < self.size[0] and 0 <= y < self.size[1]:
            self.image.putpixel((x, y), (*self.palette[tone], 255))

    def column(self, x: int, top: int, bottom: int) -> None:
        """縦1列を、上辺を明るく、下辺を暗く、間を基本色で塗る。"""
        for y in range(top, bottom + 1):
            tone = 'light' if y == top else ('shade' if y == bottom and bottom > top else 'body')
            self.put(x, y, tone)


# ---- 刀身: 根元(x0)から先端(tip)まで。axisは中心線の行 ----

def _blade(canvas, x0, tip, axis, half, *, bend=0.0, wave=0, notch=False, groove=False, taper=3):
    """halfは中心からの半幅（関数または整数）。bendは先へ向かう上反り、waveは波打ち。"""
    for x in range(x0, tip + 1):
        t = (x - x0) / max(1, tip - x0)
        h = half(t) if callable(half) else half
        if x > tip - taper:
            h = min(h, max(0, tip - x))
        center = axis - round(bend * t * t * 4) + (round(wave * ((x - x0) % 4 in (0, 1)) - wave / 2) if wave else 0)
        top, bottom = center - h, center + h
        if notch and (x - x0) % 3 == 2:
            bottom -= 1
        canvas.column(x, top, bottom)
        if groove and h >= 2 and x < tip - 3 and x > x0 + 1:
            canvas.put(x, center, 'shade')
    if bend == 0 and not wave and taper:
        canvas.put(tip, axis, 'light')


def _single_edge(canvas, x0, tip, axis, half):
    """反りのない片刃。背（上辺）は直線、刃（下辺）だけが先端で背へ斜めに寄る。"""
    slope_start = tip - 2 * half
    for x in range(x0, tip + 1):
        bottom = axis + half - max(0, x - slope_start)
        canvas.column(x, axis - half, max(bottom, axis - half))


def blade_patterns(config):
    start, axis = config['blade_start_x'], config['axis_row']
    grip_x = config['grip'][0]
    lengths = config['blade_length_range']
    low, high = lengths
    patterns = [
        ('直刀',       lambda c, t: _blade(c, start, grip_x + 22, axis, 2)),
        ('幅広',       lambda c, t: _blade(c, start, grip_x + 19, axis, 3, taper=4)),
        ('細身',       lambda c, t: _blade(c, start, grip_x + low + 12, axis, 1, taper=2)),
        ('木の葉',     lambda c, t: _blade(c, start, grip_x + 21, axis, lambda t: 2 if t < 0.2 else (3 if t < 0.75 else 2), taper=4)),
        ('反り',       lambda c, t: _blade(c, start, grip_x + 21, axis, 2, bend=1.0)),
        ('樋入り',     lambda c, t: _blade(c, start, grip_x + 23, axis, 3, groove=True)),
        ('鋸刃',       lambda c, t: _blade(c, start, grip_x + 19, axis, 3, notch=True)),
        ('平頭',       lambda c, t: _blade(c, start, grip_x + 20, axis, 3, taper=0)),
        ('楔形',       lambda c, t: _blade(c, start, grip_x + high - 1, axis, lambda t: round(3 * (1 - t)) + 0, taper=1)),
        ('片刃',       lambda c, t: _single_edge(c, start, grip_x + 22, axis, 2)),
    ]
    return patterns


# ---- 鍔: 刀身の根元の手前（guard_x付近） ----

def _bar(canvas, x, top, bottom):
    canvas.column(x, top, bottom)


def guard_patterns(config):
    g, a = config['guard_x'], config['axis_row']

    def bar(c, t):
        for x in (g, g + 1):
            _bar(c, x, a - 3, a + 3)

    def thin(c, t):
        _bar(c, g, a - 4, a + 4)

    def wide(c, t):
        for x in (g, g + 1):
            _bar(c, x, a - 5, a + 5)

    def hook(c, t):
        for x in (g, g + 1):
            _bar(c, x, a - 3, a + 3)
        for y in (a - 4, a + 4):
            c.put(g + 2, y, 'body')

    def disc(c, t):
        for dx, half in ((0, 2), (1, 3), (2, 2)):
            _bar(c, g + dx, a - half, a + half)

    def diamond(c, t):
        for dx, half in ((0, 1), (1, 3), (2, 1)):
            _bar(c, g + dx, a - half, a + half)

    def wings(c, t):
        for dy in range(1, 6):
            x = g if dy < 4 else g + 1
            c.put(x, a - dy, 'light' if dy == 5 else 'body')
            c.put(x, a + dy, 'shade' if dy == 5 else 'body')
        for y in range(a - 1, a + 2):
            c.put(g, y, 'body')

    def stepped(c, t):
        _bar(c, g, a - 4, a + 4)
        _bar(c, g + 1, a - 2, a + 2)

    def gem(c, t):
        for x in (g, g + 1):
            _bar(c, x, a - 3, a + 3)
        for y in range(a - 1, a + 2):  # 中央の宝石（明るい色）
            c.put(g, y, 'light')
            c.put(g + 1, y, 'light')
        c.put(g + 1, a - 4, 'body')
        c.put(g + 1, a + 4, 'shade')

    def mini(c, t):
        for x in (g, g + 1):
            _bar(c, x, a - 1, a + 1)

    return [('平型', bar), ('細十字', thin), ('大型', wide), ('鉤型', hook), ('円盤', disc),
            ('菱形', diamond), ('翼型', wings), ('段付き', stepped), ('宝飾', gem), ('小型', mini)]


# ---- 柄: 持ち手(grip)を中心に、鍔の手前まで ----

def hilt_patterns(config):
    gx, a = config['grip']
    end = config['guard_x'] - 1  # 鍔の直前

    def shaft(c, left, half=1, stripes=False, taper=False):
        for x in range(left, end + 1):
            h = half
            if taper and x < left + 3:
                h = max(0, half - 1)
            c.column(x, a - h, a + h)
            if stripes and (x - left) % 2 == 1:
                for y in range(a - h, a + h + 1):
                    c.put(x, y, 'shade')

    def plain(c, t):
        shaft(c, gx - 4)

    def wrapped(c, t):
        shaft(c, gx - 4, stripes=True)

    def long_round(c, t):
        shaft(c, gx - 5)
        for y in (a - 1, a, a + 1):
            c.put(gx - 6, y, 'light' if y == a - 1 else 'body')
        c.put(gx - 7, a, 'body')

    def thick(c, t):
        shaft(c, gx - 3, half=2)

    def round_pommel(c, t):
        shaft(c, gx - 3)
        for dx, half in ((-5, 1), (-4, 2)):
            c.column(gx + dx, a - half, a + half)

    def disc_pommel(c, t):
        shaft(c, gx - 3)
        c.column(gx - 5, a - 3, a + 3)
        c.column(gx - 4, a - 3, a + 3)

    def spike(c, t):
        shaft(c, gx - 3)
        c.put(gx - 4, a, 'body')
        c.put(gx - 5, a, 'light')

    def segmented(c, t):
        for x in range(gx - 4, end + 1):
            c.column(x, a - 1, a + 1)
            if (x - gx) % 3 == 0:
                for y in range(a - 2, a + 3):
                    c.put(x, y, 'shade')

    def tapered(c, t):
        shaft(c, gx - 4, half=2, taper=True)

    def short_big(c, t):
        shaft(c, gx - 1)
        for dx, half in ((-5, 1), (-4, 3), (-3, 3), (-2, 1)):
            c.column(gx + dx, a - half, a + half)

    return [('素直', plain), ('巻き', wrapped), ('長尻', long_round), ('太柄', thick), ('丸頭', round_pommel),
            ('円盤頭', disc_pommel), ('尖り頭', spike), ('節入り', segmented), ('先細り', tapered), ('短柄大頭', short_big)]


def dagger_blade_patterns(config):
    """短剣の刀身。剣の形を短く細くしたもの。"""
    start, axis = config['blade_start_x'], config['axis_row']
    grip_x = config['grip'][0]
    return [
        ('直刃',   lambda c, t: _blade(c, start, grip_x + 14, axis, 1, taper=2)),
        ('幅広',   lambda c, t: _blade(c, start, grip_x + 13, axis, 2, taper=3)),
        ('針',     lambda c, t: _blade(c, start, grip_x + 15, axis, 0, taper=1)),
        ('木の葉', lambda c, t: _blade(c, start, grip_x + 14, axis, lambda t: 1 if t < 0.2 else (2 if t < 0.7 else 1), taper=3)),
        ('反り',   lambda c, t: _blade(c, start, grip_x + 14, axis, 1, bend=1.0, taper=2)),
        ('樋入り', lambda c, t: _blade(c, start, grip_x + 15, axis, 2, groove=True, taper=3)),
        ('鋸刃',   lambda c, t: _blade(c, start, grip_x + 13, axis, 2, notch=True, taper=3)),
        ('平頭',   lambda c, t: _blade(c, start, grip_x + 13, axis, 2, taper=0)),
        ('楔形',   lambda c, t: _blade(c, start, grip_x + 14, axis, lambda t: round(2 * (1 - t)), taper=1)),
        ('片刃',   lambda c, t: _single_edge(c, start, grip_x + 14, axis, 1)),
    ]


PATTERNS = {
    'sword': {'blade': blade_patterns, 'guard': guard_patterns, 'hilt': hilt_patterns},
    'dagger': {'blade': dagger_blade_patterns, 'guard': guard_patterns, 'hilt': hilt_patterns},
    **weapon_parts_patterns.PATTERNS,
}


def render_part(config: dict, kind: str, weapon: str = 'sword') -> list[tuple[str, Image.Image]]:
    """武器種・パーツ種別の全パターンを、拡大後の画像で返す。"""
    scale = config['scale']
    frames = []
    patterns = PATTERNS[weapon][kind](config)
    if len(patterns) != config['count']:
        raise ValueError(f'{kind}のパターン数がcount({config["count"]})と一致しません')
    for name, draw in patterns:
        canvas = PartCanvas(config, colors_key(config, weapon, kind))
        draw(canvas, name)
        frames.append((name, canvas.image.resize((canvas.size[0] * scale, canvas.size[1] * scale), Image.NEAREST)))
    return frames


def guide_image(config: dict) -> Image.Image:
    """持ち手の位置と刀身の中心線を示す、書き出し前に非表示にするガイド。"""
    scale = config['scale']
    width, height = (value * scale for value in config['base_size'])
    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    guide = config['guide']
    gx, gy = (value * scale for value in config['grip'])
    axis = config['axis_row'] * scale + scale // 2
    for x in range(0, width, 2):
        image.putpixel((x, axis), tuple(guide['axis_color']))
    for dx in range(scale):
        for dy in range(scale):
            if dx in (0, scale - 1) or dy in (0, scale - 1):
                image.putpixel((gx + dx, gy + dy), tuple(guide['grip_color']))
    return image


def glow_draft(config: dict, blade: Image.Image) -> Image.Image:
    """発光マスクの下書き。刀身の中心を通る1マス幅の線（フラー）。手直しで形を変えてよい。"""
    scale = config['scale']
    result = Image.new('RGBA', blade.size, (0, 0, 0, 0))
    alpha = blade.getchannel('A')
    columns = {}
    for bx in range(blade.width // scale):
        rows = [y for y in range(blade.height) if alpha.getpixel((bx * scale + scale // 2, y)) > 0]
        if rows:
            columns[bx] = (rows[0] + rows[-1]) // 2
    if not columns:
        return result
    first, last = min(columns), max(columns)
    for bx, center in columns.items():
        if first + 2 <= bx <= last - 3:
            top = center // scale * scale
            for dx in range(scale):
                for dy in range(scale):
                    result.putpixel((bx * scale + dx, top + dy), tuple(config['glow_draft_color']))
    return result


def lua(value) -> str:
    """Luaの文字列リテラル。日本語を含むパスは\\uエスケープにせず、そのまま書く。"""
    return json.dumps(str(value), ensure_ascii=False)


def export_parts(output_dir: Path | None = None, executable: str | None = None, weapon: str = 'sword') -> Path:
    """武器種のパーツを別レイヤーに、パターンをフレームにした1つの.asepriteへ書き出す。"""
    config = load_settings('weapon_parts.yml')
    executable = executable or which('aseprite') or (str(MAC_ASEPRITE) if MAC_ASEPRITE.is_file() else None)
    if executable is None:
        raise ValueError('Aseprite CLIが見つかりません')
    output_dir = output_dir or ROOT / config['output_dir']
    output_dir.mkdir(parents=True, exist_ok=True)
    width, height = (value * config['scale'] for value in config['base_size'])
    parts = {kind: render_part(config, kind, weapon) for kind in PARTS}
    target = output_dir / config['weapon_types'][weapon]['sprite_name']
    with TemporaryDirectory() as temp:
        root = Path(temp)
        guide_path = root / 'guide.png'
        guide_image(config).save(guide_path)
        lines = [f'local s = Sprite({width}, {height}, ColorMode.RGB)']
        for index in range(2, config['count'] + 1):
            lines.append(f's:newEmptyFrame({index})')
        # 下のレイヤーから順に作る。後に作るほど手前に重なる（柄が最前面）。
        for layer_index, kind in enumerate(PARTS, start=1):
            lines.append('local layer = s.layers[1]' if layer_index == 1 else 'layer = s:newLayer()')
            lines.append(f'layer.name = {json.dumps(part_name(config, weapon, kind), ensure_ascii=False)}')
            for index, (_, image) in enumerate(parts[kind], start=1):
                path = root / f'{kind}_{index:02d}.png'
                image.save(path)
                lines.append(f's:newCel(layer, {index}, Image{{fromFile={lua(path)}}}, Point(0,0))')
        lines.append('local glow = s:newLayer()')
        lines.append(f"glow.name = {json.dumps(config['glow_layer_name'], ensure_ascii=False)}")
        for index, (_, image) in enumerate(parts['blade'], start=1):
            path = root / f'glow_{index:02d}.png'
            glow_draft(config, image).save(path)
            lines.append(f's:newCel(glow, {index}, Image{{fromFile={lua(path)}}}, Point(0,0))')
        lines.append('local guide = s:newLayer()')
        lines.append(f"guide.name = {json.dumps(config['guide']['layer_name'])}")
        for index in range(1, config['count'] + 1):
            lines.append(f's:newCel(guide, {index}, Image{{fromFile={lua(guide_path)}}}, Point(0,0))')
        for index in range(config['count']):
            names = '・'.join(parts[kind][index][0] for kind in PARTS)
            lines.append(f'local tag = s:newTag({index + 1}, {index + 1})')
            lines.append(f'tag.name = {json.dumps(f"{index + 1:02d} {names}", ensure_ascii=False)}')
        lines.append(f's:saveAs({lua(target)})')
        script = root / 'build.lua'
        script.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        try:
            run([executable, '-b', '--script', str(script)], check=True, capture_output=True)
        except (OSError, CalledProcessError) as error:
            detail = (getattr(error, 'stderr', b'') or b'').decode(errors='replace')[:300]
            raise ValueError(f'Asepriteの書き出しに失敗しました: {detail}') from error
    return target


def contact_sheet(config: dict, picks: list[tuple[int, int, int]], weapon: str = 'sword') -> Image.Image:
    """パーツの組み合わせを重ねて確認用の1枚にする（組み合わせの見え方の確認用）。"""
    parts = {kind: [image for _, image in render_part(config, kind, weapon)] for kind in PARTS}
    width, height = (value * config['scale'] for value in config['base_size'])
    sheet = Image.new('RGBA', (width * 2, height * ((len(picks) + 1) // 2)), (40, 48, 60, 255))
    for i, (b, g, h) in enumerate(picks):
        cell = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        for kind, index in (('blade', b), ('guard', g), ('hilt', h)):
            cell.alpha_composite(parts[kind][index])
        sheet.alpha_composite(cell, ((i % 2) * width, (i // 2) * height))
    return sheet


if __name__ == '__main__':
    # 手直し済みの原稿を消さないよう、まだ無い武器種だけを書き出す
    settings = load_settings('weapon_parts.yml')
    for weapon_id, entry in settings['weapon_types'].items():
        if (ROOT / settings['output_dir'] / entry['sprite_name']).exists():
            print(f'skip（既にあります）: {entry["sprite_name"]}')
        else:
            print(export_parts(weapon=weapon_id))
