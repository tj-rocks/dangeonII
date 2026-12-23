import pytest

from game.main import _load_fixed_area
from game.system.configuration import load_settings
from game.system.gameplay.dungeon.fixed_map import VILLAGE_PATH, load_fixed_map


@pytest.mark.parametrize(('map_id', 'exit_id', 'village_portal'), [
    ('guild', 'portal_1', 'portal_1'),
    ('item_shop', 'village_exit', 'portal_2'),
    ('inn', 'village_exit', 'portal_3'),
])
def test_return_after_loading_inside_building_uses_its_village_entrance(map_id, exit_id, village_portal):
    settings = load_settings('setting.yml')['dungeon']
    building = load_fixed_map(VILLAGE_PATH.with_name(f'{map_id}.yml'))
    village = load_fixed_map(VILLAGE_PATH)
    exit_portal = building['portals'][exit_id]
    entrance = village['portals'][village_portal]
    assert entrance['destination_map'] == map_id
    assert entrance['destination_portal'] == exit_id
    assert exit_portal['destination_map'] == 'village'
    returned, _ = _load_fixed_area('village', settings, arrival_portal=exit_portal['destination_portal'])
    assert returned.player_position == tuple(entrance['return_position'])
