"""累積GP・昇格試験・セーブの一連の流れを検証する。"""

from copy import deepcopy

import pygame
import pytest

from game.save.save_logic import SaveData
from game.system.gameplay.guild import GuildRequests
from game.system.gameplay.player_state import PlayerState
from game.system.operate import BattleReactionOperate
from game.system.ui.guild_menu import GuildMenu


@pytest.mark.parametrize(('current', 'target', 'threshold'), [
    ('F', 'E', 4000), ('E', 'D', 8000), ('D', 'C', 16000),
    ('C', 'B', 32000), ('B', 'A', 64000), ('A', 'S', 128000),
])
def test_exam_unlocks_at_target_threshold_and_promotes_on_report(current, target, threshold):
    player = PlayerState.create()
    player.guild_rank, player.guild_points = current, threshold - 1
    guild = GuildRequests(player)
    assert guild.promotion_status()['target'] == target
    assert not guild.promotion_status()['can_take']
    assert '足りません' in guild.accept_promotion()
    assert player.active_quest is None and player.guild_rank == current
    player.guild_points = threshold
    assert guild.promotion_status()['can_take']
    guild.accept_promotion()
    quest = deepcopy(player.active_quest)
    assert quest['promotion'] == {'from': current, 'to': target}
    assert '足りません' in guild.report()
    assert player.guild_rank == current and player.guild_points == threshold
    player.inventory[quest['item']] = quest['quantity']
    assert target in guild.report()
    assert player.guild_rank == target and player.guild_points == threshold
    assert player.active_quest is None and quest['item'] not in player.inventory
    assert 'ありません' in guild.report()


def test_high_gp_still_requires_one_exam_per_promotion_and_ss_is_unavailable():
    player = PlayerState.create()
    player.guild_points = 1000000
    guild = GuildRequests(player)
    guild.accept_promotion()
    quest = player.active_quest
    player.inventory[quest['item']] = quest['quantity']
    guild.report()
    assert player.guild_rank == 'E'
    assert guild.promotion_status()['target'] == 'D'
    player.guild_rank = 'S'
    assert guild.promotion_status()['target'] is None
    assert 'ありません' in guild.accept_promotion()
    assert player.active_quest is None


def test_exam_and_new_rank_survive_save_and_reload(tmp_path):
    player = PlayerState.create()
    player.guild_points = 4000
    guild = GuildRequests(player)
    guild.accept_promotion()
    save = SaveData(tmp_path / 'save.yml')
    save.save_player_state(player, 'guild', (1, 1))
    saved = save.load_player_state()
    restored = PlayerState.create()
    restored.guild_rank, restored.guild_points = saved['guild_rank'], saved['guild_points']
    restored.active_quest = saved['active_quest']
    loaded = GuildRequests(restored)
    restored.inventory[restored.active_quest['item']] = restored.active_quest['quantity']
    loaded.report()
    save.save_player_state(restored, 'guild', (1, 1))
    assert save.load_player_state()['guild_rank'] == 'E'
    assert save.load_player_state()['guild_points'] == 4000


def test_promotion_report_rolls_back_everything_if_save_fails(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    pygame.display.set_mode((960, 720))
    try:
        player = PlayerState.create()
        player.guild_points = 4000
        def fail():
            raise OSError('保存不可')
        menu = GuildMenu(player, BattleReactionOperate(), fail)
        menu.guild.accept_promotion()
        quest = deepcopy(player.active_quest)
        player.inventory[quest['item']] = quest['quantity']
        before = (player.guild_rank, player.guild_points, player.gold, deepcopy(player.inventory), quest)
        menu._apply(menu.guild.report)
        assert (player.guild_rank, player.guild_points, player.gold, player.inventory, player.active_quest) == before
        assert 'セーブできません' in menu.message
    finally:
        pygame.quit()


@pytest.mark.parametrize(('start', 'notice'), [(3999, True), (4000, False), (100, False)])
def test_normal_quest_reports_exam_notification_only_when_crossing_threshold(start, notice):
    player = PlayerState.create()
    player.guild_points = start
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    quest = player.active_quest
    player.inventory[quest['item']] = quest['quantity']
    message = guild.report()
    assert ('昇格試験' in message) is notice
    assert player.guild_rank == 'F'


def test_unlock_notice_is_not_shown_if_report_save_fails(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    pygame.display.set_mode((960, 720))
    try:
        player = PlayerState.create()
        player.guild_points = 3999
        def fail():
            raise OSError('保存不可')
        menu = GuildMenu(player, BattleReactionOperate(), fail)
        menu.guild.refresh_offers()
        menu.guild.accept(0)
        quest = deepcopy(player.active_quest)
        player.inventory[quest['item']] = quest['quantity']
        menu._apply(menu.guild.report)
        assert player.guild_points == 3999 and player.active_quest == quest
        assert 'セーブできません' in menu.message and '昇格試験' not in menu.message
    finally:
        pygame.quit()
