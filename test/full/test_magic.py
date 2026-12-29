"""魔法の使用回数・戦闘と障壁の共通動作。"""
import pytest
from game.system.gameplay.combat.battle import BattleSession
from game.system.gameplay.magic import MagicSystem


def setup():
    battle = BattleSession('practice')
    magic = MagicSystem(battle.world, battle.player.state)
    battle.magic = magic
    return battle, magic


def test_magic_timing_follows_equipment_and_cancels_pending_cast():
    from game.system.configuration import load_settings
    battle, magic = setup()
    actions = load_settings('weapon_actions.yml')
    assert magic.phases_ms == load_settings('magic.yml')['phases_ms']
    battle.player.state.selected_magic = 'light'
    assert magic.cast((1, 0), battle)
    battle.player.state.equip('staff', 'training_staff')
    magic.sync_equipment()
    assert not magic.busy
    assert battle.player.state.magic_uses['light'] == 3
    assert magic.phases_ms == actions['staff']['magic']['phases_ms']
    battle.player.state.equip('staff', None)
    magic.sync_equipment()
    assert magic.phases_ms == load_settings('magic.yml')['phases_ms']


def test_heal_and_uses_and_restore():
    battle, magic = setup()
    magic.select_next()
    magic.select_next()
    assert not magic.cast((1, 0), battle)
    assert battle.player.state.magic_uses['heal'] == 3
    battle.player.state.hp -= 10
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert battle.player.state.hp == battle.player.state.max_hp
    assert battle.player.state.magic_uses['heal'] == 2
    assert magic.restore_uses()
    assert not magic.restore_uses()


def test_barrier_blocks_movement_and_expires():
    battle, magic = setup()
    magic.select_next()
    assert magic.cast((0, 1), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert magic.blocks(5, 6)
    assert not battle.move(battle.player, (0, 1))
    magic.step(magic.effects['barrier']['duration_ms'])
    assert not magic.blocks(5, 6)


def test_knockback_needs_target_but_fire_can_be_cast_without_one():
    battle, magic = setup()
    assert not magic.cast((0, 1), battle)
    assert battle.player.state.magic_uses['knockback'] == 3
    battle.player.state.selected_magic = 'fire'
    assert magic.cast((0, 1), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert battle.player.state.magic_uses['fire'] == 2
    assert magic.last_effect['kind'] == 'fire'
    assert magic.last_effect['cells']


def test_fire_can_be_cast_without_battle_or_enemies():
    from game.system.gameplay.dungeon import Dungeon, Player
    from game.system.gameplay.player_state import PlayerState
    world = Dungeon(9, 9)
    world.place(Player(), 4, 4)
    state = PlayerState.create()
    state.selected_magic = 'fire'
    magic = MagicSystem(world, state)
    assert magic.cast((1, 0))
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert state.magic_uses['fire'] == 2
    assert set(magic.last_effect['cells']) == {(x, y) for x in range(5, 8) for y in range(3, 6)}


def test_fire_uses_battle_death_and_knockback_moves_enemy():
    battle, magic = setup()
    enemy = battle.enemies[0]
    battle.world.remove_actor(enemy.entity)
    battle.world.place(enemy.entity, 6, 5)
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert battle.position(enemy) == (8, 5)
    assert battle.player.state.magic_uses['knockback'] == 2
    magic.step(magic.phases_ms['attack'] + magic.phases_ms['recovery'])
    enemy.hp = 1
    battle.player.state.selected_magic = 'fire'
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert enemy.hp == 0
    assert battle.finished
    assert battle.player.state.magic_uses['fire'] == 2


def test_fire_hits_multiple_enemies_in_three_by_three_using_attack_power():
    from game.system.gameplay.dungeon import Tile
    battle = BattleSession('duo')
    magic = MagicSystem(battle.world, battle.player.state)
    player, enemies = battle.player, battle.enemies
    for actor in (player, *enemies):
        battle.world.remove_actor(actor.entity)
    for x in range(5, 9):
        for y in range(4, 7):
            battle.world.set_tile(x, y, Tile.FLOOR)
    battle.world.place(player.entity, 5, 5)
    battle.world.place(enemies[0].entity, 6, 4)
    battle.world.place(enemies[1].entity, 7, 6)
    player.state.selected_magic = 'fire'
    player.state.attack_power = 20
    before = [enemy.hp for enemy in enemies]
    expected = [max(battle.damage_calculator.minimum_damage,
                    20 * (100 - enemy.damage_reduction_percent) // 100) for enemy in enemies]
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert [old - enemy.hp for old, enemy in zip(before, enemies)] == expected
    assert set(magic.last_effect['cells']) == {(x, y) for x in range(6, 9) for y in range(4, 7)}
    assert player.state.magic_uses['fire'] == 2


@pytest.mark.parametrize('distance', [1, 3])
@pytest.mark.parametrize('power', [10, 20])
def test_fire_damage_uses_player_power_not_weapon_distance_penalty(distance, power):
    battle, magic = setup()
    enemy = battle.enemies[0]
    battle.world.remove_actor(enemy.entity)
    battle.world.place(enemy.entity, 5 + distance, 5)
    battle.player.state.selected_magic = 'fire'
    battle.player.state.attack_power = power
    before = enemy.hp
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    expected = max(battle.damage_calculator.minimum_damage,
                   power * (100 - enemy.damage_reduction_percent) // 100)
    assert before - enemy.hp == expected


@pytest.mark.parametrize('blocker', ['wall', 'barrier', 'npc', 'height'])
def test_fire_each_lane_stops_at_obstacle(blocker):
    from game.system.gameplay.dungeon import Tile
    from game.system.gameplay.dungeon.dungeon import Npc
    battle = BattleSession('practice')
    magic = MagicSystem(battle.world, battle.player.state)
    enemy = battle.enemies[0]
    battle.world.remove_actor(enemy.entity)
    for x in range(5, 9):
        for y in range(4, 7):
            battle.world.set_tile(x, y, Tile.FLOOR)
    battle.world.place(enemy.entity, 7, 4)
    if blocker == 'wall':
        battle.world.set_tile(6, 5, Tile.WALL)
    elif blocker == 'height':
        battle.world.set_elevation(6, 5, 2)
    elif blocker == 'npc':
        battle.world.place(Npc('innkeeper'), 6, 5)
    else:
        magic.barrier_cell = (6, 5)
        magic.barrier_until_ms = 1000
    battle.player.state.selected_magic = 'fire'
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    cells = set(magic.last_effect['cells'])
    assert (7, 4) in cells
    assert not cells.intersection({(6, 5), (7, 5), (8, 5)})


def test_fire_side_origin_actor_does_not_block_forward_lane():
    from game.system.gameplay.dungeon import Tile
    from game.system.gameplay.dungeon.dungeon import Npc
    battle = BattleSession('practice')
    magic = MagicSystem(battle.world, battle.player.state)
    enemy = battle.enemies[0]
    battle.world.remove_actor(enemy.entity)
    for x in range(5, 9):
        for y in range(4, 7):
            battle.world.set_tile(x, y, Tile.FLOOR)
    battle.world.place(Npc('innkeeper'), 5, 4)
    battle.world.place(enemy.entity, 7, 4)
    battle.player.state.selected_magic = 'fire'
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert (7, 4) in magic.last_effect['cells']
    assert enemy.hp < enemy.max_hp


@pytest.mark.parametrize('direction', [(1, 0), (-1, 0), (0, 1), (0, -1)])
def test_fire_area_rotates_with_direction(direction):
    from game.system.gameplay.dungeon import Tile
    battle = BattleSession('practice')
    magic = MagicSystem(battle.world, battle.player.state)
    enemy = battle.enemies[0]
    battle.world.remove_actor(enemy.entity)
    for x in range(2, 9):
        for y in range(2, 9):
            battle.world.set_tile(x, y, Tile.FLOOR)
    dx, dy = direction
    battle.world.place(enemy.entity, 5 + 2 * dx, 5 + 2 * dy)
    battle.player.state.selected_magic = 'fire'
    assert magic.cast(direction, battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    expected = {(5 + distance * dx - side * dy, 5 + distance * dy + side * dx)
                for distance in range(1, 4) for side in (-1, 0, 1)}
    assert set(magic.last_effect['cells']) == expected


def test_light_and_selection_persist_in_player_state():
    battle, magic = setup()
    battle.player.state.selected_magic = 'light'
    assert magic.cast((0, 1), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert magic.light_until_ms > magic.time_ms
    other = MagicSystem(battle.world, battle.player.state)
    assert other.selected_id == 'light'
    assert other.player_state.magic_uses['light'] == 2


def test_magic_is_blocked_during_attack_but_allowed_while_guarding():
    battle, magic = setup()
    battle.player.state.selected_magic = 'light'
    assert battle.attack(battle.player, 'weak')
    assert not magic.cast((1, 0), battle)
    assert battle.player.state.magic_uses['light'] == 3
    battle.player.action = None
    battle.guarding = True
    assert magic.cast((1, 0), battle)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert battle.player.state.magic_uses['light'] == 2


@pytest.mark.parametrize('reason', ['hit', 'dodge', 'move'])
def test_magic_is_blocked_during_stagger_dodge_or_move(reason):
    battle, magic = setup()
    battle.player.state.selected_magic = 'light'
    if reason == 'hit':
        battle.player.last_hit_at = battle.time_ms
    elif reason == 'dodge':
        battle._begin_evade()
    else:
        battle.player.ready_at = battle.time_ms + 50
    assert not magic.cast((1, 0), battle)
    assert battle.player.state.magic_uses['light'] == 3
    assert magic.last_error == '今は魔法を使えません'


def test_npc_cannot_enter_barrier_but_can_enter_after_expiry():
    from copy import deepcopy
    from game.system.configuration import load_settings
    from game.system.gameplay.dungeon import Dungeon, Player
    from game.system.gameplay.dungeon.dungeon import Npc
    from game.system.gameplay.npc import NpcActivity
    from game.system.gameplay.player_state import PlayerState
    world = Dungeon(7, 7)
    world.place(Player(), 3, 2)
    npc = Npc('innkeeper')
    world.place(npc, 2, 3)
    magic = MagicSystem(world, PlayerState.create())
    magic.select_next()
    assert magic.cast((0, 1))
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    settings = deepcopy(load_settings('npcs.yml'))
    settings['npcs']['innkeeper']['walks'] = True
    reserved = {(1, 3), (2, 2), (2, 4)}
    activity = NpcActivity(world, settings, reserved, 0)
    assert list(activity.step(activity.interval_ms)) == []
    assert world.position_of(npc) == (2, 3)
    magic.step(magic.effects['barrier']['duration_ms'])
    assert len(list(activity.step(2 * activity.interval_ms))) == 1
    assert world.position_of(npc) == (3, 3)


@pytest.mark.parametrize(('name', 'key', 'invalid'), [
    ('fire', 'damage_percent', 0), ('fire', 'range_tiles', True),
    ('knockback', 'distance_tiles', -1), ('barrier', 'duration_ms', 1.5),
    ('light', 'duration_ms', None), ('heal', 'amount', '20'),
    ('heal', 'max_uses', 0),
])
def test_invalid_magic_settings_rejected_by_state_and_magic(monkeypatch, name, key, invalid):
    from copy import deepcopy
    from game.system.configuration import load_settings
    from game.system.gameplay.player_state import PlayerState
    battle, _ = setup()
    config = deepcopy(load_settings('magic.yml'))
    config['effects'][name][key] = invalid
    monkeypatch.setattr('game.system.gameplay.player_state.load_settings', lambda _: config)
    with pytest.raises(ValueError, match=key):
        PlayerState(hp=1, max_hp=1, attack_power=1, damage_reduction_percent=0)
    with pytest.raises(ValueError, match=key):
        MagicSystem(battle.world, battle.player.state)


def test_duplicate_magic_order_rejected(monkeypatch):
    from copy import deepcopy
    from game.system.configuration import load_settings
    from game.system.gameplay.player_state import PlayerState
    config = deepcopy(load_settings('magic.yml'))
    config['order'][1] = config['order'][0]
    monkeypatch.setattr('game.system.gameplay.player_state.load_settings', lambda _: config)
    with pytest.raises(ValueError, match='魔法一覧'):
        PlayerState(hp=1, max_hp=1, attack_power=1, damage_reduction_percent=0)


def test_magic_phases_effect_and_consumption_at_attack_boundary():
    battle, magic = setup()
    battle.player.state.selected_magic = 'light'
    assert magic.cast((1, 0), battle)
    assert magic.phase == 'prepare' and magic.busy
    assert magic.effect_serial == magic.resolution_serial == 0
    assert battle.player.state.magic_uses['light'] == 3
    assert not battle.move(battle.player, (0, 1))
    assert not battle.attack(battle.player)
    battle.face_player((0, 1))
    assert battle.player.direction == (1, 0)
    magic.step(magic.phases_ms['prepare'])
    assert magic.phase == 'charge'
    magic.step(magic.phases_ms['charge'] - 1)
    assert magic.effect_serial == 0
    magic.step(1)
    assert magic.phase == 'attack'
    assert magic.effect_serial == magic.resolution_serial == 1
    assert battle.player.state.magic_uses['light'] == 2
    magic.step(magic.phases_ms['attack'])
    assert magic.phase == 'recovery'
    magic.step(magic.phases_ms['recovery'])
    assert magic.phase is None and not magic.busy


@pytest.mark.parametrize('death', [False, True])
def test_hit_or_death_before_magic_activation_cancels_without_use(death):
    battle, magic = setup()
    battle.player.state.selected_magic = 'light'
    assert magic.cast((1, 0), battle)
    if death:
        battle.player.hp = 0
    else:
        battle.player.last_hit_at = battle.time_ms
    magic.step(500)
    assert not magic.busy and magic.effect_serial == 0 and magic.resolution_serial == 1
    assert battle.player.state.magic_uses['light'] == 3
    assert magic.last_error == '魔法が中断されました'


def test_lost_target_on_activation_does_not_consume_magic():
    battle, magic = setup()
    enemy = battle.enemies[0]
    battle.world.remove_actor(enemy.entity)
    battle.world.place(enemy.entity, 6, 5)
    assert magic.cast((1, 0), battle)
    battle.world.remove_actor(enemy.entity)
    battle.world.place(enemy.entity, 5, 8)
    magic.step(magic.phases_ms['prepare'] + magic.phases_ms['charge'])
    assert magic.effect_serial == 0 and magic.resolution_serial == 1
    assert battle.player.state.magic_uses['knockback'] == 3
    assert magic.last_error == '正面に対象がいません'


def test_cancel_and_phase_override_do_not_change_saved_defaults():
    battle, magic = setup()
    magic.set_phase_override({'prepare': 1, 'charge': 2, 'attack': 3, 'recovery': 4})
    battle.player.state.selected_magic = 'light'
    assert magic.cast((1, 0), battle)
    assert magic.cancel()
    assert magic.resolution_serial == 1 and magic.effect_serial == 0
    assert battle.player.state.magic_uses['light'] == 3
    magic.set_phase_override()
    assert magic.phases_ms['prepare'] > 1


@pytest.mark.parametrize(('hit_ms', 'expected_uses'), [(250, 3), (350, 2)])
def test_large_frame_resolves_hit_before_or_after_magic_impact(monkeypatch, hit_ms, expected_uses):
    battle, magic = setup()
    battle.player.state.selected_magic = 'light'
    assert magic.cast((1, 0), battle)
    def step_battle(delta):
        end = battle.time_ms + delta
        if battle.time_ms < hit_ms <= end:
            battle.player.last_hit_at = hit_ms
        battle.time_ms = end
    monkeypatch.setattr(battle, 'step', step_battle)
    magic.advance(400, battle)
    assert battle.player.state.magic_uses['light'] == expected_uses
    assert magic.effect_serial == 3 - expected_uses


def test_zero_delta_still_processes_battle_events(monkeypatch):
    battle, magic = setup()
    called = []
    monkeypatch.setattr(battle, 'step', lambda delta: called.append(delta))
    magic.advance(0, battle)
    assert called == [0]
