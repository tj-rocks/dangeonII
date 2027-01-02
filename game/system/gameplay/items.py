"""アイテム使用時のイベントと消費を管理する。"""

from game.system.gameplay.buff import Buff
from game.system.configuration import load_settings


class ItemEvent:
    def __init__(self, player, definitions):
        self.player = player
        self.definitions = definitions
        self.buff = Buff()
        self.capacity = load_settings('player.yml')['inventory_slots']
        if type(self.capacity) is not int or self.capacity < 0:
            raise ValueError('inventory_slotsは0以上の整数にしてください')
        self.events = {'use_heal_portion': self.use_heal_portion,
                       'use_magic_recovery': self.use_magic_recovery}

    def acquire(self, item_id):
        item = self.definitions[item_id]
        if sum(self.player.inventory.values()) + len(self.player.weapon_instances) >= self.capacity:
            return False, 'インベントリがいっぱいです'
        self.player.inventory[item_id] = self.player.inventory.get(item_id, 0) + 1
        return True, f'{item["name"]}を取得しました'

    def use(self, item_id):
        item = self.definitions[item_id]
        if self.player.inventory.get(item_id, 0) <= 0:
            raise ValueError(f'所持していないアイテム: {item_id}')
        event = item['event']
        if event is None:
            return 'このアイテムは使用できません'
        if event not in self.events:
            raise ValueError(f'未知のアイテムイベント: {event}')
        if not self.events[event](item):
            return '魔法の使用回数は満タンです' if event == 'use_magic_recovery' else 'HPは満タンです'
        self.player.inventory[item_id] -= 1
        if self.player.inventory[item_id] == 0:
            del self.player.inventory[item_id]
        return f'{item["name"]}を使いました'

    def use_heal_portion(self, item):
        return self.buff.heal(self.player, item['recovery_amount'])

    def use_magic_recovery(self, item):
        return self.player.restore_magic_uses(load_settings('magic.yml')['item_restore_amount'])
