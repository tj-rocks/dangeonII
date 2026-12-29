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
    light_source_id: str | None = None  # light.ymlのsourcesのキー（カンテラなど）。未装備はNone
    equipment_attack_bonus: int = 0
    equipment_defense_bonus: int = 0
    magic_uses: dict[str, int] = field(default_factory=lambda: {
        name: data['max_uses'] for name, data in load_magic_config()['effects'].items()})
    selected_magic: str = field(default_factory=lambda: load_magic_config()['order'][0])

    def restore_magic_uses(self, amount):
        if type(amount) is not int or amount <= 0:
            raise ValueError('魔法回復量は正の整数にしてください')
        effects = load_magic_config()['effects']
        changed = False
        for name, config in effects.items():
            current = self.magic_uses[name]
            value = min(config['max_uses'], current + amount)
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
        equipment = load_settings('player.yml')['initial_equipment']
        player.equip('weapon', equipment['weapon'])
        player.equip('shield', equipment['shield'])
        player.equip('staff', equipment['staff'])
        return player

    def equip(self, slot, item_id):
        if slot not in ('weapon', 'shield', 'staff'):
            raise ValueError('装備部位が不正です')
        definitions = load_settings('shields.yml' if slot == 'shield' else 'weapons.yml')
        if item_id is not None and item_id not in definitions:
            raise ValueError(f'装備が見つかりません: {item_id}')
        if item_id is not None and slot in ('weapon', 'staff'):
            is_staff = definitions[item_id]['weapon_type'] == 'staff'
            if is_staff != (slot == 'staff'):
                raise ValueError('装備部位と武器種が一致しません')
        if slot == 'staff':
            self.staff_id = item_id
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
