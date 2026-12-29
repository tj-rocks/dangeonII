"""討伐依頼と昇格試験の証が必要数だけ出ることを検証する。"""

from copy import deepcopy

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon, Enemy, Item, Player
from game.system.gameplay.dungeon.spawn import build_encounter
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.exploration import Exploration
from game.system.gameplay.guild import GuildRequests
from game.system.gameplay.player_state import PlayerState


def battle_for(player, count=1, *, full=False):
    world = Dungeon(max(4, count + 2), 3)
    world.place(Player(), 0, 1)
    for x in range(1, count + 1):
        world.place(Enemy('フグー', 'fuguu'), x, 1)
    if full:
        for y, row in enumerate(world.items):
            for x, _ in enumerate(row):
                world.place(Item('heal_portion'), x, y)
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    catalog = resolve_enemies(load_settings('enemies.yml'))
    encounter = deepcopy(build_encounter(load_settings('enemy_common.yml'), defaults['spawn'], defaults['enemies'], catalog))
    encounter.pop('respawn', None)
    return world, Exploration(world, 90, encounter=encounter, player_state=player).battle


def kill_all(battle):
    for enemy in battle.enemies:
        enemy.hp = 0
    battle._register_defeats()


def proof_count(world):
    return sum(item is not None and item.name == 'fuguu_proof' for row in world.items for item in row)


def test_no_quest_and_delivery_quest_do_not_drop_proofs():
    for mode in ('none', 'delivery'):
        player = PlayerState.create()
        guild = GuildRequests(player, random_count=lambda low, high: low)
        guild.refresh_offers()
        if mode == 'delivery':
            guild.accept(1)
        world, battle = battle_for(player)
        kill_all(battle)
        assert proof_count(world) == 0 and not battle._pending_guild_drops


def test_simultaneous_kills_do_not_exceed_remaining_quest_quantity():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    player.inventory['fuguu_proof'] = 1
    world, battle = battle_for(player, count=3)
    kill_all(battle)
    assert player.active_quest['quantity'] == 2
    assert proof_count(world) == 1 and not battle._pending_guild_drops


def test_full_inventory_drops_nothing():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    player.inventory['fuguu_proof'] = player.active_quest['quantity']
    world, battle = battle_for(player)
    kill_all(battle)
    assert proof_count(world) == 0 and not battle._pending_guild_drops


def test_another_quest_target_does_not_drop_proof():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    player.active_quest['target'] = 'another_enemy'
    world, battle = battle_for(player)
    kill_all(battle)
    assert proof_count(world) == 0 and not battle._pending_guild_drops


def test_pending_drops_are_limited_and_cleared_after_cancellation():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    world, battle = battle_for(player, count=3, full=True)
    kill_all(battle)
    assert len(battle._pending_guild_drops) == 2
    guild.cancel()
    world.move_player(1, 0)
    battle._place_guild_drops()
    assert proof_count(world) == 0 and not battle._pending_guild_drops


def test_old_pending_drops_do_not_transfer_to_new_quest():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    world, battle = battle_for(player, full=True)
    kill_all(battle)
    assert len(battle._pending_guild_drops) == 1
    guild.cancel()
    guild.accept(0)
    world.move_player(1, 0)
    battle._place_guild_drops()
    assert proof_count(world) == 0 and not battle._pending_guild_drops


def test_uncollected_proof_on_other_floor_counts_toward_quest_limit():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    floor_a, battle_a = battle_for(player, count=1)
    floor_b, battle_b = battle_for(player, count=3)
    battles = [battle_a, battle_b]
    battle_a.floor_battles = battle_b.floor_battles = lambda: battles
    kill_all(battle_a)
    kill_all(battle_b)
    assert proof_count(floor_a) == 1
    assert proof_count(floor_a) + proof_count(floor_b) == player.active_quest['quantity']


def test_pending_proof_on_other_floor_counts_toward_quest_limit():
    player = PlayerState.create()
    guild = GuildRequests(player, random_count=lambda low, high: low)
    guild.refresh_offers()
    guild.accept(0)
    floor_a, battle_a = battle_for(player, count=1, full=True)
    floor_b, battle_b = battle_for(player, count=3)
    battles = [battle_a, battle_b]
    battle_a.floor_battles = battle_b.floor_battles = lambda: battles
    kill_all(battle_a)
    kill_all(battle_b)
    assert len(battle_a._pending_guild_drops) == 1
    assert proof_count(floor_b) == 1
    floor_a.move_player(1, 0)  # 倒した敵の位置のアイテムを拾って空きを作る
    battle_a._place_guild_drops()
    assert proof_count(floor_a) + proof_count(floor_b) == player.active_quest['quantity']


def test_promotion_exam_kill_drops_proof():
    player = PlayerState.create()
    player.guild_points = 4000
    guild = GuildRequests(player)
    guild.accept_promotion()
    world, battle = battle_for(player)
    kill_all(battle)
    assert proof_count(world) == 1


def test_legacy_promotion_exam_migrates_and_drops_target_proof():
    player = PlayerState.create()
    player.guild_points = 4000
    guild = GuildRequests(player)
    guild.accept_promotion()
    player.active_quest.update(type='delivery', target='fuguu_proof', name='フグー討伐の証')
    GuildRequests(player)
    world, battle = battle_for(player)
    kill_all(battle)
    assert proof_count(world) == 1
