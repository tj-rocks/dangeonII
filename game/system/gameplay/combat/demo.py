"""マス移動と、キャラごとに独立した攻撃フェーズを試す。"""
from math import isfinite

from game.system.configuration import load_settings


def run_combat_demo(log_detail: int | None = None) -> None:
    """敵1体とHPを減らさず戦う試遊。保存データは変更しない。"""
    import pygame
    from game.system.gameplay.combat.battle import BattleSession
    from game.system.gameplay.player_state import PlayerState
    from game.system.gameplay.magic import MagicSystem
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
        renderer = BattleRenderer(screen)
        magic_ui = MagicUI(load_settings('renderer.yml'))
        music = Music()
        def new_session():
            state = PlayerState.create()
            equipment = SaveData().load_equipment()
            if equipment is not None:
                for slot in ('weapon', 'shield', 'staff'):
                    state.equip(slot, equipment[slot])
            session = BattleSession(playback['scene'], player_state=state, training=True)
            magic = MagicSystem(session.world, state)
            session.magic = magic
            return session, magic

        battle, magic = new_session()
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
            magic.advance(elapsed, battle)
            now_ms = pygame.time.get_ticks()
            controls.update_input_lock(now_ms, action_pending=battle.space_action_pending,
                                       step_pending=battle.fixed_step_pending)
            if controls.guard_held and not battle.guarding:
                battle.press_guard(allow_dodge=False)
            if (turn := controls.take_turn()) is not None:
                battle.face_player(turn)
            for event in pygame.event.get():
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
                    battle, magic = new_session()
            if not running:
                break
            direction = controls.held_direction
            if direction is not None:
                battle.move(battle.player, direction)
            music.battle_sounds(battle)
            renderer.draw(battle, controls, speed=speeds[speed_index])
            magic_ui.draw_battle(screen, renderer, magic)
            pygame.display.flip()
    finally:
        pygame.quit()
