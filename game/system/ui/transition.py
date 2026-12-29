"""画面全体の暗転と復帰を時間で制御する。"""

import pygame


class FadeTransition:
    def __init__(self, settings):
        self.fade_out = settings['fade_out_ms']
        self.hold = settings['hold_ms']
        self.fade_in = settings['fade_in_ms']
        if any(type(value) is not int or value <= 0 for value in (self.fade_out, self.hold, self.fade_in)):
            raise ValueError('暗転時間は正の整数にしてください')
        self.started_at = None

    @property
    def active(self):
        return self.started_at is not None

    def start(self, now_ms):
        self.started_at = now_ms

    def update(self, now_ms):
        if not self.active:
            return False
        if now_ms - self.started_at >= self.fade_out + self.hold + self.fade_in:
            self.started_at = None
            return True
        return False

    def draw(self, screen, now_ms):
        if not self.active:
            return
        elapsed = max(0, now_ms - self.started_at)
        if elapsed < self.fade_out:
            alpha = round(255 * elapsed / self.fade_out)
        elif elapsed < self.fade_out + self.hold:
            alpha = 255
        else:
            alpha = round(255 * max(0, 1 - (elapsed - self.fade_out - self.hold) / self.fade_in))
        overlay = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, alpha))
        screen.blit(overlay, (0, 0))
