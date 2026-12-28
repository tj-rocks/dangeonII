import pygame

from game.system.configuration import load_settings
from game.system.gameplay.combat.battle import BattleSession
from game.system.renderer import BattleRenderer, DungeonRenderer


def test_training_has_one_enemy_and_hits_do_not_change_health():
    scene = load_settings('setting.yml')['battle_playtest']['scene']
    battle = BattleSession(scene, training=True)
    assert len(battle.enemies) == 1
    enemy = battle.enemies[0]
    player_hp, enemy_hp = battle.player.hp, enemy.hp
    battle._apply_hit(battle.player, enemy, enemy_hp + 10, False, False, False)
    battle._apply_hit(enemy, battle.player, player_hp + 10, False, False, False)
    assert (battle.player.hp, enemy.hp) == (player_hp, enemy_hp)
    assert not battle.finished
    assert battle.player.last_hit_at is not None and enemy.last_hit_at is not None


def test_normal_battle_still_loses_health():
    battle = BattleSession('practice')
    enemy = battle.enemies[0]
    hp = enemy.hp
    battle._apply_hit(battle.player, enemy, 1, False, False, False)
    assert enemy.hp == hp - 1


def test_training_uses_same_tile_projection_as_game(dungeon):
    pygame.init()
    screen = pygame.Surface((960, 600))
    zoom = load_settings('setting.yml')['dungeon']['zoom']
    world = DungeonRenderer(screen, zoom=zoom)
    demo = BattleRenderer(screen)
    assert (demo.config['tile_width'], demo.config['tile_height']) == (world.tile_width, world.tile_height)
    origin = demo.map_to_screen((0, 0))
    for point in ((1, 0), (0, 1), (1, 1)):
        world_origin = world.map_to_screen(0, 0, dungeon)
        world_point = world.map_to_screen(*point, dungeon)
        demo_point = demo.map_to_screen(point)
        assert tuple(a - b for a, b in zip(demo_point, origin)) == tuple(
            a - b for a, b in zip(world_point, world_origin))
