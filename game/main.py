"""実行: python main.py。ウィンドウを選択して矢印キーで操作。"""

import pygame

from game.system.gameplay.dungeon import Enemy, PatternDungeonGenerator
from game.system.gameplay.dungeon.fixed_map import VILLAGE_PATH, build_fixed_map, load_fixed_map
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.dungeon.spawn import enemy_spawn_limit, enemy_spawn_range
from game.system.gameplay.exploration import Exploration
from game.system.music import Music
from game.system.operate import BattleReactionOperate
from game.system.renderer import DungeonRenderer
from game.system.texture_export import refresh_map_sprites
from game.system.logs.tracing import begin_trace_frame, configure_logging, logger
from game.system.configuration import load_settings
from game.save import SaveData


def _generate_dungeon(world, *, preview_walk: bool):
    enemy_settings = load_settings("enemies.yml")
    encounter = None if preview_walk else enemy_settings["encounter"]
    catalog = resolve_enemies(enemy_settings)
    enemies = [Enemy(catalog[entry["id"]]["name"], entry["id"]) for entry in enemy_settings["initial"]]
    if encounter is not None and encounter.get("respawn") is not None:
        enemies = enemies[:enemy_spawn_limit(encounter["respawn"], 0)]
    generator = PatternDungeonGenerator(world, load_settings("dungeon_patterns.yml"))
    logger.info1("ダンジョンパターン: %s (%s)", world["pattern"], generator.pattern["name"])
    dungeon = generator.generate()
    generator.populate(dungeon, world["player"]["name"],
                       [item["name"] for item in world["items"]], enemies,
                       enemy_distance=enemy_spawn_range(encounter) if encounter is not None else None)
    return dungeon, encounter


def _load_fixed_area(map_id, world, *, arrival_portal=None, arrival_position=None):
    data = load_fixed_map(VILLAGE_PATH.with_name(f"{map_id}.yml"))
    if arrival_position is not None:
        data = {**data, "player_start": list(arrival_position)}
    elif arrival_portal is not None:
        portal = data["portals"].get(arrival_portal)
        if portal is None:
            logger.warn1("帰還先の入口が見つからないため開始地点へ移動: %s/%s", map_id, arrival_portal)
        else:
            data = {**data, "player_start": portal["return_position"]}
    dungeon = build_fixed_map(data, world["player"]["name"])
    portals = {}
    for portal_id, portal in data["portals"].items():
        if "destination_map" not in portal and portal_id != world["entrance_id"]:
            raise ValueError(f'行き先が未設定の入口: {portal_id}')
        portals[tuple(portal["position"])] = portal
    return dungeon, portals


def main(log_detail: int | None = None, debug_surfaces: bool = False, *, preview_walk: bool = False) -> None:
    settings = load_settings("setting.yml")
    configure_logging(settings["logging"]["detail"] if log_detail is None else log_detail)
    for error in refresh_map_sprites():
        logger.warn1("素材の自動書き出し: %s", error)
    pygame.init()
    try:
        music = Music()
        window = settings["window"]
        screen = pygame.display.set_mode((window["width"], window["height"]))
        pygame.display.set_caption(window["title"])
        clock = pygame.time.Clock()

        world = settings["dungeon"]
        savedata = SaveData()
        appearance = savedata.load_character()
        def create_renderer(controls, *, armed):
            renderer = DungeonRenderer(screen, controls.movement.settings, preview_walk=preview_walk,
                                       appearance=appearance, armed=armed, zoom=world["zoom"])
            if debug_surfaces:
                renderer.config["surface_debug"]["enabled"] = True
            return renderer

        portals = {}
        current_map_id = settings["start_map"]
        previous_portal = None
        if preview_walk:
            dungeon, encounter = _generate_dungeon(world, preview_walk=True)
            savedata.enter_dungeon()
        else:
            dungeon, portals = _load_fixed_area(current_map_id, world)
            encounter = None
            music.bgm(current_map_id)
        controls = BattleReactionOperate(exploration=False, lock_space=False)
        pygame.key.set_repeat()  # OSのキーリピートではなく押下状態で連続移動する
        renderer = create_renderer(controls, armed=False)
        walk = load_settings('player.yml')['walk']
        duration = walk['preview_duration_ms' if preview_walk else 'duration_ms']
        exploration = Exploration(dungeon, duration, encounter=encounter)
        battle = exploration.battle
        pending_portal = None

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
            if pending_portal is not None and not renderer.move_animation.is_active(now_ms):
                destination = pending_portal.get("destination_map")
                if destination is not None:
                    arrival_position = None
                    if previous_portal is not None and destination == previous_portal[0]:
                        arrival_position = previous_portal[1]
                    previous_portal = current_map_id, dungeon.player_position
                    dungeon, portals = _load_fixed_area(
                        destination, world, arrival_portal=pending_portal.get("destination_portal"),
                        arrival_position=arrival_position)
                    current_map_id = destination
                    encounter = None
                    logger.info1("固定マップへ移動: %s", destination)
                else:
                    dungeon, encounter = _generate_dungeon(world, preview_walk=False)
                    portals = {}
                exploration = Exploration(dungeon, duration, encounter=encounter)
                battle = exploration.battle
                if destination is None:
                    savedata.enter_dungeon()
                    logger.info1("村の入口からダンジョンへ移動: %s", world["entrance_id"])
                armed = encounter is not None
                controls = BattleReactionOperate(exploration=armed, lock_space=armed)
                renderer = create_renderer(controls, armed=armed)
                music.bgm(destination)
                pending_portal = None
                now_ms = previous_ms = pygame.time.get_ticks()
            direction = controls.held_direction
            if direction is not None and pending_portal is None:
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
                pending_portal = portals.get(after)
                if result.level_stair is not None:
                    logger.info1("階層移動階段に到達: %s", after)
            renderer.draw(dungeon, now_ms, battle=battle, portals=portals, battle_key=pygame.key.name(controls.reaction_key),
                          attack_key=pygame.key.name(controls.attack_key) if controls.attack_key is not None else None,
                          step_keys=tuple(pygame.key.name(key) for key in controls.step_keys))
            pygame.display.flip()
            clock.tick(window["fps"])
    finally:
        pygame.quit()
