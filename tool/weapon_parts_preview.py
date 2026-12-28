"""武器パーツ（刀身・鍔・柄）の10パターンを切り替えて、組み合わせを確認するプレビューツール。"""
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
from tool.weapon_parts_sketch import MAC_ASEPRITE, PART_NAMES

PARTS = ('blade', 'guard', 'hilt')  # 下から順に重ねる（柄が最前面）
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

    def __init__(self, config: dict, executable: str | None = None):
        self.config = config
        self.path = Path(__file__).resolve().parents[1] / config['output_dir'] / config['sprite_name']
        self.executable = executable or find_aseprite()
        self.images: dict[str, list[Image.Image]] = {}
        self.names: dict[str, list[str]] = {}
        self.loaded_mtime = None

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
            for index, kind in enumerate(PARTS):
                out = Path(directory) / f'{kind}_{{frame}}.png'
                run([self.executable, '-b', '--layer', PART_NAMES[kind], str(self.path), '--save-as', str(out)],
                    check=True, capture_output=True)
                files = sorted(Path(directory).glob(f'{kind}_*.png'), key=lambda p: int(p.stem.split('_')[1]))
                if not files:
                    raise ValueError(f'レイヤー「{PART_NAMES[kind]}」の画像を書き出せませんでした')
                images[kind] = [Image.open(file).convert('RGBA') for file in files]
                for image in images[kind]:
                    image.load()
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

    def __init__(self, library: PartsLibrary, settings: dict, font_path: str):
        logger.info1('WeaponPartsPreview.__init__')
        self.library = library
        self.settings = settings
        self.selection = {kind: 0 for kind in PARTS}
        self.color = {kind: 0 for kind in PARTS}
        self.status = ''
        self.next_poll = 0
        self.font = pygame.font.Font(font_path, settings['font_size'])
        self.title = pygame.font.Font(font_path, settings['title_size'])
        self.direction, self.pose = settings['initial_direction'], 'Idle'
        self.elapsed = 0
        self.action = None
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
        attacks = load_settings('combat.yml')['battle']['player']['attacks']
        self.strike_ms = attacks['weak']['phases_ms']['attack']

    def blade_length_4x(self, image: Image.Image) -> int:
        """持ち手から先端までの長さ（4倍画像のpx）。刃先は縮小後の整数列で数える。"""
        scale = self.library.config['scale']
        right = image.getchannel('A').getbbox()[2] - 1
        return (right // scale - self.library.config['grip'][0]) * scale

    def rebuild_action(self):
        """選択中の組み合わせを画像にして、持たせた状態の描画クラスを作り直す。"""
        image = self.composite()
        path = Path(self.hand_dir.name) / 'weapon.png'
        image.save(path)
        scale = self.library.config['scale']
        length = self.blade_length_4x(image)
        item = {'image': str(path), 'grip': [v * scale for v in self.library.config['grip']],
                'image_blade_length': length,
                'blade_length_scale': (length / scale) / self.settings['reference_blade_pixels']}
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
        source = [tuple(config['palette'][kind][tone]) for tone in TONES]
        target = [tuple(config['colors'][kind][self.color[kind]][tone]) for tone in TONES]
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
        base = Image.new('RGBA', self.library.images[PARTS[0]][0].size, (0, 0, 0, 0))
        for kind in PARTS:
            base = Image.alpha_composite(base, self.recolor(kind))
        return base

    def color_rectangles(self):
        """(kind, index, rect) 色見本。パーツ列の下に並べる。"""
        s = self.settings
        size = (s['column_width'] - 10) // 5 - 2
        return [(kind, i, pygame.Rect(20 + c * s['column_width'] + i * (size + 2), 520, size, 28))
                for c, kind in enumerate(PARTS) for i in range(len(self.library.config['colors'][kind]))]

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
        """左右=刀身、上下=鍔、A/D=柄、Rで読み込み。"""
        moves = {pygame.K_LEFT: ('blade', -1), pygame.K_RIGHT: ('blade', 1),
                 pygame.K_UP: ('guard', -1), pygame.K_DOWN: ('guard', 1),
                 pygame.K_a: ('hilt', -1), pygame.K_d: ('hilt', 1)}
        if key in moves:
            self.step(*moves[key])
        elif key == pygame.K_r:
            self.reload()

    def draw(self, screen, dt=0):
        s = self.settings
        screen.fill(s['background'])
        screen.blit(self.title.render('武器パーツプレビュー', True, s['text']), (20, 18))
        pygame.draw.rect(screen, s['selected'], self.load_button(), border_radius=6)
        label = self.font.render('読み込み (R)', True, s['text'])
        screen.blit(label, label.get_rect(center=self.load_button().center))
        for column, kind in enumerate(PARTS):
            screen.blit(self.font.render(PART_NAMES[kind], True, s['muted']), (20 + column * s['column_width'], 78))
        for kind, index, rect in self.part_rectangles():
            chosen = self.selection[kind] == index
            pygame.draw.rect(screen, s['selected'] if chosen else s['panel'], rect, border_radius=5)
            text = f'{index + 1:02d} {self.library.names[kind][index]}'
            screen.blit(self.font.render(text, True, s['text']), (rect.x + 8, rect.y + 6))
        for kind, index, rect in self.color_rectangles():
            tones = self.library.config['colors'][kind][index]
            pygame.draw.rect(screen, tones['body'], rect, border_radius=4)
            if self.color[kind] == index:
                pygame.draw.rect(screen, s['text'], rect.inflate(4, 4), 2, border_radius=5)
        self.draw_preview(screen, dt)
        screen.blit(self.font.render(self.status, True, s['muted']), (20, s['window'][1] - 34))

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
        surface = pygame.image.frombytes(image.tobytes(), image.size, 'RGBA')
        zoom = s['zoom']
        big = pygame.transform.scale(surface, (image.width * zoom, image.height * zoom))
        x0 = 20 + 3 * s['column_width'] + 20
        area = pygame.Rect(x0, 110, big.get_width() + 40, big.get_height() + 40)
        pygame.draw.rect(screen, s['preview_background'], area, border_radius=8)
        screen.blit(big, (area.x + 20, area.y + 20))
        grip = self.library.config['grip']
        scale = self.library.config['scale']
        pygame.draw.circle(screen, s['grip_marker'], (area.x + 20 + grip[0] * scale * zoom, area.y + 20 + grip[1] * scale * zoom), 4, 1)
        names = ' / '.join(f"{self.library.names[k][self.selection[k]]}（{self.library.config['colors'][k][self.color[k]]['name']}）" for k in PARTS)
        screen.blit(self.font.render(names, True, s['text']), (20, 580))
        screen.blit(self.font.render('キー: ←→ 刀身 / ↑↓ 鍔 / A・D 柄 / R 読み込み', True, s['muted']),
                    (20, 616))
        self.draw_hand(screen, dt)

    def draw_hand(self, screen, dt):
        """主人公に持たせた状態を実ゲームの描画クラスで表示する。"""
        s = self.settings
        if self.hand_dirty:
            self.rebuild_action()
        self.elapsed += dt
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
    app = WeaponPartsPreview(PartsLibrary(config), settings, font_path)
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
