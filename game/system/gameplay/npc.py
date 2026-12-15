"""固定マップのNPCの散歩と、話しかけられたときの反応。"""

from random import shuffle
from dataclasses import dataclass

from game.system.gameplay.dungeon.dungeon import Dungeon, Npc

DIRECTIONS = ((0, -1), (0, 1), (-1, 0), (1, 0))


class NpcActivity:
    def __init__(self, dungeon: Dungeon, settings: dict, reserved_cells, now_ms: int):
        self.dungeon = dungeon
        self.reserved_cells = frozenset(reserved_cells)
        movement = settings['movement']
        for key in ('radius_tiles', 'interval_ms', 'step_duration_ms', 'interaction_pause_ms'):
            if type(movement[key]) is not int or movement[key] <= 0:
                raise ValueError(f'npcs.yml: movement.{key} は正の整数にしてください')
        self.radius = movement['radius_tiles']
        self.interval_ms = movement['interval_ms']
        self.step_duration_ms = movement['step_duration_ms']
        self.interaction_pause_ms = movement['interaction_pause_ms']
        if self.interval_ms < self.step_duration_ms or self.interaction_pause_ms < self.step_duration_ms:
            raise ValueError('npcs.yml: 歩行間隔と会話待機は歩行時間以上にしてください')
        self.walkers = {}
        self.ready_at = {}
        profiles = settings['npcs']
        for y, row in enumerate(dungeon.actors):
            for x, actor in enumerate(row):
                if isinstance(actor, Npc) and actor.npc_id in profiles:
                    walks = profiles[actor.npc_id]['walks']
                    if type(walks) is not bool:
                        raise ValueError(f'npcs.yml: {actor.npc_id}.walks は true または false にしてください')
                    if walks:
                        self.walkers[actor] = (x, y)
                        self.ready_at[actor] = now_ms + self.interval_ms

    def step(self, now_ms: int):
        """配置地点からのマス距離内で、一歩ずつ移動する。"""
        for actor, (home_x, home_y) in self.walkers.items():
            if now_ms < self.ready_at[actor]:
                continue
            self.ready_at[actor] = now_ms + self.interval_ms
            x, y = self.dungeon.position_of(actor)
            directions = list(DIRECTIONS)
            shuffle(directions)
            for dx, dy in directions:
                nx, ny = x + dx, y + dy
                if (abs(nx - home_x) + abs(ny - home_y) > self.radius
                        or (nx, ny) in self.reserved_cells):
                    continue
                if self.dungeon.move_actor(actor, dx, dy).moved:
                    yield actor.npc_id, (x, y), (nx, ny)
                    break

    def interact(self, now_ms: int, facing):
        """隣接NPCを選び、主人公に向く方向を返す。正面を優先する。"""
        x, y = self.dungeon.player_position
        actors = self.dungeon.actors
        directions = (facing, *(direction for direction in DIRECTIONS if direction != facing)) if facing else DIRECTIONS
        for dx, dy in directions:
            nx, ny = x + dx, y + dy
            if not self.dungeon.can_step(x, y, nx, ny):
                continue
            actor = actors[ny][nx]
            if isinstance(actor, Npc):
                if actor in self.walkers:
                    self.ready_at[actor] = now_ms + self.interaction_pause_ms
                return actor.npc_id, (-dx, -dy)
        return None


@dataclass(frozen=True)
class NpcEventResult:
    lines: list[str]
    stayed: bool = False


class NpcEvent:
    """NPCの会話選択からイベントを実行する。"""

    def __init__(self, player):
        self.player = player

    def execute(self, choice):
        event = choice.get('event')
        if event is None:
            return NpcEventResult(choice['lines'])
        if event != 'stay_at_inn':
            raise ValueError(f'未知のNPCイベントです: {event}')
        price = choice['price']
        if type(price) is not int or price < 0:
            raise ValueError('宿泊料金は0以上の整数にしてください')
        if self.player.gold < price:
            return NpcEventResult(choice['insufficient_funds'])
        self.player.gold -= price
        self.player.heal(self.player.max_hp)
        return NpcEventResult(choice['lines'], stayed=True)
