"""設定と分けて、プレイ中に変化する状態をYAMLへ保存する。"""

import os
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from system.configuration import SETTINGS_DIR
from system.combat import TurnState
from system.logs.tracing import trace_class


@trace_class(info_methods=("__init__", "enter_dungeon", "save_combat_turn", "load_combat_turn", "save_character", "load_character",
                           "save_npc", "load_npcs"))
class SaveData:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else SETTINGS_DIR / "savedata.yml"

    def load(self) -> dict:
        if not self.path.exists():
            return {}
        with self.path.open(encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
        if not isinstance(data, dict):
            raise ValueError(f"{self.path}: セーブデータはマッピングにしてください")
        return data

    def enter_dungeon(self) -> None:
        data = self.load()
        data["dungeon"] = True
        self._save(data)

    def save_combat_turn(self, state: TurnState) -> None:
        """他のセーブ項目を維持し、検証済みのターン状態を保存する。"""
        if not isinstance(state, TurnState):
            raise TypeError("TurnStateを指定してください")
        data = self.load()
        data["combat_turn"] = json.loads(state.to_json())
        self._save(data)

    def load_combat_turn(self) -> TurnState | None:
        data = self.load()
        if "combat_turn" not in data:
            return None
        return TurnState.from_json(json.dumps(data["combat_turn"], ensure_ascii=False))

    def load_character(self) -> dict[str, str] | None:
        return self.load().get("character")

    @staticmethod
    def _check_character(character: dict[str, str]) -> None:
        if (not isinstance(character, dict)
                or not {"body", "face"} <= character.keys()
                <= {"body", "head", "face_base", "face", "hair", "beard", "armor", "outline"}
                or not ({"head", "hair"} & character.keys())
                or any(not isinstance(key, str) or not key for key in character.values())):
            raise ValueError("キャラクターの体・頭部・目元・ヒゲ・胴装備のIDを確認してください")

    def save_character(self, character: dict[str, str]) -> None:
        self._check_character(character)
        data = self.load()
        data["character"] = dict(character)
        self._save(data)

    def load_npcs(self) -> dict[str, dict[str, str]]:
        entries = self.load().get("npcs", {})
        if not isinstance(entries, dict) or any(not isinstance(key, str) or not key for key in entries):
            raise ValueError(f"{self.path}: npcsはIDをキーにしたマッピングにしてください")
        for character in entries.values():
            self._check_character(character)
        return entries

    def save_npc(self, npc_id: str, character: dict[str, str]) -> None:
        if not isinstance(npc_id, str) or not npc_id:
            raise ValueError("NPCのIDを指定してください")
        self._check_character(character)
        data = self.load()
        entries = data.setdefault("npcs", {})
        if not isinstance(entries, dict):
            raise ValueError(f"{self.path}: npcsはマッピングにしてください")
        entries[npc_id] = dict(character)
        self._save(data)

    def _save(self, data: dict) -> None:
        # 書き込み途中の終了で元データが欠けないよう、一時ファイルから置換する。
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                    prefix=".savedata-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                yaml.safe_dump(data, stream, allow_unicode=True, sort_keys=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
