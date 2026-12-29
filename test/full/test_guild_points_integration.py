"""ギルドGPと階層ランクの利用者向け動作を検証する。"""

from copy import deepcopy

import pygame
import pytest
import yaml

from game.save.save_logic import SaveData
from game.system.gameplay.dungeon.journey import DungeonJourney
from game.system.gameplay.guild import GuildRequests
from game.system.gameplay.player_state import PlayerState
from game.system.operate import BattleReactionOperate
from game.system.ui.guild_menu import GuildMenu
from tool.dungeon_maker import DungeonDocument


@pytest.mark.parametrize('index', [0, 1])
def test_quest_points_are_fixed_at_accept_and_awarded_only_on_report(index):
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    quest = deepcopy(guild.offers[index])
    definition = guild.enemies[quest['target']] if index == 0 else guild.items[quest['target']]
    assert quest['guild_points'] == definition['guild_points'] * quest['quantity']
    assert player.guild_rank == 'F' and player.guild_points == 0
    guild.accept(index)
    assert player.guild_points == 0
    assert '足りません' in guild.report()
    assert player.guild_points == 0
    definition['guild_points'] += 100
    player.inventory[quest['item']] = quest['quantity']
    guild.report()
    assert player.guild_points == quest['guild_points']
    assert player.guild_rank == 'F'
    guild.report()
    assert player.guild_points == quest['guild_points']


def test_old_accepted_quest_can_be_reported_and_points_persist(tmp_path):
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    quest = dict(guild.offers[0])
    del quest['guild_points']
    player.active_quest = quest
    player.inventory[quest['item']] = quest['quantity']
    points = guild.quest_points(quest)
    guild.report()
    save = SaveData(tmp_path / 'save.yml')
    save.save_player_state(player, 'guild', (1, 1))
    state = save.load_player_state()
    assert state['guild_rank'] == 'F' and state['guild_points'] == points


def test_existing_save_without_guild_fields_is_accepted(tmp_path):
    player = PlayerState.create()
    path = tmp_path / 'save.yml'
    save = SaveData(path)
    save.save_player_state(player, 'guild', (1, 1))
    data = yaml.safe_load(path.read_text())
    del data['player_state']['guild_rank']
    del data['player_state']['guild_points']
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    assert save.load_player_state()['gold'] == player.gold


def test_failed_save_restores_report_and_points(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    pygame.display.set_mode((960, 720))
    try:
        player = PlayerState.create()
        def fail():
            raise OSError('保存不可')
        menu = GuildMenu(player, BattleReactionOperate(), fail)
        menu.guild.refresh_offers()
        menu.guild.accept(0)
        quest = deepcopy(player.active_quest)
        player.inventory[quest['item']] = quest['quantity']
        gold = player.gold
        menu._apply(menu.guild.report)
        assert player.guild_points == 0 and player.gold == gold
        assert player.active_quest == quest and player.inventory[quest['item']] == quest['quantity']
        assert 'セーブできません' in menu.message
    finally:
        pygame.quit()


def test_weapon_rank_uses_floor_ranges_including_fixed_floor():
    journey = DungeonJourney('tutorial_dungeon', {5: 'tutorial_gateway'}, 'Player', 7)
    assert journey.weapon_rank(1) == 'F'
    assert journey.weapon_rank(5) == 'F'
    sample = DungeonJourney('sample_dungeon', {}, 'Player', 7)
    assert [sample.weapon_rank(n) for n in (1, 3, 4, 7, 8, 10)] == ['F', 'F', 'E', 'E', 'D', 'D']
    with pytest.raises(ValueError):
        sample.weapon_rank(11)


def test_dungeon_weapon_rank_inherits_default_and_can_override_floor(monkeypatch):
    from game.system.gameplay.dungeon import journey as journey_module

    original = journey_module.load_settings
    data = deepcopy(original('dungeons/dungeon_1.yml'))
    data['defaults']['weapon_rank'] = 'F'
    data['max_floor'] = 3  # 実データの最終階が変わっても、このテストは3階建てで確認する
    data['ranges'] = [{'floors': [1, 2]}, {'floors': [3, 3], 'weapon_rank': 'D'}]
    monkeypatch.setattr(journey_module, 'load_settings',
                        lambda path: deepcopy(data) if path == 'dungeons/dungeon_1.yml' else original(path))
    journey = DungeonJourney('dungeon_1', {}, 'Player', 7)
    assert [journey.weapon_rank(n) for n in (1, 2, 3)] == ['F', 'F', 'D']


def test_dungeon_maker_round_trips_rank_overrides_and_inheritance():
    doc = DungeonDocument.load('dungeon_1')
    assert doc.effective(0, 'weapon_rank') == ('F', True)
    doc.split(0)
    doc.set_weapon_rank(1, 'D')
    saved = doc.to_data()
    assert saved['defaults']['weapon_rank'] == 'F'
    assert 'weapon_rank' not in saved['ranges'][0]
    assert saved['ranges'][1]['weapon_rank'] == 'D'
    restored = DungeonDocument('dungeon_1', saved)
    assert restored.effective(0, 'weapon_rank') == ('F', True)
    assert restored.effective(1, 'weapon_rank') == ('D', False)
    restored.inherit(1, 'weapon_rank')
    assert restored.effective(1, 'weapon_rank') == ('F', True)
