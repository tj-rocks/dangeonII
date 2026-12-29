"""NPCのセリフを画面下に表示する。"""

import pygame


class DialogueWindow:
    def __init__(self, settings):
        self.settings = settings
        self.font = pygame.font.Font(settings['font_path'], settings['font_size'])
        self.name = ''
        self.lines = ()
        self.index = 0
        self.choices = ()
        self.selected = 0
        self.choosing = False

    @property
    def active(self):
        return bool(self.lines)

    def open(self, name, lines, choices=()):
        if not isinstance(name, str) or not isinstance(lines, list) or not lines or any(
            not isinstance(line, str) or not line for line in lines
        ):
            raise ValueError('NPCの会話には名前と空でないセリフのリストが必要です')
        self.name, self.lines, self.index = name, tuple(lines), 0
        self.choices = tuple(choices)
        self.selected = 0
        self.choosing = bool(self.choices and len(self.lines) == 1)

    def advance(self):
        if self.choosing:
            return self.choices[self.selected]
        self.index += 1
        if self.index == len(self.lines) - 1 and self.choices:
            self.choosing = True
        if self.index >= len(self.lines):
            self.lines = ()
            return False
        return True

    def select(self, direction):
        if self.choosing:
            self.selected = (self.selected + direction) % len(self.choices)

    def draw(self, screen, *, status=None):
        if not self.active and status is None:
            return
        c = self.settings
        margin = c['margin']
        rect = pygame.Rect(margin, screen.get_height() - margin - c['height'],
                           screen.get_width() - margin * 2, c['height'])
        panel = pygame.Surface(rect.size, pygame.SRCALPHA)
        panel.fill(c['background'])
        pygame.draw.rect(panel, c['border'], panel.get_rect(), width=2, border_radius=5)
        screen.blit(panel, rect)
        x, y = rect.x + c['padding'], rect.y + c['padding']
        if status is None:
            screen.blit(self.font.render(self.name, True, c['name_color']), (x, y))
            y += self.font.get_linesize() + c['line_gap']
        text = self.lines[self.index] if status is None else status
        line = ''
        for character in text:
            if character == '\n' or self.font.size(line + character)[0] > rect.width - c['padding'] * 2:
                screen.blit(self.font.render(line, True, c['text_color']), (x, y))
                y += self.font.get_linesize()
                line = ''
                if character == '\n':
                    continue
            line += character
        screen.blit(self.font.render(line, True, c['text_color']), (x, y))

        if status is None and self.choosing:
            y += self.font.get_linesize() + c['line_gap']
            marker = self.font.render('▶', True, c['text_color'])
            marker_width = marker.get_width() + c['padding'] // 2
            for index, choice in enumerate(self.choices):
                if index == self.selected:
                    screen.blit(marker, (x, y))
                label = self.font.render(choice['label'], True, c['text_color'])
                screen.blit(label, (x + marker_width, y))
                x += marker_width + label.get_width() + c['padding']
