"""プレイ中の主人公のHPと能力を保持する。"""

from dataclasses import dataclass, field

from game.system.configuration import load_settings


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
        return cls(hp, hp, base['attack_power'] + growth.get('attack_power', 0),
                   min(100, base['damage_reduction_percent'] + growth.get('damage_reduction_percent', 0)),
                   gold=load_settings('player.yml')['initial_gold'],
                   dexterity=base['dexterity'] + growth.get('dexterity', 0),
                   speed=base['speed'] + growth.get('speed', 0))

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
