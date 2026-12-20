"""マス移動と、キャラごとに独立した攻撃フェーズを試す。"""
from math import isfinite

from game.system.configuration import load_settings


def run_combat_demo(log_detail: int | None = None) -> None:
    """クォータービューの複数敵試遊。探索とは独立し、保存データを変更しない。"""
    import pygame
    from game.system.gameplay.combat.battle import BattleSession
    from game.system.operate import BattleReactionOperate
    from game.system.renderer import BattleRenderer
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
        music = Music()
        battle = BattleSession()
        controls = BattleReactionOperate()
        if controls.attack_tap_ms >= battle.settings['charge_input']['hold_ms']:
            raise ValueError('attack_tap_msはhold_ms未満にしてください')
        if len(controls.scene_keys) != len(battle.settings['scene_order']):
            raise ValueError('シーン切替キー数とscene_orderの数が一致しません')
        clock = pygame.time.Clock()
        pygame.key.set_repeat()
        running = True
        while running:
            begin_trace_frame()
            battle.step(clock.tick(window['fps']) * speeds[speed_index])
            now_ms = pygame.time.get_ticks()
            controls.update_input_lock(now_ms, action_pending=battle.space_action_pending,
                                       step_pending=battle.fixed_step_pending)
            if (turn := controls.take_turn()) is not None:
                battle.face_player(turn)
            for event in pygame.event.get():
                step_facing = (battle.player.direction
                               if battle is not None and battle.directional_step_available else None)
                command = controls.track(event, now_ms=now_ms, step_facing=step_facing)
                if (turn := controls.take_turn()) is not None:
                    battle.face_player(turn)
                if command == 'quit':
                    running = False
                    break
                if command == 'react':
                    battle.press_space(input_ms=now_ms)
                elif command == 'attack_release':
                    battle.release_attack(controls.attack_tap_ms)
                elif command == 'focus_lost':
                    battle.cancel_attack_input()
                elif isinstance(command, tuple) and command[0] == 'step':
                    if battle.step_with_fixed_facing(command[1]):
                        controls.lock_step_until_landing()
                elif command == 'slower':
                    speed_index = max(0, speed_index - 1)
                elif command == 'faster':
                    speed_index = min(len(speeds) - 1, speed_index + 1)
                elif command == 'restart' or isinstance(command, tuple):
                    scene = (battle.scene_name if command == 'restart'
                             else battle.settings['scene_order'][command[1]])
                    battle = BattleSession(scene)
            if not running:
                break
            direction = controls.held_direction
            if direction is not None:
                battle.move(battle.player, direction)
            music.battle_sounds(battle)
            renderer.draw(battle, controls, speed=speeds[speed_index])
            pygame.display.flip()
    finally:
        pygame.quit()
