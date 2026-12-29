"""探索メニューの表示と操作。"""

import pygame
from pathlib import Path

from game.system.configuration import load_settings
from game.system.gameplay.guild import quest_progress
from game.system.gameplay.items import ItemEvent
from game.system.texture_sprite import load_texture_sprite


class Menu:
    def __init__(self, player, controls):
        self.player = player
        self.controls = controls
        config = load_settings('menu.yml')
        self.entries = config['menus']
        if not isinstance(self.entries, list) or not self.entries:
            raise ValueError('menu.ymlにはメニュー項目が必要です')
        self.display = config['display']
        self.quest_text = config['quest_status']
        self.items = load_settings('items.yml')
        self.categories = config['item_categories']
        self.event_text = config['event_list']
        for item_id, item in self.items.items():
            if item.get('item_category') not in self.categories.values():
                raise ValueError(f'items.yml の {item_id} の item_category が不正です: {item.get("item_category")!r}')
        weapons = load_settings('weapons.yml')
        self.equipment = {'weapon': {key: value for key, value in weapons.items() if value['weapon_type'] != 'staff'},
                          'staff': {key: value for key, value in weapons.items() if value['weapon_type'] == 'staff'},
                          'shield': load_settings('shields.yml')}
        self.item_events = ItemEvent(player, self.items)
        self.item_images = {}
        self.font = pygame.font.Font(self.display['font_path'], self.display['font_size'])
        self.active = False
        self.mode = 'categories'
        self.category_index = 0
        self.item_index = 0
        self.confirm_index = 0
        self.back_selected = False
        self.message = ''

    def open(self):
        self.active = True
        self.mode = 'categories'
        self.category_index = self.item_index = 0
        self.back_selected = False
        self.message = ''

    def close(self):
        self.active = False
        self.mode = 'categories'

    def _item_ids(self):
        """通常アイテム（item_category: normal）だけを所持数分並べる。イベントアイテムは含めない。"""
        return [item for item, count in self.player.inventory.items()
                if item in self.items and self.items[item]['item_category'] == self.categories['normal']
                for _ in range(count)]

    def _event_items(self):
        """所持中のイベントアイテム（item_category: event）を (定義, 所持数) で返す。"""
        return [(self.items[item], count) for item, count in self.player.inventory.items()
                if item in self.items and count > 0 and self.items[item]['item_category'] == self.categories['event']]

    def _enter_items(self):
        if not self._item_ids():
            return
        self.mode = 'items'
        self.item_index = 0

    def _enter_events(self):
        """イベント一覧の閲覧に入る。空でも入れ、もどる欄へ移れる。"""
        self.mode = 'events'
        self.item_index = 0

    def _back(self):
        self.message = ''
        self.back_selected = False
        if self.mode == 'confirm':
            self.mode = 'items'
        elif self.mode in ('items', 'equipment', 'events'):
            self.mode = 'categories'
        else:
            self.close()
            return 'close'
        return 'select'

    def _equipment_choices(self):
        return [(slot, item_id) for slot in ('weapon', 'shield', 'staff')
                for item_id in (None, *self.equipment[slot])]

    def _enter_equipment(self):
        self.mode = 'equipment'
        self.item_index = 0

    def _back_rect(self, screen):
        c = self.display
        rect = screen.get_rect().inflate(-2 * c['margin'], -2 * c['margin'])
        return pygame.Rect(rect.x + c['padding'], rect.bottom - c['padding'] - c['row_height'],
                           c['left_width'] - 2 * c['padding'], c['row_height'])

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            screen = pygame.display.get_surface()
            if screen is not None and self._back_rect(screen).collidepoint(event.pos):
                return self._back()
        if event.type != pygame.KEYDOWN or getattr(event, 'repeat', False):
            return None
        key = event.key
        move = self.controls.movement.settings
        if key in (move.move_up, move.move_down):
            direction = -1 if key == move.move_up else 1
            if self.mode == 'categories':
                count, index = len(self.entries), self.category_index
            elif self.mode == 'items':
                count, index = len(self._item_ids()), self.item_index
            elif self.mode == 'equipment':
                count, index = len(self._equipment_choices()), self.item_index
            elif self.mode == 'events':
                count, index = len(self._event_items()), self.item_index
            else:
                count, index = 1, 0
            index = ((count if self.back_selected else index) + direction) % (count + 1)
            self.back_selected = index == count
            if not self.back_selected and self.mode == 'categories':
                self.category_index = index
            elif not self.back_selected and self.mode in ('items', 'equipment', 'events'):
                self.item_index = index
            self.message = ''
            return 'select'
        if key == move.move_left:
            if self.back_selected:
                self.back_selected = False
            elif self.mode == 'confirm':
                self.confirm_index = 0
            elif self.mode in ('items', 'equipment', 'events'):
                self.mode = 'categories'
            return 'select'
        if key == move.move_right:
            if self.back_selected:
                self.back_selected = False
            elif self.mode == 'confirm':
                self.confirm_index = 1
            elif self.mode == 'categories' and self.entries[self.category_index]['content'] == 'item_list':
                self._enter_items()
            elif self.mode == 'categories' and self.entries[self.category_index]['content'] == 'equipment':
                self._enter_equipment()
            elif self.mode == 'categories' and self.entries[self.category_index]['content'] == 'event_list':
                self._enter_events()
            return 'select'
        if key != self.controls.reaction_key:
            return None
        if self.back_selected:
            return self._back()
        if self.mode == 'categories':
            if self.entries[self.category_index]['content'] == 'item_list':
                self._enter_items()
            elif self.entries[self.category_index]['content'] == 'equipment':
                self._enter_equipment()
            elif self.entries[self.category_index]['content'] == 'event_list':
                self._enter_events()
        elif self.mode == 'events':
            pass  # 閲覧のみ。使用・消費はしない
        elif self.mode == 'equipment':
            slot, item_id = self._equipment_choices()[self.item_index]
            if getattr(self.player, slot + '_id') == item_id:
                return 'confirm'
            self.player.equip(slot, item_id)
            return 'equipment_changed'
        elif self.mode == 'items' and self._item_ids():
            self.mode = 'confirm'
            self.confirm_index = 0
        elif self.mode == 'confirm':
            if self.confirm_index == 0:
                item_id = self._item_ids()[self.item_index]
                self.message = self.item_events.use(item_id)
                self.item_index = min(self.item_index, max(0, len(self._item_ids()) - 1))
            self.mode = 'items' if self._item_ids() else 'categories'
        return 'confirm'

    def _draw_quest_status(self, text, x, top, row):
        """受注中の依頼の名前・種類・対象・進捗・達成状態。受注状態と持ち物を描画ごとに直接読むので、受注・報告・取消の直後に反映される。"""
        t, quest = self.quest_text, self.player.active_quest
        if quest is None:
            text(t['none'], x, top + row)
            return
        progress = quest_progress(quest, self.player.inventory)
        kind = t['kinds'][progress['kind']]
        label = quest.get('label')
        text(f'{t["name"]}：{label + "・" if label else ""}{kind}', x, top + row)
        text(f'{t["target"]}：{quest["name"]}（{kind}）', x, top + row * 2)
        text(f'{t["progress"]}：{self.items[quest["item"]]["name"]}　{progress["count"]} / {progress["required"]}',
             x, top + row * 3)
        text(f'{t["state"]}：{t["done"] if progress["done"] else t["in_progress"]}', x, top + row * 4,
             progress['done'])

    def _draw_event_list(self, text, x, top, row, rect, padding):
        """イベントアイテムを項目選択・上下スクロールで全件見られるよう表示し、選択中の説明を下部に出す（閲覧のみで使用操作はない）。"""
        events = self._event_items()
        if not events:
            text(self.event_text['none'], x, top + row)
            return
        width = rect.right - padding - x
        lines = []
        if self.mode == 'events' and not self.back_selected:
            line = ''
            for char in events[self.item_index][0]['description'] + '\n':
                if char == '\n' or self.font.size(line + char)[0] > width:
                    if line:
                        lines.append(line)
                    line = '' if char == '\n' else char
                else:
                    line += char
        visible = max(1, (rect.height - padding * 2 - row * 2 - row * len(lines)) // row)
        start = max(0, min(self.item_index - visible + 1, len(events) - visible)) if self.mode == 'events' else 0
        for index in range(start, min(len(events), start + visible)):
            item, count = events[index]
            selected = self.mode == 'events' and not self.back_selected and index == self.item_index
            label = f'{item["name"]}\u3000{self.event_text["count"]}：{count}'
            text(('▶ ' if selected else '\u3000 ') + label, x, top + row * (index - start + 1), selected)
        y = rect.bottom - padding - row * 2 - row * len(lines)
        for line in lines:
            text(line, x, y)
            y += row

    def draw(self, screen):
        if not self.active:
            return
        c = self.display
        margin, padding, row = c['margin'], c['padding'], c['row_height']
        rect = screen.get_rect().inflate(-2 * margin, -2 * margin)
        panel = pygame.Surface(rect.size, pygame.SRCALPHA)
        panel.fill(c['background'])
        pygame.draw.rect(panel, c['border'], panel.get_rect(), 2)
        pygame.draw.line(panel, c['border'], (c['left_width'], 0), (c['left_width'], rect.height), 1)
        screen.blit(panel, rect)

        def text(value, x, y, selected=False):
            color = c['selected'] if selected else c['text']
            screen.blit(self.font.render(value, True, color), (x, y))

        left = rect.x + padding
        right = rect.x + c['left_width'] + padding
        top = rect.y + padding
        text('メニュー', left, top)
        back_rect = self._back_rect(screen)
        pygame.draw.rect(screen, c['selected'] if self.back_selected else c['border'], back_rect, 1, border_radius=4)
        text(('▶ ' if self.back_selected else '　 ') + 'もどる',
             back_rect.x + 8, back_rect.y + (row - self.font.get_height()) // 2, self.back_selected)
        for index, entry in enumerate(self.entries):
            selected = self.mode == 'categories' and not self.back_selected and index == self.category_index
            text(('▶ ' if selected else '　 ') + entry['label'],
                 left, top + row * (index + 1), selected)
        section = self.entries[self.category_index]
        text(section['label'], right, top)
        if section['content'] == 'item_list':
            ids = self._item_ids()
            if self.mode == 'confirm':
                item = self.items[ids[self.item_index]]
                text(item['name'], right, top + row)
                image_top = top + row * 2
                image_size = min(c['item_image_size'], rect.right - right - padding,
                                 max(0, rect.height - padding * 2 - row * 6))
                if item['photo'] and image_size > 0:
                    photo = item['photo']
                    if (photo, image_size) not in self.item_images:
                        path = Path(__file__).resolve().parents[2] / photo
                        image = load_texture_sprite(path, first_frame_only=True)[0]
                        bounds = image.get_rect().fit(pygame.Rect(0, 0, image_size, image_size))
                        self.item_images[photo, image_size] = pygame.transform.scale(image, bounds.size)
                    screen.blit(self.item_images[photo, image_size], (right, image_top))
                description_y = image_top + image_size + padding
                line = ''
                for char in item['description'] + '\n':
                    if char == '\n' or self.font.size(line + char)[0] > rect.right - padding - right:
                        if line and description_y + row <= rect.bottom - padding - row * 2:
                            text(line, right, description_y)
                            description_y += row
                        line = '' if char == '\n' else char
                    else:
                        line += char
                text('使用しますか？', right, rect.bottom - padding - row * 2)
                text(('▶ ' if not self.back_selected and self.confirm_index == 0 else '　 ') + 'はい',
                     right, rect.bottom - padding - row, not self.back_selected and self.confirm_index == 0)
                text(('▶ ' if not self.back_selected and self.confirm_index == 1 else '　 ') + 'いいえ',
                     right + 130, rect.bottom - padding - row, not self.back_selected and self.confirm_index == 1)
            else:
                if not ids:
                    text('アイテムはありません', right, top + row)
                visible_count = max(1, (rect.height - padding - row * 5) // row)
                start = max(0, self.item_index - visible_count + 1)
                for index in range(start, min(len(ids), start + visible_count)):
                    item_id = ids[index]
                    selected = self.mode == 'items' and not self.back_selected and index == self.item_index
                    item = self.items[item_id]
                    text(('▶ ' if selected else '　 ') + item['name'],
                         right, top + row * (index - start + 1), selected)
                if ids and self.mode == 'items':
                    text(self.items[ids[self.item_index]]['description'], right, rect.bottom - row * 3)
                if self.message:
                    text(self.message, right, rect.bottom - row)
        elif section['content'] == 'event_list':
            self._draw_event_list(text, right, top, row, rect, padding)
        elif section['content'] == 'player_status':
            text(f'HP  {self.player.hp} / {self.player.max_hp}', right, top + row)
            text(f'攻撃力  {self.player.attack_power}', right, top + row * 2)
            text(f'軽減率  {min(100, self.player.damage_reduction_percent)}%', right, top + row * 3)
            text(f'DEX  {self.player.dexterity}', right, top + row * 4)
            text(f'SPD  {self.player.speed}', right, top + row * 5)
            text(f'ゴールド  {self.player.gold}', right, top + row * 6)
        elif section['content'] == 'quest_status':
            self._draw_quest_status(text, right, top, row)
        elif section['content'] == 'equipment':
            choices = self._equipment_choices()
            rows = []
            for index, (slot, item_id) in enumerate(choices):
                if index == 0 or choices[index - 1][0] != slot:
                    rows.append((None, {'weapon': '武器', 'shield': '盾', 'staff': '杖'}[slot]))
                name = 'なし' if item_id is None else self.equipment[slot][item_id]['name']
                equipped = getattr(self.player, slot + '_id') == item_id
                rows.append((index, name + ('（装備中）' if equipped else '')))
            visible_count = max(1, (rect.height - padding - row * 3) // row)
            selected_row = next((i for i, (index, _) in enumerate(rows) if index == self.item_index), 0)
            start = max(0, selected_row - visible_count + 1) if self.mode == 'equipment' else 0
            for row_index, (index, label) in enumerate(rows[start:start + visible_count]):
                selected = index is not None and self.mode == 'equipment' and not self.back_selected and index == self.item_index
                prefix = '' if index is None else ('  ▶ ' if selected else '     ')
                text(prefix + label, right, top + row * (row_index + 1), selected)
            if self.message:
                text(self.message, right, rect.bottom - row)
        else:
            raise ValueError(f'未知のメニュー内容: {section["content"]}')
