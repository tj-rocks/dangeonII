from copy import deepcopy
from pathlib import Path

import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Player, Tile
from game.system.gameplay.dungeon.dungeon import Npc
from game.system.gameplay.dungeon.fixed_map import build_fixed_map, load_fixed_map
from game.system.gameplay.npc import NpcActivity


def test_guild_receptionist_can_be_addressed_across_designated_counter():
    data = {'terrain': [[0] * 9 for _ in range(8)], 'elevations': [[0] * 9 for _ in range(8)],
            'stairs': [], 'player_start': [7, 5], 'portals': {}, 'npcs': {}}
    data['terrain'][4][7] = int(Tile.WALL)
    data['elevations'][4][7] = 0
    data['conversation_pass_through'] = [[7, 4]]
    data['terrain'][3][7] = data['terrain'][5][7] = int(Tile.FLOOR)
    data['npcs'] = {'guild_receptionist': {'position': [7, 3]}}
    world = build_fixed_map(data)
    player = world._player
    world.remove_actor(player)
    world.place(player, 7, 5)
    activity = NpcActivity(world, load_settings('npcs.yml'), set(), 0)
    assert activity.interact(0, (0, -1)) == ('guild_receptionist', (0, 1))
    assert not world.can_step(7, 5, 7, 4)
    world.conversation_pass_through = frozenset()
    assert activity.interact(0, (0, -1)) is None


def test_other_npcs_use_configured_distance_and_walls_block():
    world = Dungeon(7, 3)
    world.place(Player(), 1, 1)
    world.place(Npc('innkeeper'), 4, 1)
    settings = deepcopy(load_settings('npcs.yml'))
    activity = NpcActivity(world, settings, set(), 0)
    assert activity.interact(0, (1, 0)) is None
    settings['npcs']['innkeeper']['interaction_distance_tiles'] = 3
    activity = NpcActivity(world, settings, set(), 0)
    assert activity.interact(0, (1, 0)) == ('innkeeper', (-1, 0))
    world.set_tile(3, 1, Tile.WALL)
    assert activity.interact(0, (1, 0)) is None
    world.conversation_pass_through = frozenset({(3, 1)})
    assert activity.interact(0, (1, 0)) == ('innkeeper', (-1, 0))


def test_receptionist_can_be_addressed_across_raised_counter():
    world = Dungeon(5, 3)
    world.place(Player(), 1, 1)
    world.place(Npc('guild_receptionist'), 3, 1)
    world.set_elevation(2, 1, 2)
    activity = NpcActivity(world, load_settings('npcs.yml'), set(), 0)
    assert not world.can_step(1, 1, 2, 1)
    assert activity.interact(0, (1, 0)) == ('guild_receptionist', (-1, 0))
    world.set_tile(2, 1, Tile.VOID)
    assert activity.interact(0, (1, 0)) is None


@pytest.mark.parametrize('distance', [0, -1, True, 1.5])
def test_invalid_npc_distance_is_rejected(distance):
    settings = deepcopy(load_settings('npcs.yml'))
    settings['npcs']['innkeeper']['interaction_distance_tiles'] = distance
    world = Dungeon(2, 2)
    with pytest.raises(ValueError):
        NpcActivity(world, settings, set(), 0)
