"""スプライトのパーツを組み替え、構成IDを保存する独立試作。"""

import json
from pathlib import Path

import pygame

from system.configuration import SETTINGS_DIR, load_settings
from system.logs.tracing import begin_trace_frame, configure_logging, trace_class
from system.operate import OperateSettings
from system.savedata import SaveData


PART_GROUPS = ('body', 'face', 'hair', 'armor')


@trace_class(info_methods=('__init__', 'draw', 'handle_event'))
class CharacterMaker:
    def __init__(self, screen, savedata=None, npcdata=None):
        self.screen = screen
        config = load_settings('character_maker.yml')
        self.colors = config['colors']
        self.scale = config['scale']
        if type(self.scale) is not int or self.scale < 1:
            raise ValueError('scaleは正の整数にしてください')
        project = Path(__file__).resolve().parent.parent
        root = project / config['assets']
        self.idle_comparison = {label: project / path
                                for label, path in config['idle_comparison'].items()}
        self.comparing_idle = False
        with (root / 'manifest.json').open(encoding='utf-8') as stream:
            manifest = json.load(stream)
        self.canvas = tuple(manifest['canvas'])
        idle = manifest['idle_directions']
        self.feet = idle['feet_anchor']
        self.folder = root / idle['directory']
        self.mirrored = idle['mirrored_from']
        self.directions = config['directions']
        self.bodies = config['bodies']
        self.faces = config['faces']
        self.hair = config['hair']
        self.armor = config['armor']
        self.assets = root
        self.options = {
            'direction': self.directions,
            'body': {key: item['name'] for key, item in self.bodies.items()},
            'face': {key: item['name'] for key, item in self.faces.items()},
            'hair': {key: item['name'] for key, item in self.hair.items()},
            'armor': {key: item['name'] for key, item in self.armor.items()},
        }
        if set(self.directions) != set(idle['neck_anchors']) or any(not group for group in self.options.values()):
            raise ValueError('方向と選べるパーツを設定してください')
        self.idle = config['idle']
        lifts = self.idle['lift_pixels']
        duration = self.idle['frame_duration_ms']
        if (type(duration) is not int or duration <= 0
                or not lifts or any(type(lift) is not int or lift < 0 for lift in lifts)):
            raise ValueError('待機モーションのコマ時間・移動量が不正です')
        bounds = pygame.Rect(0, 0, *self.canvas)
        self.shoulders = {}
        for direction in self.directions:
            source = self.mirrored.get(direction, direction)
            regions = []
            for region in self.idle['shoulders'][source]:
                if len(region) != 4 or any(type(value) is not int for value in region):
                    raise ValueError('肩の領域は整数の座標と寸法で指定してください')
                rect = pygame.Rect(region)
                if source != direction:
                    rect.x = bounds.width - rect.right
                if (rect.width <= 0 or rect.height <= max(lifts)
                        or not bounds.contains(rect) or not bounds.contains(rect.move(0, -max(lifts)))):
                    raise ValueError('肩の領域と呼吸による移動はキャンバス内に収めてください')
                regions.append(rect)
            self.shoulders[direction] = regions
        self.savedata = SaveData() if savedata is None else savedata
        self.npcdata = SaveData(SETTINGS_DIR / config['npc_file']) if npcdata is None else npcdata
        self.defaults = config['default']
        self.legacy_parts = config['legacy_parts']
        self.catalog = {'body': self.bodies, 'face': self.faces, 'hair': self.hair, 'armor': self.armor}
        self.default_parts = self._parts(self.defaults)
        self.npcs = {npc_id: self._parts(parts) for npc_id, parts in self.npcdata.load_npcs().items()}
        saved = self.savedata.load_character()
        self.player_parts = None if saved is None else self._parts(saved)
        self.active_npc = None
        self.saved = self.player_parts
        self.drafts = {}
        self.selection = {'direction': next(iter(self.directions)), **(self.saved or self.default_parts)}
        self.pages = dict.fromkeys(PART_GROUPS, 0)
        self._sync_pages()
        run = config['run_preview']
        self.run_label = run['label']
        self.run_parts = self._parts(run['parts'])
        self.run_duration = run['frame_duration_ms']
        self.run_frames = {direction: tuple(root / folder / frame for frame in run['frames'])
                           for direction, folder in run['directories'].items()}
        if (not self.run_frames or not set(self.run_frames) <= self.directions.keys()
                or type(self.run_duration) is not int or self.run_duration <= 0
                or not all(self.run_frames.values())):
            raise ValueError('走りプレビューの方向・コマ時間・素材が不正です')
        self.run_started_at = None
        self.layers = {}
        self.controls = OperateSettings.load()
        font_path = load_settings('renderer.yml')['battle']['font_path']
        self.large = pygame.font.Font(font_path, 32)
        self.font = pygame.font.Font(font_path, 18)
        self.small = pygame.font.Font(font_path, 14)
        self.buttons = []
        self._previews = {}

    def _compatible_parts(self, body, group):
        return self.bodies[body]['parts'][group]

    def _available_options(self, group):
        options = self.options[group]
        if group in ('direction', 'body'):
            return options
        return {part: options[part] for part in self._compatible_parts(self.selection['body'], group)}

    def _sync_pages(self):
        for group in PART_GROUPS:
            self.pages[group] = list(self._available_options(group)).index(self.selection[group]) // 2

    def _parts(self, parts):
        if isinstance(parts, dict) and parts.keys() == {'body', 'face', 'hair'}:
            parts = {**parts, 'armor': self.defaults['armor']}
        if isinstance(parts, dict):
            parts = {group: self.legacy_parts.get(group, {}).get(part, part) if isinstance(part, str) else part
                     for group, part in parts.items()}
        if (not isinstance(parts, dict) or parts.keys() != self.catalog.keys()
                or any(not isinstance(part, str) or part not in self.catalog[group]
                       for group, part in parts.items())):
            raise ValueError('キャラクターの体・顔・髪・胴装備に登録済みのIDを指定してください')
        for group in ('face', 'hair', 'armor'):
            if parts[group] not in self._compatible_parts(parts['body'], group):
                raise ValueError(f'{parts[group]}は{parts["body"]}に対応していません')
        return dict(parts)

    def _current_parts(self):
        return {group: self.selection[group] for group in PART_GROUPS}

    def _open_target(self, npc_id):
        self.drafts[self.active_npc] = self._current_parts()
        self.active_npc = npc_id
        self.saved = self.player_parts if npc_id is None else self.npcs.get(npc_id)
        self.selection.update(self.drafts.get(npc_id, self.saved or self.default_parts))
        self.comparing_idle = False
        if not self._can_preview_run():
            self.run_started_at = None
        self._sync_pages()

    def _new_npc(self):
        number = 1
        while f'npc_{number:03d}' in self.npcs or f'npc_{number:03d}' in self.drafts or self.active_npc == f'npc_{number:03d}':
            number += 1
        self._open_target(f'npc_{number:03d}')

    def _next_npc(self):
        ids = sorted({*self.npcs, *(key for key in self.drafts if key is not None)})
        if not ids:
            return
        index = ids.index(self.active_npc) if self.active_npc in ids else -1
        self._open_target(ids[(index + 1) % len(ids)])

    def _layer(self, path):
        if path not in self.layers:
            surface = pygame.image.load(path).convert_alpha()
            if surface.get_size() != self.canvas:
                raise ValueError(f'{path} の画像サイズがキャンバスと一致しません')
            self.layers[path] = surface
        return self.layers[path]

    def _idle_body(self, body, direction, lift):
        """肩の輪郭の上端だけを上げ、胸や背中の陰影は保つ。"""
        for rect in self.shoulders[direction]:
            for x in range(rect.left, rect.right):
                for y in range(rect.top, rect.bottom - 1):
                    edge = body.get_at((x, y))
                    if not edge.a:
                        continue
                    interior = body.get_at((x, y + 1))
                    if interior.a and not any(body.get_at((x, y - step)).a
                                              for step in range(1, lift + 1)):
                        for step in range(1, lift + 1):
                            body.set_at((x, y - step), edge if step == lift else interior)
                        body.set_at((x, y), interior)
                    break

    def compose(self, idle_lift=0):
        direction = self.selection['direction']
        body = self.bodies[self.selection['body']]
        face = self.faces[self.selection['face']]
        hair = self.hair[self.selection['hair']]
        idle_folder = self.folder / direction
        head = self._layer(idle_folder / face['layer'])
        patches = face.get('patches', {})
        source_direction = self.mirrored.get(direction, direction)
        if source_direction in patches:
            adjusted = head.copy()
            for patch in patches[source_direction]:
                sx, sy = patch['from']
                tx, ty = patch['to']
                if source_direction != direction:
                    sx, tx = self.canvas[0] - 1 - sx, self.canvas[0] - 1 - tx
                adjusted.set_at((tx, ty), head.get_at((sx, sy)))
            head = adjusted
        sprite = self._layer(idle_folder / body['layer']).copy()
        if idle_lift:
            self._idle_body(sprite, direction, idle_lift)
        equipped = self.armor[self.selection['armor']]['directory']
        if equipped is not None:
            sprite.blit(self._layer(self.assets / equipped / f'{direction}.png'), (0, 0))
        sprite.blit(head, (0, 0))
        if hair['layer'] is not None:
            sprite.blit(self._layer(idle_folder / hair['layer']), (0, 0))
        return sprite

    def _can_preview_run(self):
        return self._current_parts() == self.run_parts and self.selection['direction'] in self.run_frames

    def _select(self, group, value):
        self.comparing_idle = False
        if group == 'body' and value != self.selection['body']:
            for part_group in ('face', 'hair', 'armor'):
                self.selection[part_group] = self._compatible_parts(value, part_group)[0]
        self.selection[group] = value
        if group == 'body':
            self._sync_pages()
        if not self._can_preview_run():
            self.run_started_at = None

    def _save(self):
        parts = self._current_parts()
        if self.active_npc is None:
            self.savedata.save_character(parts)
            self.player_parts = parts
        else:
            self.npcdata.save_npc(self.active_npc, parts)
            self.npcs[self.active_npc] = parts
        self.saved = parts

    def handle_event(self, event):
        if event.type == pygame.QUIT:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == self.controls.quit:
                return False
            steps = {self.controls.move_left: -1, self.controls.move_right: 1}
            if event.key in steps:
                directions = list(self.directions)
                current = directions.index(self.selection['direction'])
                self._select('direction', directions[(current + steps[event.key]) % len(directions)])
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for rect, group, value in self.buttons:
                if not rect.collidepoint(event.pos):
                    continue
                if group == 'save':
                    self._save()
                elif group == 'player':
                    self._open_target(None)
                elif group == 'new_npc':
                    self._new_npc()
                elif group == 'next_npc':
                    self._next_npc()
                elif group == 'page':
                    self.pages[value] = (self.pages[value] + 1) % ((len(self._available_options(value)) + 1) // 2)
                elif group == 'compare':
                    self.comparing_idle = not self.comparing_idle
                elif group == 'run':
                    self.comparing_idle = False
                    self.run_started_at = pygame.time.get_ticks() if self.run_started_at is None else None
                else:
                    self._select(group, value)
                break
        return True

    def _text(self, text, position, font, color='text'):
        self.screen.blit(font.render(text, True, self.colors[color]), position)

    def _draw_target_picker(self, width):
        target = '主人公' if self.active_npc is None else self.active_npc
        self._text(f'編集中  {target}', (width - 342, 28), self.small, 'accent')
        for index, (key, label) in enumerate((('player', '主人公'), ('new_npc', 'NPCを追加'),
                                               ('next_npc', 'NPC切替'))):
            rect = pygame.Rect(width - 342 + index * 104, 54, 98, 30)
            pygame.draw.rect(self.screen, self.colors['muted'], rect, width=1, border_radius=6)
            self._text(label, (rect.left + 9, rect.top + 6), self.small)
            self.buttons.append((rect, key, None))

    def _draw_idle_comparison(self, stage, baseline):
        column_width = stage.width // len(self.idle_comparison)
        size = tuple(value * self.scale for value in self.canvas)
        for index, (label, path) in enumerate(self.idle_comparison.items()):
            center = stage.left + (index * 2 + 1) * column_width // 2
            key = ('idle_comparison', path)
            if key not in self._previews:
                self._previews[key] = pygame.transform.scale(self._layer(path), size)
            label_width = self.small.size(label)[0]
            self._text(label, (center - label_width // 2, stage.top + 52), self.small)
            self.screen.blit(self._previews[key], (center - self.feet[0] * self.scale,
                                                  baseline - self.feet[1] * self.scale))

    def draw(self, now_ms=None):
        colors = self.colors
        width, height = self.screen.get_size()
        self.screen.fill(colors['background'])
        self._text('キャラメイク', (40, 29), self.large)
        frames = self.run_frames.get(self.selection['direction'], ())
        pose = '待機'
        if self.comparing_idle:
            pose = '髪あり・なしの比較 · 右下'
        elif self.run_started_at is not None:
            pose = f'{self.run_label} · {len(frames)}コマ'
        self._text(f'{pose} · {self.canvas[0]} × {self.canvas[1]} px', (42, 77), self.small, 'muted')
        stage = pygame.Rect(40, 112, width * 3 // 5 - 50, height - 147)
        panel = pygame.Rect(stage.right + 20, stage.top, width - stage.right - 60, stage.height)
        pygame.draw.rect(self.screen, colors['stage'], stage, border_radius=12)
        pygame.draw.rect(self.screen, colors['panel'], panel, border_radius=12)

        baseline = stage.bottom - 28
        if self.comparing_idle:
            pygame.draw.line(self.screen, colors['muted'],
                             (stage.left + 35, baseline + 1), (stage.right - 35, baseline + 1))
            self._draw_idle_comparison(stage, baseline)
        else:
            now_ms = pygame.time.get_ticks() if now_ms is None else now_ms
            if self.run_started_at is None:
                lifts = self.idle['lift_pixels']
                idle_lift = lifts[(now_ms // self.idle['frame_duration_ms']) % len(lifts)]
                key = (*self.selection.values(), idle_lift)
                if key not in self._previews:
                    self._previews[key] = pygame.transform.scale(
                        self.compose(idle_lift), tuple(n * self.scale for n in self.canvas))
            else:
                elapsed = now_ms - self.run_started_at
                frame = frames[(elapsed // self.run_duration) % len(frames)]
                key = ('run', frame)
                if key not in self._previews:
                    self._previews[key] = pygame.transform.scale(
                        self._layer(frame), tuple(n * self.scale for n in self.canvas))
            pygame.draw.line(self.screen, colors['muted'],
                             (stage.centerx - 96, baseline + 1), (stage.centerx + 96, baseline + 1))
            self.screen.blit(self._previews[key], (stage.centerx - self.feet[0] * self.scale,
                                                 baseline - self.feet[1] * self.scale))

        compare = pygame.Rect(stage.left + 14, stage.top + 12, 128, 32)
        compare_label = '比較を閉じる' if self.comparing_idle else '髪あり・なしを比較'
        pygame.draw.rect(self.screen, colors['panel'], compare, border_radius=6)
        pygame.draw.rect(self.screen, colors['accent'], compare, width=1, border_radius=6)
        self._text(compare_label, (compare.left + 10, compare.top + 6), self.small, 'accent')
        self.buttons[:] = [(compare, 'compare', None)]
        self._draw_target_picker(width)
        y = panel.top + 12
        groups = [('direction', '向き'), ('body', '体'), ('face', '顔'), ('hair', '髪'), ('armor', '胴装備')]
        button_width = (panel.width - 52) // 2
        for group, label in groups:
            options = list(self._available_options(group).items())
            if group == 'body' and len(options) <= 1:
                continue
            self._text(label, (panel.left + 22, y), self.font)
            if group != 'direction' and len(options) > 2:
                page = self.pages[group]
                page_count = (len(options) + 1) // 2
                page_button = pygame.Rect(panel.right - 86, y, 64, 20)
                pygame.draw.rect(self.screen, colors['muted'], page_button, width=1, border_radius=4)
                self._text(f'{page + 1}/{page_count} →', (page_button.left + 7, y + 1), self.small)
                self.buttons.append((page_button, 'page', group))
                options = options[2 * page:2 * page + 2]
            y += 23
            for index, (value, name) in enumerate(options):
                rect = pygame.Rect(panel.left + 22 + (index % 2) * (button_width + 8),
                                   y + (index // 2) * 32, button_width, 29)
                active = self.selection[group] == value
                pygame.draw.rect(self.screen, colors['stage'], rect, border_radius=6)
                pygame.draw.rect(self.screen, colors['accent' if active else 'muted'],
                                 rect, width=2 if active else 1, border_radius=6)
                self._text(name, (rect.left + 10, rect.top + 8), self.small,
                           'accent' if active else 'text')
                self.buttons.append((rect, group, value))
            y += ((len(options) + 1) // 2) * 32 + 7
        current = self._current_parts()
        save = '保存済み' if current == self.saved else '構成を保存'
        rect = pygame.Rect(panel.left + 22, panel.bottom - 63, button_width, 37)
        pygame.draw.rect(self.screen, colors['accent'], rect, width=1, border_radius=6)
        self._text(save, (rect.left + 10, rect.top + 8), self.small, 'accent')
        self.buttons.append((rect, 'save', None))
        if self._can_preview_run():
            run_button = rect.move(button_width + 8, 0)
            label = '待機に戻す' if self.run_started_at is not None else f'{self.run_label}を試す'
            pygame.draw.rect(self.screen, colors['accent'], run_button, width=1, border_radius=6)
            self._text(label, (run_button.left + 10, run_button.top + 8), self.small, 'accent')
            self.buttons.append((run_button, 'run', None))
        left = pygame.key.name(self.controls.move_left)
        right = pygame.key.name(self.controls.move_right)
        quit_key = pygame.key.name(self.controls.quit)
        self._text(f'{left} / {right} で向き変更 · {quit_key} で終了',
                   (42, stage.bottom + 9), self.small, 'muted')


def run_character_maker(log_detail=None):
    settings = load_settings('setting.yml')
    configure_logging(settings['logging']['detail'] if log_detail is None else log_detail)
    pygame.init()
    try:
        window = settings['window']
        screen = pygame.display.set_mode((window['width'], window['height']))
        pygame.display.set_caption('キャラメイク')
        maker = CharacterMaker(screen)
        clock = pygame.time.Clock()
        running = True
        while running:
            begin_trace_frame()
            for event in pygame.event.get():
                if not maker.handle_event(event):
                    running = False
                    break
            if running:
                maker.draw()
                pygame.display.flip()
                clock.tick(window['fps'])
    finally:
        pygame.quit()
