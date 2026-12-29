"""武器パーツ（武器種ごとの先端・中間・根元）の10パターンを切り替えて、組み合わせを確認するプレビューツール。"""
import math
import tempfile
from copy import deepcopy
from pathlib import Path
from shutil import which
from subprocess import run

import pygame
from PIL import Image

from game.save.save_logic import SaveData
from game.system.character_appearance import CharacterAppearance
from game.system.configuration import load_settings
from game.system.logs.tracing import logger
from game.system.renderer import OneHandedSwordAction, PlayerSprites, battle_sprite_assets
from tool.weapon_parts_sketch import MAC_ASEPRITE, colors_key, part_name

PARTS = ('blade', 'guard', 'hilt')  # 下から順に重ねる（柄が最前面）
LAYERS = PARTS + ('glow',)  # 発光マスクは重ねる絵ではなく、オーバーレイ用
TONES = ('light', 'body', 'shade')
DIRECTIONS = ('NW', 'NE', 'SW', 'SE')
POSES = ('Idle', 'Prepare', 'Charge', 'Strike', 'Recovery')  # Idleはphase=-1、他は2つ戻した番号


def find_aseprite() -> str:
    executable = which('aseprite') or (str(MAC_ASEPRITE) if MAC_ASEPRITE.is_file() else None)
    if executable is None:
        raise FileNotFoundError('Asepriteが見つかりません')
    return executable


class PartsLibrary:
    """Asepriteファイルからパーツ別・フレーム別の画像と名前を読み込む。"""

    def __init__(self, config: dict, weapon: str = 'sword', executable: str | None = None):
        self.config = config
        self.weapon = weapon
        self.path = (Path(__file__).resolve().parents[1] / config['output_dir']
                     / config['weapon_types'][weapon]['sprite_name'])
        self.executable = executable or find_aseprite()
        self.images: dict[str, list[Image.Image]] = {}
        self.names: dict[str, list[str]] = {}
        self.loaded_mtime = None

    def part_name(self, kind: str) -> str:
        return part_name(self.config, self.weapon, kind)

    def palette(self, kind: str) -> dict:
        """下書きの3階調（このパーツが使う色セット）。"""
        return self.config['palette'][colors_key(self.config, self.weapon, kind)]

    def colors(self, kind: str) -> list:
        """このパーツで選べる色プリセット。"""
        return self.config['colors'][colors_key(self.config, self.weapon, kind)]

    def changed(self) -> bool:
        return self.path.is_file() and self.path.stat().st_mtime_ns != self.loaded_mtime

    def load(self):
        """レイヤーごとに全フレームを書き出して読み直す。失敗時は直前の内容を保つ。"""
        logger.info1('PartsLibrary.load')
        if not self.path.is_file():
            raise FileNotFoundError(f'{self.path} がありません')
        mtime = self.path.stat().st_mtime_ns
        images, names = {}, {}
        with tempfile.TemporaryDirectory() as directory:
            tags = run([self.executable, '-b', '--list-tags', str(self.path)],
                       check=True, capture_output=True, text=True).stdout.splitlines()
            tags = [line.strip() for line in tags if line.strip()]
            for index, kind in enumerate(LAYERS):
                layer = self.config['glow_layer_name'] if kind == 'glow' else self.part_name(kind)
                out = Path(directory) / f'{kind}_{{frame}}.png'
                run([self.executable, '-b', '--layer', layer, str(self.path), '--save-as', str(out)],
                    check=True, capture_output=True)
                files = sorted(Path(directory).glob(f'{kind}_*.png'), key=lambda p: int(p.stem.split('_')[1]))
                if not files:
                    raise ValueError(f'レイヤー「{layer}」の画像を書き出せませんでした')
                images[kind] = [Image.open(file).convert('RGBA') for file in files]
                for image in images[kind]:
                    image.load()
                if kind in PARTS:
                    names[kind] = [self._part_name(tags, i, index) for i in range(len(files))]
        self.images, self.names, self.loaded_mtime = images, names, mtime

    @staticmethod
    def _part_name(tags: list[str], frame: int, part_index: int) -> str:
        """タグ名「01 直刀・平型・素直」から該当パーツの名前を取り出す。"""
        if frame < len(tags):
            words = tags[frame].split(' ', 1)[-1].split('・')
            if part_index < len(words):
                return words[part_index]
        return f'{frame + 1}'

    def count(self, kind: str) -> int:
        return len(self.images[kind])


class WeaponPartsPreview:
    """3つのパーツ列から1つずつ選び、重ねた剣を拡大・実寸で表示する。"""

    def __init__(self, libraries: dict[str, PartsLibrary], settings: dict, font_path: str):
        logger.info1('WeaponPartsPreview.__init__')
        self.libraries = libraries
        self.weapon = settings['initial_weapon']
        self.library = libraries[self.weapon]
        self.states = {}  # 武器種ごとの選択状態（切り替えても戻せる）
        self.settings = settings
        self.selection = {kind: 0 for kind in PARTS}
        self.color = {kind: 0 for kind in PARTS}
        self.overlay = 0
        self.glow_color = 0
        self.cache = {}
        self.status = ''
        self.next_poll = 0
        self.font = pygame.font.Font(font_path, settings['font_size'])
        self.title = pygame.font.Font(font_path, settings['title_size'])
        self.direction, self.pose = settings['initial_direction'], 'Idle'
        self.elapsed = 0
        self.action = None
        self.hand_dirty = True
        self.hand_dir = tempfile.TemporaryDirectory()
        self._prepare_hand()
        self.reload()

    def _prepare_hand(self):
        """実ゲームと同じ描画クラスを作るための主人公・設定を読み込む。"""
        self.renderer = load_settings('renderer.yml')
        parts, self.sword = battle_sprite_assets(self.renderer)
        self.parts = CharacterAppearance(self.renderer['player_sprite']['parts']).sprite_parts(
            SaveData().load_character())
        self.player = load_settings('player.yml')
        self.weapon_data = load_settings('weapons.yml')
        attacks = load_settings('combat.yml')['battle']['player']['attacks']
        self.strike_ms = attacks['weak']['phases_ms']['attack']

    def blade_length_4x(self, image: Image.Image) -> int:
        """持ち手から先端までの長さ（4倍画像のpx）。刃先は縮小後の整数列で数える。"""
        scale = self.library.config['scale']
        right = image.getchannel('A').getbbox()[2] - 1
        return (right // scale - self.library.config['grip'][0]) * scale

    def rebuild_action(self):
        """選択中の組み合わせを画像にして、持たせた状態の描画クラスを作り直す。"""
        self.composite()
        lit, _ = self.lit_surface(1.0)
        image = Image.frombytes('RGBA', lit.get_size(), pygame.image.tobytes(lit, 'RGBA'))
        path = Path(self.hand_dir.name) / 'weapon.png'
        image.save(path)
        length = self.blade_length_4x(image)
        # 見本の武器（weapons.yml）の持ち手・戦闘設定を引き継ぎ、刃長の倍率だけ4倍絵の長さから求める
        reference = self.weapon_data[self.library.config['weapon_types'][self.weapon]['reference_weapon']]
        item = deepcopy(reference)
        item.update({'image': str(path), 'image_blade_length': length,
                     'blade_length_scale': reference['blade_length_scale'] * length / reference['image_blade_length']})
        config = deepcopy(self.sword)
        config['equipment_weapon'] = item
        config['equipment_shield'] = load_settings('shields.yml')[self.settings['shield']]
        sprite = self.renderer['player_sprite']
        canvas = tuple(self.parts['canvas'])
        size = tuple(v * sprite['scale'] for v in sprite['display_size'])
        anchor = PlayerSprites(sprite, self.parts, (255, 255, 255), 255, player=self.player, mode='battle').anchor
        waist = round(config['lean_waist_y'] * size[1] / canvas[1])
        self.action = OneHandedSwordAction(config, self.parts, canvas, size, anchor, waist, set(),
            attack_motion=self.player['attack'], walk_offsets=self.player['walk']['breathing']['offsets_y'])
        self.hand_dirty = False

    def set_weapon(self, weapon: str):
        """武器種を切り替える。選択・色は武器種ごとに覚えておく。"""
        if weapon == self.weapon:
            return
        self.states[self.weapon] = (dict(self.selection), dict(self.color))
        self.weapon, self.library = weapon, self.libraries[weapon]
        saved = self.states.get(weapon)
        self.selection, self.color = (dict(saved[0]), dict(saved[1])) if saved else (
            {kind: 0 for kind in PARTS}, {kind: 0 for kind in PARTS})
        self.cache.clear()
        self.hand_dirty = True
        if not self.library.images:
            self.reload()
        else:
            self.status = f'{self.library.config["weapon_types"][weapon]["name"]}に切り替えました'

    def weapon_rectangles(self):
        return [(weapon, pygame.Rect(300 + i * 118, 20, 110, 44)) for i, weapon in enumerate(self.libraries)]

    def reload(self):
        try:
            self.library.load()
        except Exception as error:  # 読み込み失敗は画面に出して直前の表示を残す
            self.status = f'読み込み失敗: {error}'
            return
        for kind in PARTS:
            self.selection[kind] = min(self.selection[kind], self.library.count(kind) - 1)
        self.status = '読み込み済み'
        self.hand_dirty = True
        self.cache.clear()

    def poll(self, now_ms: int):
        """Asepriteで保存されたら自動で読み直す。"""
        if now_ms < self.next_poll:
            return
        self.next_poll = now_ms + self.settings['poll_interval_ms']
        if self.library.changed():
            self.reload()
            if self.status == '読み込み済み':
                self.status = '更新を検知して読み込みました'

    def select(self, kind: str, index: int):
        self.selection[kind] = max(0, min(index, self.library.count(kind) - 1))
        self.hand_dirty = True

    def step(self, kind: str, delta: int):
        self.select(kind, (self.selection[kind] + delta) % self.library.count(kind))

    def recolor(self, kind: str) -> Image.Image:
        """下書きの3階調のうち最も近いものを、選択中のプリセットの階調へ置き換える。"""
        config = self.library.config
        source = [tuple(self.library.palette(kind)[tone]) for tone in TONES]
        target = [tuple(self.library.colors(kind)[self.color[kind]][tone]) for tone in TONES]
        image = self.library.images[kind][self.selection[kind]].copy()
        cache = {}
        pixels = image.load()
        for y in range(image.height):
            for x in range(image.width):
                red, green, blue, alpha = pixels[x, y]
                if alpha == 0:
                    continue
                key = (red, green, blue)
                if key not in cache:
                    nearest = min(range(3), key=lambda i: sum((a - b) ** 2 for a, b in zip(key, source[i])))
                    cache[key] = target[nearest]
                pixels[x, y] = (*cache[key], alpha)
        return image

    def composite(self) -> Image.Image:
        key = (tuple(self.selection.values()), tuple(self.color.values()))
        if self.cache.get('key') != key:
            self.cache['key'], self.cache['image'] = key, self._composite()
            self.cache['surface'] = pygame.image.frombytes(self.cache['image'].tobytes(), self.cache['image'].size, 'RGBA')
        return self.cache['image']

    def _composite(self) -> Image.Image:
        base = Image.new('RGBA', self.library.images[PARTS[0]][0].size, (0, 0, 0, 0))
        for kind in PARTS:
            base = Image.alpha_composite(base, self.recolor(kind))
        return base

    def overlay_settings(self) -> dict:
        return self.library.config['overlays'][self.overlay]

    def mask_surface(self, overlay: dict):
        """発光させる場所のマスク（刀身全体、または発光レイヤー）。なければNone。"""
        if 'mask' not in overlay:
            return None
        kind = 'blade' if overlay['mask'] == 'blade' else 'glow'
        image = self.library.images[kind][self.selection['blade']]
        return pygame.image.frombytes(image.tobytes(), image.size, 'RGBA')

    def pulse(self) -> float:
        a = self.library.config['overlay_animation']
        wave = 0.5 + 0.5 * math.sin(2 * math.pi * self.elapsed / a['pulse_ms'])
        return a['pulse_min'] + (1 - a['pulse_min']) * wave

    def lit_surface(self, factor: float):
        """重ねる絵に、オーバーレイの色を加算した表示と、後光（なければNone）を返す。"""
        self.composite()
        base = self.cache['surface']
        overlay = self.overlay_settings()
        animation = self.library.config['overlay_animation']
        mask = self.mask_surface(overlay)
        if mask is None:
            return base, None
        color = self.library.config['glow_colors'][self.glow_color]['color']
        level = overlay['strength'] * factor
        shape = pygame.mask.from_surface(mask)
        # 淡い刀身は加算だけだと白く飛ぶので、発光色へ寄せる乗算に、弱い加算を重ねる
        mult = tuple(round(255 - level * (255 - v)) for v in color)
        add = tuple(round(v * level * animation['add_ratio']) for v in color)
        lit = base.copy()
        lit.blit(shape.to_surface(setcolor=mult + (255,), unsetcolor=(255, 255, 255, 255)), (0, 0),
                 special_flags=pygame.BLEND_RGB_MULT)
        lit.blit(shape.to_surface(setcolor=add + (255,), unsetcolor=(0, 0, 0, 0)), (0, 0),
                 special_flags=pygame.BLEND_RGB_ADD)
        if not overlay['halo']:
            return lit, None
        # 後光は加算合成するので、濃さは色の明るさで表す（アルファは使わない）
        glow = tuple(round(v * animation['halo_alpha'] * factor) for v in color)
        halo = shape.to_surface(pygame.Surface(mask.get_size()), setcolor=glow, unsetcolor=(0, 0, 0))
        small = pygame.transform.smoothscale(halo, (halo.get_width() // animation['halo_blur'], halo.get_height() // animation['halo_blur']))
        halo = pygame.transform.smoothscale(small, halo.get_size())
        return lit, halo

    def overlay_rectangles(self):
        s = self.settings
        return [(i, pygame.Rect(s['window'][0] - 150, 110 + i * 44, 140, 38))
                for i in range(len(self.library.config['overlays']))]

    def glow_color_rectangles(self):
        """発光色の見本。発光の種類ボタンの下に2列で並べる。"""
        x = self.settings['window'][0] - 150
        top = 110 + len(self.library.config['overlays']) * 44 + 12
        return [(i, pygame.Rect(x + (i % 2) * 74, top + (i // 2) * 44, 66, 38))
                for i in range(len(self.library.config['glow_colors']))]

    def color_rectangles(self):
        """(kind, index, rect) 色見本。パーツ列の下に並べる。"""
        s = self.settings
        size = (s['column_width'] - 10) // 5 - 2
        return [(kind, i, pygame.Rect(20 + c * s['column_width'] + i * (size + 2), 520, size, 28))
                for c, kind in enumerate(PARTS) for i in range(len(self.library.colors(kind)))]

    def part_rectangles(self):
        """(kind, index, rect) の一覧。クリック判定と描画で共通に使う。"""
        s = self.settings
        result = []
        for column, kind in enumerate(PARTS):
            for index in range(self.library.count(kind)):
                result.append((kind, index, pygame.Rect(
                    20 + column * s['column_width'], 110 + index * s['row_height'],
                    s['column_width'] - 10, s['row_height'] - 4)))
        return result

    def load_button(self):
        return pygame.Rect(self.settings['window'][0] - 200, 20, 180, 44)

    def click(self, position):
        if self.load_button().collidepoint(position):
            self.reload()
            return
        for weapon, rect in self.weapon_rectangles():
            if rect.collidepoint(position):
                self.set_weapon(weapon)
                return
        if not self.library.images:
            return
        for index, rect in self.overlay_rectangles():
            if rect.collidepoint(position):
                self.overlay = index
                self.hand_dirty = True
        for index, rect in self.glow_color_rectangles():
            if rect.collidepoint(position):
                self.glow_color = index
                self.hand_dirty = True
        for kind, index, rect in self.color_rectangles():
            if rect.collidepoint(position):
                self.color[kind] = index
                self.hand_dirty = True
        for label, rect, _ in self.hand_buttons():
            if rect.collidepoint(position):
                if label in DIRECTIONS:
                    self.direction = label
                else:
                    self.pose = label
        for kind, index, rect in self.part_rectangles():
            if rect.collidepoint(position):
                self.select(kind, index)

    def key(self, key):
        """左右=先端パーツ、上下=中間、A/D=根元、数字=武器種、O/C=発光、Rで読み込み。"""
        moves = {pygame.K_LEFT: ('blade', -1), pygame.K_RIGHT: ('blade', 1),
                 pygame.K_UP: ('guard', -1), pygame.K_DOWN: ('guard', 1),
                 pygame.K_a: ('hilt', -1), pygame.K_d: ('hilt', 1)}
        digits = {pygame.K_1 + i: weapon for i, weapon in enumerate(self.libraries)}
        if key in digits:
            self.set_weapon(digits[key])
        elif not self.library.images:
            if key == pygame.K_r:
                self.reload()
        elif key in moves:
            self.step(*moves[key])
        elif key == pygame.K_o:
            self.overlay = (self.overlay + 1) % len(self.library.config['overlays'])
            self.hand_dirty = True
        elif key == pygame.K_c:
            self.glow_color = (self.glow_color + 1) % len(self.library.config['glow_colors'])
            self.hand_dirty = True
        elif key == pygame.K_r:
            self.reload()

    def draw(self, screen, dt=0):
        s = self.settings
        self.elapsed += dt
        screen.fill(s['background'])
        screen.blit(self.title.render('武器パーツプレビュー', True, s['text']), (20, 18))
        pygame.draw.rect(screen, s['selected'], self.load_button(), border_radius=6)
        label = self.font.render('読み込み (R)', True, s['text'])
        screen.blit(label, label.get_rect(center=self.load_button().center))
        for weapon, rect in self.weapon_rectangles():
            pygame.draw.rect(screen, s['selected'] if weapon == self.weapon else s['panel'], rect, border_radius=6)
            name = self.font.render(self.library.config['weapon_types'][weapon]['name'], True, s['text'])
            screen.blit(name, name.get_rect(center=rect.center))
        screen.blit(self.font.render(self.status, True, s['muted']), (20, s['window'][1] - 34))
        if not self.library.images:  # Asepriteファイルがまだ読み込めていない
            return
        for column, kind in enumerate(PARTS):
            screen.blit(self.font.render(self.library.part_name(kind), True, s['muted']), (20 + column * s['column_width'], 78))
        for kind, index, rect in self.part_rectangles():
            chosen = self.selection[kind] == index
            pygame.draw.rect(screen, s['selected'] if chosen else s['panel'], rect, border_radius=5)
            text = f'{index + 1:02d} {self.library.names[kind][index]}'
            screen.blit(self.font.render(text, True, s['text']), (rect.x + 8, rect.y + 6))
        for kind, index, rect in self.color_rectangles():
            tones = self.library.colors(kind)[index]
            pygame.draw.rect(screen, tones['body'], rect, border_radius=4)
            if self.color[kind] == index:
                pygame.draw.rect(screen, s['text'], rect.inflate(4, 4), 2, border_radius=5)
        self.draw_preview(screen, dt)

    def hand_rectangle(self):
        x0 = 20 + 3 * self.settings['column_width'] + 20
        size = self.settings['hand_preview_size'] * self.settings['hand_zoom']
        return pygame.Rect(x0, 380, size, size)

    def hand_buttons(self):
        """(ラベル, 矩形, 選択中か) 向きと姿勢の切り替えボタン。"""
        rect = self.hand_rectangle()
        x, width = rect.right + 20, 120
        for i, label in enumerate(DIRECTIONS):
            yield label, pygame.Rect(x + (i % 2) * (width + 6), rect.y + (i // 2) * 40, width, 34), label == self.direction
        for i, label in enumerate(POSES):
            yield label, pygame.Rect(x, rect.y + 100 + i * 40, width * 2 + 6, 34), label == self.pose

    def draw_preview(self, screen, dt=0):
        s = self.settings
        image = self.composite()
        surface, halo = self.lit_surface(self.pulse())
        zoom = s['zoom']
        big = pygame.transform.scale(surface, (image.width * zoom, image.height * zoom))
        x0 = 20 + 3 * s['column_width'] + 20
        area = pygame.Rect(x0, 110, big.get_width() + 40, big.get_height() + 40)
        pygame.draw.rect(screen, s['preview_background'], area, border_radius=8)
        if halo is not None:
            screen.blit(pygame.transform.scale(halo, big.get_size()), (area.x + 20, area.y + 20), special_flags=pygame.BLEND_RGB_ADD)
        screen.blit(big, (area.x + 20, area.y + 20))
        for index, rect in self.overlay_rectangles():
            pygame.draw.rect(screen, s['selected'] if index == self.overlay else s['panel'], rect, border_radius=5)
            label = self.font.render(self.library.config['overlays'][index]['name'], True, s['text'])
            screen.blit(label, label.get_rect(center=rect.center))
        for index, rect in self.glow_color_rectangles():
            entry = self.library.config['glow_colors'][index]
            pygame.draw.rect(screen, entry['color'], rect, border_radius=5)
            if index == self.glow_color:
                pygame.draw.rect(screen, s['text'], rect.inflate(6, 6), 2, border_radius=6)
            dark = sum(entry['color']) > 500
            label = self.font.render(entry['name'], True, (30, 36, 48) if dark else (255, 255, 255))
            screen.blit(label, label.get_rect(center=rect.center))
        grip = self.library.config['grip']
        scale = self.library.config['scale']
        pygame.draw.circle(screen, s['grip_marker'], (area.x + 20 + grip[0] * scale * zoom, area.y + 20 + grip[1] * scale * zoom), 4, 1)
        names = ' / '.join(f"{self.library.names[k][self.selection[k]]}（{self.library.colors(k)[self.color[k]]['name']}）" for k in PARTS)
        screen.blit(self.font.render(names, True, s['text']), (20, 580))
        for row, text in enumerate(('キー: ←→ 先端 / ↑↓ 中間 / A・D 根元', '　　　O 発光 / C 発光色 / 1-5 武器種 / R 読み込み')):
            screen.blit(self.font.render(text, True, s['muted']), (20, 612 + row * 26))
        self.draw_hand(screen, dt)

    def draw_hand(self, screen, dt):
        """主人公に持たせた状態を実ゲームの描画クラスで表示する。"""
        s = self.settings
        if self.hand_dirty:
            self.rebuild_action()
        rect = self.hand_rectangle()
        pygame.draw.rect(screen, s['preview_background'], rect, border_radius=8)
        canvas = pygame.Surface((s['hand_preview_size'],) * 2, pygame.SRCALPHA)
        foot = s['hand_foot']
        pygame.draw.line(canvas, (85, 95, 110), (foot[0] - 8, foot[1]), (foot[0] + 8, foot[1]))
        phase = -1 if self.pose == 'Idle' else POSES.index(self.pose) - 1
        cycle = s['hand_cycle_ms']
        self.action.draw(canvas, foot, self.direction, phase, self.elapsed % cycle / cycle, 255,
                         weak=True, lowered_sink=None, strike_duration_ms=self.strike_ms)
        screen.blit(pygame.transform.scale_by(canvas, s['hand_zoom']), rect.topleft)
        for label, button, active in self.hand_buttons():
            pygame.draw.rect(screen, s['selected'] if active else s['panel'], button, border_radius=5)
            text = self.font.render(label, True, s['text'])
            screen.blit(text, text.get_rect(center=button.center))


def run_weapon_parts_preview():
    config = load_settings('weapon_parts.yml')
    settings = config['preview']
    font_path = load_settings('renderer.yml')['battle']['font_path']
    pygame.init()
    screen = pygame.display.set_mode(settings['window'])
    pygame.display.set_caption('武器パーツプレビュー')
    libraries = {weapon: PartsLibrary(config, weapon) for weapon in config['weapon_types']}
    app = WeaponPartsPreview(libraries, settings, font_path)
    clock = pygame.time.Clock()
    running = True
    dt = 0
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                running = False
            elif event.type == pygame.KEYDOWN:
                app.key(event.key)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                app.click(event.pos)
        app.poll(pygame.time.get_ticks())
        app.draw(screen, dt)
        pygame.display.flip()
        dt = clock.tick(settings['fps'])
    pygame.quit()


if __name__ == '__main__':
    run_weapon_parts_preview()
