"""実行: python main.py。ウィンドウを選択して矢印キーで操作。"""

import pygame

from game.system.gameplay.dungeon import PatternDungeonGenerator
from game.system.gameplay.dungeon.spawn import enemy_spawn_limit, enemy_spawn_range
from game.system.gameplay.exploration import Exploration
from game.system.operate import BattleReactionOperate
from game.system.renderer import DungeonRenderer
from game.system.logs.tracing import begin_trace_frame, configure_logging, logger
from game.system.configuration import load_settings
from game.save import SaveData


def main(log_detail: int | None = None, debug_surfaces: bool = False, *, preview_walk: bool = False) -> None:
    settings = load_settings("setting.yml")
    configure_logging(settings["logging"]["detail"] if log_detail is None else log_detail)
    pygame.init()
    try:
        window = settings["window"]
        screen = pygame.display.set_mode((window["width"], window["height"]))
        pygame.display.set_caption(window["title"])
        clock = pygame.time.Clock()

        world = settings["dungeon"]
        enemy_settings = load_settings("enemies.yml")
        encounter = None if preview_walk else enemy_settings["encounter"]
        depth = 0
        enemies = [enemy["name"] for enemy in enemy_settings["initial"]]
        if encounter is not None and encounter.get("respawn") is not None:
            enemies = enemies[:enemy_spawn_limit(encounter["respawn"], depth)]
        generator = PatternDungeonGenerator(world, load_settings("dungeon_patterns.yml"))
        logger.info1("ダンジョンパターン: %s (%s)", world["pattern"], generator.pattern["name"])
        dungeon = generator.generate()
        generator.populate(dungeon, world["player"]["name"],
                           [item["name"] for item in world["items"]],
                           enemies,
                           enemy_distance=enemy_spawn_range(encounter) if encounter is not None else None)
        savedata = SaveData()
        savedata.enter_dungeon()
        controls = BattleReactionOperate(exploration=not preview_walk, lock_space=not preview_walk)
        pygame.key.set_repeat()  # OSのキーリピートではなく押下状態で連続移動する
        renderer = DungeonRenderer(screen, controls.movement.settings, preview_walk=preview_walk,
                                   appearance=savedata.load_character(), armed=not preview_walk,
                                   zoom=world["zoom"])
        walk = load_settings('player.yml')['walk']
        duration = walk['preview_duration_ms' if preview_walk else 'duration_ms']
        exploration = Exploration(dungeon, duration, encounter=encounter, depth=depth)
        battle = exploration.battle
        if debug_surfaces:
            renderer.config["surface_debug"]["enabled"] = True
        logger.info3("現在座標: %s", dungeon.player_position)

        running = True
        previous_ms = pygame.time.get_ticks()
        while running:
            begin_trace_frame()
            now_ms = pygame.time.get_ticks()
            exploration.step(now_ms - previous_ms)
            previous_ms = now_ms
            controls.update_input_lock(now_ms, action_pending=battle is not None and battle.space_action_pending,
                                       step_pending=battle is not None and battle.fixed_step_pending)
            if battle is not None and (turn := controls.take_turn()) is not None:
                battle.face_player(turn)
            for event in pygame.event.get():
                command = controls.track(event, now_ms=now_ms)
                if battle is not None and (turn := controls.take_turn()) is not None:
                    battle.face_player(turn)
                if command == 'quit':
                    running = False
                    break
                if isinstance(command, tuple) and command[0] == 'step':
                    if exploration.move(command[1], now_ms, keep_facing=True) is not None:
                        controls.lock_step_until_landing()
                elif battle is not None:
                    if command == 'react':
                        battle.press_space(input_ms=now_ms)
                    elif command == 'attack':
                        battle.press_attack()
                    elif command == 'attack_release':
                        battle.release_attack(controls.attack_tap_ms)
                    elif command == 'focus_lost':
                        battle.cancel_attack_input()
            if not running:
                break
            direction = controls.held_direction
            if direction is not None:
                exploration.move(direction, now_ms)
            moved = exploration.take_move(now_ms)
            if moved is not None:
                before, result = moved
                after = dungeon.player_position
                battle_move = battle is not None and battle.player.move_result is result
                renderer.move_animation.duration_ms = (
                    battle.player.move_duration if battle_move else duration
                )
                facing = battle.player.direction if battle_move and battle.player.move_keeps_facing else None
                renderer.move_animation.start(before, after, now_ms, dungeon.floor_height(*before),
                                              dungeon.floor_height(*after), facing=facing)
                if result.level_stair is not None:
                    logger.info1("階層移動階段に到達: %s", after)
            renderer.draw(dungeon, now_ms, battle=battle, battle_key=pygame.key.name(controls.reaction_key),
                          attack_key=pygame.key.name(controls.attack_key) if controls.attack_key is not None else None,
                          step_keys=tuple(pygame.key.name(key) for key in controls.step_keys))
            pygame.display.flip()
            clock.tick(window["fps"])
    finally:
        pygame.quit()
