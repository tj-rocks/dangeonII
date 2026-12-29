"""村用とダンジョン用のテクスチャ分離、および既存マップを検証する。"""

from pathlib import Path

import pytest

from game.system.configuration import SETTINGS_DIR
from game.system.gameplay.dungeon.fixed_map import build_fixed_map, load_fixed_map
from tool import dungeon_maker


def test_dungeon_catalog_lists_only_dungeon_textures(monkeypatch, tmp_path):
    dungeon = tmp_path / 'assets/texture/dungeon'
    village = tmp_path / 'assets/texture/village'
    dungeon.mkdir(parents=True)
    village.mkdir(parents=True)
    (dungeon / 'stone.sprite.png').write_bytes(b'dungeon')
    (village / 'wood.sprite.png').write_bytes(b'village')
    monkeypatch.setattr(dungeon_maker, 'GAME_ROOT', tmp_path)
    result = dungeon_maker.texture_catalog({'texture_root': 'assets/texture/dungeon'})
    assert result == ['assets/texture/dungeon/stone.sprite.png']


@pytest.mark.parametrize('dungeon_id', [
    'tutorial_dungeon', 'sample_dungeon', 'dungeon_1', 'dungeon_2', 'dungeon_3', 'dungeon_4', 'last_dungeon',
])
def test_existing_dungeon_definitions_load_without_village_textures(dungeon_id):
    doc = dungeon_maker.DungeonDocument.load(dungeon_id)
    data = doc.to_data()
    for entry in [data.get('defaults', {}), *data['ranges']]:
        for paths in entry.get('textures', {}).values():
            assert all(path.startswith('assets/texture/dungeon/') for path in paths)


@pytest.mark.parametrize('map_id', ['village', 'guild', 'inn', 'item_shop', 'weapon_shop', 'tutorial_gateway'])
def test_existing_fixed_map_assets_load_after_move(map_id):
    data = load_fixed_map(Path(SETTINGS_DIR) / 'maps' / f'{map_id}.yml')
    dungeon = build_fixed_map(data, 'Player')
    assert dungeon.player_position is not None
