"""設定と分けて、プレイ中に変化する状態をYAMLへ保存する。"""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from game.system.logs.tracing import trace_class
from game.system.configuration import load_settings


@trace_class(info_methods=("__init__", "enter_dungeon", "leave_dungeon", "save_character", "load_character",
                           "save_npc", "load_npcs", "load_player_growth", "save_player_state", "load_player_state"))
class SaveData:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else Path(__file__).resolve().with_name("savedata.yml")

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

    def leave_dungeon(self) -> None:
        data = self.load()
        data['dungeon'] = False
        self._save(data)

    def load_game_progress(self) -> int:
        data = self.load()
        progress = data['game_progress'] if 'game_progress' in data else load_settings('setting.yml')['initial_game_progress']
        if type(progress) is not int or progress < 1:
            raise ValueError(f'{self.path}: game_progressは1以上の整数にしてください')
        return progress

    def save_game_progress(self, progress: int) -> None:
        if type(progress) is not int or progress < 1:
            raise ValueError('game_progressは1以上の整数にしてください')
        data = self.load()
        data['game_progress'] = progress
        self._save(data)

    def load_equipment(self):
        data = self.load()
        equipment = data.get('player_equipment')
        if equipment is None:
            state = data.get('player_state')
            equipment = state.get('equipment') if isinstance(state, dict) else None
        self._check_equipment(equipment)
        if equipment is None:
            return None
        equipment = dict(equipment)
        equipment.setdefault('armor', None)
        if 'staff' not in equipment:
            weapon = equipment['weapon']
            weapons = load_settings('weapons.yml')
            equipment['staff'] = weapon if weapon in weapons and weapons[weapon]['weapon_type'] == 'staff' else None
            if equipment['staff'] is not None:
                equipment['weapon'] = None
        return equipment

    def _check_equipment(self, equipment):
        """新旧セーブの装備情報を同じ条件で検証する。"""
        if equipment is not None and (not isinstance(equipment, dict) or not {'weapon', 'shield'} <= set(equipment)
                or not set(equipment) <= {'weapon', 'shield', 'staff', 'armor'}
                or any(value is not None and (not isinstance(value, str) or not value) for value in equipment.values())):
            raise ValueError(f'{self.path}: 装備データが不正です')

    def save_equipment(self, player):
        """装備・所持武器と装備変更後のHP・魔法回数をまとめて保存する。"""
        data = self.load()
        data['player_equipment'] = {'weapon': player.weapon_id, 'shield': player.shield_id,
                                    'staff': player.staff_id, 'armor': player.armor_id}
        data['weapon_instances'] = player.weapon_instances
        data['owned_equipment'] = player.owned_equipment
        data['magic'] = {'selected': player.selected_magic, 'uses': dict(player.magic_uses)}
        if isinstance(data.get('player_state'), dict):
            data['player_state']['hp'] = player.hp
        self._save(data)

    def load_owned_equipment(self):
        return self.load().get('owned_equipment')

    def load_generated_weapons(self):
        weapons = self.load().get('weapon_instances', {})
        if not isinstance(weapons, dict) or any(not isinstance(value, dict) or value.get('id') != key
                                               for key, value in weapons.items()):
            raise ValueError(f'{self.path}: 武器の所持データが不正です')
        return weapons

    def load_magic(self, player=None):
        magic = self.load().get('magic')
        if magic is None:
            return None
        config = load_settings('magic.yml')
        if (not isinstance(magic, dict) or set(magic) != {'selected', 'uses'}
                or magic['selected'] not in config['order'] or not isinstance(magic['uses'], dict)
                or set(magic['uses']) != set(config['order'])
                or any(type(magic['uses'][key]) is not int or not 0 <= magic['uses'][key] <= (player.magic_capacity(key) if player is not None else config['effects'][key]['max_uses'])
                       for key in config['order'])):
            raise ValueError(f'{self.path}: 魔法の選択・使用回数が不正です')
        return magic

    def save_magic(self, player):
        """魔法の残回数と、回復時のHP・回復薬の所持数を一緒に保存する。"""
        data = self.load()
        data['magic'] = {'selected': player.selected_magic, 'uses': dict(player.magic_uses)}
        if isinstance(data.get('player_state'), dict):
            data['player_state']['hp'] = player.hp
            data['player_state']['inventory'] = dict(player.inventory)
        self._save(data)

    def load_player_growth(self) -> dict[str, int]:
        growth = self.load().get('player_growth', {})
        if (not isinstance(growth, dict) or any(
                not isinstance(key, str) or type(value) is not int or value < 0
                for key, value in growth.items()
        )):
            raise ValueError(f'{self.path}: player_growthは能力名と0以上の整数で指定してください')
        return growth

    def load_player_state(self):
        state = self.load().get('player_state')
        if state is None:
            return None
        if (not isinstance(state, dict) or type(state.get('hp')) is not int or state['hp'] < 0
                or type(state.get('gold')) is not int or state['gold'] < 0
                or not isinstance(state.get('map'), str) or not state['map'].isidentifier()
                or not isinstance(state.get('position'), list) or len(state['position']) != 2
                or any(type(value) is not int for value in state['position'])):
            raise ValueError(f'{self.path}: player_stateのHP・所持金・位置が不正です')
        # ギルドのランク・GPは旧セーブにないため、無い場合は呼び出し側が初期値のまま使う。
        if (('guild_rank' in state and state['guild_rank'] not in load_settings('guild.yml')['ranks'])
                or ('guild_points' in state and (type(state['guild_points']) is not int or state['guild_points'] < 0))):
            raise ValueError(f'{self.path}: ギルドランク・GPが不正です')
        inventory = state.get('inventory', {})
        collected = state.get('collected_items', [])
        equipment = state.get('equipment')
        self._check_equipment(equipment)
        if (not isinstance(inventory, dict) or any(not isinstance(key, str) or not key
                or type(value) is not int or value < 1 for key, value in inventory.items())
                or not isinstance(collected, list) or any(not isinstance(key, str) or not key for key in collected)):
            raise ValueError(f'{self.path}: アイテムのセーブデータが不正です')
        return state

    def save_player_state(self, player, map_id, position):
        data = self.load()
        data['weapon_instances'] = player.weapon_instances
        data['owned_equipment'] = player.owned_equipment
        data['player_state'] = {**data.get('player_state', {}), 'hp': player.hp, 'gold': player.gold,
                                'map': map_id, 'position': list(position),
                                'inventory': dict(player.inventory),
                                'active_quest': player.active_quest,
                                'guild_rank': player.guild_rank, 'guild_points': player.guild_points,
                                'equipment': {'weapon': player.weapon_id, 'shield': player.shield_id, 'staff': player.staff_id, 'armor': player.armor_id},
                                'collected_items': sorted(player.collected_items)}
        self._save(data)

    def load_character(self) -> dict[str, str] | None:
        return self.load().get("character")

    @staticmethod
    def _check_character(character: dict[str, str]) -> None:
        if (not isinstance(character, dict)
                or 'face' not in character or not ({'body', 'equipment'} & character.keys())
                or not character.keys()
                <= {"body", "equipment", "head", "face_base", "face", "hair", "beard", "armor", "outline", "armor_color", "shoulder", "gender"}
                or not ({"head", "hair"} & character.keys())
                or any((not isinstance(value, str) or not value) and not (key == 'shoulder' and value is None)
                       for key, value in character.items())):
            raise ValueError("キャラクターの体・頭部・目元・ヒゲ・胴装備のIDを確認してください")

    def save_character(self, character: dict[str, str]) -> None:
        self._check_character(character)
        data = self.load()
        data["character"] = self._equipment_key(character)
        self._save(data)

    @staticmethod
    def _equipment_key(character):
        result = dict(character)
        if 'body' in result:
            result.setdefault('equipment', result.pop('body'))
        return result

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
        entries[npc_id] = self._equipment_key(character)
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
