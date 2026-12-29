"""武器パーツプレビュー: Asepriteから読み込み、選択・自動更新できること。"""
import os
import time

import pygame
from PIL import Image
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
    libraries = {weapon: preview.PartsLibrary(config, weapon) for weapon in config['weapon_types']}
    yield preview.WeaponPartsPreview(libraries, config['preview'], font), screen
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


def test_color_presets_recolor_each_part_and_keep_shape(app):
    tool, screen = app
    config = tool.library.config
    assert all(len(tool.library.colors(kind)) == 5 for kind in preview.PARTS)
    for kind in preview.PARTS:  # 標準色は下書きのpaletteと同じ
        assert {t: tool.library.colors(kind)[0][t] for t in preview.TONES} == {t: tool.library.palette(kind)[t] for t in preview.TONES}
    before = tool.recolor('blade')
    tool.click([r for k, i, r in tool.color_rectangles() if k == 'blade' and i == 3][0].center)
    after = tool.recolor('blade')
    assert tool.color['blade'] == 3 and tool.color['guard'] == 0
    assert after.tobytes() != before.tobytes()
    assert after.getchannel('A').tobytes() == before.getchannel('A').tobytes()  # 形は変わらない
    colors = {p[:3] for p in after.getdata() if p[3]}
    assert colors <= {tuple(tool.library.colors('blade')[3][t]) for t in preview.TONES}
    tool.draw(screen, 0)


def test_overlays_tint_only_masked_pixels_and_keep_shape(app):
    tool, screen = app
    config = tool.library.config
    assert tool.library.count('glow') == config['count']
    base = tool.composite()
    plain, _ = tool.lit_surface(1.0)
    assert pygame.image.tobytes(plain, 'RGBA') == base.tobytes()  # 「なし」は絵そのまま
    for index, overlay in enumerate(config['overlays'][1:], start=1):
        tool.overlay = index
        lit, halo = tool.lit_surface(1.0)
        assert lit.get_size() == base.size
        assert (halo is not None) == overlay['halo']
        changed = pygame.image.tobytes(lit, 'RGBA')
        assert changed != base.tobytes()
        alpha_before = base.getchannel('A').tobytes()
        assert Image.frombytes('RGBA', base.size, changed).getchannel('A').tobytes() == alpha_before
        mask = tool.library.images['blade' if overlay['mask'] == 'blade' else 'glow'][tool.selection['blade']]
        lit_image = Image.frombytes('RGBA', base.size, changed)
        for x, y in [(x, y) for y in range(base.height) for x in range(base.width) if mask.getpixel((x, y))[3] == 0]:
            assert lit_image.getpixel((x, y)) == base.getpixel((x, y))  # マスク外は変わらない
        tool.draw(screen, 100)
    tool.key(pygame.K_o)
    assert tool.overlay == 0


def test_glow_color_is_selectable_separately_from_overlay_kind(app):
    tool, screen = app
    config = tool.library.config
    assert len(config['glow_colors']) >= 2
    tool.overlay = 1
    results = []
    for index, rect in tool.glow_color_rectangles():
        tool.click(rect.center)
        assert tool.glow_color == index
        lit, halo = tool.lit_surface(1.0)
        results.append(pygame.image.tobytes(lit, 'RGBA'))
        tool.draw(screen, 0)
    assert len(set(results)) == len(config['glow_colors'])  # 色ごとに見た目が違う
    tool.key(pygame.K_c)
    assert tool.glow_color == 0  # 最後の色の次は先頭へ戻る


def test_every_weapon_type_loads_and_switches_with_its_own_selection(app):
    tool, screen = app
    config = tool.library.config
    names = [entry['name'] for entry in config['weapon_types'].values()]
    assert names == ['剣', '槍', '斧棍棒', '杖', '短剣']
    tool.step('blade', 3)
    for weapon, rect in tool.weapon_rectangles():
        tool.click(rect.center)
        assert tool.weapon == weapon and tool.library.weapon == weapon
        assert tool.status in ('読み込み済み', f'{config["weapon_types"][weapon]["name"]}に切り替えました')
        assert all(tool.library.count(kind) == 10 for kind in preview.PARTS)
        tool.draw(screen, 0)
        assert tool.action is not None
        # パーツ名は武器種ごと（Asepriteのレイヤー名と同じ）
        assert tool.library.part_name('blade') == config['weapon_types'][weapon]['parts']['blade']['name']
    tool.click(tool.weapon_rectangles()[0][1].center)  # 剣へ戻ると、選択も戻る
    assert tool.selection['blade'] == 3


def test_hand_preview_uses_reference_weapon_settings(app):
    tool, screen = app
    for weapon, rect in tool.weapon_rectangles():
        tool.click(rect.center)
        tool.draw(screen, 0)
        item = tool.action.config['equipment_weapon'] if hasattr(tool.action, 'config') else None
        reference = tool.weapon_data[tool.library.config['weapon_types'][weapon]['reference_weapon']]
        if item is not None:
            assert item['weapon_type'] == reference['weapon_type']
