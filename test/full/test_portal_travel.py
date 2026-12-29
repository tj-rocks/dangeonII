from game.system.gameplay.dungeon.portal import PortalTravel


def test_three_map_travel_keeps_most_recent_entry():
    travel = PortalTravel()
    assert travel.arrival_position('b') is None
    travel.remember('a', (1, 2))
    assert travel.arrival_position('c') is None
    travel.remember('b', (3, 4))
    assert travel.arrival_position('b') == (3, 4)
    assert travel.arrival_position('a') is None


def test_shared_destination_returns_to_the_entry_used():
    for entrance in ((2, 3), (8, 9)):
        travel = PortalTravel()
        travel.remember('village', entrance)
        assert travel.arrival_position('village') == entrance


def test_generated_dungeon_exit_uses_remembered_map_and_returns_to_entry():
    travel = PortalTravel()
    travel.remember('village', (4, 5))
    assert travel.dungeon_exit((10, 11)) == {
        (10, 11): {'destination_map': 'village', 'return_position': [10, 11]}
    }
    assert travel.arrival_position('village') == (4, 5)


def test_nested_dungeon_returns_to_the_used_entry_in_order():
    travel = PortalTravel()
    first, second = object(), object()
    travel.enter_dungeon(first, {'floor': 5}, (3, 4))
    travel.enter_dungeon(second, {}, (7, 8))
    assert travel.leave_dungeon() == (second, {}, (7, 8))
    assert travel.leave_dungeon() == (first, {'floor': 5}, (3, 4))
    assert travel.leave_dungeon() is None
