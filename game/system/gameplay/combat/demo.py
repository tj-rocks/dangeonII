"""マス移動と、キャラごとに独立した攻撃フェーズを試す。"""
from math import isfinite

from game.system.configuration import load_settings


def run_combat_demo(log_detail: int | None = None) -> None:
    """敵1体と戦い、生成装備を試す。保存データは変更しない。"""
    import pygame
    from game.system.gameplay.combat.battle import BattleSession
    from game.system.gameplay.player_state import PlayerState
    from game.system.gameplay.magic import MagicSystem
    from game.system.gameplay.combat.equipment_debug import BattleEquipmentDebug
    from game.save import SaveData
    from game.system.operate import BattleReactionOperate
    from game.system.renderer import BattleRenderer, MagicUI
    from game.system.music import Music
    from game.system.logs.tracing import begin_trace_frame, configure_logging

    settings = load_settings('setting.yml')
    playback = settings['battle_playtest']
    speeds = playback['speeds']
    if (not speeds or any(type(speed) not in (int, float) or not isfinite(speed) or speed <= 0 for speed in speeds)
            or speeds != sorted(set(speeds)) or playback['initial_speed'] not in speeds):
        raise ValueError('battle_playtestのspeedsは正の倍率を昇順で指定し、initial_speedはその中から選んでください')
    speed_index = speeds.index(playback['initial_speed'])
    configure_logging(settings['logging']['detail'] if log_detail is None else log_detail)
    pygame.mixer.pre_init(buffer=load_settings('music.yml')['audio']['buffer_samples'])
    pygame.init()
    try:
        window = settings['window']
        screen = pygame.display.set_mode((window['width'], window['height']))
        pygame.display.set_caption('Battle playtest')
        magic_ui = MagicUI(load_settings('renderer.yml'))
        music = Music()
        def new_session(state=None, *, training=True):
            if state is None:
                state = PlayerState.create()
                savedata = SaveData()
                for weapon in savedata.load_generated_weapons().values():
                    state.add_generated_weapon(weapon)
                equipment = savedata.load_equipment()
                owned = savedata.load_owned_equipment()
                if owned is None:
                    state.initialize_legacy_equipment(equipment)
                else:
                    state.set_owned_equipment(owned)
                if equipment is not None:
                    for slot, item_id in equipment.items():
                        state.equip(slot, item_id)
            else:
                state.hp = state.max_hp
            session = BattleSession(playback['scene'], player_state=state, training=training)
            magic = MagicSystem(session.world, state)
            session.magic = magic
            return session, magic

        battle, magic = new_session()
        renderer = BattleRenderer(screen, battle.player.state)
        equipment_debug = BattleEquipmentDebug(battle.player.state, renderer, battle, magic)
        if len(battle.enemies) != 1:
            raise ValueError('battle_playtest.sceneは敵1体のシーンを指定してください')
        controls = BattleReactionOperate(combat=True)
        if controls.attack_tap_ms >= battle.settings['charge_input']['hold_ms']:
            raise ValueError('attack_tap_msはhold_ms未満にしてください')
        clock = pygame.time.Clock()
        pygame.key.set_repeat()
        running = True
        while running:
            begin_trace_frame()
            elapsed = clock.tick(window['fps']) * speeds[speed_index]
            if not equipment_debug.opened:
                magic.advance(elapsed, battle)
            now_ms = pygame.time.get_ticks()
            controls.update_input_lock(now_ms, action_pending=battle.space_action_pending,
                                       step_pending=battle.fixed_step_pending)
            if controls.guard_held and not battle.guarding:
                battle.press_guard(allow_dodge=False)
            if (turn := controls.take_turn()) is not None:
                battle.face_player(turn)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                    break
                if (event.type == pygame.KEYDOWN and not getattr(event, 'repeat', False)
                        and event.key == equipment_debug.toggle_key):
                    equipment_debug.opened = not equipment_debug.opened
                    battle.cancel_attack_input()
                    battle.release_guard(cancel_dodge=True)
                    controls = BattleReactionOperate(combat=True)
                    continue
                if equipment_debug.opened:
                    equipment_debug.handle_event(event)
                    continue
                command = controls.track(event, now_ms=now_ms)
                if (turn := controls.take_turn()) is not None:
                    battle.face_player(turn)
                if command == 'quit':
                    running = False
                    break
                if command == 'react':
                    battle.press_attack()
                elif command == 'magic_next':
                    magic.select_next()
                elif command == 'magic_cast':
                    if not magic.cast(battle.player.direction, battle) and magic.last_error:
                        battle.notify(magic.last_error)
                elif command == 'guard':
                    battle.press_guard()
                elif command == 'guard_release':
                    battle.release_guard()
                elif command == 'attack_release':
                    battle.release_attack(controls.attack_tap_ms)
                elif command == 'focus_lost':
                    battle.cancel_attack_input()
                    battle.release_guard(cancel_dodge=True)
                elif isinstance(command, tuple) and command[0] == 'step':
                    if battle.step_with_fixed_facing(command[1]):
                        controls.lock_step_until_landing()
                elif command == 'slower':
                    speed_index = max(0, speed_index - 1)
                elif command == 'faster':
                    speed_index = min(len(speeds) - 1, speed_index + 1)
                elif command == 'restart':
                    battle, magic = new_session(battle.player.state, training=battle.training)
                    equipment_debug.battle, equipment_debug.magic = battle, magic
            if not running:
                break
            direction = controls.held_direction
            if direction is not None and not equipment_debug.opened:
                battle.move(battle.player, direction)
            music.battle_sounds(battle)
            renderer.draw(battle, controls, speed=speeds[speed_index])
            magic_ui.draw_battle(screen, renderer, magic)
            hint = f'{pygame.key.name(equipment_debug.toggle_key)}: 装備デバッグ'
            label = renderer.small_font.render(hint, True, renderer.config['text'])
            screen.blit(label, label.get_rect(topright=(screen.get_width() - 12, 12)))
            if equipment_debug.opened:
                equipment_debug.draw(screen)
            pygame.display.flip()
    finally:
        pygame.quit()
