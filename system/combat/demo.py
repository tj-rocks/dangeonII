"""マス移動と、キャラごとに独立した攻撃フェーズを試す。"""
from dataclasses import dataclass

from system.configuration import load_settings
from system.logs.tracing import trace_class


@dataclass
class DemoActor:
    position: tuple
    direction: tuple
    hp: int
    elapsed: float = -1
    cooldown: float = 0
    hit: bool = False
    dodge_remaining: float = 0
    invulnerable: float = 0


@trace_class(info_methods=('__init__', 'attack', 'move', 'dodge', 'step'))
class CombatDemo:
    phases = ('構え', '溜め', '攻撃', '残心')

    def __init__(self, config, combat_settings=None):
        self.config = self._resolve_settings(config, combat_settings)
        config = self.config
        duration = load_settings('player.yml')['walk']['duration_ms']
        dodge_duration = load_settings('renderer.yml')['move_animation']['demo_dodge_duration_ms']
        if type(duration) is not int or duration <= 0:
            raise ValueError('player.ymlのwalk.duration_msは正の整数が必要です')
        if type(dodge_duration) is not int or dodge_duration <= 0:
            raise ValueError('move_animation.demo_dodge_duration_msは正の整数が必要です')
        self.motion = {'duration_ms': duration, 'demo_dodge_duration_ms': dodge_duration}
        for key in ('tick_ms', 'player_hp', 'enemy_hp',
                    'enemy_damage', 'enemy_counter_damage', 'counter_damage', 'enemy_approach_steps', 'dodge_ticks', 'dodge_invulnerable_ticks', 'player_reach', 'enemy_reach', 'damage'):
            if type(config[key]) is not int or config[key] <= 0:
                raise ValueError(f'combat_demo.{key}は正の整数が必要です')
        for key in ('move_ticks', 'enemy_observe_ticks', 'enemy_wait_ticks'):
            if not isinstance(config[key], (int, float)) or config[key] <= 0:
                raise ValueError(f'combat_demo.{key}は正の数値が必要です')
        for key in ('player_attack', 'enemy_attack'):
            if len(config[key]) != 4 or any(type(n) not in (int, float) or n <= 0 for n in config[key]):
                raise ValueError(f'combat_demo.{key}は4個の正の数値が必要です')
        if config['dodge_invulnerable_ticks'] > config['dodge_ticks']:
            raise ValueError('回避の無敵時間は回避全体の時間以下にしてください')
        w, h = config['arena']
        if type(w) is not int or type(h) is not int or min(w, h) < 2:
            raise ValueError('combat_demo.arenaが不正です')
        for key in ('player_start', 'enemy_start'):
            x, y = config[key]
            if type(x) is not int or type(y) is not int or not (0 <= x < w and 0 <= y < h):
                raise ValueError(f'combat_demo.{key}が範囲外です')
        if config['player_start'] == config['enemy_start']:
            raise ValueError('初期位置が重複しています')
        self.player = DemoActor(tuple(config['player_start']), (1, 0), config['player_hp'])
        self.enemy = DemoActor(tuple(config['enemy_start']), (-1, 0), config['enemy_hp'])
        self.tick = 0
        self.enemy.cooldown = config['enemy_observe_ticks']
        self.enemy_target = None
        self.approach_remaining = 0
        self.counter_count = 0
        self.enemy_counter_count = 0
        self.last_event = '敵の構えを見て横へ避け、残心に反撃しよう'
        self.event_time = 0

    @staticmethod
    def _resolve_settings(config, combat_settings):
        """選択した敵パターンと、名前つきミリ秒設定を実行用の時間へ変換する。"""
        source = load_settings('combat.yml') if combat_settings is None else combat_settings
        result = dict(config)
        unit = result['tick_ms']
        if type(unit) is not int or unit <= 0:
            raise ValueError('tick_msは正の整数が必要です')
        try:
            player = source['player']
            enemy = source['enemies'][result['enemy_pattern']]
            if enemy['behavior'] not in ('approach_and_attack', 'bait_and_punish'):
                raise ValueError('未知の敵behaviorです')
            if not isinstance(enemy['name'], str) or not enemy['name']:
                raise ValueError('敵のnameが必要です')
            for role, data in (('player', player), ('enemy', enemy)):
                phases = data['phases_ms']
                keys = ('prepare', 'charge', 'attack', 'recovery')
                if set(phases) != set(keys):
                    raise ValueError('phases_msにはprepare/charge/attack/recoveryを指定してください')
                durations = [phases[key] for key in keys]
                if any(type(n) is not int or n <= 0 for n in durations):
                    raise ValueError('phases_msは正の整数ミリ秒が必要です')
                result[role + '_attack'] = [n / unit for n in durations]
                result[role + '_reach'] = data['reach']
            for target, key in (('enemy_observe_ticks', 'observe_ms'),
                                ('move_ticks', 'move_ms'), ('enemy_wait_ticks', 'wait_ms')):
                if type(enemy[key]) is not int or enemy[key] <= 0:
                    raise ValueError(f'{key}は正の整数ミリ秒が必要です')
                result[target] = enemy[key] / unit
            result.update(enemy_name=enemy['name'], enemy_behavior=enemy['behavior'],
                          enemy_hp=enemy['hp'], enemy_approach_steps=enemy['approach_steps'],
                          damage=player['damage'], counter_damage=player['recovery_damage'],
                          enemy_damage=enemy['damage'], enemy_counter_damage=enemy['recovery_damage'])
        except (KeyError, TypeError) as error:
            raise ValueError(f'combat.ymlの設定が不足または不正です: {error}') from error
        return result

    @property
    def finished(self):
        return self.player.hp <= 0 or self.enemy.hp <= 0

    def phase(self, actor, kind):
        if actor.elapsed < 0:
            return -1
        end = 0
        for i, duration in enumerate(self.config[kind + '_attack']):
            end += duration
            if actor.elapsed < end:
                return i
        return -1

    def attack(self, actor):
        if (self.finished or actor.elapsed >= 0 or actor.dodge_remaining
                or (actor is self.enemy and actor.cooldown)):
            return False
        actor.cooldown = 0
        actor.elapsed, actor.hit = 0, False
        return True

    def move(self, actor, other, direction):
        if self.finished or actor.elapsed >= 0 or actor.dodge_remaining:
            return False
        actor.direction = direction
        if actor.cooldown:
            return False
        target = tuple(a + b for a, b in zip(actor.position, direction))
        w, h = self.config['arena']
        if target == other.position or not (0 <= target[0] < w and 0 <= target[1] < h):
            return False
        actor.position = target
        actor.cooldown = (self.motion['duration_ms'] / self.config['tick_ms']
                          if actor is self.player else self.config['move_ticks'])
        return True

    def dodge(self, direction):
        """攻撃を中断せず、指定方向へ1マス回避。冒頭のみ無敵。"""
        actor = self.player
        if self.finished or actor.elapsed >= 0 or actor.dodge_remaining:
            return False
        target = tuple(a + b for a, b in zip(actor.position, direction))
        w, h = self.config['arena']
        if target == self.enemy.position or not (0 <= target[0] < w and 0 <= target[1] < h):
            return False
        actor.direction = direction
        actor.position = target
        actor.cooldown = 0
        actor.dodge_remaining = self.config['dodge_ticks']
        actor.invulnerable = self.config['dodge_invulnerable_ticks']
        return True

    def attack_cells(self, actor, kind):
        x, y = actor.position
        dx, dy = actor.direction
        return [(x + dx * n, y + dy * n) for n in range(1, self.config[kind + '_reach'] + 1)]

    def step(self, delta_ms=None):
        """各キャラの行動開始からの経過を進める。共通tick境界を待たない。

        delta_ms省略時は設定の時間単位1つぶん進める（検証用）。
        時間単位は所作の長さを表すだけで、開始時刻を揃えない。
        """
        if delta_ms is None:
            delta_ms = self.config['tick_ms']
        if delta_ms < 0:
            raise ValueError('経過時間は0以上にしてください')
        if delta_ms == 0:
            return
        # 長いフレームでも所作・無敵終了を飛び越さないよう、
        # 次に状態が変わる時点まで進めてから再評価する。
        remaining = delta_ms / self.config['tick_ms']
        while remaining > 1e-9 and not self.finished:
            self._enemy_action()
            boundaries = [remaining]
            for actor, kind in ((self.player, 'player'), (self.enemy, 'enemy')):
                boundaries.extend(n for n in (actor.cooldown, actor.dodge_remaining, actor.invulnerable) if n > 1e-9)
                if actor.elapsed >= 0:
                    end = 0
                    for duration in self.config[kind + '_attack']:
                        end += duration
                        if end - actor.elapsed > 1e-9:
                            boundaries.append(end - actor.elapsed)
                            break
            amount = min(boundaries)
            self._advance(amount)
            remaining -= amount

    def _enemy_action(self):
        """観察時の位置へ数歩だけ接近し、攻撃開始後は狙い直さない。"""
        enemy = self.enemy
        if enemy.elapsed >= 0 or enemy.cooldown:
            return
        if self.config['enemy_behavior'] == 'bait_and_punish':
            player_phase = self.phase(self.player, 'player')
            if player_phase in (0, 1, 2):
                # 相手が振り終わるまで待つ。届く範囲にいれば後退する。
                if enemy.position in self.attack_cells(self.player, 'player'):
                    dx = enemy.position[0] - self.player.position[0]
                    dy = enemy.position[1] - self.player.position[1]
                    away = ((1 if dx > 0 else -1), 0) if abs(dx) >= abs(dy) else (0, (1 if dy > 0 else -1))
                    self.move(enemy, self.player, away)
                self.enemy_target = None
                enemy.cooldown = max(enemy.cooldown, self.config['enemy_observe_ticks'])
                return
            dx = abs(self.player.position[0] - enemy.position[0])
            dy = abs(self.player.position[1] - enemy.position[1])
            if player_phase < 0 and (dx == 0 or dy == 0) and dx + dy <= self.config['enemy_reach']:
                self.enemy_target = None
                enemy.cooldown = self.config['enemy_observe_ticks']
                return
        if self.enemy_target is None:
            self.enemy_target = self.player.position
            self.approach_remaining = self.config['enemy_approach_steps']
        dx = self.enemy_target[0] - enemy.position[0]
        dy = self.enemy_target[1] - enemy.position[1]
        if dx == dy == 0:
            self.enemy_target = None
            enemy.cooldown = self.config['enemy_observe_ticks']
            return
        enemy.direction = ((1 if dx > 0 else -1), 0) if abs(dx) >= abs(dy) else (0, (1 if dy > 0 else -1))
        if self.enemy_target in self.attack_cells(enemy, 'enemy'):
            self.attack(enemy)
            self.enemy_target = None
        else:
            moved = self.move(enemy, self.player, enemy.direction)
            self.approach_remaining -= 1
            if not moved or self.approach_remaining <= 0:
                self.enemy_target = None
                enemy.cooldown = max(enemy.cooldown, self.config['enemy_observe_ticks'])

    def _resolve_clash(self):
        """互いに届く攻撃同士は、攻撃フェーズへ先に入った側を優先する。"""
        player, enemy = self.player, self.enemy
        if (self.phase(player, 'player') != 2 or self.phase(enemy, 'enemy') != 2
                or player.direction != tuple(-n for n in enemy.direction)
                or enemy.position not in self.attack_cells(player, 'player')
                or player.position not in self.attack_cells(enemy, 'enemy')):
            return None
        player_age = player.elapsed - sum(self.config['player_attack'][:2])
        enemy_age = enemy.elapsed - sum(self.config['enemy_attack'][:2])
        if abs(player_age - enemy_age) <= 1e-9:
            return None  # 攻撃開始が同時なら相打ち。
        loser = enemy if player_age > enemy_age else player
        if loser.hit:
            return None
        loser.hit = True  # 残りの攻撃持続中も負けた攻撃は命中しない。
        return 'player' if loser is enemy else 'enemy'

    def _advance(self, amount):
        """次の所作境界まで進行し、その区間内の命中を解決する。"""
        if self.finished:
            return
        self.tick += amount
        enemy = self.enemy
        clash_winner = self._resolve_clash()
        # 同時に攻撃フェーズへ入った場合のみ、かち合いの相打ちを認める。
        for actor, other, kind in ((self.player, enemy, 'player'), (enemy, self.player, 'enemy')):
            if self.phase(actor, kind) == 2 and not actor.hit and not other.invulnerable and other.position in self.attack_cells(actor, kind):
                other_kind = 'enemy' if kind == 'player' else 'player'
                counter = self.phase(other, other_kind) == 3
                normal_key, counter_key = (('damage', 'counter_damage') if kind == 'player'
                                           else ('enemy_damage', 'enemy_counter_damage'))
                damage = self.config[counter_key if counter else normal_key]
                other.hp = max(0, other.hp - damage)
                actor.hit = True
                if counter and kind == 'player':
                    self.counter_count += 1
                    self.last_event = f'残心に反撃！  {damage}ダメージ'
                elif counter:
                    self.enemy_counter_count += 1
                    self.last_event = f'敵がこちらの残心に反撃！  {damage}ダメージ'
                elif kind == 'player':
                    self.last_event = f'攻撃命中  {damage}ダメージ'
                else:
                    self.last_event = f'被弾  {damage}ダメージ / 敵の正面から横へ避けよう'
                self.event_time = self.tick
        if clash_winner is not None:
            self.last_event = ('かち合い勝ち！  先に攻撃が発動' if clash_winner == 'player'
                               else 'かち合い負け  敵の攻撃が先に発動')
            self.event_time = self.tick
        for actor, kind in ((self.player, 'player'), (enemy, 'enemy')):
            if actor.dodge_remaining:
                actor.dodge_remaining = max(0, actor.dodge_remaining - amount)
            if actor.invulnerable:
                actor.invulnerable = max(0, actor.invulnerable - amount)
            if actor.cooldown:
                actor.cooldown = max(0, actor.cooldown - amount)
            if actor.elapsed >= 0:
                actor.elapsed += amount
                if actor.elapsed >= sum(self.config[kind + '_attack']):
                    actor.elapsed = -1
                    if kind == 'enemy':
                        actor.cooldown = self.config['enemy_wait_ticks']


def run_combat_demo(log_detail: int | None = None) -> None:
    """クォータービューの複数敵試遊。探索とは独立し、保存データを変更しない。"""
    import pygame
    from system.combat.battle import BattleSession
    from system.operate import BattleReactionOperate
    from system.renderer import BattleRenderer
    from system.logs.tracing import begin_trace_frame, configure_logging

    settings = load_settings('setting.yml')
    configure_logging(settings['logging']['detail'] if log_detail is None else log_detail)
    pygame.init()
    try:
        window = settings['window']
        screen = pygame.display.set_mode((window['width'], window['height']))
        pygame.display.set_caption('Battle playtest')
        renderer = BattleRenderer(screen)
        battle = BattleSession(reaction_only=True)
        controls = BattleReactionOperate(battle.world)
        if controls.attack_tap_ms >= battle.settings['charge_input']['hold_ms']:
            raise ValueError('attack_tap_msはhold_ms未満にしてください')
        if len(controls.scene_keys) != len(battle.settings['scene_order']):
            raise ValueError('シーン切替キー数とscene_orderの数が一致しません')
        clock = pygame.time.Clock()
        pygame.key.set_repeat()
        running = True
        while running:
            begin_trace_frame()
            battle.step(clock.tick(window['fps']))
            for event in pygame.event.get():
                command = controls.track(event)
                if command == 'quit':
                    running = False
                    break
                if command == 'react':
                    battle.press_space()
                elif command == 'attack_release':
                    battle.release_attack(controls.attack_tap_ms)
                elif command == 'focus_lost':
                    battle.cancel_attack_input()
                elif command == 'restart' or isinstance(command, tuple):
                    scene = (battle.scene_name if command == 'restart'
                             else battle.settings['scene_order'][command[1]])
                    battle = BattleSession(scene, reaction_only=True)
                    controls.movement.dungeon = battle.world
            if not running:
                break
            direction = controls.movement.held_direction
            if direction is not None:
                battle.move(battle.player, direction)
            renderer.draw(battle, controls)
            pygame.display.flip()
    finally:
        pygame.quit()
