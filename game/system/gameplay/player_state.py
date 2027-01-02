"""プレイ中の主人公のHPと能力を保持する。"""

from dataclasses import dataclass, field

from game.system.configuration import load_settings


def load_magic_config():
    """回数と効果に必要な魔法設定を共通で検証する。"""
    config = load_settings('magic.yml')
    fields = {
        'knockback': ('range_tiles', 'distance_tiles'),
        'barrier': ('duration_ms',),
        'heal': ('amount',),
        'light': ('duration_ms',),
        'fire': ('range_tiles', 'width_tiles', 'damage_percent'),
    }
    if not isinstance(config, dict):
        raise ValueError('magic.ymlはマッピングにしてください')
    order, effects = config.get('order'), config.get('effects')
    if (not isinstance(order, list) or any(not isinstance(name, str) for name in order)
            or len(order) != len(fields) or set(order) != set(fields)
            or not isinstance(effects, dict) or set(effects) != set(fields)):
        raise ValueError('magic.ymlの魔法一覧が不正です')
    if type(config.get('item_restore_amount')) is not int or config['item_restore_amount'] <= 0:
        raise ValueError('magic.ymlのitem_restore_amountは正の整数にしてください')
    phases = config.get('phases_ms')
    if (not isinstance(phases, dict) or set(phases) != {'prepare', 'charge', 'attack', 'recovery'}
            or any(type(value) is not int or value <= 0 for value in phases.values())):
        raise ValueError('magic.ymlのphases_msは各フェーズを正の整数にしてください')
    for name, keys in fields.items():
        entry = effects[name]
        if not isinstance(entry, dict) or not isinstance(entry.get('name'), str) or not entry['name']:
            raise ValueError(f'magic.ymlの{name}.nameが不正です')
        for key in ('max_uses', *keys):
            if type(entry.get(key)) is not int or entry[key] <= 0:
                raise ValueError(f'magic.ymlの{name}.{key}は正の整数にしてください')
        if name == 'fire' and entry['width_tiles'] % 2 == 0:
            raise ValueError('magic.ymlのfire.width_tilesは奇数にしてください')
    return config


@dataclass
class PlayerState:
    hp: int
    max_hp: int
    attack_power: int
    damage_reduction_percent: int
    gold: int = 0
    dexterity: int = 0
    speed: int = 0
    inventory: dict[str, int] = field(default_factory=dict)
    collected_items: set[str] = field(default_factory=set)
    active_quest: dict | None = None
    guild_rank: str = field(default_factory=lambda: load_settings('guild.yml')['initial_rank'])
    guild_points: int = 0
    weapon_id: str | None = None
    shield_id: str | None = None
    staff_id: str | None = None
    armor_id: str | None = None
    weapon_instances: dict[str, dict] = field(default_factory=dict)
    owned_equipment: dict[str, list[str]] = field(default_factory=lambda: {
        'weapon': [], 'shield': [], 'armor': [], 'staff': []})
    equipment_bonuses: dict[str, int] = field(default_factory=dict)
    equipment_skills: dict[str, dict] = field(default_factory=dict)
    temporary_equipment_definitions: dict[str, dict[str, dict]] = field(default_factory=dict, repr=False)
    light_source_id: str | None = None  # light.ymlのsourcesのキー（カンテラなど）。未装備はNone
    equipment_attack_bonus: int = 0
    equipment_defense_bonus: int = 0
    magic_uses: dict[str, int] = field(default_factory=lambda: {
        name: data['max_uses'] for name, data in load_magic_config()['effects'].items()})
    selected_magic: str = field(default_factory=lambda: load_magic_config()['order'][0])

    def magic_capacity(self, name):
        return max(1, load_magic_config()['effects'][name]['max_uses'] + self.equipment_bonuses.get('mp', 0))

    def add_generated_weapon(self, weapon):
        """抽選済みの武器を個体IDで所持する。"""
        from copy import deepcopy
        weapon_id = weapon['id']
        if (not isinstance(weapon_id, str) or not weapon_id or weapon_id in self.weapon_instances
                or weapon_id in load_settings('weapons.yml')
                or any(weapon_id in items for items in self.owned_equipment.values())):
            raise ValueError('武器の個体IDが不正または重複しています')
        self.weapon_instances[weapon_id] = deepcopy(weapon)
        self.owned_equipment['weapon'].append(weapon_id)
        return weapon_id

    def initialize_legacy_equipment(self, equipped=None):
        """旧セーブでは従来メニューにあった装備と装備中のIDを所持扱いにする。"""
        weapons = load_settings('weapons.yml')
        initial = load_settings('player.yml')['initial_equipment']['weapon']
        owned = {'weapon': [initial] if initial is not None else [],
                 'shield': list(load_settings('shields.yml')),
                 'armor': list(load_settings('armors.yml')),
                 'staff': [key for key, value in weapons.items() if value['weapon_type'] == 'staff']}
        owned['weapon'].extend(key for key in self.weapon_instances if key not in owned['weapon'])
        if equipped is not None:
            for slot, item_id in equipped.items():
                if slot not in owned:
                    raise ValueError('装備部位が不正です')
                if item_id is not None and item_id not in owned[slot]:
                    owned[slot].append(item_id)
        self.set_owned_equipment(owned)

    def set_owned_equipment(self, owned):
        """保存された所有IDを検証して、外部の辞書と独立して保持する。"""
        slots = ('weapon', 'shield', 'armor', 'staff')
        if not isinstance(owned, dict) or set(owned) != set(slots):
            raise ValueError('装備の所持データが不正です')
        definitions = {'weapon': {**load_settings('weapons.yml'), **self.weapon_instances},
                       'shield': load_settings('shields.yml'), 'armor': load_settings('armors.yml'),
                       'staff': load_settings('weapons.yml')}
        for slot in slots:
            items = owned[slot]
            if (not isinstance(items, list) or any(not isinstance(item, str) or not item for item in items)
                    or len(items) != len(set(items)) or any(item not in definitions[slot] for item in items)):
                raise ValueError(f'{slot}の所持データが不正です')
            if slot in ('weapon', 'staff') and any(
                    (definitions[slot][item]['weapon_type'] == 'staff') != (slot == 'staff') for item in items):
                raise ValueError(f'{slot}の装備種別が不正です')
        if set(self.weapon_instances) != (set(owned['weapon']) & set(self.weapon_instances)):
            raise ValueError('生成武器の所持データが不正です')
        self.owned_equipment = {slot: list(owned[slot]) for slot in slots}

    def discard_equipment(self, slot, item_id):
        """未装備の所持品を外し、元の順序と個体を復元するための記録を返す。"""
        if (slot not in self.owned_equipment or item_id is None
                or item_id not in self.owned_equipment[slot] or item_id == getattr(self, f'{slot}_id')):
            raise ValueError('捨てられない装備です')
        index = self.owned_equipment[slot].index(item_id)
        self.owned_equipment[slot].pop(index)
        weapon = self.weapon_instances.pop(item_id, None) if slot == 'weapon' else None
        return {'slot': slot, 'id': item_id, 'index': index, 'weapon': weapon}

    def restore_discarded_equipment(self, record):
        """保存失敗時に破棄した装備を元の位置へ戻す。"""
        slot, item_id, index, weapon = record['slot'], record['id'], record['index'], record['weapon']
        if (slot not in self.owned_equipment or item_id in self.owned_equipment[slot]
                or type(index) is not int or not 0 <= index <= len(self.owned_equipment[slot])
                or (weapon is not None and (slot != 'weapon' or not isinstance(weapon, dict)
                                             or weapon.get('id') != item_id))):
            raise ValueError('復元する装備データが不正です')
        self.owned_equipment[slot].insert(index, item_id)
        if weapon is not None:
            self.weapon_instances[item_id] = weapon

    def discard_weapon(self, weapon_id):
        """装備していない生成武器を手放し、取り除いた内容を返す。"""
        if weapon_id not in self.weapon_instances:
            raise ValueError('捨てられない武器です')
        return self.discard_equipment('weapon', weapon_id)['weapon']

    def weapon_definition(self, weapon_id):
        if weapon_id in self.weapon_instances:
            return self.weapon_instances[weapon_id]
        return load_settings('weapons.yml')[weapon_id]

    def restore_magic_uses(self, amount):
        if type(amount) is not int or amount <= 0:
            raise ValueError('魔法回復量は正の整数にしてください')
        effects = load_magic_config()['effects']
        changed = False
        for name, config in effects.items():
            current = self.magic_uses[name]
            value = min(self.magic_capacity(name), current + amount)
            self.magic_uses[name] = value
            changed |= value != current
        return changed

    @classmethod
    def create(cls, growth=None):
        growth = {} if growth is None else growth
        base = load_settings('player.yml')['base_stats']
        hp = load_settings('combat.yml')['battle']['player']['hp']
        for name, value in (('hp', hp), *base.items(), *growth.items()):
            if type(value) is not int or value < 0 or (name == 'hp' and value == 0):
                raise ValueError(f'{name}の値が不正です')
        if base['damage_reduction_percent'] > 100:
            raise ValueError('基本軽減率は100以下にしてください')
        player = cls(hp, hp, base['attack_power'] + growth.get('attack_power', 0),
                   min(100, base['damage_reduction_percent'] + growth.get('damage_reduction_percent', 0)),
                   gold=load_settings('player.yml')['initial_gold'],
                   dexterity=base['dexterity'] + growth.get('dexterity', 0),
                   speed=base['speed'] + growth.get('speed', 0))
        player.initialize_legacy_equipment()
        equipment = load_settings('player.yml')['initial_equipment']
        player.equip('weapon', equipment['weapon'])
        player.equip('shield', equipment['shield'])
        player.equip('staff', equipment['staff'])
        return player

    def equip(self, slot, item_id):
        if slot not in ('weapon', 'shield', 'staff', 'armor'):
            raise ValueError('装備部位が不正です')
        filename = {'shield': 'shields.yml', 'armor': 'armors.yml', 'weapon': 'weapons.yml', 'staff': 'weapons.yml'}[slot]
        definitions = {**load_settings(filename), **self.temporary_equipment_definitions.get(slot, {})}
        if slot == 'weapon':
            definitions = {**definitions, **self.weapon_instances}
        if item_id is not None and item_id not in definitions:
            raise ValueError(f'装備が見つかりません: {item_id}')
        if (item_id is not None and item_id not in self.owned_equipment[slot]
                and item_id not in self.temporary_equipment_definitions.get(slot, {})):
            raise ValueError(f'所持していない装備です: {item_id}')
        if item_id is not None and slot in ('weapon', 'staff'):
            is_staff = definitions[item_id]['weapon_type'] == 'staff'
            if is_staff != (slot == 'staff'):
                raise ValueError('装備部位と武器種が一致しません')
        if slot == 'staff':
            self.staff_id = item_id
            return
        if slot == 'armor':
            self.armor_id = item_id
            self._apply_equipment_bonuses()
            return
        if slot == 'weapon' and item_id in self.weapon_instances:
            self.attack_power -= self.equipment_attack_bonus
            self.equipment_attack_bonus = 0
            self.weapon_id = item_id
            self._apply_equipment_bonuses()
            return
        key = 'attack_power' if slot == 'weapon' else 'defense_percent'
        bonus = 0 if item_id is None else definitions[item_id][key]
        if type(bonus) is not int or bonus < 0 or (slot == 'shield' and bonus > 100):
            raise ValueError(f'装備の{key}が不正です')
        if slot == 'weapon':
            self.attack_power += bonus - self.equipment_attack_bonus
            self.equipment_attack_bonus = bonus
            self.weapon_id = item_id
        else:
            self.damage_reduction_percent += bonus - self.equipment_defense_bonus
            self.equipment_defense_bonus = bonus
            self.shield_id = item_id
        self._apply_equipment_bonuses()

    def _apply_equipment_bonuses(self):
        """装備の補正を再集計し、前回との差だけ基本能力へ適用する。"""
        previous = self.equipment_bonuses
        totals = dict.fromkeys(('attack', 'defense', 'speed', 'detection', 'regen', 'hp', 'mp'), 0)
        skills = {}
        definitions = []
        if self.weapon_id in self.weapon_instances:
            weapon = self.weapon_instances[self.weapon_id]
            definitions.append(weapon)
            totals['attack'] += weapon['base_attack']
        if self.armor_id is not None:
            definitions.append({**load_settings('armors.yml'),
                                **self.temporary_equipment_definitions.get('armor', {})}[self.armor_id])
        if self.shield_id is not None:
            definitions.append({**load_settings('shields.yml'),
                                **self.temporary_equipment_definitions.get('shield', {})}[self.shield_id])
        for definition in definitions:
            for key, value in definition.get('bonuses', {}).items():
                if key not in totals or type(value) is not int:
                    raise ValueError('装備の能力補正が不正です')
                totals[key] += value
            skill = definition.get('skill')
            if skill:
                entry = skills.setdefault(skill['id'], dict.fromkeys(('count', 'chance', 'power', 'duration_ms', 'distance'), 0))
                for key in entry:
                    entry[key] += skill[key]
        self.attack_power += totals['attack'] - previous.get('attack', 0)
        self.damage_reduction_percent += totals['defense'] - previous.get('defense', 0)
        self.speed += totals['speed'] - previous.get('speed', 0)
        self.max_hp += totals['hp'] - previous.get('hp', 0)
        self.hp = min(self.hp, self.max_hp)
        self.equipment_bonuses, self.equipment_skills = totals, skills
        for name in self.magic_uses:
            self.magic_uses[name] = min(self.magic_uses[name], self.magic_capacity(name))

    def take_damage(self, amount):
        if type(amount) is not int or amount < 0:
            raise ValueError('ダメージは0以上の整数にしてください')
        self.hp = max(0, self.hp - amount)

    def heal(self, amount):
        if type(amount) is not int or amount < 0:
            raise ValueError('回復量は0以上の整数にしてください')
        self.hp = min(self.max_hp, self.hp + amount)


class PlayerStatusRules:
    """主人公の能力値を命中率と歩行時間に変換する。"""

    def __init__(self, settings):
        self.settings = settings
        for key, value in settings.items():
            if type(value) is not int or value < 0:
                raise ValueError(f'{key}は0以上の整数にしてください')
        if settings['speed_reference'] == 0 or settings['minimum_walk_duration_ms'] == 0:
            raise ValueError('速度の基準値と最短歩行時間は1以上にしてください')

    def hit_percent(self, player):
        c = self.settings
        value = c['hit_base_percent'] + (player.dexterity - c['hit_reference_dexterity']) * c['hit_percent_per_dexterity']
        return max(0, min(100, value))

    def walk_duration_ms(self, player, base_duration):
        c = self.settings
        return max(c['minimum_walk_duration_ms'], round(base_duration * c['speed_reference'] / max(1, player.speed)))
