"""ギルドの依頼、必要な品、報告時の報酬を管理する。"""

from random import randint
from decimal import Decimal
from math import isfinite

from game.system.configuration import load_settings
from game.system.gameplay.enemy.catalog import resolve_enemies


class GuildRequests:
    def __init__(self, player, *, random_count=randint):
        self.player = player
        self.settings = load_settings('guild.yml')
        self.items = load_settings('items.yml')
        self.enemies = resolve_enemies(load_settings('enemies.yml'))
        self.receptionist = load_settings('npcs.yml')['npcs'][self.settings['receptionist_id']]
        self.random_count = random_count
        self.offers = []
        if player.active_quest is not None:
            self._validate_quest(player.active_quest)

    def _validate_quest(self, quest):
        if (not isinstance(quest, dict) or quest.get('type') not in ('hunt', 'delivery')
                or not isinstance(quest.get('target'), str) or quest.get('item') not in self.items
                or type(quest.get('quantity')) is not int or quest['quantity'] < 1
                or type(quest.get('reward')) is not int or quest['reward'] < 0
                or not isinstance(quest.get('name'), str) or not quest['name']):
            raise ValueError('ギルド依頼のセーブデータが不正です')

    def refresh_offers(self):
        offers = []
        for entry in self.settings['requests']:
            kind, target, limits = entry['type'], entry['target'], entry['quantity']
            template_id = entry['template']
            templates = self.settings['templates']
            if not isinstance(templates, dict) or template_id not in templates:
                raise ValueError('ギルド依頼のテンプレートが不正です')
            template = templates[template_id]
            if not isinstance(template, dict) or not isinstance(template.get('label'), str) or not template['label']:
                raise ValueError('ギルド依頼のテンプレート名が不正です')
            multiplier = entry['reward_multiplier'] if 'reward_multiplier' in entry else template['reward_multiplier']
            if (kind not in ('hunt', 'delivery') or not isinstance(limits, list) or len(limits) != 2
                    or any(type(n) is not int or n < 1 for n in limits) or limits[0] > limits[1]
                    or type(multiplier) not in (int, float) or not isfinite(multiplier) or multiplier < 0):
                raise ValueError('ギルド依頼の種類・必要数・報酬倍率が不正です')
            definition = self.enemies[target] if kind == 'hunt' else self.items[target]
            item = definition['guild_proof_item'] if kind == 'hunt' else target
            unit = definition['guild_reward_gold'] if kind == 'hunt' else definition['price']
            if item not in self.items or type(unit) is not int or unit < 0:
                raise ValueError('ギルド依頼の対象または報酬が不正です')
            count = self.random_count(*limits)
            buy_multiplier = self.receptionist['trade']['buy_price_multiplier'] if kind == 'delivery' else 1
            if type(buy_multiplier) not in (int, float) or not isfinite(buy_multiplier) or buy_multiplier < 0:
                raise ValueError('NPCの買い取り倍率が不正です')
            offers.append({'type': kind, 'target': target, 'item': item, 'quantity': count,
                           'reward': int(Decimal(unit) * count * Decimal(str(buy_multiplier)) * Decimal(str(multiplier))),
                           'name': definition['name'], 'template': template_id, 'label': template['label']})
        self.offers = offers

    def accept(self, index):
        if self.player.active_quest is not None:
            return '受注できる依頼は1件までです'
        self.player.active_quest = dict(self.offers[index])
        return '依頼を受注しました'

    def report(self):
        quest = self.player.active_quest
        if quest is None:
            return '受注中の依頼はありません'
        count = self.player.inventory.get(quest['item'], 0)
        if count < quest['quantity']:
            return f'必要な品が足りません（{count} / {quest["quantity"]}）'
        remaining = count - quest['quantity']
        if remaining:
            self.player.inventory[quest['item']] = remaining
        else:
            del self.player.inventory[quest['item']]
        self.player.gold += quest['reward']
        self.player.active_quest = None
        return f'依頼達成！ {quest["reward"]}ゴールドを受け取りました'

    def cancel(self):
        if self.player.active_quest is None:
            return '受注中の依頼はありません'
        self.player.active_quest = None
        return '依頼をキャンセルしました'
