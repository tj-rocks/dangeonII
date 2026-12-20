"""ゲームの進行を止めずに短い通知を表示する。"""

from pathlib import Path

import pygame

from game.system.texture_sprite import load_texture_sprite


class Notification:
    def __init__(self, settings):
        self.settings = settings
        self.font = pygame.font.Font(settings['font_path'], settings['font_size'])
        self.entries = []
        self.images = {}

    def notify(self, message, now_ms, *, photo=None):
        self.entries.append((message, photo, now_ms + self.settings['duration_ms']))
        self.entries = self.entries[-self.settings['max_visible']:]

    def draw(self, screen, now_ms):
        self.entries = [entry for entry in self.entries if now_ms < entry[2]]
        c = self.settings
        for index, (message, photo, _) in enumerate(self.entries):
            rect = pygame.Rect(screen.get_width() - c['margin'] - c['width'],
                               c['margin'] + index * (c['height'] + c['gap']),
                               c['width'], c['height'])
            panel = pygame.Surface(rect.size, pygame.SRCALPHA)
            panel.fill(c['background'])
            pygame.draw.rect(panel, c['border'], panel.get_rect(), 1, border_radius=4)
            x = c['padding']
            if photo:
                if photo not in self.images:
                    path = Path(__file__).resolve().parents[2] / photo
                    image = load_texture_sprite(path, first_frame_only=True)[0]
                    bounds = image.get_rect().fit(pygame.Rect(0, 0, c['icon_size'], c['icon_size']))
                    self.images[photo] = pygame.transform.scale(image, bounds.size)
                image = self.images[photo]
                panel.blit(image, (x, (rect.height - image.get_height()) // 2))
                x += c['icon_size'] + c['padding']
            label = self.font.render(message, True, c['text'])
            panel.blit(label, (x, (rect.height - label.get_height()) // 2))
            screen.blit(panel, rect)
