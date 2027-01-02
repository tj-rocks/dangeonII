"""実行: python main.py。ウィンドウを選択して矢印キーで操作。"""

from random import Random

import pygame

from game.system.gameplay.dungeon import Enemy, PatternDungeonGenerator
from game.system.gameplay.guild import migrate_legacy_promotion
from game.system.gameplay.player_state import PlayerState, PlayerStatusRules
from game.system.gameplay.dungeon.fixed_map import VILLAGE_PATH, build_fixed_map, load_fixed_map
from game.system.gameplay.dungeon.portal import PortalTravel
from game.system.gameplay.dungeon.journey import DungeonJourney
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.gameplay.dungeon.spawn import build_encounter, enemy_spawn_range, validate_spawn_settings
from game.system.gameplay.exploration import Exploration
from game.system.gameplay.light import LightField, LightSettings
from game.system.gameplay.npc import NpcActivity, NpcEvent, NpcSequence
from game.system.music import Music
from game.system.ui.dialogue import DialogueWindow
from game.system.ui.menu import Menu
from game.system.ui.guild_menu import GuildMenu
from game.system.ui.notification import Notification
from game.system.ui.transition import FadeTransition
from game.system.operate import BattleReactionOperate
from game.system.renderer import DungeonRenderer, MagicUI, MiniMapView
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


def _collect_items(dungeon, result, item_events, notification, music, now_ms, current_map_id, savedata=None):
    for item, position in zip((result.item, *result.additional_items), result.item_positions):
        if item.weapon is not None:
            player = item_events.player
            if len(player.weapon_instances) + sum(player.inventory.values()) >= item_events.capacity:
                dungeon.place(item, *position)
                notification.notify('インベントリがいっぱいです', now_ms)
                continue
            weapon_id = player.add_generated_weapon(item.weapon)
            try:
                if savedata is not None:
                    savedata.save_equipment(player)
            except (OSError, ValueError):
                player.discard_equipment('weapon', weapon_id)
                dungeon.place(item, *position)
                notification.notify('武器を保存できませんでした', now_ms)
                continue
            notification.notify(f"{item.weapon['name']}を取得しました", now_ms)
            music.sound('pickup')
            continue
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
    catalog = resolve_enemies(enemy_settings)
    defaults = load_settings('dungeons/tutorial_dungeon.yml')['defaults']
    enemy_ids, spawn = defaults['enemies'], defaults['spawn']
    configured = build_encounter(load_settings('enemy_common.yml'), spawn, enemy_ids, catalog)
    encounter = None if preview_walk else configured
    random = Random(world['generation']['seed'])
    chosen = random.choices(enemy_ids, weights=validate_spawn_settings(spawn, enemy_ids), k=spawn['initial_count'])
    enemies = [Enemy(catalog[enemy_id]['name'], enemy_id) for enemy_id in chosen]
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
        if ("destination_map" not in portal and "destination_dungeon" not in portal
                and portal_id != world["entrance_id"]):
            raise ValueError(f'行き先が未設定の入口: {portal_id}')
        portals[tuple(portal["position"])] = portal
    return dungeon, portals


def main(log_detail: int | None = None, debug_surfaces: bool = False, *, preview_walk: bool = False) -> None:
    settings = load_settings("setting.yml")
    peaceful_maps = settings['peaceful_maps']
    if (not isinstance(peaceful_maps, list)
            or any(not isinstance(map_id, str) or not map_id.isidentifier() for map_id in peaceful_maps)):
        raise ValueError('peaceful_mapsはマップIDの配列にしてください')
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
        instances = savedata.load_generated_weapons()
        for weapon_id, weapon in instances.items():
            if not isinstance(weapon, dict) or weapon.get('id') != weapon_id:
                raise ValueError('武器の個体IDが不正です')
            player_state.add_generated_weapon(weapon)
        saved_equipment = savedata.load_equipment()
        owned_equipment = savedata.load_owned_equipment()
        if owned_equipment is None:
            player_state.initialize_legacy_equipment(saved_equipment)
        else:
            player_state.set_owned_equipment(owned_equipment)
        if saved_equipment is not None:
            for slot, item_id in saved_equipment.items():
                player_state.equip(slot, item_id)
        saved_magic = savedata.load_magic(player_state)
        if saved_magic is not None:
            player_state.selected_magic = saved_magic['selected']
            player_state.magic_uses = dict(saved_magic['uses'])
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
            player_state.active_quest = migrate_legacy_promotion(saved_player.get('active_quest'))  # 旧セーブの昇格試験を討伐型へ
            player_state.guild_rank = saved_player.get('guild_rank', player_state.guild_rank)  # 旧セーブは初期ランク
            player_state.guild_points = saved_player.get('guild_points', player_state.guild_points)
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
            renderer.set_equipment(None if current_map_id in peaceful_maps else player_state.weapon_id,
                                   player_state.shield_id, player_state.staff_id,
                                   player_state.weapon_instances.get(player_state.weapon_id))
            if debug_surfaces:
                renderer.config["surface_debug"]["enabled"] = True
            return renderer

        portals = {}
        journey = None
        journey_explorations = {}

        def floor_battles():
            """今の階群と、戻れる親ダンジョン群の探索済み階の戦闘を重複なく返す。
            破棄済みの子ダンジョンは辞書ごと入れ替わるため数えない。"""
            groups = [journey_explorations, *(explorations for _, explorations, _ in portal_travel.dungeon_returns)]
            battles = []
            for group in groups:
                for e in group.values():
                    if e.battle is not None and all(e.battle is not known for known in battles):
                        battles.append(e.battle)
            return battles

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
        controls = BattleReactionOperate(exploration=False, lock_space=False, combat=encounter is not None)
        menu = Menu(player_state, controls)
        guild_menu = GuildMenu(player_state, controls,
                               lambda: savedata.save_player_state(player_state, current_map_id, dungeon.player_position))
        npc_methods = {'open_guild_menu': guild_menu.open}
        npc_sequence = NpcSequence(npc_methods)
        pygame.key.set_repeat()  # OSのキーリピートではなく押下状態で連続移動する
        renderer = create_renderer(controls)
        magic_ui = MagicUI(load_settings('renderer.yml'))
        light_settings = LightSettings()
        minimap_view = MiniMapView(load_settings('minimap.yml'))
        player_settings = load_settings('player.yml')
        duration = PlayerStatusRules(player_settings['status_rules']).walk_duration_ms(
            player_state, player_settings['walk']['duration_ms'])
        exploration = Exploration(dungeon, duration, encounter=encounter, player_state=player_state)
        battle = exploration.battle
        pending_portal = None
        pending_stair = False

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
                magic_effect_serial = exploration.magic.effect_serial
                magic_resolution_serial = exploration.magic.resolution_serial
                exploration.step(now_ms - previous_ms)
                if exploration.magic.effect_serial != magic_effect_serial:
                    try:
                        savedata.save_magic(player_state)
                    except (OSError, ValueError) as error:
                        logger.error1('魔法のセーブに失敗: %s', error)
                        notification.notify('魔法をセーブできませんでした', now_ms)
                elif (exploration.magic.resolution_serial != magic_resolution_serial
                      and exploration.magic.last_error):
                    notification.notify(exploration.magic.last_error, now_ms)
            previous_ms = now_ms
            controls.update_input_lock(now_ms, action_pending=battle is not None and battle.space_action_pending,
                                       step_pending=battle is not None and battle.fixed_step_pending)
            if battle is not None and controls.guard_held and not battle.guarding:
                battle.press_guard(allow_dodge=False)
            if battle is not None and (turn := controls.take_turn()) is not None:
                battle.face_player(turn)
            for event in pygame.event.get():
                if menu.active or guild_menu.active:
                    current_menu = guild_menu if guild_menu.active else menu
                    if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN
                            and event.key == controls.movement.settings.quit):
                        running = False
                        break
                    previous_equipment = (player_state.weapon_id, player_state.shield_id, player_state.staff_id, player_state.armor_id)
                    previous_hp = player_state.hp
                    previous_magic = dict(player_state.magic_uses)
                    previous_inventory = dict(player_state.inventory)
                    result = current_menu.handle_event(event)
                    if result != 'equipment_changed' and player_state.magic_uses != previous_magic:
                        try:
                            savedata.save_magic(player_state)
                        except (OSError, ValueError) as error:
                            player_state.magic_uses = previous_magic
                            player_state.inventory = previous_inventory
                            menu.message = '魔法の回復をセーブできませんでした'
                            logger.error1('魔法のセーブに失敗: %s', error)
                    if result == 'equipment_changed':
                        duration = PlayerStatusRules(player_settings['status_rules']).walk_duration_ms(
                            player_state, player_settings['walk']['duration_ms'])
                        try:
                            savedata.save_equipment(player_state)
                        except (OSError, ValueError) as error:
                            player_state.equip('weapon', previous_equipment[0])
                            player_state.equip('shield', previous_equipment[1])
                            player_state.equip('staff', previous_equipment[2])
                            player_state.equip('armor', previous_equipment[3])
                            player_state.hp = previous_hp
                            player_state.magic_uses = previous_magic
                            duration = PlayerStatusRules(player_settings['status_rules']).walk_duration_ms(
                                player_state, player_settings['walk']['duration_ms'])
                            menu.message = '装備を保存できませんでした'
                            logger.error1('装備のセーブに失敗: %s', error)
                        renderer.set_equipment(None if current_map_id in peaceful_maps else player_state.weapon_id,
                                               player_state.shield_id, player_state.staff_id,
                                               player_state.weapon_instances.get(player_state.weapon_id))
                        if battle is not None:
                            battle.sync_weapon()
                        exploration.magic.sync_equipment()
                        music.sound('confirm')
                    if result == 'weapon_discarded':
                        try:
                            savedata.save_equipment(player_state)
                            music.sound('confirm')
                        except (OSError, ValueError) as error:
                            menu.restore_discarded()
                            menu.message = '武器を捨てた結果を保存できませんでした'
                            logger.error1('武器の破棄のセーブに失敗: %s', error)
                    if result == 'close':
                        controls.release_keys('menu')
                        if current_menu is guild_menu and npc_sequence.active:
                            _advance_npc_sequence(npc_sequence, dialogue, controls, npc_methods)
                    elif result in ('select', 'confirm'):
                        music.sound(result)
                    if event.type in (pygame.KEYUP, pygame.WINDOWFOCUSLOST):
                        command = controls.track(event, now_ms=now_ms)
                        if battle is not None and command in ('guard_release', 'focus_lost'):
                            battle.release_guard(cancel_dodge=command == 'focus_lost')
                    continue
                if inn_transition.active:
                    command = controls.track(event, now_ms=now_ms)
                    if battle is not None and command in ('guard_release', 'focus_lost'):
                        battle.release_guard(cancel_dodge=command == 'focus_lost')
                    if command == 'quit':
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
                command = controls.track(event, now_ms=now_ms)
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
                if command == 'menu' and not dialogue.active and pending_portal is None and not pending_stair:
                    menu.open()
                    controls.restrict_keys('menu', (controls.menu_key, controls.movement.settings.quit))
                    music.sound('confirm')
                elif command == 'magic_next' and pending_portal is None and not pending_stair:
                    exploration.magic.select_next()
                    try:
                        savedata.save_magic(player_state)
                    except (OSError, ValueError) as error:
                        logger.error1('魔法の選択のセーブに失敗: %s', error)
                        notification.notify('魔法の選択をセーブできませんでした', now_ms)
                elif command == 'magic_cast' and pending_portal is None and not pending_stair:
                    if current_map_id in peaceful_maps:
                        notification.notify('ここでは魔法を使えません', now_ms)
                    elif renderer.move_animation.is_active(now_ms):
                        notification.notify('移動中は魔法を使えません', now_ms)
                    else:
                        facing = (battle.player.direction if battle is not None else
                                  renderer.move_animation.direction or (1, 0))
                        if not exploration.magic.cast(facing, battle) and exploration.magic.last_error:
                            notification.notify(exploration.magic.last_error, now_ms)
                elif isinstance(command, tuple) and command[0] == 'step':
                    if exploration.move(command[1], now_ms, keep_facing=True) is not None:
                        controls.lock_step_until_landing()
                elif command == 'react' and battle is None and pending_portal is None and not pending_stair:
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
                        battle.press_attack()
                    elif command == 'guard':
                        battle.press_guard()
                    elif command == 'guard_release':
                        battle.release_guard()
                    elif command == 'attack':
                        battle.press_attack()
                    elif command == 'attack_release':
                        battle.release_attack(controls.attack_tap_ms)
                    elif command == 'focus_lost':
                        battle.cancel_attack_input()
                        battle.release_guard(cancel_dodge=True)
            if not running:
                break
            if pending_stair and not renderer.move_animation.is_active(now_ms):
                exploration.magic.cancel()
                if journey.current is not None:
                    journey_explorations[journey.current] = exploration
                destination = journey.use_stair()
                if destination.to_origin:
                    parent = portal_travel.leave_dungeon()
                    if parent is not None:
                        journey, journey_explorations, return_position = parent
                        floor = journey.floor(journey.current)
                        dungeon, portals, current_map_id = floor.dungeon, floor.portals or {}, None
                        dungeon.place(journey.player, *return_position)
                        encounter = floor.encounter
                        exploration = journey_explorations[journey.current]
                    else:
                        village_map, village_position = portal_travel.previous
                        dungeon, portals = _load_fixed_area(village_map, world, arrival_position=village_position,
                                                           collected_items=player_state.collected_items)
                        current_map_id, encounter, journey = village_map, None, None
                        journey_explorations.clear()
                        savedata.save_player_state(player_state, current_map_id, dungeon.player_position)
                        savedata.leave_dungeon()
                        exploration = Exploration(dungeon, duration, encounter=None, player_state=player_state,
                                                  reserved_cells=set(portals))
                else:
                    floor = journey.floor(journey.current)
                    dungeon, portals, current_map_id = destination.dungeon, floor.portals or {}, None
                    encounter = floor.encounter
                    exploration = journey_explorations.get(journey.current)
                    if exploration is None:
                        exploration = Exploration(dungeon, duration, encounter=encounter,
                                                  depth=journey.current - 1, player_state=player_state,
                                                  reserved_cells=set(floor.stairs) | set(portals),
                                                  floor_battles=floor_battles)
                        journey_explorations[journey.current] = exploration
                    savedata.enter_dungeon()
                battle = exploration.battle
                armed = encounter is not None
                controls = BattleReactionOperate(exploration=armed, lock_space=armed, combat=armed)
                menu.controls = guild_menu.controls = controls
                renderer = create_renderer(controls)
                if journey is not None and journey.floor(journey.current).textures is not None:
                    floor = journey.floor(journey.current)
                    renderer.set_dungeon_textures(floor.textures, playback=floor.texture_playback)
                music.bgm(dungeon.bgm)
                pending_stair = False
                now_ms = previous_ms = pygame.time.get_ticks()
                npcs = npc_activity(dungeon, portals, now_ms)
            if pending_portal is not None and not renderer.move_animation.is_active(now_ms):
                exploration.magic.cancel()
                destination = pending_portal.get("destination_map")
                destination_dungeon = pending_portal.get('destination_dungeon')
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
                    dungeon_id = destination_dungeon if destination_dungeon is not None else world['definition']
                    definition = load_settings(f'dungeons/{dungeon_id}.yml')
                    next_journey = DungeonJourney(dungeon_id, definition.get('fixed_floors', {}),
                                                  world['player']['name'], world['generation']['seed'])
                    destination_floor = next_journey.enter()
                    if journey is not None:
                        journey_explorations[journey.current] = exploration
                        portal_travel.enter_dungeon(journey, journey_explorations, pending_portal['return_position'])
                        dungeon.remove_actor(journey.player)
                        journey_explorations = {}
                    else:
                        portal_travel.remember(current_map_id, pending_portal['return_position'])
                    journey = next_journey
                    dungeon, portals = destination_floor.dungeon, {}
                    encounter = journey.floor(journey.current).encounter
                    current_map_id = None
                exploration = Exploration(dungeon, duration, encounter=encounter, player_state=player_state,
                                          reserved_cells=(set(journey.floor(journey.current).stairs) | set(portals)) if journey else set(portals),
                                          floor_battles=floor_battles if journey else None)
                if journey is not None:
                    journey_explorations[journey.current] = exploration
                battle = exploration.battle
                if destination is None:
                    savedata.enter_dungeon()
                    logger.info1("村の入口からダンジョンへ移動: %s", world["entrance_id"])
                armed = encounter is not None
                controls = BattleReactionOperate(exploration=armed, lock_space=armed, combat=armed)
                menu.controls = controls
                guild_menu.controls = controls
                renderer = create_renderer(controls)
                if journey is not None and journey.floor(journey.current).textures is not None:
                    floor = journey.floor(journey.current)
                    renderer.set_dungeon_textures(floor.textures, playback=floor.texture_playback)
                music.bgm(dungeon.bgm)
                pending_portal = None
                now_ms = previous_ms = pygame.time.get_ticks()
                npcs = npc_activity(dungeon, portals, now_ms)
            direction = controls.held_direction
            if direction is not None and pending_portal is None and not pending_stair:
                result = exploration.move(direction, now_ms)
                if result is not None and not result.moved:
                    renderer.move_animation.face(direction)
            moved = exploration.take_move(now_ms)
            if moved is not None:
                before, result = moved
                after = dungeon.player_position
                _collect_items(dungeon, result, menu.item_events, notification, music, now_ms, current_map_id, savedata)
                battle_move = battle is not None and battle.player.move_result is result
                renderer.move_animation.duration_ms = (
                    battle.player.move_duration if battle_move else duration
                )
                facing = battle.player.direction if battle_move and battle.player.move_keeps_facing else None
                renderer.move_animation.start(before, after, now_ms, dungeon.floor_height(*before),
                                              dungeon.floor_height(*after), facing=facing)
                pending_portal = portals.get(after)
                pending_stair = journey is not None and journey.stair_at(journey.current, after) is not None
                if result.level_stair is not None:
                    logger.info1("階層移動階段に到達: %s", after)
            if not dialogue.active and not menu.active and not guild_menu.active:
                for npc_id, start, end in npcs.step(now_ms):
                    renderer.start_npc_move(npc_id, start, end, now_ms, dungeon, npcs.step_duration_ms)
            if battle is not None:
                music.battle_sounds(battle)
            light = LightField(light_settings, player_state.light_source_id,
                               tile_width=renderer.tile_width, tile_height=renderer.tile_height)
            revealed = exploration.magic.floor_revealed
            if journey is not None:
                exploration.memory.observe(dungeon, light, revealed)
            renderer.draw(dungeon, now_ms, battle=battle, portals=portals, battle_key=pygame.key.name(controls.reaction_key),
                          attack_key=pygame.key.name(controls.attack_key) if controls.attack_key is not None else None,
                          step_keys=tuple(pygame.key.name(key) for key in controls.step_keys),
                          player_health=(player_state.hp, player_state.max_hp), player_gold=player_state.gold,
                          menu_key=pygame.key.name(controls.menu_key),
                          light=light if dungeon.dark and not revealed else None)
            magic_ui.draw_exploration(screen, renderer, dungeon, exploration.magic)
            if journey is not None:
                minimap_view.draw(screen, exploration.memory, dungeon)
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
