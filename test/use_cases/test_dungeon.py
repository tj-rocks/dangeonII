import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Tile


@pytest.mark.parametrize('pattern', list(load_settings('dungeon_patterns.yml')['patterns']))
def test_enter_generated_floor_and_reach_every_floor_tile(generate_floor, pattern):
    world, settings = generate_floor(pattern)
    start = world.player_position
    floors = {(x, y) for y, row in enumerate(world.terrain)
              for x, tile in enumerate(row) if tile == Tile.FLOOR}
    assert start in floors, f'{pattern}: 主人公の開始地点 {start} が床にありません'
    unreachable = floors - world.reachable_from(start)
    assert not unreachable, (
        f'{pattern}: seed={settings["generation"]["seed"]}, 開始={start}, '
        f'未到達={len(unreachable)}マス {sorted(unreachable)[:20]}'
    )
