"""イベントアイテムを通常アイテムと分けて確認できる。"""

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
        yield view, screen
    finally:
        pygame.quit()


def content(view, screen, name):
    view.category_index = next(i for i, entry in enumerate(view.entries) if entry['label'] == name)
    view.font.lines.clear()
    view.draw(screen)
    return '\n'.join(view.font.lines)


def test_event_proof_is_separate_and_counted_in_menu(menu):
    view, screen = menu
    view.player.inventory = {'fuguu_proof': 2, 'heal_portion': 1}
    event_text = content(view, screen, 'イベント')
    assert 'フグー討伐の証' in event_text and '2' in event_text
    assert '回復ポーション' not in event_text
    item_text = content(view, screen, 'アイテム')
    assert '回復ポーション' in item_text and 'フグー討伐の証' not in item_text


def test_empty_event_category_and_guild_report_still_work(menu):
    view, screen = menu
    empty = content(view, screen, 'イベント')
    assert 'ありません' in empty
    guild = GuildRequests(view.player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    quest = view.player.active_quest
    view.player.inventory[quest['item']] = quest['quantity']
    assert 'フグー討伐の証' in content(view, screen, 'イベント')
    assert '依頼達成' in guild.report()
    assert 'ありません' in content(view, screen, 'イベント')


def test_long_event_inventory_can_be_navigated_without_consuming_items(menu):
    view, screen = menu
    template = view.items['fuguu_proof']
    for i in range(20):
        item_id = f'event_{i}'
        view.items[item_id] = {**template, 'name': f'イベントアイテム{i}', 'description': f'説明{i}'}
        view.player.inventory[item_id] = 1
    content(view, screen, 'イベント')
    right = view.controls.movement.settings.move_right
    down = view.controls.movement.settings.move_down
    view.handle_event(pygame.event.Event(pygame.KEYDOWN, key=right))
    for _ in range(19):
        view.handle_event(pygame.event.Event(pygame.KEYDOWN, key=down))
    view.font.lines.clear()
    view.draw(screen)
    assert any('イベントアイテム19' in line for line in view.font.lines)
    assert any('説明19' in line for line in view.font.lines)
    before = dict(view.player.inventory)
    view.handle_event(pygame.event.Event(pygame.KEYDOWN, key=view.controls.reaction_key))
    assert view.player.inventory == before


def test_empty_event_list_can_be_entered_and_left(menu):
    view, screen = menu
    content(view, screen, 'イベント')
    view.handle_event(pygame.event.Event(pygame.KEYDOWN, key=view.controls.movement.settings.move_right))
    assert view.mode == 'events'
    view.handle_event(pygame.event.Event(pygame.KEYDOWN, key=view.controls.movement.settings.move_left))
    assert view.mode == 'categories'
