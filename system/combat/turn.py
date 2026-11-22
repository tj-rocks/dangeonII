"""Player側・敵側の行動権を一元管理する。攻撃などの処理は上位側が担当する。"""

import json
from dataclasses import dataclass
from enum import Enum

from system.logs.tracing import trace_class


class TurnSide(str, Enum):
    PLAYER = "player"
    ENEMIES = "enemies"


class TurnPhase(str, Enum):
    WAITING_FOR_ACTION = "waiting_for_action"
    RESOLVING_ACTION = "resolving_action"
    ENDING_TURN = "ending_turn"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"ターンJSONのキーが重複しています: {key}")
        result[key] = value
    return result


@dataclass(frozen=True)
class TurnState:
    turn_number: int
    active_side: TurnSide
    phase: TurnPhase = TurnPhase.WAITING_FOR_ACTION

    def __post_init__(self):
        if type(self.turn_number) is not int or self.turn_number < 1:
            raise ValueError("turn_numberは1以上の整数にしてください")
        if not isinstance(self.active_side, str):
            raise ValueError("active_sideはplayer/enemiesにしてください")
        object.__setattr__(self, "active_side", TurnSide(self.active_side))
        if not isinstance(self.phase, TurnPhase):
            raise ValueError("phaseはTurnPhaseで指定してください")

    def to_json(self) -> str:
        return json.dumps({"turn_number": self.turn_number,
                           "active_side": self.active_side.value,
                           "phase": self.phase.value}, ensure_ascii=False)

    @classmethod
    def from_json(cls, source: str) -> "TurnState":
        data = json.loads(source, object_pairs_hook=_unique_object)
        if not isinstance(data, dict) or set(data) != {"turn_number", "active_side", "phase"}:
            raise ValueError("ターンJSONにはturn_number・active_side・phaseを指定してください")
        return cls(data["turn_number"], data["active_side"], TurnPhase(data["phase"]))


@trace_class(info_methods=("__init__", "begin_action", "finish_action", "advance_turn"))
class TurnManager:
    def __init__(self, state: TurnState):
        if not isinstance(state, TurnState):
            raise TypeError("TurnStateを指定してください")
        self._state = state

    @property
    def state(self) -> TurnState:
        return self._state

    def _check(self, side: str, turn_number: int, phase: TurnPhase) -> None:
        state = self._state
        if (type(turn_number) is not int or turn_number != state.turn_number
                or side != state.active_side or state.phase != phase):
            raise ValueError("行動側・ターン番号・処理段階が現在のターンと一致しません")

    def begin_action(self, side: str, turn_number: int) -> None:
        self._check(side, turn_number, TurnPhase.WAITING_FOR_ACTION)
        self._state = TurnState(turn_number, side, TurnPhase.RESOLVING_ACTION)

    def finish_action(self, side: str, turn_number: int) -> None:
        self._check(side, turn_number, TurnPhase.RESOLVING_ACTION)
        self._state = TurnState(turn_number, side, TurnPhase.ENDING_TURN)

    def advance_turn(self, side: str, turn_number: int) -> None:
        self._check(side, turn_number, TurnPhase.ENDING_TURN)
        next_side = TurnSide.ENEMIES if self._state.active_side == TurnSide.PLAYER else TurnSide.PLAYER
        self._state = TurnState(turn_number + 1, next_side, TurnPhase.WAITING_FOR_ACTION)
