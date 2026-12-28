"""村とダンジョン入口を往復する。"""

from game.main import _generate_dungeon, _load_fixed_area
from game.system.configuration import load_settings
from game.system.gameplay.exploration import Exploration
from game.system.gameplay.player_state import PlayerState


def test_village_dungeon_entrance_and_return(village_item_and_entrance):
    settings = load_settings('setting.yml')['dungeon']
    village, portals = _load_fixed_area('village', settings)
    entry = next(point for point, portal in portals.items() if 'destination_map' not in portal)
    assert entry == (20, 25)
    assert village.move_player(-1, 0).moved
    assert village.move_player(-1, 0).moved
    assert village.player_position == entry

    state = PlayerState.create()
    state.take_damage(13)
    dungeon, encounter = _generate_dungeon(settings, preview_walk=False)
    items = [(x, y, item) for y, row in enumerate(dungeon.items)
             for x, item in enumerate(row) if item is not None]
    assert sum(item.name == 'heal_portion' for _, _, item in items) == 10
    assert sum(item.name == 'magic_recovery' for _, _, item in items) == 3
    assert all(dungeon.stair_blocks[y][x] is None for x, y, _ in items)
    exit_point = dungeon.player_position
    x, y = exit_point
    step = next((dx, dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                if dungeon.can_step(x, y, x + dx, y + dy)
                and dungeon.actors[y + dy][x + dx] is None)
    assert dungeon.move_player(*step).moved
    assert dungeon.move_player(-step[0], -step[1]).moved
    assert dungeon.player_position == exit_point

    exploration = Exploration(dungeon, 140, encounter=encounter, player_state=state,
                              reserved_cells={exit_point})
    assert exploration.battle.player.hp == state.max_hp - 13
    returned, _ = _load_fixed_area('village', settings, arrival_position=entry)
    assert returned.player_position == entry
