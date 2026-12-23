"""実行: python main.py。ウィンドウを選択して矢印キーで操作。"""

import pygame

from game.system.gameplay.dungeon import Enemy, PatternDungeonGenerator
from game.system.gameplay.player_state import PlayerState, PlayerStatusRules
from game.system.gameplay.dungeon.fixed_map import VILLAGE_PATH, build_fixed_map, load_fixed_map
from game.system.gameplay.dungeon.portal import PortalTravel
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.dungeon.spawn import enemy_spawn_limit, enemy_spawn_range
from game.system.gameplay.exploration import Exploration
from game.system.gameplay.npc import NpcActivity, NpcEvent, NpcSequence
from game.system.music import Music
from game.system.ui.dialogue import DialogueWindow
from game.system.ui.menu import Menu
from game.system.ui.guild_menu import GuildMenu
from game.system.ui.notification import Notification
from game.system.ui.transition import FadeTransition
from game.system.operate import BattleReactionOperate
from game.system.renderer import DungeonRenderer
from game.system.texture_export import refresh_map_sprites
from game.system.logs.tracing import begin_trace_frame, configure_logging, logger
from game.system.configuration import load_settings
from game.save import SaveData


def _advance_npc_sequence(sequence, dialogue, controls, methods):
    """NPCの次の台詞または登録済みの画面を開始する。"""
    step = sequence.next_step()
    if step is None:
        return
    kind, value = step
    if kind == 'dialogue':
        dialogue.open(sequence.name, [value])
        controls.restrict_keys('dialogue', (controls.reaction_key, controls.movement.settings.quit))
    elif kind == 'choices':
        dialogue.open(sequence.name, [value['dialogue']], value['options'])
        controls.restrict_keys('dialogue', (controls.reaction_key, controls.movement.settings.quit))
    else:
        methods[value]()
        controls.restrict_keys('menu', (controls.menu_key, controls.movement.settings.quit))


def _collect_items(dungeon, result, item_events, notification, music, now_ms, current_map_id):
    for item, position in zip((result.item, *result.additional_items), result.item_positions):
        if item.name not in item_events.definitions:
            dungeon.place(item, *position)
            continue
        definition = item_events.definitions[item.name]
        acquired, message = item_events.acquire(item.name)
        notification.notify(message, now_ms, photo=definition['photo'] if acquired else None)
        if not acquired:
            dungeon.place(item, *position)
        else:
            music.sound('pickup')
            if item.placement_id is not None and current_map_id is not None:
                item_events.player.collected_items.add(f'{current_map_id}:{item.placement_id}')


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
    item_names = []
    for item in world['items']:
        if type(item['count']) is not int or item['count'] < 0:
            raise ValueError('アイテム配置数は0以上の整数にしてください')
        item_names.extend([item['name']] * item['count'])
    generator.populate(dungeon, world["player"]["name"],
                       item_names, enemies,
                       enemy_distance=enemy_spawn_range(encounter) if encounter is not None else None)
    return dungeon, encounter


def _load_fixed_area(map_id, world, *, arrival_portal=None, arrival_position=None, collected_items=()):
    data = load_fixed_map(VILLAGE_PATH.with_name(f"{map_id}.yml"))
    if arrival_position is not None:
        data = {**data, "player_start": list(arrival_position)}
    elif arrival_portal is not None:
        portal = data["portals"].get(arrival_portal)
        if portal is None:
            logger.warn1("帰還先の入口が見つからないため開始地点へ移動: %s/%s", map_id, arrival_portal)
        else:
            data = {**data, "player_start": portal["return_position"]}
    if collected_items and 'items' in data:
        data = {**data, 'items': {key: value for key, value in data['items'].items()
                                  if f'{map_id}:{key}' not in collected_items}}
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
    pygame.mixer.pre_init(buffer=load_settings('music.yml')['audio']['buffer_samples'])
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
        player_growth = savedata.load_player_growth()
        npc_settings = load_settings('npcs.yml')
        npc_appearances = {npc_id: profile['appearance'] for npc_id, profile in npc_settings['npcs'].items()
                           if 'appearance' in profile}
        npc_appearances.update(savedata.load_npcs())
        dialogue = DialogueWindow(load_settings('dialogue.yml'))
        notification = Notification(load_settings('notification.yml'))
        player_state = PlayerState.create(player_growth)
        npc_events = NpcEvent(player_state)
        inn_transition = FadeTransition(npc_settings['inn_transition'])
        inn_sound = None
        saved_player = None if preview_walk else savedata.load_player_state()
        if saved_player is not None:
            if saved_player['hp'] > player_state.max_hp:
                raise ValueError('セーブされたHPが最大HPを超えています')
            player_state.hp = saved_player['hp']
            player_state.gold = saved_player['gold']
            player_state.inventory = dict(saved_player.get('inventory', {}))
            player_state.collected_items = set(saved_player.get('collected_items', []))
            player_state.active_quest = saved_player.get('active_quest')
        saved_equipment = savedata.load_equipment()
        if saved_equipment is not None:
            for slot, item_id in saved_equipment.items():
                player_state.equip(slot, item_id)

        def npc_activity(dungeon, portals, now_ms):
            reserved = set(portals)
            reserved.update(tuple(portal['return_position']) for portal in portals.values())
            reserved.add(dungeon.player_position)
            return NpcActivity(dungeon, npc_settings, reserved, now_ms)

        def create_renderer(controls):
            renderer = DungeonRenderer(screen, controls.movement.settings, preview_walk=preview_walk,
                                       appearance=appearance, armed=bool(player_state.weapon_id or player_state.shield_id), zoom=world["zoom"],
                                       npc_appearances=npc_appearances)
            renderer.game_progress = savedata.load_game_progress()
            renderer.set_equipment(player_state.weapon_id, player_state.shield_id)
            if debug_surfaces:
                renderer.config["surface_debug"]["enabled"] = True
            return renderer

        portals = {}
        current_map_id = saved_player['map'] if saved_player is not None else settings["start_map"]
        portal_travel = PortalTravel()
        if preview_walk:
            dungeon, encounter = _generate_dungeon(world, preview_walk=True)
            savedata.enter_dungeon()
        else:
            dungeon, portals = _load_fixed_area(
                current_map_id, world, arrival_position=saved_player['position'] if saved_player else None,
                collected_items=player_state.collected_items)
            encounter = None
            music.bgm(dungeon.bgm)
        controls = BattleReactionOperate(exploration=False, lock_space=False)
        menu = Menu(player_state, controls)
        guild_menu = GuildMenu(player_state, controls,
                               lambda: savedata.save_player_state(player_state, current_map_id, dungeon.player_position))
        npc_methods = {'open_guild_menu': guild_menu.open}
        npc_sequence = NpcSequence(npc_methods)
        pygame.key.set_repeat()  # OSのキーリピートではなく押下状態で連続移動する
        renderer = create_renderer(controls)
        player_settings = load_settings('player.yml')
        duration = PlayerStatusRules(player_settings['status_rules']).walk_duration_ms(
            player_state, player_settings['walk']['duration_ms'])
        exploration = Exploration(dungeon, duration, encounter=encounter, player_state=player_state)
        battle = exploration.battle
        pending_portal = None

        running = True
        previous_ms = pygame.time.get_ticks()
        npcs = npc_activity(dungeon, portals, previous_ms)
        while running:
            begin_trace_frame()
            now_ms = pygame.time.get_ticks()
            if inn_transition.update(now_ms):
                if inn_sound is not None:
                    inn_sound.stop()
                    inn_sound = None
                if pygame.mixer.get_init():
                    pygame.mixer.music.unpause()
                controls.release_keys('inn_transition')
            if not inn_transition.active and not menu.active and not guild_menu.active:
                exploration.step(now_ms - previous_ms)
            previous_ms = now_ms
            controls.update_input_lock(now_ms, action_pending=battle is not None and battle.space_action_pending,
                                       step_pending=battle is not None and battle.fixed_step_pending)
            if battle is not None and (turn := controls.take_turn()) is not None:
                battle.face_player(turn)
            for event in pygame.event.get():
                if menu.active or guild_menu.active:
                    current_menu = guild_menu if guild_menu.active else menu
                    if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN
                            and event.key == controls.movement.settings.quit):
                        running = False
                        break
                    previous_equipment = (player_state.weapon_id, player_state.shield_id)
                    result = current_menu.handle_event(event)
                    if result == 'equipment_changed':
                        try:
                            savedata.save_equipment(player_state)
                        except (OSError, ValueError) as error:
                            player_state.equip('weapon', previous_equipment[0])
                            player_state.equip('shield', previous_equipment[1])
                            menu.message = '装備を保存できませんでした'
                            logger.error1('装備のセーブに失敗: %s', error)
                        renderer.set_equipment(player_state.weapon_id, player_state.shield_id)
                        music.sound('confirm')
                    if result == 'close':
                        controls.release_keys('menu')
                        if current_menu is guild_menu and npc_sequence.active:
                            _advance_npc_sequence(npc_sequence, dialogue, controls, npc_methods)
                    elif result in ('select', 'confirm'):
                        music.sound(result)
                    if event.type in (pygame.KEYUP, pygame.WINDOWFOCUSLOST):
                        controls.track(event, now_ms=now_ms)
                    continue
                if inn_transition.active:
                    if controls.track(event, now_ms=now_ms) == 'quit':
                        running = False
                        break
                    continue
                if dialogue.active and event.type == pygame.KEYDOWN and not getattr(event, 'repeat', False):
                    if event.key in (controls.movement.settings.move_up, controls.movement.settings.move_left):
                        if dialogue.choosing:
                            dialogue.select(-1)
                            music.sound('select')
                        continue
                    if event.key in (controls.movement.settings.move_down, controls.movement.settings.move_right):
                        if dialogue.choosing:
                            dialogue.select(1)
                            music.sound('select')
                        continue
                step_facing = (battle.player.direction
                               if battle is not None and battle.directional_step_available else None)
                command = controls.track(event, now_ms=now_ms, step_facing=step_facing)
                if battle is not None and (turn := controls.take_turn()) is not None:
                    battle.face_player(turn)
                if command == 'quit':
                    running = False
                    break
                if dialogue.active:
                    if command == 'react':
                        music.sound('confirm')
                        result = dialogue.advance()
                        if isinstance(result, dict):
                            before_hp, before_gold = player_state.hp, player_state.gold
                            outcome = npc_events.execute(result)
                            if outcome.stayed:
                                dialogue.draw(screen, status=npc_settings['inn_transition']['saving_message'])
                                pygame.display.flip()
                                try:
                                    savedata.save_player_state(player_state, current_map_id, dungeon.player_position)
                                except (OSError, ValueError) as error:
                                    player_state.hp, player_state.gold = before_hp, before_gold
                                    logger.error1('宿泊のセーブに失敗: %s', error)
                                    dialogue.open(dialogue.name, ['セーブできなかったよ。もう一度試してね。'])
                                    continue
                                if pygame.mixer.get_init():
                                    pygame.mixer.music.pause()
                                inn_sound = music.sound('inn')
                                now_ms = pygame.time.get_ticks()
                                inn_transition.start(now_ms)
                                controls.restrict_keys('inn_transition', (controls.movement.settings.quit,))
                            dialogue.open(dialogue.name, outcome.lines)
                        elif not result:
                            controls.release_keys('dialogue')
                            if npc_sequence.active:
                                _advance_npc_sequence(npc_sequence, dialogue, controls, npc_methods)
                    continue
                if command == 'menu' and not dialogue.active and pending_portal is None:
                    menu.open()
                    controls.restrict_keys('menu', (controls.menu_key, controls.movement.settings.quit))
                    music.sound('confirm')
                elif isinstance(command, tuple) and command[0] == 'step':
                    if exploration.move(command[1], now_ms, keep_facing=True) is not None:
                        controls.lock_step_until_landing()
                elif command == 'react' and battle is None and pending_portal is None:
                    target = npcs.interact(now_ms, renderer.move_animation.direction)
                    if target is not None:
                        renderer.face_npc(*target)
                        profile = npc_settings['npcs'].get(target[0], {})
                        if 'sequence' in profile:
                            npc_sequence.start(profile['name'], profile['sequence'])
                            _advance_npc_sequence(npc_sequence, dialogue, controls, npc_methods)
                        elif profile.get('dialogue'):
                            dialogue.open(profile['name'], profile['dialogue'], profile.get('choices', ()))
                            controls.restrict_keys('dialogue', (controls.reaction_key, controls.movement.settings.quit))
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
                    returning_from_dungeon = current_map_id is None
                    arrival_position = portal_travel.arrival_position(destination)
                    portal_travel.remember(current_map_id, dungeon.player_position)
                    dungeon, portals = _load_fixed_area(
                        destination, world, arrival_portal=pending_portal.get("destination_portal"),
                        arrival_position=arrival_position, collected_items=player_state.collected_items)
                    current_map_id = destination
                    encounter = None
                    if returning_from_dungeon and player_state.active_quest is not None:
                        try:
                            savedata.save_player_state(player_state, current_map_id, dungeon.player_position)
                        except (OSError, ValueError) as error:
                            logger.error1('依頼進捗のセーブに失敗: %s', error)
                            notification.notify('依頼進捗をセーブできませんでした', now_ms)
                    logger.info1("固定マップへ移動: %s", destination)
                else:
                    portal_travel.remember(current_map_id, dungeon.player_position)
                    dungeon, encounter = _generate_dungeon(world, preview_walk=False)
                    portals = portal_travel.dungeon_exit(dungeon.player_position)
                    current_map_id = None
                exploration = Exploration(dungeon, duration, encounter=encounter, player_state=player_state,
                                          reserved_cells=set(portals))
                battle = exploration.battle
                if destination is None:
                    savedata.enter_dungeon()
                    logger.info1("村の入口からダンジョンへ移動: %s", world["entrance_id"])
                armed = encounter is not None
                controls = BattleReactionOperate(exploration=armed, lock_space=armed)
                menu.controls = controls
                guild_menu.controls = controls
                renderer = create_renderer(controls)
                music.bgm(dungeon.bgm)
                pending_portal = None
                now_ms = previous_ms = pygame.time.get_ticks()
                npcs = npc_activity(dungeon, portals, now_ms)
            direction = controls.held_direction
            if direction is not None and pending_portal is None:
                result = exploration.move(direction, now_ms)
                if result is not None and not result.moved:
                    renderer.move_animation.face(direction)
            moved = exploration.take_move(now_ms)
            if moved is not None:
                before, result = moved
                after = dungeon.player_position
                _collect_items(dungeon, result, menu.item_events, notification, music, now_ms, current_map_id)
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
            if not dialogue.active and not menu.active and not guild_menu.active:
                for npc_id, start, end in npcs.step(now_ms):
                    renderer.start_npc_move(npc_id, start, end, now_ms, dungeon, npcs.step_duration_ms)
            if battle is not None:
                music.battle_sounds(battle)
            renderer.draw(dungeon, now_ms, battle=battle, portals=portals, battle_key=pygame.key.name(controls.reaction_key),
                          attack_key=pygame.key.name(controls.attack_key) if controls.attack_key is not None else None,
                          step_keys=tuple(pygame.key.name(key) for key in controls.step_keys),
                          player_health=(player_state.hp, player_state.max_hp), player_gold=player_state.gold,
                          menu_key=pygame.key.name(controls.menu_key))
            menu.draw(screen)
            guild_menu.draw(screen)
            if inn_transition.active:
                inn_transition.draw(screen, now_ms)
                dialogue.draw(screen, status=npc_settings['inn_transition']['saving_message'])
            else:
                dialogue.draw(screen)
            notification.draw(screen, now_ms)
            pygame.display.flip()
            clock.tick(window["fps"])
    finally:
        pygame.quit()
