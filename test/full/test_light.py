"""暗闇の視界・発見の記録・ミニマップ・レミーラの階全体の効果。"""
from copy import deepcopy
from types import SimpleNamespace

import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, Item, Player, Tile
from game.system.gameplay.light import ExploredMemory, LightField, LightSettings
from game.system.gameplay.magic import MagicSystem
from game.system.renderer import DarknessOverlay, MiniMapView


@pytest.fixture(scope='module', autouse=True)
def _pygame():
    pygame.init()
    yield
    pygame.quit()


def field(source=None):
    return LightField(LightSettings(), source)


def room(size=40, at=(20, 20)):
    dungeon = Dungeon(size, size)
    dungeon.place(Player('Player'), *at)
    return dungeon


def test_light_has_three_stages_by_distance():
    light, s = field(), LightSettings()
    full, dim, blend = light.full_radius, light.dim_radius, light.blend  # 数値はlight.ymlで調整するので、値は決め打ちしない
    assert light.brightness(0) == light.brightness(full) == 1
    assert light.brightness(full + blend) == pytest.approx(s.dim_brightness) == pytest.approx(light.brightness(dim))
    assert light.brightness(dim + blend) == pytest.approx(s.dark_brightness) == pytest.approx(light.brightness(99))
    assert 1 > light.brightness(full + blend / 2) > s.dim_brightness  # 境目はなだらか
    assert [light.level(d) for d in (full, full + 0.1, dim, dim + 0.1)] == ['full', 'dim', 'dim', 'dark']


def test_distance_follows_the_ground_circle_by_default():
    light = field()
    assert light.distance(3, 0) == pytest.approx(3) and light.distance(0, -4) == pytest.approx(4)
    assert light.distance(3, 4) == pytest.approx(5)  # 地面の円=マス数どおりの距離


def test_light_source_adds_to_the_base_radii_and_is_validated():
    base, lantern = field(), field('lantern')
    bonus = LightSettings().sources['lantern']
    assert (lantern.full_radius, lantern.dim_radius) == (base.full_radius + bonus['full_radius'],
                                                          base.dim_radius + bonus['dim_radius'])
    with pytest.raises(ValueError, match='未定義'):
        field('moon')
    data = load_settings('light.yml')
    for key, value in (('full_radius', -1), ('dim_radius', 3.5), ('dim_brightness', 2), ('color', [0, 0])):
        bad = deepcopy(data)
        bad['base'][key] = value
        with pytest.raises(ValueError):
            LightSettings(bad)
    bad = deepcopy(data)
    del bad['discover']
    with pytest.raises(ValueError):
        LightSettings(bad)


def test_memory_records_only_what_was_in_sight_and_forgets_removed_things():
    dungeon = room()
    near, far, hidden = Enemy('near'), Enemy('far'), Enemy('hidden')
    dungeon.place(near, 23, 20)
    dungeon.place(Item('near'), 20, 24)
    dungeon.place(far, 20, 35)
    dungeon.place(Item('far'), 35, 20)
    memory, light = ExploredMemory(), field()
    memory.observe(dungeon, light)
    assert (23, 20) in memory.seen and (20, 24) in memory.seen and (20, 35) not in memory.seen
    assert memory.enemies == {id(near): (23, 20)} and memory.items == {(20, 24)}
    # 見えている場所から敵が動けば記録も動き、拾われたアイテムの記録は消える
    dungeon.move_actor(near, 0, 1)
    memory.observe(dungeon, light)
    assert memory.enemies == {id(near): (23, 21)}
    # 視界の外へ出たあとは、最後に見た位置を覚えている
    dungeon.remove_actor(dungeon.actors[20][20])
    dungeon.place(Player('Player'), 20, 33)
    memory.observe(dungeon, light)
    assert memory.enemies[id(near)] == (23, 21) and (20, 24) in memory.items and id(far) in memory.enemies


def test_revealed_memory_shows_the_whole_floor_with_current_positions():
    dungeon = room()
    enemy = Enemy('far')
    dungeon.place(enemy, 2, 2)
    dungeon.place(Item('far'), 38, 38)
    memory = ExploredMemory()
    memory.observe(dungeon, field(), revealed=True)
    assert len(memory.seen) == 40 * 40
    assert memory.enemies == {id(enemy): (2, 2)} and memory.items == {(38, 38)} and memory.revealed


def test_darkness_clears_around_the_center_and_covers_the_rest():
    light = field()
    screen = pygame.Surface((1000, 700))
    screen.fill((200, 200, 200))
    DarknessOverlay().draw(screen, (500, 350), light)
    unit = 64 / 2 ** 0.5
    assert screen.get_at((500, 350))[:3] == (200, 200, 200)
    far = screen.get_at((5, 5))[0]
    assert far == round(200 * light.settings.dark_brightness)
    assert screen.get_at((500 + int((light.full_radius + light.blend / 2) * unit), 350))[0] > far
    assert screen.get_at((500 + int((light.dim_radius + light.blend) * unit) + 5, 350))[0] == far


def test_minimap_draws_seen_cells_player_enemy_and_item_only():
    dungeon = room(30, (15, 15))
    enemy = Enemy('e')
    dungeon.place(enemy, 17, 15)
    dungeon.place(Item('i'), 15, 13)
    memory = ExploredMemory()
    memory.observe(dungeon, field())
    view = MiniMapView(load_settings('minimap.yml'))
    screen = pygame.Surface((800, 600))
    view.draw(screen, memory, dungeon)
    colors = view.config['colors']
    cell = min(view.config['cell_pixels'], view.size[0] / dungeon.width, view.size[1] / dungeon.height)
    left, top = ((view.size[0] - dungeon.width * cell) / 2, (view.size[1] - dungeon.height * cell) / 2)
    at = lambda x, y: view._surface.get_at((round(left + (x + .5) * cell), round(top + (y + .5) * cell)))
    assert at(15, 15)[:3] == tuple(colors['player'])
    assert at(17, 15)[:3] == tuple(colors['enemy']) and at(15, 13)[:3] == tuple(colors['item'])
    assert at(16, 16) == tuple(colors['floor'])
    assert at(15, 29).a == 0  # 未発見は透明


def test_minimap_fits_distant_discovered_cells_on_large_floors():
    dungeon = room(100, (2, 2))
    memory = ExploredMemory()
    memory.seen = {(2, 2), (95, 95)}
    memory.items = {(95, 95)}
    view = MiniMapView(load_settings('minimap.yml'))
    view.draw(pygame.Surface((800, 600)), memory, dungeon)
    scale = min(view.config['cell_pixels'], view.size[0] / dungeon.width, view.size[1] / dungeon.height)
    left, top = ((view.size[0] - dungeon.width * scale) / 2, (view.size[1] - dungeon.height * scale) / 2)
    point = (round(left + 95.5 * scale), round(top + 95.5 * scale))
    assert view._surface.get_at(point)[:3] == tuple(view.config['colors']['item'])


def test_remira_reveals_the_floor_once_and_lasts_on_that_floor():
    dungeon = room()
    state = SimpleNamespace(hp=10, max_hp=10, staff_id=None, selected_magic='light',
                            magic_uses={name: 3 for name in load_settings('magic.yml')['effects']})
    magic = MagicSystem(dungeon, state)
    assert not magic.floor_revealed
    assert magic.cast((1, 0))
    magic.advance(2000)
    assert magic.floor_revealed and state.magic_uses['light'] == 2
    assert not magic.cast((1, 0)) and 'すでに' in magic.last_error and state.magic_uses['light'] == 2
    assert not MagicSystem(room(), state).floor_revealed  # 別の階（別のMagicSystem）には効かない


def test_generated_dungeons_are_dark_but_the_village_pattern_is_not():
    patterns = load_settings('dungeon_patterns.yml')['patterns']
    assert patterns['outdoor_village']['dark'] is False
    assert all(pattern['dark'] is True for name, pattern in patterns.items() if name != 'outdoor_village')
    assert Dungeon(3, 3).dark is False  # 固定マップ・村は暗くしない


def test_darkness_also_covers_the_corners_of_the_light_image():
    light = field()
    screen = pygame.Surface((1000, 700))
    screen.fill((200, 200, 200))
    DarknessOverlay().draw(screen, (500, 350), light)
    unit = 64 / 2 ** 0.5
    radius_x = int((light.dim_radius + light.blend) * unit)
    radius_y = int(radius_x * light.vertical_ratio)
    corner = (500 + radius_x - 3, 350 - radius_y + 3)  # 光の画像の四隅（楕円の外）
    assert screen.get_at(corner)[0] == round(200 * light.settings.dark_brightness)
