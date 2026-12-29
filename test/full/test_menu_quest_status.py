"""通常メニューで受注中の依頼と報告可能な進捗を確認する。"""

import pygame
import pytest

from game.system.gameplay.guild import GuildRequests
from game.system.gameplay.player_state import PlayerState
from game.system.operate import BattleReactionOperate
from game.system.ui.menu import Menu


class RecordingFont:
    def __init__(self, font):
        self.font, self.lines = font, []

    def render(self, text, *args):
        self.lines.append(text)
        return self.font.render(text, *args)

    def __getattr__(self, name):
        return getattr(self.font, name)


@pytest.fixture
def menu(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        screen = pygame.display.set_mode((960, 720))
        player = PlayerState.create()
        view = Menu(player, BattleReactionOperate())
        view.font = RecordingFont(view.font)
        view.open()
        view.category_index = next(i for i, item in enumerate(view.entries) if item['label'] == '依頼')
        yield view, screen
    finally:
        pygame.quit()


def render_text(view, screen):
    view.font.lines.clear()
    view.draw(screen)
    return '\n'.join(view.font.lines)


def test_quest_menu_shows_no_quest_and_updates_without_reopening(menu):
    view, screen = menu
    assert '受注中の依頼はありません' in render_text(view, screen)
    guild = GuildRequests(view.player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    quest = view.player.active_quest
    text = render_text(view, screen)
    assert quest['name'] in text and '0' in text and str(quest['quantity']) in text
    view.player.inventory[quest['item']] = quest['quantity']
    text = render_text(view, screen)
    assert '達成' in text and '報告' in text
    guild.report()
    assert '受注中の依頼はありません' in render_text(view, screen)


def test_cancelled_quest_disappears_immediately(menu):
    view, screen = menu
    guild = GuildRequests(view.player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    assert 'フグー' in render_text(view, screen)
    guild.cancel()
    assert '受注中の依頼はありません' in render_text(view, screen)


@pytest.mark.parametrize('mode', ['hunt', 'delivery', 'promotion'])
def test_quest_menu_counts_inventory_for_each_quest_type(menu, mode):
    view, screen = menu
    guild = GuildRequests(view.player, random_count=lambda low, high: low)
    guild.refresh_offers()
    if mode == 'promotion':
        view.player.guild_points = 4000
        guild.accept_promotion()
    else:
        guild.accept(0 if mode == 'hunt' else 1)
    quest = view.player.active_quest
    view.player.inventory[quest['item']] = quest['quantity']
    text = render_text(view, screen)
    assert quest['name'] in text and '達成' in text and '報告' in text
    assert str(quest['quantity']) in text
