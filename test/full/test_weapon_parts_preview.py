"""武器パーツプレビュー: Asepriteから読み込み、選択・自動更新できること。"""
import os
import time

import pygame
import pytest

from game.system.configuration import load_settings
from tool import weapon_parts_preview as preview

try:
    preview.find_aseprite()
except FileNotFoundError:
    pytest.skip('Asepriteがありません', allow_module_level=True)


@pytest.fixture
def app():
    os.environ['SDL_VIDEODRIVER'] = 'dummy'
    pygame.init()
    config = load_settings('weapon_parts.yml')
    screen = pygame.display.set_mode(config['preview']['window'])
    font = load_settings('renderer.yml')['battle']['font_path']
    yield preview.WeaponPartsPreview(preview.PartsLibrary(config), config['preview'], font), screen
    pygame.quit()


def test_loads_ten_patterns_per_part_and_switches(app):
    tool, screen = app
    assert tool.status == '読み込み済み'
    assert all(tool.library.count(kind) == 10 for kind in preview.PARTS)
    assert tool.library.names['blade'][0] == '直刀'
    before = tool.composite().tobytes()
    tool.step('blade', 1)
    tool.click([r for k, i, r in tool.part_rectangles() if k == 'guard' and i == 3][0].center)
    assert tool.selection == {'blade': 1, 'guard': 3, 'hilt': 0}
    assert tool.composite().tobytes() != before
    tool.draw(screen)


def test_poll_reloads_when_file_changes(app):
    tool, _ = app
    tool.next_poll = 0
    tool.poll(0)
    assert tool.status == '読み込み済み'  # 変更なし
    path = tool.library.path
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
    try:
        tool.poll(10**6)
        assert tool.status == '更新を検知して読み込みました'
    finally:
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def test_hand_preview_follows_selection_and_buttons(app):
    tool, screen = app
    tool.draw(screen, 0)
    first = tool.action
    tool.step('blade', 2)
    tool.draw(screen, 0)
    assert tool.action is not first  # 選択変更で持たせた武器を作り直す
    for label, rect, _ in tool.hand_buttons():
        tool.click(rect.center)
        tool.draw(screen, 50)
    assert (tool.direction, tool.pose) == ('SE', 'Recovery')
