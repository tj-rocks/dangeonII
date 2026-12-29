"""槍・斧棍棒・杖の下書きパターン（各パーツ10種）。基準画像（34×17px）上で描く。

スロットは剣と共通: blade=先端側の主要パーツ、guard=中間（柄・軸）、hilt=根元側（石突）。
形状の数値はパターンの定義としてコードに置く。位置・色・名前は`weapon_parts.yml`で管理する。
"""

SHAFT_RANGES = {'spear': (3, 22), 'axe': (3, 24), 'staff': (3, 26)}  # 柄・軸のx範囲（右端は先端パーツの左端。重ね順で先端を隠さない）
HEAD_START = {'spear': 22, 'axe': 24, 'staff': 26}  # 先端パーツの左端x
BUTT_WIDTH = 4  # 石突の幅（x=0..3）


def _profile(canvas, x0, axis, halves):
    """左から右へ、各列の半幅を指定して塗る（穂先・柄の太さ用）。"""
    for i, half in enumerate(halves):
        canvas.column(x0 + i, axis - half, axis + half)


def _span(canvas, x0, axis, columns):
    """左から右へ、各列の（上端, 下端）を軸からの相対位置で指定して塗る。"""
    for i, (top, bottom) in enumerate(columns):
        canvas.column(x0 + i, axis + top, axis + bottom)


def _art(canvas, x0, axis, rows):
    """文字で描く。'+'=明 '#'=中 '-'=暗 '.'=空。中央の行が軸に重なる。"""
    tones = {'+': 'light', '#': 'body', '-': 'shade'}
    top = axis - len(rows) // 2
    for dy, row in enumerate(rows):
        for dx, char in enumerate(row):
            if char in tones:
                canvas.put(x0 + dx, top + dy, tones[char])


# ---- 槍の穂先 ----

def spear_heads(config):
    x0, a = HEAD_START['spear'], config['axis_row']

    def bar(c, x, top, bottom):
        c.column(x, top, bottom)

    def cross(c, t):
        _profile(c, x0, a, [1] * 9 + [0])
        bar(c, x0 + 3, a - 4, a + 4)

    def sickle(c, t):
        _profile(c, x0, a, [1] * 9 + [0])
        bar(c, x0 + 3, a - 4, a - 1)
        c.put(x0 + 4, a - 4, 'body')

    def trident(c, t):
        _profile(c, x0, a, [0] * 12)
        bar(c, x0 + 2, a - 3, a + 3)
        for x in range(x0 + 3, x0 + 9):
            c.put(x, a - 3, 'light')
            c.put(x, a + 3, 'shade')

    return [
        ('素槍', lambda c, t: _profile(c, x0, a, [1] * 9 + [0, 0])),
        ('笹穂', lambda c, t: _profile(c, x0, a, [1, 1, 2, 2, 3, 3, 3, 2, 2, 1, 1, 0])),
        ('針', lambda c, t: _profile(c, x0, a, [1, 1] + [0] * 10)),
        ('幅広', lambda c, t: _profile(c, x0, a, [1, 2, 3, 3, 3, 3, 3, 3, 2, 2, 1, 0])),
        ('菱形', lambda c, t: _profile(c, x0, a, [1, 1, 2, 3, 4, 3, 2, 1, 1, 0])),
        ('短穂', lambda c, t: _profile(c, x0, a, [1, 1, 2, 2, 2, 1, 0])),
        ('十文字', cross),
        ('鎌槍', sickle),
        ('三叉', trident),
        ('大身槍', lambda c, t: _profile(c, x0, a, [2, 3, 3, 4, 4, 4, 4, 3, 3, 2, 1, 0])),
    ]


# ---- 斧・棍棒の頭部（斧と棍棒を1つの武器種として扱う） ----

def axe_heads(config):
    x0, a = HEAD_START['axe'], config['axis_row']

    def flanged(c, t):
        _span(c, x0, a, [(-2, 2), (-3, 3), (-3, 3), (-3, 3), (-2, 2)])
        for dy in (-4, 4):
            c.put(x0 + 2, a + dy, 'body')

    def spiked(c, t):
        _span(c, x0, a, [(-2, 2), (-3, 3), (-3, 3), (-3, 3), (-2, 2)])
        for x, y in ((x0 + 2, a - 4), (x0 + 2, a - 5), (x0 + 2, a + 4), (x0 + 2, a + 5), (x0 + 5, a), (x0 + 6, a)):
            c.put(x, y, 'light')

    def pick(c, t):
        _span(c, x0, a, [(-1, 1)] * 6)
        c.column(x0 + 1, a - 5, a + 5)

    def morning(c, t):
        _span(c, x0, a, [(-1, 1), (-3, 3), (-4, 4), (-4, 4), (-4, 4), (-3, 3), (-1, 1)])
        c.put(x0 + 7, a, 'light')

    return [
        ('戦斧', lambda c, t: _span(c, x0, a, [(-1, 1), (-2, 2), (-3, 3), (-4, 4), (-5, 5), (-5, 5)])),
        ('手斧', lambda c, t: _span(c, x0, a, [(-1, 1), (-2, 1), (-3, 2), (-3, 2)])),
        ('大斧', lambda c, t: _span(c, x0, a, [(-1, 1), (-2, 2), (-4, 3), (-5, 5), (-6, 6), (-7, 7), (-7, 7)])),
        ('三日月斧', lambda c, t: _span(c, x0, a, [(-1, 1), (-3, 3), (-5, 5), (-6, 6), (-5, 5), (-3, 3), (-1, 1)])),
        ('鉈斧', lambda c, t: _span(c, x0, a, [(-1, 1), (-1, 1), (-4, 4), (-4, 4), (-4, 4)])),
        ('フランジ', flanged),
        ('鉄球', morning),
        ('戦槌', lambda c, t: _span(c, x0, a, [(-4, 4)] * 5)),
        ('棘メイス', spiked),
        ('つるはし', pick),
    ]


# ---- 杖の先端飾り ----

ORNAMENTS = {
    '宝珠': ['..+++..', '.+###+.', '+#####-', '+#####-', '+#####-', '.-###-.', '..---..'],
    '水晶': ['...++...', '.+####+.', '+#######', '.-####-.', '...--...'],
    '三日月': ['..+++.', '.+###.', '+##...', '+#....', '+#....', '+##...', '.-###.', '..---.'],
    '環': ['..+++..', '.+...+.', '+.....#', '#.....#', '+.....#', '.-...-.', '..---..'],
    '二股': ['.######-', '.#------', '.#......', '##......', '##......', '.#......', '.#------', '.######-'],
    '十字': ['...+...', '...#...', '...#...', '+#####-', '...#...', '...#...', '...-...'],
    '炎': ['.+++....', '+####+..', '+######+', '+####++.', '.-##-...'],
    '翼': ['...+....', '..+#+...', '+##-#+..', '.+###...', '...#....'],
    '爪と珠': ['.++++++.', '+#....#+', '#..++..#', '#.+##+.#', '#..--..#', '-#....#-', '.------.'],
    '星': ['...+...', '...#...', '.+###+.', '+#####-', '.-###-.', '..#.#..', '.-...-.'],
}


def staff_ornaments(config):
    x0, a = HEAD_START['staff'], config['axis_row']
    return [(name, (lambda rows: lambda c, t: _art(c, x0, a, rows))(rows)) for name, rows in ORNAMENTS.items()]


# ---- 柄・軸（槍・斧棍棒・杖で共通。範囲だけ武器種ごとに変える） ----

def shaft_patterns(config, weapon):
    x0, x1 = SHAFT_RANGES[weapon]
    a = config['axis_row']

    def plain(c, t, top=a - 1, bottom=a):
        for x in range(x0, x1 + 1):
            c.column(x, top, bottom)

    def banded(c, t, every=4, offset=0):
        plain(c, t)
        for x in range(x0 + offset, x1 + 1, every):
            c.column(x, a - 1, a)
            c.put(x, a - 1, 'shade')
            c.put(x, a, 'shade')

    def nodes(c, t):
        plain(c, t, a - 1, a + 1)
        for x in range(x0 + 3, x1, 6):
            for dx in (0, 1):
                c.column(x + dx, a - 2, a + 2)

    def stripes(c, t):
        for i, x in enumerate(range(x0, x1 + 1)):
            c.column(x, a - 1, a)
            if i % 2:
                c.put(x, a - 1, 'body')

    def thickening(c, t):
        for x in range(x0, x1 + 1):
            half = 0 if x < x0 + (x1 - x0) // 3 else (1 if x < x0 + 2 * (x1 - x0) // 3 else 2)
            c.column(x, a - half, a + half)

    def carved(c, t):
        plain(c, t, a - 1, a + 1)
        for x in range(x0 + 2, x1, 3):
            c.put(x, a, 'shade')

    def octagon(c, t):
        plain(c, t, a - 1, a + 1)
        for x in range(x0, x1 + 1):
            c.put(x, a, 'light')

    return [
        ('素直', plain),
        ('太め', lambda c, t: plain(c, t, a - 1, a + 1)),
        ('巻き', banded),
        ('節入り', nodes),
        ('細身', lambda c, t: plain(c, t, a, a)),
        ('縞', stripes),
        ('先太', thickening),
        ('二重巻き', lambda c, t: banded(c, t, every=3, offset=1)),
        ('彫り', carved),
        ('八角', octagon),
    ]


# ---- 石突（槍・斧棍棒・杖で共通） ----

def butt_patterns(config):
    a = config['axis_row']

    def hook(c, t):
        _profile(c, 0, a, [1, 1, 1, 1])
        c.put(0, a + 2, 'body')
        c.put(0, a + 3, 'body')

    def ring(c, t):
        c.column(0, a - 2, a + 2)
        c.column(3, a - 2, a + 2)
        for x in (1, 2):
            c.put(x, a - 2, 'light')
            c.put(x, a + 2, 'shade')

    return [
        ('平キャップ', lambda c, t: _profile(c, 0, a, [1, 1, 1, 1])),
        ('尖り', lambda c, t: _profile(c, 0, a, [0, 0, 1, 1])),
        ('丸石突', lambda c, t: _profile(c, 0, a, [1, 2, 2, 1])),
        ('太石突', lambda c, t: _profile(c, 0, a, [2, 2, 2, 2])),
        ('球', lambda c, t: _profile(c, 0, a, [1, 2, 2, 2])),
        ('針', lambda c, t: _profile(c, 0, a, [0, 0, 0, 1])),
        ('二段', lambda c, t: _profile(c, 0, a, [1, 1, 2, 2])),
        ('菱', lambda c, t: _profile(c, 0, a, [0, 1, 2, 1])),
        ('鉤', hook),
        ('輪', ring),
    ]


PATTERNS = {
    'spear': {'blade': lambda config: spear_heads(config), 'guard': lambda config: shaft_patterns(config, 'spear'),
              'hilt': butt_patterns},
    'axe': {'blade': lambda config: axe_heads(config), 'guard': lambda config: shaft_patterns(config, 'axe'),
            'hilt': butt_patterns},
    'staff': {'blade': lambda config: staff_ornaments(config), 'guard': lambda config: shaft_patterns(config, 'staff'),
              'hilt': butt_patterns},
}
