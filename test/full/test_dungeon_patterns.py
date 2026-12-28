from game.system.gameplay.dungeon.spawn import build_encounter
from game.system.gameplay.enemy.catalog import resolve_enemies
from copy import deepcopy

import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, PatternDungeonGenerator, Player, Tile
from game.system.gameplay.exploration import Exploration
from game.system.renderer import DungeonRenderer


@pytest.mark.parametrize('seed', [0, 42])
@pytest.mark.parametrize('pattern_id', list(load_settings('dungeon_patterns.yml')['patterns']))
def test_patterns_populate_and_reproduce(pattern_id, seed):
    world = deepcopy(load_settings('setting.yml')['dungeon'])
    world['pattern'] = pattern_id
    world['generation']['seed'] = seed
    world['descent_generation']['seed'] = seed
    definitions = load_settings('dungeon_patterns.yml')
    generator = PatternDungeonGenerator(world, definitions)
    dungeon = generator.generate()
    terrain, elevations = dungeon.terrain, dungeon.elevations
    floors = {(x, y) for y, row in enumerate(terrain)
              for x, tile in enumerate(row) if tile == Tile.FLOOR}
    if seed == 0:
        assert dungeon.reachable_from(generator.start) == floors
    heights = {elevations[y][x] for x, y in floors}
    pattern = definitions['patterns'][pattern_id]
    assert (len(heights) > 1) == pattern['elevation_changes']
    assert any(tile == Tile.WALL for row in terrain for tile in row) == pattern['walls']
    if pattern['void']:
        assert any(tile == Tile.VOID for row in terrain for tile in row)
    assert any(stair is not None for row in dungeon.level_stairs for stair in row)
    if pattern_id == 'open_plaza':
        margin = world['generation']['wall_thickness']
        assert len(floors) == (world['width']-2*margin)*(world['height']-2*margin)
    second = generator.generate()
    assert second.terrain == terrain
    assert second.elevations == elevations
    assert second.stair_blocks == dungeon.stair_blocks
    assert second.level_stairs == dungeon.level_stairs
    generator.populate(second, '主人公', ['薬'], ['敵'])
    for y, row in enumerate(second.actors):
        for x, actor in enumerate(row):
            if actor is not None or second.items[y][x] is not None:
                assert (x, y) in floors
                assert second.stair_blocks[y][x] is None
                assert second.level_stairs[y][x] is None


def test_dungeon_enemy_routes_around_a_wall():
    dungeon = Dungeon(5, 3)
    dungeon.place(Player(), 3, 1)
    dungeon.place(Enemy("敵"), 1, 1)
    dungeon.set_tile(2, 1, Tile.WALL)
    dungeon.set_tile(1, 2, Tile.WALL)
    encounter = configured_encounter()
    exploration = Exploration(dungeon, 90, encounter=encounter)
    battle = exploration.battle
    enemy = battle.enemies[0]
    enemy.profile['feint']['probability'] = 0
    exploration.step(100)
    assert battle.position(enemy) == (1, 1)
    assert 0 < battle.enemy_draw_position(enemy)[1] < 1
    exploration.step(enemy.move_midpoint_at - battle.time_ms)
    assert battle.position(enemy) == (1, 0)
    for _ in range(40):
        if battle.reaction_phase(enemy) == 1:
            break
        exploration.step(100)
    assert battle.reaction_phase(enemy) == 1


def test_void_blocks_movement_and_clears_terrain_data():
    dungeon = Dungeon(3, 3)
    dungeon.place(Player(), 0, 1)
    dungeon.set_level_stair(1, 1, (0, 1), 4)
    dungeon.set_tile(1, 1, Tile.VOID)
    assert not dungeon.move_player(1, 0).moved
    assert dungeon.player_position == (0, 1)
    assert dungeon.level_stairs[1][1] is None
    with pytest.raises(ValueError):
        dungeon.set_tile(0, 1, Tile.VOID)
    dungeon.set_tile(1, 1, Tile.FLOOR)
    dungeon.set_stair_block(1, 1, 2, (1, 0))
    dungeon.set_tile(1, 1, Tile.VOID)
    assert dungeon.stair_blocks[1][1] is None
    assert dungeon.elevations[1][1] == 0


def test_void_has_no_wall_faces():
    renderer = object.__new__(DungeonRenderer)
    terrain = [[Tile.VOID]*3 for _ in range(3)]
    terrain[1][1] = Tile.FLOOR
    assert renderer.wall_faces(terrain, 1, 1) == []
    terrain[1][2] = Tile.WALL
    assert renderer.wall_faces(terrain, 1, 1) == [('east', 1, 0)]


def test_pattern_configuration_errors_are_explicit():
    world = load_settings('setting.yml')['dungeon']
    definitions = load_settings('dungeon_patterns.yml')
    with pytest.raises(ValueError, match='dungeon.pattern'):
        PatternDungeonGenerator(world | {'pattern': 'unknown'}, definitions)
    incomplete = dict(world)
    del incomplete['pattern']
    with pytest.raises(KeyError):
        PatternDungeonGenerator(incomplete, definitions)


def test_south_terraces_connect_multiple_height_steps():
    world = load_settings('setting.yml')['dungeon']
    definitions = load_settings('dungeon_patterns.yml')
    definitions['patterns']['terraces']['descent_direction'] = 'south'
    world['generation']['section_elevations'] = [1, 3, 5]
    generator = PatternDungeonGenerator(world | {'pattern': 'terraces'}, definitions)
    dungeon = generator.generate()
    assert len(dungeon.reachable_from(generator.start)) == sum(
        tile == Tile.FLOOR for row in dungeon.terrain for tile in row)
    assert {block.up_direction for row in dungeon.stair_blocks for block in row if block} == {(0, -1)}


def test_single_room_keeps_player_off_level_stair():
    world = load_settings('setting.yml')['dungeon']
    world['pattern'] = 'flat_maze'
    world['generation']['section_count'] = 1
    generator = PatternDungeonGenerator(world, load_settings('dungeon_patterns.yml'))
    dungeon = generator.generate()
    generator.populate(dungeon, 'Player', [], [])
    x, y = dungeon.player_position
    assert dungeon.level_stairs[y][x] is None


def test_island_supports_change_only_appearance():
    world = load_settings('setting.yml')['dungeon']
    world['pattern'] = 'islands_and_bridges'
    world['generation']['seed'] = 42
    definitions = load_settings('dungeon_patterns.yml')
    generator = PatternDungeonGenerator(world, definitions)
    supported = generator.generate()
    del definitions['patterns']['islands_and_bridges']['support_depth_tiles']
    plain = PatternDungeonGenerator(world, definitions).generate()
    assert supported.terrain == plain.terrain
    assert supported.elevations == plain.elevations
    assert supported.reachable_from(generator.start) == plain.reachable_from(generator.start)
    depths, kinds = supported.support_depths, supported.floor_kinds
    assert {depths[y][x] for y, row in enumerate(supported.terrain)
            for x, tile in enumerate(row) if tile == Tile.FLOOR and kinds[y][x] == 'floor'} == {10}
    assert {depths[y][x] for y, row in enumerate(supported.terrain)
            for x, tile in enumerate(row) if tile == Tile.FLOOR and kinds[y][x] == 'corridor'} == {1}


def test_support_faces_hide_internal_seams_and_extend_below_bridges():
    renderer = object.__new__(DungeonRenderer)
    terrain = [[Tile.FLOOR]*3 for _ in range(3)]
    elevations = [[2]*3 for _ in range(3)]
    depths = [[10]*3 for _ in range(3)]
    assert renderer._support_faces(terrain, elevations, depths, 1, 1) == []
    depths[1][2] = 1
    assert renderer._support_faces(terrain, elevations, depths, 1, 1) == [('east', 0, -9)]
    terrain[2][1] = Tile.VOID
    assert renderer._support_faces(terrain, elevations, depths, 1, 1) == [
        ('south', 0, -9), ('east', 0, -9)]


def test_outdoor_pattern_creates_walkable_textured_terraces():
    world = deepcopy(load_settings('setting.yml')['dungeon'])
    world.update(pattern='outdoor_village', width=50, height=50)
    world['generation']['seed'] = 42
    definitions = load_settings('dungeon_patterns.yml')
    generator = PatternDungeonGenerator(world, definitions)
    dungeon = generator.generate()
    floors = {(x, y) for y, row in enumerate(dungeon.terrain)
              for x, tile in enumerate(row) if tile == Tile.FLOOR}
    assert dungeon.reachable_from(generator.start) == floors
    assert len({dungeon.elevations[y][x] for x, y in floors}) > 1
    textures = definitions['patterns']['outdoor_village']['textures']
    assert set(dungeon.floor_textures.values()) == {textures['plaza'], textures['path']}
    assert any(stair and stair.texture == textures['path']
               for row in dungeon.stair_blocks for stair in row)
    assert not dungeon.show_floor_grid


def configured_encounter():
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    catalog = resolve_enemies(load_settings('enemies.yml'))
    return build_encounter(load_settings('enemy_common.yml'), defaults['spawn'], defaults['enemies'], catalog)
