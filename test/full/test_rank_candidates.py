"""階層ランクによる武器・道具の出現範囲を検証する。"""

from copy import deepcopy

import pytest

from game.system.gameplay import rank_candidates as candidates
from game.system.gameplay.dungeon.journey import DungeonJourney


def test_weapon_range_includes_both_endpoints_in_guild_rank_order():
    definitions = {'iron': {'min_rank': 'F', 'max_rank': 'D'},
                   'gold': {'min_rank': 'D', 'max_rank': 'S'}}
    assert candidates.candidates_for_rank(definitions, 'F') == ['iron']
    assert candidates.candidates_for_rank(definitions, 'E') == ['iron']
    assert candidates.candidates_for_rank(definitions, 'D') == ['iron', 'gold']
    assert candidates.candidates_for_rank(definitions, 'C') == ['gold']
    assert candidates.candidates_for_rank(definitions, 'S') == ['gold']


@pytest.mark.parametrize('definition', [
    {'min_rank': 'D', 'max_rank': 'E'}, {'min_rank': 'Z', 'max_rank': 'S'},
    {'min_rank': 'F'}, {'min_rank': True, 'max_rank': 'S'},
])
def test_invalid_ranges_fail_even_when_not_a_candidate(definition):
    with pytest.raises(ValueError):
        candidates.candidates_for_rank({'invalid': definition}, 'F')


def test_current_item_candidates_exclude_quest_proof():
    assert 'heal_portion' in candidates.item_candidates('F')
    assert 'magic_recovery' in candidates.item_candidates('F')
    assert 'fuguu_proof' not in candidates.item_candidates('F')
    assert 'training_sword' in candidates.weapon_candidates('F')


@pytest.mark.parametrize('value', [None, 'yes', 1])
def test_invalid_random_spawn_flag_is_rejected(monkeypatch, value):
    real_load = candidates.load_settings
    items = deepcopy(real_load('items.yml'))
    items['heal_portion']['random_spawn'] = value
    monkeypatch.setattr(candidates, 'load_settings',
                        lambda path: deepcopy(items) if path == 'items.yml' else real_load(path))
    with pytest.raises(ValueError):
        candidates.item_candidates('F')


def test_normal_floor_placement_filters_out_of_range_items(monkeypatch):
    real_load = candidates.load_settings
    items = deepcopy(real_load('items.yml'))
    items['heal_portion']['max_rank'] = 'F'
    monkeypatch.setattr(candidates, 'load_settings',
                        lambda path: deepcopy(items) if path == 'items.yml' else real_load(path))
    assert candidates.filter_items_for_rank(['heal_portion', 'magic_recovery', 'fuguu_proof'], 'E') == ['magic_recovery']
    journey = DungeonJourney('dungeon_2', {}, 'Player', 7)
    floor = journey.floor(1).dungeon
    placed = [item.name for row in floor.items for item in row if item is not None]
    assert 'heal_portion' not in placed
    assert placed.count('magic_recovery') == 3


def test_unknown_floor_rank_or_item_is_rejected():
    with pytest.raises(ValueError):
        candidates.weapon_candidates('invalid')
    with pytest.raises(ValueError):
        candidates.filter_items_for_rank(['missing_item'], 'F')
