"""村でやくそうを拾い、メニューから使う。"""

import pygame
import pytest
from unittest.mock import Mock

from game.main import _collect_items, _load_fixed_area
from game.save import SaveData
from game.system.configuration import load_settings
from game.system.gameplay.player_state import PlayerState
from game.system.gameplay.items import ItemEvent
from game.system.operate import BattleReactionOperate
from game.system.ui.menu import Menu
from game.system.ui.notification import Notification


def test_pick_up_use_and_restore_village_item(tmp_path, screen, village_item_and_entrance):
    settings = load_settings('setting.yml')['dungeon']
    village, _ = _load_fixed_area('village', settings)
    player = PlayerState.create()
    player.take_damage(40)
    result = village.move_player(0, -1)
    assert result.moved and result.item.name == 'heal_portion'
    player.inventory[result.item.name] = 1
    player.collected_items.add(f'village:{result.item.placement_id}')

    controls = BattleReactionOperate()
    menu = Menu(player, controls)
    menu.open()
    space = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
    right = pygame.event.Event(pygame.KEYDOWN, key=controls.movement.settings.move_right)
    menu.handle_event(space)
    menu.handle_event(space)
    assert menu.mode == 'confirm'
    menu.handle_event(right)
    menu.handle_event(space)
    assert player.hp == player.max_hp - 40 and player.inventory == {'heal_portion': 1}
    menu.handle_event(space)
    menu.handle_event(space)
    assert player.hp == player.max_hp - 10 and player.inventory == {}
    assert menu.mode == 'categories'
    menu.draw(screen)

    save = SaveData(tmp_path / 'savedata.yml')
    save.save_player_state(player, 'village', village.player_position)
    loaded = save.load_player_state()
    assert loaded['inventory'] == {}
    assert loaded['collected_items'] == ['village:village_yakuso']
    restored, _ = _load_fixed_area('village', settings, arrival_position=loaded['position'],
                                   collected_items=loaded['collected_items'])
    assert restored.items[24][22] is None


def test_menu_input_is_blocked_during_space_action(screen):
    controls = BattleReactionOperate()
    space = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
    menu = pygame.event.Event(pygame.KEYDOWN, key=controls.menu_key)
    assert controls.track(space, now_ms=0) == 'react'
    assert controls.track(menu, now_ms=1) is None
    controls.update_input_lock(controls.double_tap_ms + 1, action_pending=False)
    assert controls.track(menu, now_ms=controls.double_tap_ms + 2) == 'menu'


def test_heal_portion_at_full_hp_is_not_consumed():
    player = PlayerState.create()
    player.inventory['heal_portion'] = 1
    items = ItemEvent(player, load_settings('items.yml'))
    assert items.use('heal_portion') == 'HPは満タンです'
    assert player.hp == player.max_hp
    assert player.inventory == {'heal_portion': 1}


def test_unknown_item_event_does_not_consume_item():
    player = PlayerState.create()
    player.take_damage(10)
    player.inventory['heal_portion'] = 1
    definitions = load_settings('items.yml')
    definitions['heal_portion']['event'] = 'unknown'
    with pytest.raises(ValueError, match='未知のアイテムイベント'):
        ItemEvent(player, definitions).use('heal_portion')
    assert player.hp == player.max_hp - 10
    assert player.inventory == {'heal_portion': 1}


def test_back_steps_through_menu_without_using_item(screen):
    player = PlayerState.create()
    player.take_damage(10)
    player.inventory['heal_portion'] = 1
    controls = BattleReactionOperate()
    menu = Menu(player, controls)
    menu.open()
    space = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
    down = pygame.event.Event(pygame.KEYDOWN, key=controls.movement.settings.move_down)
    up = pygame.event.Event(pygame.KEYDOWN, key=controls.movement.settings.move_up)
    menu.handle_event(space)
    menu.handle_event(space)
    assert menu.mode == 'confirm'
    menu.handle_event(down)
    assert menu.back_selected
    assert menu.handle_event(space) == 'select' and menu.mode == 'items'
    assert player.inventory == {'heal_portion': 1} and player.hp == player.max_hp - 10
    menu.handle_event(down)
    assert menu.back_selected
    assert menu.handle_event(space) == 'select' and menu.mode == 'categories'
    menu.handle_event(up)
    assert menu.back_selected
    assert menu.handle_event(space) == 'close' and not menu.active


@pytest.mark.parametrize('entry_key', ['reaction_key', 'move_right'])
def test_empty_item_list_does_not_trap_menu_navigation(screen, entry_key):
    controls = BattleReactionOperate()
    menu = Menu(PlayerState.create(), controls)
    menu.open()
    key = (controls.reaction_key if entry_key == 'reaction_key'
           else controls.movement.settings.move_right)
    menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=key))
    assert menu.mode == 'categories'
    down = pygame.event.Event(pygame.KEYDOWN, key=controls.movement.settings.move_down)
    menu.handle_event(down)
    assert menu.category_index == 1
    menu.handle_event(down)
    assert menu.entries[menu.category_index]['content'] == 'player_status'
    menu.draw(screen)


def test_item_confirmation_replaces_list_and_returns(screen):
    player = PlayerState.create()
    player.take_damage(40)
    player.inventory['heal_portion'] = 2
    controls = BattleReactionOperate()
    menu = Menu(player, controls)
    menu.open()
    space = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
    right = pygame.event.Event(pygame.KEYDOWN, key=controls.movement.settings.move_right)
    menu.handle_event(space)
    menu.handle_event(space)

    class RecordingFont:
        def __init__(self, font):
            self.font = font
            self.strings = []

        def render(self, value, *args):
            self.strings.append(value)
            return self.font.render(value, *args)

        def get_height(self):
            return self.font.get_height()

        def size(self, value):
            return self.font.size(value)

    menu.font = RecordingFont(menu.font)
    menu.draw(screen)
    assert '回復ポーション' in menu.font.strings
    assert 'HPを30回復する。' in menu.font.strings
    assert '使用しますか？' in menu.font.strings
    assert menu.item_images
    assert not any('×' in value for value in menu.font.strings)
    menu.handle_event(right)
    menu.handle_event(space)
    assert menu.mode == 'items' and player.inventory['heal_portion'] == 2
    menu.handle_event(space)
    menu.handle_event(space)
    assert menu.mode == 'items' and player.inventory['heal_portion'] == 1


def test_inventory_capacity_and_individual_items(screen, village_item_and_entrance):
    player = PlayerState.create()
    player.inventory['heal_portion'] = 19
    controls = BattleReactionOperate()
    menu = Menu(player, controls)
    notification = Notification(load_settings('notification.yml'))
    music = Mock()
    settings = load_settings('setting.yml')['dungeon']
    village, _ = _load_fixed_area('village', settings)
    result = village.move_player(0, -1)
    _collect_items(village, result, menu.item_events, notification, music, 0, 'village')
    assert player.inventory == {'heal_portion': 20}
    assert len(menu._item_ids()) == 20
    assert notification.entries[-1][0] == '回復ポーションを取得しました'
    music.sound.assert_called_once_with('pickup')

    village, _ = _load_fixed_area('village', settings)
    result = village.move_player(0, -1)
    _collect_items(village, result, menu.item_events, notification, music, 1, 'village')
    assert player.inventory == {'heal_portion': 20}
    assert village.items[24][22] is result.item
    assert notification.entries[-1][0] == 'インベントリがいっぱいです'
    music.sound.assert_called_once_with('pickup')
