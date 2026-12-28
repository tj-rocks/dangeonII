"""固定マップのNPCの散歩と、話しかけられたときの反応。"""

from random import shuffle
from dataclasses import dataclass

from game.system.gameplay.dungeon.dungeon import Dungeon, Npc, Tile

DIRECTIONS = ((0, -1), (0, 1), (-1, 0), (1, 0))


class NpcSequence:
    """NPCの台詞と登録済みメソッドを上から順に実行する。"""

    def __init__(self, methods):
        self.methods = frozenset(methods)
        self.name = None
        self.steps = ()
        self.index = 0

    @property
    def active(self):
        return self.name is not None

    def start(self, name, steps):
        if not isinstance(name, str) or not name or not isinstance(steps, list) or not steps:
            raise ValueError('NPCの名前と空でないsequenceが必要です')
        for step in steps:
            if not isinstance(step, dict) or len(step) != 1:
                raise ValueError('NPCのsequenceはdialogue・choices・methodを1つずつ指定してください')
            kind, value = next(iter(step.items()))
            if kind == 'dialogue':
                if not isinstance(value, str) or not value:
                    raise ValueError('NPCのdialogueには空でない文字列が必要です')
            elif kind == 'method':
                if not isinstance(value, str) or value not in self.methods:
                    raise ValueError(f'未知のNPCメソッドです: {value}')
            elif kind == 'choices':
                if (not isinstance(value, dict) or not isinstance(value.get('dialogue'), str)
                        or not value['dialogue'] or not isinstance(value.get('options'), list)
                        or not value['options'] or any(not isinstance(option, dict)
                        or not isinstance(option.get('label'), str) or not option['label']
                        for option in value['options'])):
                    raise ValueError('NPCのchoicesには台詞と選択肢が必要です')
            else:
                raise ValueError(f'未知のNPCシーケンスです: {kind}')
        self.name, self.steps, self.index = name, tuple(steps), 0

    def next_step(self):
        if not self.active:
            return None
        if self.index == len(self.steps):
            self.name, self.steps, self.index = None, (), 0
            return None
        step = self.steps[self.index]
        self.index += 1
        return next(iter(step.items()))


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
        self.default_interaction_distance = movement['interaction_distance_tiles']
        if type(self.default_interaction_distance) is not int or self.default_interaction_distance < 1:
            raise ValueError('npcs.yml: interaction_distance_tiles は1以上の整数にしてください')
        if self.interval_ms < self.step_duration_ms or self.interaction_pause_ms < self.step_duration_ms:
            raise ValueError('npcs.yml: 歩行間隔と会話待機は歩行時間以上にしてください')
        self.walkers = {}
        self.ready_at = {}
        profiles = settings['npcs']
        self.interaction_distances = {}
        for npc_id, profile in profiles.items():
            distance = profile.get('interaction_distance_tiles', self.default_interaction_distance)
            if type(distance) is not int or distance < 1:
                raise ValueError(f'npcs.yml: {npc_id}.interaction_distance_tiles は1以上の整数にしてください')
            self.interaction_distances[npc_id] = distance
        self.max_interaction_distance = max([self.default_interaction_distance, *self.interaction_distances.values()])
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
                        or (nx, ny) in self.reserved_cells
                        or (getattr(self.dungeon, 'magic', None) is not None
                            and self.dungeon.magic.blocks(nx, ny))):
                    continue
                if self.dungeon.move_actor(actor, dx, dy).moved:
                    yield actor.npc_id, (x, y), (nx, ny)
                    break

    def interact(self, now_ms: int, facing):
        """距離と会話可能な遮蔽物を考慮し、近いNPCから正面優先で選ぶ。"""
        x, y = self.dungeon.player_position
        actors = self.dungeon.actors
        directions = (facing, *(direction for direction in DIRECTIONS if direction != facing)) if facing else DIRECTIONS
        terrain = self.dungeon.terrain
        for distance in range(1, self.max_interaction_distance + 1):
            for dx, dy in directions:
                nx, ny = x + dx * distance, y + dy * distance
                if not self.dungeon.in_bounds(nx, ny):
                    continue
                actor = actors[ny][nx]
                if not isinstance(actor, Npc):
                    continue
                if distance > self.interaction_distances.get(actor.npc_id, self.default_interaction_distance):
                    continue
                valid = True
                for step in range(1, distance + 1):
                    point = (x + dx * step, y + dy * step)
                    tile = terrain[point[1]][point[0]]
                    if step < distance and actors[point[1]][point[0]] is not None:
                        valid = False
                        break
                    if tile == Tile.WALL and point in self.dungeon.conversation_pass_through:
                        continue
                    if tile != Tile.FLOOR or self.dungeon._building_blocks(point):
                        valid = False
                        break
                if valid:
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
        event = choice.get('method', choice.get('event'))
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
