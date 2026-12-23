"""制作ツールを選び、終了後に一覧へ戻る。"""
import importlib
import traceback

import pygame

from game.system.configuration import load_settings
from game.system.logs.tracing import logger


class ToolLauncher:
    """YAMLのツール一覧を表示し、既存の各起動関数を呼び出す。"""

    def __init__(self, settings):
        logger.info1('ToolLauncher.__init__')
        self.settings = settings
        self.entries = settings['tools']
        if not self.entries or len({entry['id'] for entry in self.entries}) != len(self.entries):
            raise ValueError('toolsは重複しないIDを持つ一覧が必要です')
        self.selected = 0
        self.status = ''
        self.open_window()

    def open_window(self):
        """子ツールがpygameを終了した後もメニュー画面を作り直す。"""
        pygame.init()
        self.screen = pygame.display.set_mode(self.settings['window'])
        pygame.display.set_caption('制作ツール')
        font = load_settings('renderer.yml')['battle']['font_path']
        self.font = pygame.font.Font(font, self.settings['font_size'])
        self.title_font = pygame.font.Font(font, self.settings['title_size'])
        pygame.event.clear()

    def rectangles(self):
        width, _ = self.settings['window']
        return [pygame.Rect(32, 100 + i * 80, width - 64, 70) for i in range(len(self.entries))]

    def launch(self, index):
        """ツールを閉じたらランチャーを復帰し、例外も画面で知らせる。"""
        logger.info1('ToolLauncher.launch')
        entry = self.entries[index]
        self.status = ''
        try:
            pygame.display.quit()
            getattr(importlib.import_module(entry['module']), entry['function'])()
        except Exception as error:
            traceback.print_exc()
            self.status = f"{entry['name']}: {type(error).__name__}: {error}"
        finally:
            self.open_window()

    def handle_event(self, event):
        if event.type == pygame.QUIT:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                return False
            if event.key in (pygame.K_UP, pygame.K_DOWN):
                self.selected = (self.selected + (1 if event.key == pygame.K_DOWN else -1)) % len(self.entries)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.launch(self.selected)
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for index, rect in enumerate(self.rectangles()):
                if rect.collidepoint(event.pos):
                    self.selected = index
                    self.launch(index)
                    break
        return True

    def draw(self):
        self.screen.fill(self.settings['background'])
        self.screen.blit(self.title_font.render('制作ツール', True, self.settings['text']), (32, 25))
        for index, (entry, rect) in enumerate(zip(self.entries, self.rectangles())):
            pygame.draw.rect(self.screen, self.settings['selected'] if index == self.selected
                             else self.settings['panel'], rect, border_radius=8)
            self.screen.blit(self.font.render(entry['name'], True, self.settings['text']), (rect.x + 16, rect.y + 7))
            self.screen.blit(self.font.render(entry['description'], True, self.settings['muted']), (rect.x + 16, rect.y + 37))
        message = self.status or 'クリック / 上下キー＋Enterで起動　Escで終了'
        self.screen.blit(self.font.render(message, True, self.settings['text']), (32, self.settings['window'][1] - 38))
        pygame.display.flip()


def run_tool_launcher():
    logger.info1('ToolLauncher.run_tool_launcher')
    launcher = ToolLauncher(load_settings('tool_launcher.yml'))
    clock = pygame.time.Clock()
    try:
        running = True
        while running:
            for event in pygame.event.get():
                if not launcher.handle_event(event):
                    running = False
                    break
            if running:
                launcher.draw()
                clock.tick(launcher.settings['fps'])
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_tool_launcher()
