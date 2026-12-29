"""2×2の階層移動階段を、地形・移動・描画の利用側から検証する。"""

import pygame
import pytest

from game.system.gameplay.dungeon import Dungeon, Player, Tile
from game.system.gameplay.dungeon.journey import DOWN, UP, DungeonJourney, StairSpaceError
from tool.village_editor import VillageEditor
from game.system.renderer import DungeonRenderer


@pytest.mark.parametrize('kind', ['up', 'down'])
def test_all_four_cells_share_one_stair_and_trigger_movement(kind):
    for cell, origin in [((1, 1), (0, 1)), ((2, 1), (3, 1)),
                         ((1, 2), (0, 2)), ((2, 2), (3, 2))]:
        dungeon = Dungeon(4, 4)
        dungeon.set_level_stair(1, 1, (0, 1), 4, kind=kind, size=2)
        stair = dungeon.level_stairs[1][1]
        assert len(stair.cells) == 4
        assert all(dungeon.level_stairs[y][x] is stair for x, y in stair.cells)
        dungeon.place(Player(), *origin)
        result = dungeon.move_player(cell[0] - origin[0], cell[1] - origin[1])
        assert result.level_stair is stair and result.level_stair.kind == kind


def test_changing_any_cell_to_wall_removes_the_entire_level_stair():
    dungeon = Dungeon(4, 4)
    dungeon.set_level_stair(1, 1, (0, 1), 4, size=2)
    dungeon.set_tile(2, 2, Tile.WALL)
    assert all(dungeon.level_stairs[y][x] is None for x, y in ((1, 1), (2, 1), (1, 2), (2, 2)))


def test_generated_stairs_are_four_safe_tiles_and_fixed_floor_matches():
    journey = DungeonJourney('tutorial_dungeon', {5: 'tutorial_gateway'}, 'Player', 7)
    for number in (1, 4, 5):
        floor = journey.floor(number)
        up = journey.stair_cells(number, UP)
        down = journey.stair_cells(number, DOWN)
        assert len(up) == 4 and len(set(up)) == 4
        assert len(down) == (0 if number == 5 else 4)
        assert set(up).isdisjoint(down)
        assert all(floor.dungeon.actors[y][x] is None and floor.dungeon.items[y][x] is None
                   for x, y in (*up, *down))
        assert journey.arrival_position(number, 'descend') not in floor.stairs
    assert set(journey.stair_cells(5, UP)) == {(8, 12), (9, 12), (8, 13), (9, 13)}


def test_each_down_stair_cell_transfers_to_next_floor():
    journey = DungeonJourney('tutorial_dungeon', {5: 'tutorial_gateway'}, 'Player', 7)
    journey.enter(4)
    floor = journey.floor(4)
    for cell in journey.stair_cells(4, DOWN):
        floor.dungeon.remove_actor(journey.player)
        floor.dungeon.place(journey.player, *cell)
        move = journey.use_stair()
        assert move.floor == 5 and move.position not in journey.floor(5).stairs
        move.dungeon.remove_actor(journey.player)
        journey.current = None
        journey.enter(4)


@pytest.mark.parametrize('cell', [(8, 12), (9, 12), (8, 13), (9, 13)])
def test_editor_can_remove_large_stair_from_any_cell(cell):
    editor = VillageEditor.__new__(VillageEditor)
    editor.data = {'portals': {}, 'level_stairs': [{'position': [8, 12], 'size': 2, 'kind': 'up'}]}
    editor.history = []
    editor.quarter_surface = None
    editor._erase_portal_at(cell)
    assert editor.data['level_stairs'] == []
    assert editor.history[-1]['level_stairs'][0]['size'] == 2


def test_stair_space_failure_retries_with_reproducible_seed(monkeypatch):
    def generate():
        journey = DungeonJourney('tutorial_dungeon', {5: 'tutorial_gateway'}, 'Player', 7)
        original = journey._choose_stairs
        calls = []

        def fail_first(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise StairSpaceError('試験用の配置失敗')
            return original(*args, **kwargs)

        monkeypatch.setattr(journey, '_choose_stairs', fail_first)
        floor = journey.floor(1)
        assert len(calls) == 2
        return floor.dungeon.terrain, journey.stair_map(1)

    assert generate() == generate()


def test_stair_is_drawn_when_origin_is_off_screen_but_image_is_visible(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    try:
        screen = pygame.display.set_mode((320, 240))
        dungeon = Dungeon(30, 30)
        dungeon.set_level_stair(15, 15, (0, 1), 4, size=2)
        renderer = DungeonRenderer(screen)
        calls = []
        original = renderer._draw_level_stair

        def record(cx, cy, stair):
            calls.append((cx, cy, stair))
            original(cx, cy, stair)

        monkeypatch.setattr(renderer, '_draw_level_stair', record)
        renderer.draw(dungeon, now_ms=0, show_hud=False, view_center=(18, 12))
        assert len(calls) == 1 and calls[0][0] < 0
        assert renderer._level_stair_rect(*calls[0]).colliderect(screen.get_rect())
    finally:
        pygame.quit()
