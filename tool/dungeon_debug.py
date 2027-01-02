"""ダンジョンの各階を本編と同じ生成・描画で確認する。セーブデータは使用しない。"""
from collections import Counter
from random import Random

import pygame
import yaml

from game.system.configuration import SETTINGS_DIR, load_settings
from game.system.gameplay.dungeon import Enemy, Tile
from game.system.gameplay.dungeon.journey import DungeonJourney
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.renderer import DungeonRenderer


class DungeonDebug:
    """階を一つだけ生成し、明るいプレビューと配置一覧を表示する。"""

    def __init__(self, screen):
        self.screen = screen
        self.config = load_settings('dungeon_debug.yml')
        self.font = pygame.font.Font(load_settings('renderer.yml')['battle']['font_path'], self.config['font_size'])
        self.paths = sorted((SETTINGS_DIR / 'dungeons').glob('*.yml'))
        if not self.paths:
            raise ValueError('ダンジョンYAMLがありません')
        selected = load_settings('setting.yml')['dungeon']['definition']
        self.index = next((i for i, path in enumerate(self.paths) if path.stem == selected), 0)
        self.floor_number = 1
        self.seed = Random().randrange(2**31)
        self.error = ''
        self.journey = self.floor = self.renderer = None
        self.view_center = (0, 0)
        self.enemy_catalog = resolve_enemies(load_settings('enemies.yml'))
        self.item_catalog = load_settings('items.yml')
        self.preview = pygame.Surface((880, 700))
        self.overview_rect = pygame.Rect(910, 100, 350, 350)
        self.load_floor()

    def load_floor(self):
        """指定階だけを生成する。失敗時は原因を画面へ表示する。"""
        try:
            definition = load_settings(f'dungeons/{self.paths[self.index].stem}.yml')
            journey = DungeonJourney(self.paths[self.index].stem, definition.get('fixed_floors', {}), 'Player', self.seed)
            number = min(max(1, self.floor_number), journey.max_floor)
            floor = journey.floor(number)
            renderer = DungeonRenderer(self.preview, zoom=self.config['preview_zoom'])
            if floor.textures is not None:
                renderer.set_dungeon_textures(floor.textures, playback=floor.texture_playback)
            self.journey, self.floor, self.renderer, self.floor_number = journey, floor, renderer, number
            self.view_center = journey.arrival_position(number, 'descend')
            self.error = ''
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
            self.journey = self.floor = self.renderer = None
            self.error = f'{type(error).__name__}: {error}'

    def change_dungeon(self, amount):
        self.index = (self.index + amount) % len(self.paths)
        self.floor_number = 1
        self.load_floor()

    def change_floor(self, amount):
        if self.journey is not None:
            target = self.floor_number + amount
            if 1 <= target <= self.journey.max_floor:
                self.floor_number = target
                self.load_floor()

    def pan(self, dx, dy):
        if self.floor is not None:
            dungeon = self.floor.dungeon
            step = self.config['pan_step_tiles']
            self.view_center = (max(0, min(dungeon.width - 1, self.view_center[0] + dx * step)),
                                max(0, min(dungeon.height - 1, self.view_center[1] + dy * step)))

    def handle_event(self, event):
        if event.type == pygame.QUIT:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                return False
            if event.key == pygame.K_n:
                self.change_floor(1)
            elif event.key == pygame.K_b:
                self.change_floor(-1)
            elif event.key in (pygame.K_LEFTBRACKET, pygame.K_PAGEUP):
                self.change_dungeon(-1)
            elif event.key in (pygame.K_RIGHTBRACKET, pygame.K_PAGEDOWN):
                self.change_dungeon(1)
            elif event.key == pygame.K_r:
                self.seed = Random().randrange(2**31)
                self.load_floor()
            elif event.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN):
                self.pan((event.key == pygame.K_RIGHT) - (event.key == pygame.K_LEFT),
                         (event.key == pygame.K_DOWN) - (event.key == pygame.K_UP))
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if pygame.Rect(10, 14, 45, 34).collidepoint(event.pos):
                self.change_dungeon(-1)
            elif pygame.Rect(400, 14, 45, 34).collidepoint(event.pos):
                self.change_dungeon(1)
            elif self.floor is not None and self.overview_rect.collidepoint(event.pos):
                dungeon = self.floor.dungeon
                self.view_center = (min(dungeon.width - 1, int((event.pos[0] - self.overview_rect.x) * dungeon.width / self.overview_rect.width)),
                                    min(dungeon.height - 1, int((event.pos[1] - self.overview_rect.y) * dungeon.height / self.overview_rect.height)))
        return True

    def text(self, text, position, color=None):
        self.screen.blit(self.font.render(str(text), True, color or self.config['text']), position)

    def draw_overview(self):
        dungeon = self.floor.dungeon
        rect = self.overview_rect
        image = pygame.Surface((dungeon.width, dungeon.height))
        image.fill((8, 12, 18))
        terrain, stairs = dungeon.terrain, dungeon.level_stairs
        actors, items = dungeon.actors, dungeon.items
        for y in range(dungeon.height):
            for x in range(dungeon.width):
                if terrain[y][x] == Tile.FLOOR:
                    image.set_at((x, y), (105, 128, 142))
                elif terrain[y][x] == Tile.WALL:
                    image.set_at((x, y), (54, 66, 79))
                if stairs[y][x] is not None:
                    image.set_at((x, y), (105, 200, 255))
        image = pygame.transform.scale(image, rect.size)
        self.screen.blit(image, rect)
        for y, row in enumerate(items):
            for x, item in enumerate(row):
                if item is not None:
                    pygame.draw.circle(self.screen, self.config['item'], (rect.x + round((x + .5) * rect.width / dungeon.width), rect.y + round((y + .5) * rect.height / dungeon.height)), 3)
        for y, row in enumerate(actors):
            for x, actor in enumerate(row):
                if isinstance(actor, Enemy):
                    pygame.draw.circle(self.screen, self.config['enemy'], (rect.x + round((x + .5) * rect.width / dungeon.width), rect.y + round((y + .5) * rect.height / dungeon.height)), 3)
        cx, cy = self.view_center
        pygame.draw.circle(self.screen, self.config['text'], (rect.x + round((cx + .5) * rect.width / dungeon.width), rect.y + round((cy + .5) * rect.height / dungeon.height)), 4, 1)

    def draw(self):
        self.screen.fill(self.config['background'])
        self.text('◀', (18, 17))
        self.text(self.paths[self.index].stem, (60, 17))
        self.text('▶', (409, 17))
        self.text('[ / ] ダンジョン選択　N / B 階層　R 再生成　Esc 戻る', (465, 17))
        if self.error:
            self.text('生成できません: ' + self.error, (20, 80), self.config['error'])
            pygame.display.flip()
            return
        floor, dungeon = self.floor, self.floor.dungeon
        self.text(f'{self.floor_number}F / {self.journey.max_floor}F　シード {self.seed}　矢印: 視点移動', (15, 57))
        self.renderer.draw(dungeon, pygame.time.get_ticks(), show_hud=False, view_center=self.view_center,
                           portals=floor.portals or {}, light=None)
        self.screen.blit(self.preview, (10, 90))
        self.draw_overview()
        enemies = Counter(actor.enemy_id or actor.name for row in dungeon.actors for actor in row if isinstance(actor, Enemy))
        items = Counter(item.name for row in dungeon.items for item in row if item is not None)
        entry = next(entry for entry in self.journey._ranges if entry['floors'][0] <= self.floor_number <= entry['floors'][1])
        configured = entry.get('enemies', self.journey.defaults['enemies'])
        lines = [('全体図（クリックで移動） 赤:敵 黄:アイテム', self.config['muted']),
                 ('配置された敵: ' + ('、'.join(f"{self.enemy_catalog.get(k, {}).get('name', k)} ×{v}" for k, v in enemies.items()) or 'なし'), self.config['enemy']),
                 ('出現候補: ' + ('、'.join(self.enemy_catalog.get(k, {}).get('name', k) for k in configured) or 'なし'), self.config['text']),
                 ('床のアイテム: ' + ('、'.join(f"{self.item_catalog.get(k, {}).get('name', k)} ×{v}" for k, v in items.items()) or 'なし'), self.config['item'])]
        proofs = sorted({self.enemy_catalog[k].get('guild_proof_item') for k in configured if k in self.enemy_catalog and self.enemy_catalog[k].get('guild_proof_item')})
        lines.append(('依頼中の討伐証: ' + ('、'.join(self.item_catalog.get(k, {}).get('name', k) for k in proofs) or 'なし'), self.config['muted']))
        y = 460
        for line, color in lines:
            part = ''
            for char in line:
                if part and self.font.size(part + char)[0] > 350:
                    self.text(part, (910, y), color)
                    y += 23
                    part = ''
                part += char
            if part:
                self.text(part, (910, y), color)
                y += 27
        pygame.display.flip()


def run_dungeon_debug():
    """ダンジョン確認ツールを開き、終了時にランチャーへ戻る。"""
    pygame.init()
    config = load_settings('dungeon_debug.yml')
    screen = pygame.display.set_mode(config['window'])
    pygame.display.set_caption('ダンジョン確認')
    debug = DungeonDebug(screen)
    clock = pygame.time.Clock()
    try:
        running = True
        while running:
            for event in pygame.event.get():
                if not debug.handle_event(event):
                    running = False
                    break
            debug.draw()
            clock.tick(config['fps'])
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_dungeon_debug()
