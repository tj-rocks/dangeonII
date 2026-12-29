from game.system.gameplay.dungeon.spawn import build_encounter
from game.system.gameplay.enemy.catalog import resolve_enemies
from copy import deepcopy

import pygame
import pytest

from game.save.save_logic import SaveData
from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, Item, Player
from game.system.gameplay.exploration import Exploration
from game.system.gameplay.guild import GuildRequests
from game.system.gameplay.items import ItemEvent
from game.system.gameplay.player_state import PlayerState
from game.system.operate import BattleReactionOperate
from game.system.ui.guild_menu import GuildMenu
from game.system.ui.dialogue import DialogueWindow


def test_normal_and_urgent_templates_and_individual_override():
    guild = GuildRequests(PlayerState.create(), random_count=lambda low, high: 3)
    normal = guild.settings['requests'][0]
    guild.settings['requests'].append({**normal, 'template': 'urgent'})
    guild.settings['requests'].append({**normal, 'template': 'urgent', 'reward_multiplier': 2.0})
    guild.refresh_offers()
    assert [(q['label'], q['reward']) for q in (guild.offers[0], *guild.offers[-2:])] == [
        ('通常', 90), ('緊急', 135), ('緊急', 180)]
    assert guild.accept(len(guild.offers) - 2) == '依頼を受注しました'
    assert guild.player.active_quest['template'] == 'urgent'
    assert guild.player.active_quest['reward'] == 135


def test_unknown_guild_template_is_rejected():
    guild = GuildRequests(PlayerState.create())
    guild.settings['requests'][0]['template'] = 'missing'
    with pytest.raises(ValueError, match='テンプレート'):
        guild.refresh_offers()


def test_reward_multiplier_and_accepted_reward_stays_fixed(tmp_path):
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: 3)
    guild.settings['requests'][0]['reward_multiplier'] = 1.5
    guild.refresh_offers()
    assert guild.offers[0]['reward'] == 135
    guild.accept(0)
    guild.settings['requests'][0]['reward_multiplier'] = 2.0
    guild.enemies['fuguu']['guild_reward_gold'] = 100
    guild.refresh_offers()
    assert guild.offers[0]['reward'] == 600
    assert player.active_quest['reward'] == 135
    save = SaveData(tmp_path / 'save.yml')
    save.save_player_state(player, 'guild', (1, 1))
    player.active_quest = save.load_player_state()['active_quest']
    player.inventory['fuguu_proof'] = 3
    gold = player.gold
    guild.report()
    assert player.gold == gold + 135


@pytest.mark.parametrize('value', [-1, True, float('inf'), float('nan'), '1.5'])
def test_invalid_reward_multiplier_is_rejected(value):
    guild = GuildRequests(PlayerState.create())
    guild.settings['requests'][0]['reward_multiplier'] = value
    with pytest.raises(ValueError, match='報酬倍率'):
        guild.refresh_offers()


def test_fractional_reward_is_rounded_down():
    guild = GuildRequests(PlayerState.create(), random_count=lambda low, high: 1)
    guild.settings['requests'][1]['reward_multiplier'] = 0.125
    guild.refresh_offers()
    assert guild.offers[1]['reward'] == 2


def test_delivery_price_uses_item_base_and_receptionist_multiplier():
    guild = GuildRequests(PlayerState.create(), random_count=lambda low, high: 3)
    guild.items['heal_portion']['price'] = 20
    guild.receptionist['trade']['buy_price_multiplier'] = 0.5
    guild.settings['requests'][1]['reward_multiplier'] = 1.5
    guild.refresh_offers()
    assert guild.offers[1]['reward'] == 45
    assert guild.offers[0]['reward'] == 90  # 討伐報酬は敵の単価を使う
    guild.accept(1)
    guild.receptionist['trade']['buy_price_multiplier'] = 0.1
    assert guild.player.active_quest['reward'] == 45


@pytest.mark.parametrize('value', [-1, True, float('inf'), float('nan'), '0.5'])
def test_invalid_receptionist_buy_multiplier_is_rejected(value):
    guild = GuildRequests(PlayerState.create())
    guild.receptionist['trade']['buy_price_multiplier'] = value
    with pytest.raises(ValueError, match='買い取り倍率'):
        guild.refresh_offers()


def test_hunt_accept_drop_collect_and_report(tmp_path):
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    quest = guild.offers[0]
    guild.accept(0)
    assert guild.accept(1) == '受注できる依頼は1件までです'
    world = Dungeon(5, 5)
    world.place(Player(), 1, 2)
    world.place(Enemy('フグー', 'fuguu'), 2, 2)
    encounter = deepcopy(configured_encounter())
    del encounter['respawn']
    exploration = Exploration(world, 90, encounter=encounter, player_state=player)
    enemy = exploration.battle.enemies[0]
    for _ in range(quest['quantity']):
        enemy.hp = 0
        exploration.battle._register_defeats()
        assert world.items[2][2].name == 'fuguu_proof'
        result = world.move_player(1, 0)
        assert ItemEvent(player, load_settings('items.yml')).acquire(result.item.name)[0]
        world.move_player(-1, 0)
        exploration.battle.defeated_positions.clear()
        world.place(enemy.entity, 2, 2)
    save = SaveData(tmp_path / 'save.yml')
    save.save_player_state(player, 'guild', (1, 2))
    assert save.load_player_state()['active_quest'] == quest
    gold = player.gold
    assert '依頼達成' in guild.report()
    assert player.gold == gold + quest['reward'] and player.active_quest is None
    assert 'fuguu_proof' not in player.inventory
    assert 'ありません' in guild.report()


def test_delivery_cancel_and_failed_report():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: high)
    guild.refresh_offers()
    guild.accept(1)
    gold = player.gold
    assert '足りません' in guild.report()
    assert player.gold == gold and player.active_quest is not None
    player.inventory['heal_portion'] = guild.offers[1]['quantity'] + 1
    assert '依頼達成' in guild.report()
    assert player.inventory['heal_portion'] == 1
    guild.accept(0)
    before = dict(player.inventory)
    assert 'キャンセル' in guild.cancel()
    assert player.inventory == before and player.active_quest is None


def test_proof_waits_when_all_floor_item_slots_are_occupied():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    world = Dungeon(3, 1)
    world.place(Player(), 0, 0)
    world.place(Enemy('フグー', 'fuguu'), 1, 0)
    for x in range(3):
        world.place(Item('heal_portion'), x, 0)
    encounter = deepcopy(configured_encounter())
    del encounter['respawn']
    battle = Exploration(world, 90, encounter=encounter, player_state=player).battle
    battle.enemies[0].hp = 0
    battle._register_defeats()
    assert len(battle._pending_guild_drops) == 1
    world.move_player(1, 0)
    battle.step(1)
    assert world.items[0][1].name == 'fuguu_proof'
    assert not battle._pending_guild_drops


def test_guild_menu_accepts_and_rolls_back_failed_save(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    pygame.display.set_mode((960, 720))
    player = PlayerState.create()
    controls = BattleReactionOperate()
    def fail_save():
        raise OSError('保存不可')
    menu = GuildMenu(player, controls, fail_save)
    menu.open()
    enter = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
    menu.handle_event(enter)
    assert menu.mode == 'offers'
    menu.handle_event(enter)
    assert player.active_quest is None and 'セーブできません' in menu.message
    pygame.quit()


def test_receptionist_sequence_resumes_dialogue_after_guild_menu(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    from game.main import _advance_npc_sequence
    from game.system.gameplay.npc import NpcSequence
    pygame.init()
    pygame.display.set_mode((960, 720))
    controls = BattleReactionOperate()
    menu = GuildMenu(PlayerState.create(), controls, lambda: None)
    dialogue = DialogueWindow(load_settings('dialogue.yml'))
    methods = {'open_guild_menu': menu.open}
    sequence = NpcSequence(methods)
    profile = load_settings('npcs.yml')['npcs']['guild_receptionist']
    sequence.start(profile['name'], profile['sequence'])
    _advance_npc_sequence(sequence, dialogue, controls, methods)
    assert dialogue.active and dialogue.lines == ('ようこそ冒険者ギルドへ',)
    assert not menu.active
    assert dialogue.advance() is False
    controls.release_keys('dialogue')
    _advance_npc_sequence(sequence, dialogue, controls, methods)
    assert menu.active and not dialogue.active
    menu.close()
    controls.release_keys('menu')
    _advance_npc_sequence(sequence, dialogue, controls, methods)
    assert dialogue.active and dialogue.lines == ('冒険、頑張ってくださいね！',)
    assert dialogue.advance() is False
    controls.release_keys('dialogue')
    _advance_npc_sequence(sequence, dialogue, controls, methods)
    assert not sequence.active and not menu.active
    pygame.quit()


@pytest.mark.parametrize('steps', [[{'method': 'missing'}], [{'dialogue': ''}],
                                    [{'dialogue': 'こんにちは', 'method': 'open_guild_menu'}],
                                    [{'choices': {'dialogue': '選んで', 'options': []}}], []])
def test_invalid_npc_sequence_is_rejected_before_start(steps):
    from game.system.gameplay.npc import NpcSequence
    sequence = NpcSequence({'open_guild_menu': lambda: None})
    with pytest.raises(ValueError):
        sequence.start('受付', steps)
    assert not sequence.active


def test_guild_menu_accept_and_report_with_existing_menu_controls(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    pygame.init()
    pygame.display.set_mode((960, 720))
    player = PlayerState.create()
    controls = BattleReactionOperate()
    saved = []
    menu = GuildMenu(player, controls, lambda: saved.append(deepcopy(player.active_quest)))
    menu.open()
    enter = pygame.event.Event(pygame.KEYDOWN, key=controls.reaction_key)
    menu.handle_event(enter)
    menu.handle_event(enter)
    quest = dict(player.active_quest)
    assert quest['type'] == 'hunt' and saved[-1] == quest
    player.inventory[quest['item']] = quest['quantity']
    menu.handle_event(pygame.event.Event(pygame.KEYDOWN, key=controls.movement.settings.move_down))
    menu.handle_event(enter)
    assert player.active_quest is None and saved[-1] is None
    assert '依頼達成' in menu.message
    menu.draw(pygame.display.get_surface())
    pygame.quit()


def configured_encounter():
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    catalog = resolve_enemies(load_settings('enemies.yml'))
    return build_encounter(load_settings('enemy_common.yml'), defaults['spawn'], defaults['enemies'], catalog)
