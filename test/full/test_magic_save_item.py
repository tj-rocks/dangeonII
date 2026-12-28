"""魔法の保存・復元と魔力回復薬の使用を検証する（pygame不要）。"""

import pytest
import yaml

from game.save import SaveData
from game.system.configuration import load_settings
from game.system.gameplay.items import ItemEvent
from game.system.gameplay.player_state import PlayerState


def _config():
    return load_settings('magic.yml')


def _player(**kwargs):
    return PlayerState(hp=50, max_hp=100, attack_power=1, damage_reduction_percent=0, **kwargs)


def _items():
    return load_settings('items.yml')


def _valid_magic():
    config = _config()
    return {'selected': config['order'][-1],
            'uses': {name: config['effects'][name]['max_uses'] - 1 for name in config['order']}}


def _write(path, data):
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding='utf-8')


def test_save_and_load_magic_roundtrip_keeps_other_keys(tmp_path):
    path = tmp_path / 'savedata.yml'
    _write(path, {'dungeon': True, 'game_progress': 4, 'player_equipment': {'weapon': None, 'shield': None}})
    config = _config()
    player = _player()
    player.selected_magic = config['order'][2]
    player.magic_uses[config['order'][0]] = 0
    player.magic_uses[config['order'][1]] = 2
    save = SaveData(path)
    save.save_magic(player)
    loaded = SaveData(path).load_magic()
    assert loaded == {'selected': player.selected_magic, 'uses': player.magic_uses}
    data = save.load()
    assert data['dungeon'] is True
    assert data['game_progress'] == 4
    assert data['player_equipment'] == {'weapon': None, 'shield': None}


def test_save_magic_saves_all_magic_uses_with_max_three(tmp_path):
    config = _config()
    assert all(config['effects'][name]['max_uses'] == 3 for name in config['order'])
    save = SaveData(tmp_path / 'savedata.yml')
    save.save_magic(_player())
    assert set(save.load_magic()['uses']) == set(config['order'])


def test_load_magic_allows_old_save_without_magic(tmp_path):
    path = tmp_path / 'savedata.yml'
    assert SaveData(path).load_magic() is None
    _write(path, {'dungeon': False})
    assert SaveData(path).load_magic() is None


def _mutations():
    config = _config()
    first = config['order'][0]

    def bad(change):
        magic = _valid_magic()
        change(magic)
        return magic

    return {
        'not_mapping': 'fire',
        'extra_key': bad(lambda m: m.update(extra=1)),
        'missing_selected': {'uses': _valid_magic()['uses']},
        'unknown_selected': bad(lambda m: m.update(selected='unknown')),
        'uses_not_mapping': bad(lambda m: m.update(uses=[1, 2, 3])),
        'missing_use': bad(lambda m: m['uses'].pop(first)),
        'extra_use': bad(lambda m: m['uses'].update(unknown=1)),
        'negative': bad(lambda m: m['uses'].update({first: -1})),
        'over_max': bad(lambda m: m['uses'].update({first: config['effects'][first]['max_uses'] + 1})),
        'float': bad(lambda m: m['uses'].update({first: 1.0})),
        'bool': bad(lambda m: m['uses'].update({first: True})),
        'string': bad(lambda m: m['uses'].update({first: '1'})),
    }


@pytest.mark.parametrize('name', list(_mutations()))
def test_load_magic_rejects_invalid_values(tmp_path, name):
    path = tmp_path / 'savedata.yml'
    _write(path, {'magic': _mutations()[name]})
    with pytest.raises(ValueError):
        SaveData(path).load_magic()


def test_magic_recovery_restores_each_magic_by_one_without_exceeding_max():
    config = _config()
    order = config['order']
    player = _player(inventory={'magic_recovery': 2})
    player.magic_uses[order[0]] = 0
    player.magic_uses[order[1]] = 2
    events = ItemEvent(player, _items())
    assert events.use('magic_recovery') == '魔力回復薬を使いました'
    expected = {name: config['effects'][name]['max_uses'] for name in order}
    expected[order[0]] = 1
    assert player.magic_uses == expected
    assert player.magic_uses[order[1]] == 3
    assert player.inventory['magic_recovery'] == 1


def test_magic_recovery_is_not_consumed_when_all_full():
    player = _player(inventory={'magic_recovery': 1})
    before = dict(player.magic_uses)
    message = ItemEvent(player, _items()).use('magic_recovery')
    assert message == '魔法の使用回数は満タンです'
    assert player.magic_uses == before
    assert player.inventory == {'magic_recovery': 1}


def test_magic_recovery_last_item_removed_from_inventory():
    player = _player(inventory={'magic_recovery': 1})
    player.magic_uses[_config()['order'][0]] = 0
    ItemEvent(player, _items()).use('magic_recovery')
    assert 'magic_recovery' not in player.inventory
