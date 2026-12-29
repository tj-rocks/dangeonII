"""受付嬢の依頼メニュー。探索メニューと同じ画面設定・操作を使う。"""

from copy import deepcopy

import pygame

from game.system.gameplay.guild import GuildRequests
from game.system.ui.menu import Menu


class GuildMenu(Menu):
    def __init__(self, player, controls, save):
        super().__init__(player, controls)
        self.guild = GuildRequests(player)
        self.save_guild_state = save
        self.entries = [{'label': label} for label in ('依頼を受ける', '達成報告をする', '依頼をキャンセル')]
    def open(self):
        super().open()
        if self.player.active_quest is None:
            self.guild.refresh_offers()

    def _back(self):
        if self.mode == 'offers':
            self.mode = 'categories'
            self.back_selected = False
            return 'select'
        self.close()
        return 'close'

    def _apply(self, action):
        before = deepcopy((self.player.active_quest, self.player.inventory, self.player.gold))
        self.message = action()
        after = (self.player.active_quest, self.player.inventory, self.player.gold)
        if after != before:
            try:
                self.save_guild_state()
            except (OSError, ValueError) as error:
                self.player.active_quest, self.player.inventory, self.player.gold = before
                self.message = f'セーブできませんでした: {error}'
        if self.player.active_quest is None:
            self.guild.refresh_offers()

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            screen = pygame.display.get_surface()
            if screen is not None and self._back_rect(screen).collidepoint(event.pos):
                return self._back()
        if event.type != pygame.KEYDOWN or getattr(event, 'repeat', False):
            return None
        key, move = event.key, self.controls.movement.settings
        if key in (move.move_up, move.move_down):
            delta = -1 if key == move.move_up else 1
            count = len(self.entries) if self.mode == 'categories' else len(self.guild.offers)
            index = self.category_index if self.mode == 'categories' else self.item_index
            index = ((count if self.back_selected else index) + delta) % (count + 1)
            self.back_selected = index == count
            if not self.back_selected:
                if self.mode == 'categories':
                    self.category_index = index
                else:
                    self.item_index = index
            self.message = ''
            return 'select'
        if key == move.move_left and self.mode == 'offers':
            return self._back()
        if key == move.move_right:
            if self.mode == 'categories' and not self.back_selected and self.category_index == 0:
                if self.player.active_quest is None:
                    self.mode, self.item_index = 'offers', 0
                else:
                    self.message = '受注できる依頼は1件までです'
            return 'select'
        if key != self.controls.reaction_key:
            return None
        if self.back_selected:
            return self._back()
        if self.mode == 'offers':
            if self.guild.offers:
                self._apply(lambda: self.guild.accept(self.item_index))
                self.mode = 'categories'
        elif self.category_index == 0:
            if self.player.active_quest is not None:
                self.message = '受注できる依頼は1件までです'
            else:
                self.mode, self.item_index = 'offers', 0
        elif self.category_index == 1:
            self._apply(self.guild.report)
        else:
            self._apply(self.guild.cancel)
        return 'confirm'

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
            screen.blit(self.font.render(value, True, c['selected'] if selected else c['text']), (x, y))

        left, right, top = rect.x + padding, rect.x + c['left_width'] + padding, rect.y + padding
        text('ギルド依頼', left, top)
        for index, entry in enumerate(self.entries):
            selected = self.mode == 'categories' and not self.back_selected and index == self.category_index
            text(('▶ ' if selected else '　 ') + entry['label'], left, top + row * (index + 1), selected)
        back = self._back_rect(screen)
        pygame.draw.rect(screen, c['selected'] if self.back_selected else c['border'], back, 1, border_radius=4)
        text(('▶ ' if self.back_selected else '　 ') + 'もどる', back.x + 8, back.y + (row - self.font.get_height()) // 2, self.back_selected)
        text(self.entries[self.category_index]['label'], right, top)
        if self.mode == 'offers':
            for index, quest in enumerate(self.guild.offers):
                selected = index == self.item_index and not self.back_selected
                kind = '討伐' if quest['type'] == 'hunt' else '納品'
                text(('▶ ' if selected else '　 ') + f'{quest["label"]}・{kind}　{quest["name"]} × {quest["quantity"]}　{quest["reward"]}G',
                     right, top + row * (index + 1), selected)
        elif (quest := self.player.active_quest) is not None:
            kind = '討伐' if quest['type'] == 'hunt' else '納品'
            label = quest.get('label')
            text(f'受注中：{label + "・" if label else ""}{kind}　{quest["name"]} × {quest["quantity"]}', right, top + row)
            count = self.player.inventory.get(quest['item'], 0)
            item_name = self.guild.items[quest['item']]['name']
            text(f'{item_name}　{count} / {quest["quantity"]}', right, top + row * 2)
            text(f'報酬：{quest["reward"]}G', right, top + row * 3)
            if count >= quest['quantity']:
                text('達成！ 受付へ報告してください', right, top + row * 4)
        else:
            text('受注中の依頼はありません', right, top + row)
        if self.message:
            text(self.message, right, rect.bottom - padding - row)
