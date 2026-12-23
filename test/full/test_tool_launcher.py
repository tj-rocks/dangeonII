import pygame
import pytest

from game.system.configuration import load_settings
from tool.tool_launcher import ToolLauncher


@pytest.fixture
def launcher(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        yield ToolLauncher(load_settings('tool_launcher.yml'))
    finally:
        pygame.quit()


def test_tool_close_restores_menu(launcher, monkeypatch):
    calls = []
    module = type('Module', (), {'run_dungeon_maker': staticmethod(lambda: (calls.append('opened'), pygame.quit()))})
    monkeypatch.setattr('tool.tool_launcher.importlib.import_module', lambda _: module)
    launcher.launch(0)
    assert calls == ['opened']
    assert pygame.display.get_surface() is launcher.screen
    launcher.draw()
    assert launcher.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
    assert launcher.selected == 1


def test_tool_failure_returns_to_menu(launcher, monkeypatch):
    def fail(_):
        raise RuntimeError('failed')
    monkeypatch.setattr('tool.tool_launcher.importlib.import_module', fail)
    launcher.launch(0)
    assert 'RuntimeError' in launcher.status
    assert pygame.display.get_surface() is launcher.screen
