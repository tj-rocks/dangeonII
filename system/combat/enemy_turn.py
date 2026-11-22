"""同じ開始状態に対する敵の移動予約を、固定ID順で解決して一括反映する。"""

from dataclasses import dataclass
from typing import Mapping

from system.dungeon import Dungeon, Enemy, Player, StairBlock, Tile
from system.logs.tracing import trace_class
from .turn import TurnManager, TurnPhase, TurnSide


@dataclass(frozen=True)
class EnemyPosition:
    enemy_id: int
    position: tuple[int, int]
    legal_moves: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class EnemyTurnSnapshot:
    enemies: tuple[EnemyPosition, ...]
    player_position: tuple[int, int] | None
    actors: tuple[tuple[Player | Enemy | None, ...], ...]
    terrain: tuple[tuple[Tile, ...], ...]
    elevations: tuple[tuple[int, ...], ...]
    stairs: tuple[tuple[StairBlock | None, ...], ...]

    @classmethod
    def capture(cls, dungeon: Dungeon) -> "EnemyTurnSnapshot":
        actors = tuple(tuple(row) for row in dungeon.actors)
        enemies = []
        for number, enemy in sorted(dungeon.enemies.items()):
            x, y = dungeon.position_of(enemy)
            legal = tuple((nx, ny) for nx, ny in ((x-1, y), (x+1, y), (x, y-1), (x, y+1))
                          if dungeon.can_step(x, y, nx, ny) and actors[ny][nx] is None)
            enemies.append(EnemyPosition(number, (x, y), legal))
        return cls(tuple(enemies), dungeon.player_position, actors,
                   tuple(tuple(row) for row in dungeon.terrain),
                   tuple(tuple(row) for row in dungeon.elevations),
                   tuple(tuple(row) for row in dungeon.stair_blocks))


@dataclass(frozen=True)
class EnemyMoveResult:
    enemy_id: int
    source: tuple[int, int]
    destination: tuple[int, int]
    moved: bool
    reason: str


@trace_class(info_methods=("__init__", "resolve"))
class EnemyTurn:
    def __init__(self, dungeon: Dungeon, turns: TurnManager, turn_number: int):
        snapshot = EnemyTurnSnapshot.capture(dungeon)
        turns.begin_action(TurnSide.ENEMIES, turn_number)
        self._dungeon = dungeon
        self._turns = turns
        self._turn_number = turn_number
        self._snapshot = snapshot
        self._resolved = False

    @property
    def snapshot(self) -> EnemyTurnSnapshot:
        return self._snapshot

    def resolve(self, intents: Mapping[int, tuple[int, int] | None]) -> tuple[EnemyMoveResult, ...]:
        """全敵の希望移動先を受け取る。Noneは待機。競合負けの再選択はしない。"""
        state = self._turns.state
        if (self._resolved or state.active_side != TurnSide.ENEMIES
                or state.phase != TurnPhase.RESOLVING_ACTION or state.turn_number != self._turn_number):
            raise ValueError("現在の敵ターンではないか、既に反映済みです")
        intents = dict(intents)
        ids = {enemy.enemy_id for enemy in self._snapshot.enemies}
        if any(type(number) is not int for number in intents) or set(intents) != ids:
            raise ValueError("開始時点の全敵IDについて、移動先または待機を予約してください")
        for target in intents.values():
            if target is not None and (not isinstance(target, tuple) or len(target) != 2
                                      or any(type(value) is not int for value in target)):
                raise ValueError("移動先は整数の(x, y)、待機はNoneで指定してください")
        if EnemyTurnSnapshot.capture(self._dungeon) != self._snapshot:
            raise ValueError("予約中に地形またはキャラクターが変化したため反映できません")
        accepted, results = {}, []
        reserved = set()
        # スナップショットの敵は数値ID昇順。予約の提出順には依存しない。
        for enemy in self._snapshot.enemies:
            target = intents[enemy.enemy_id]
            if target is None or target == enemy.position:
                reason = "waiting"
            elif target not in enemy.legal_moves:
                reason = "blocked"
            elif target in reserved:
                reason = "destination_conflict"
            else:
                reason = "moved"
                reserved.add(target)
                accepted[enemy.enemy_id] = target
            moved = reason == "moved"
            results.append(EnemyMoveResult(enemy.enemy_id, enemy.position,
                                           target if moved else enemy.position, moved, reason))
        self._dungeon.apply_enemy_moves(accepted)
        self._resolved = True
        self._turns.finish_action(TurnSide.ENEMIES, self._turn_number)
        return tuple(results)
