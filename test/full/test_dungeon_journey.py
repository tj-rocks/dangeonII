import pytest

from game.system.gameplay.dungeon import Enemy, Tile
from game.system.gameplay.dungeon.journey import DOWN, UP, DungeonJourney

FIXED = {5: 'tutorial_gateway'}


def make(seed=7):
    return DungeonJourney('tutorial_dungeon', FIXED, 'Player', seed)


def walk_to(journey, target):
    """経路探索で主人公を目標マスへ歩かせる。階段を踏んだ結果は返さず位置だけ進める。"""
    dungeon = journey.floor(journey.current).dungeon
    start = dungeon.player_position
    previous, queue = {start: None}, [start]
    for x, y in queue:
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            n = x + dx, y + dy
            if n not in previous and dungeon.in_bounds(*n) and dungeon.terrain[n[1]][n[0]] == Tile.FLOOR \
                    and dungeon.can_step(x, y, *n) and dungeon.actors[n[1]][n[0]] is None:
                previous[n] = (x, y)
                queue.append(n)
    assert target in previous
    path = []
    while target != start:
        path.append(target)
        target = previous[target]
    for x, y in reversed(path):
        px, py = dungeon.player_position
        assert dungeon.move_player(x - px, y - py).moved


def test_floors_are_generated_with_separated_stairs_and_enemies():
    journey = make()
    for number in range(1, 5):
        floor = journey.floor(number)
        up, down = journey.stair_position(number, UP), journey.stair_position(number, DOWN)
        assert up != down and abs(up[0] - down[0]) + abs(up[1] - down[1]) >= 10
        assert floor.dungeon.level_stairs[down[1]][down[0]] is not None
        reach = floor.dungeon.reachable_from(journey.arrival_position(number, 'descend'))
        assert up in reach and down in reach
        enemies = [a for row in floor.dungeon.actors for a in row if isinstance(a, Enemy)]
        assert enemies and all(journey.stair_at(number, p) is None for p in
                               [(x, y) for y, row in enumerate(floor.dungeon.actors)
                                for x, a in enumerate(row) if a is not None])
    assert journey.stair_position(5, DOWN) is None


def test_fixed_floor_uses_walkable_level_stair():
    journey = make()
    floor = journey.floor(5)
    assert floor.fixed and floor.dungeon.bgm == "The Dungeon's Quiet Call.mp3"
    assert not floor.dungeon.map_objects
    up = journey.stair_position(5, UP)
    assert up == (8, 12) and journey.arrival_position(5, 'descend') != up
    assert journey.arrival_position(5, 'descend') == (9, 14)


def test_travel_keeps_floors_and_leaves_to_village():
    journey = make()
    move = journey.enter()
    assert (move.kind, move.floor) == ('enter', 1) and move.dungeon.player_position == move.position
    first = journey.floor(1).dungeon
    terrain = first.terrain
    assert journey.use_stair() is None  # 到着先は階段の上ではない
    walk_to(journey, journey.stair_position(1, DOWN))
    down = journey.use_stair()
    assert (down.kind, down.floor) == ('descend', 2)
    assert first.player_position is None and down.dungeon is journey.floor(2).dungeon
    assert journey.stair_at(2, down.position) is None
    walk_to(journey, journey.stair_position(2, UP))
    up = journey.use_stair()
    assert (up.kind, up.floor) == ('ascend', 1) and up.dungeon is first and first.terrain == terrain
    assert up.position != journey.stair_position(1, DOWN)
    walk_to(journey, journey.stair_position(1, UP))
    village = journey.use_stair()
    assert village.to_origin and village.dungeon is None and journey.current is None
    assert first.player_position is None


def test_descend_to_fixed_gateway():
    journey = make()
    journey.enter(4)
    walk_to(journey, journey.stair_position(4, DOWN))
    move = journey.use_stair()
    assert move.floor == 5 and move.position == (9, 14)
    walk_to(journey, journey.stair_position(5, UP))
    assert journey.use_stair().floor == 4


def test_seed_reproduces_and_invalid_settings_raise():
    a, b = make(3), make(3)
    assert a.floor(2).dungeon.terrain == b.floor(2).dungeon.terrain
    assert a.stair_map(2) == b.stair_map(2)
    with pytest.raises(ValueError):
        DungeonJourney('tutorial_dungeon', {2: 'tutorial_gateway'}, 'Player', 1)
    with pytest.raises(ValueError):
        make().floor(6)
    with pytest.raises(ValueError):
        make().use_stair()


def test_all_floors_round_trip_and_stairs_are_visible():
    journey = make()
    journey.enter()
    original = {}
    for number in range(1, 5):
        floor = journey.floor(number)
        original[number] = floor.dungeon
        for position, kind in floor.stairs.items():
            assert floor.dungeon.level_stairs[position[1]][position[0]].kind == kind
        assert floor.dungeon.bgm == "The Dungeon's Quiet Call.mp3"
        assert floor.encounter['respawn']['enemy_ids'] == ['fuguu']
        walk_to(journey, journey.stair_position(number, DOWN))
        assert journey.use_stair().floor == number + 1
    floor = journey.floor(5)
    up = journey.stair_position(5, UP)
    assert floor.dungeon.level_stairs[up[1]][up[0]].kind == UP
    for number in range(5, 1, -1):
        walk_to(journey, journey.stair_position(number, UP))
        assert journey.use_stair().dungeon is original[number - 1]


def test_floor_override_preserves_common_enemies_and_changes_music():
    journey = make()
    journey._ranges[0]['bgm'] = 'Guild Work Song.mp3'
    journey._ranges[0]['texture_playback'] = {'wall_upper': 'animate', 'pillar': 'first'}
    floor = journey.floor(1)
    assert floor.dungeon.bgm == 'Guild Work Song.mp3'
    assert floor.encounter['respawn']['enemy_ids'] == ['fuguu']
    assert floor.texture_playback == {'wall_upper': 'animate', 'pillar': 'first'}


def test_floor_overrides_inherit_unspecified_terrain_and_textures(monkeypatch):
    from copy import deepcopy
    from game.system.gameplay.dungeon import journey as journey_module

    real_load = journey_module.load_settings
    data = real_load('dungeons/dungeon_1.yml')
    data['ranges'] = [{'floors': [1, 2]}, {'floors': [3, data['max_floor']],  # 最終階は実データに合わせる
                     'terrain': {'section_count': 3},
                     'textures': {'corridor': ['assets/texture/dungeon/stone/stone4.sprite.png']}}]
    monkeypatch.setattr(journey_module, 'load_settings',
                        lambda path: deepcopy(data) if path == 'dungeons/dungeon_1.yml' else real_load(path))
    journey = DungeonJourney('dungeon_1', {}, 'Player', 7)
    entry = journey._ranges[1]
    assert entry['terrain']['section_count'] == 3
    assert entry['terrain']['width'] == data['defaults']['terrain']['width']
    assert entry['textures']['floor'] == data['defaults']['textures']['floor']
    assert journey.floor(3).textures['corridor'] == ['assets/texture/dungeon/stone/stone4.sprite.png']
