"""ギルドの依頼、必要な品、報告時の報酬を管理する。"""

from random import randint
from decimal import Decimal
from math import isfinite

from game.system.configuration import load_settings
from game.system.gameplay.enemy.catalog import resolve_enemies


def proof_quest_shortfall(quest, enemy_id, proof_item, secured):
    """討伐の証があと何個必要か。通常の討伐依頼・昇格試験で依頼対象がenemy_idの時だけ正の数を返す。

    secured は所持＋現在フロアの未回収＋配置待ちの合計。依頼なし・納品依頼・別の敵は0。
    """
    if (not isinstance(quest, dict) or quest.get('type') != 'hunt' or enemy_id is None
            or quest.get('target') != enemy_id or quest.get('item') != proof_item):
        return 0
    return max(0, quest['quantity'] - secured)


def quest_progress(quest, inventory):
    """受注中の依頼の進捗。通常メニュー・ギルドメニュー・報告で共通に使う判定。

    討伐依頼・昇格試験は拾って持ち物に入った討伐の証の数、納品依頼は所持している品の数で数える。
    落ちたがまだ拾っていない証は持ち物にないので数えない。kindは'hunt'・'delivery'・'promotion'。
    """
    count = inventory.get(quest['item'], 0)
    return {'kind': 'promotion' if 'promotion' in quest else quest['type'],
            'count': count, 'required': quest['quantity'], 'done': count >= quest['quantity']}


def migrate_legacy_promotion(quest):
    """旧セーブの受注済み昇格試験（証の納品型）を、敵討伐型へその場で変換する。

    証を落とす敵はguild.ymlの試験の敵、なければ同じ証を持つ最初の敵から決める。
    決められない場合は納品型のまま残し、所持品での報告だけ可能にする。
    """
    if not isinstance(quest, dict) or 'promotion' not in quest or quest.get('type') != 'delivery':
        return quest
    enemies = resolve_enemies(load_settings('enemies.yml'))
    promotion = quest['promotion']
    exam = (load_settings('guild.yml').get('promotion') or {}).get(promotion.get('to') if isinstance(promotion, dict) else None)
    candidates = [exam['exam']['enemy']] if isinstance(exam, dict) and isinstance(exam.get('exam'), dict) else []
    candidates += list(enemies)
    enemy_id = next((e for e in candidates if e in enemies and enemies[e].get('guild_proof_item') == quest.get('item')), None)
    if enemy_id is not None:
        quest.update(type='hunt', target=enemy_id, name=enemies[enemy_id]['name'])
    return quest


class GuildRequests:
    def __init__(self, player, *, random_count=randint):
        self.player = player
        self.settings = load_settings('guild.yml')
        self.items = load_settings('items.yml')
        self.enemies = resolve_enemies(load_settings('enemies.yml'))
        self.receptionist = load_settings('npcs.yml')['npcs'][self.settings['receptionist_id']]
        self.random_count = random_count
        self.offers = []
        self._promotion_rules()  # 設定不正は起動時に明示的なエラーにする
        if player.active_quest is not None:
            self._validate_quest(player.active_quest)
            migrate_legacy_promotion(player.active_quest)

    def _promotion_rules(self):
        """promotionの設定を検証して返す。不足・型違い・不整合はValueError。"""
        ranks, rules = self.settings.get('ranks'), self.settings.get('promotion')
        if (not isinstance(ranks, list) or not ranks or any(type(r) is not str for r in ranks)
                or len(set(ranks)) != len(ranks)):
            raise ValueError('guild.ymlのranksは重複しない文字列の一覧にしてください')
        if self.settings.get('initial_rank') not in ranks:
            raise ValueError('guild.ymlのinitial_rankはranksから指定してください')
        if not isinstance(rules, dict) or set(rules) != set(ranks):
            raise ValueError('guild.ymlのpromotionはranksの全ランクをキーにしたマッピングにしてください')
        for rank, rule in rules.items():
            if not isinstance(rule, dict) or set(rule) != {'required_points', 'exam'}:
                raise ValueError(f'promotion.{rank}にはrequired_pointsとexamを指定してください')
            points, exam = rule['required_points'], rule['exam']
            if points is not None and (type(points) is not int or points < 0):
                raise ValueError(f'promotion.{rank}.required_pointsは0以上の整数かnullにしてください')
            if exam is None:
                continue
            if points is None:
                raise ValueError(f'promotion.{rank}: 試験があるのにrequired_pointsがありません')
            if (not isinstance(exam, dict) or set(exam) != {'label', 'enemy', 'quantity', 'reward_gold'}
                    or not isinstance(exam['label'], str) or not exam['label']
                    or exam['enemy'] not in self.enemies
                    or self.enemies[exam['enemy']].get('guild_proof_item') not in self.items
                    or type(exam['quantity']) is not int or exam['quantity'] < 1
                    or type(exam['reward_gold']) is not int or exam['reward_gold'] < 0):
                raise ValueError(f'promotion.{rank}.examの試験内容が不正です'
                                 '（label・討伐の証を持つenemy・1以上のquantity・0以上のreward_gold）')
        return rules

    def promotion_status(self):
        """現在ランクの次ランクへの昇格状況。最上位・未定のランクはtarget=None。

        keys: current, target, required_points, points, exam, can_take（試験を受けられるか）。
        """
        rules = self._promotion_rules()
        ranks = self.settings['ranks']
        current = self.player.guild_rank
        if current not in ranks:
            raise ValueError(f'ギルドランクが不正です: {current!r}')
        position = ranks.index(current)
        status = {'current': current, 'target': None, 'required_points': None,
                  'points': self.player.guild_points, 'exam': None, 'can_take': False}
        if position + 1 >= len(ranks):
            return status
        target = ranks[position + 1]
        rule = rules[target]
        if rule['required_points'] is None or rule['exam'] is None:
            return status  # 条件・試験が未定のランクへは昇格不可
        status.update(target=target, required_points=rule['required_points'], exam=rule['exam'],
                      can_take=self.player.guild_points >= rule['required_points'])
        return status

    def accept_promotion(self):
        """条件を満たす次ランクの昇格試験を、通常依頼と同じ1件の受注枠で受注する。"""
        if self.player.active_quest is not None:
            return '受注できる依頼は1件までです'
        status = self.promotion_status()
        if status['target'] is None:
            return '現在受けられる昇格試験はありません'
        if not status['can_take']:
            return f'累計GPが足りません（{status["points"]} / {status["required_points"]}）'
        exam = status['exam']
        enemy = self.enemies[exam['enemy']]
        self.player.active_quest = {
            'type': 'hunt', 'target': exam['enemy'], 'item': enemy['guild_proof_item'],
            'quantity': exam['quantity'], 'reward': exam['reward_gold'], 'guild_points': 0,
            'name': enemy['name'], 'template': None, 'label': exam['label'],
            'promotion': {'from': status['current'], 'to': status['target']}}
        return f'{status["target"]}ランクへの昇格試験を受注しました'

    def _validate_quest(self, quest):
        if isinstance(quest, dict) and 'promotion' in quest:
            ranks, promotion = self.settings['ranks'], quest['promotion']
            if (not isinstance(promotion, dict) or set(promotion) != {'from', 'to'}
                    or promotion['from'] not in ranks or promotion['to'] not in ranks
                    or ranks.index(promotion['to']) != ranks.index(promotion['from']) + 1
                    or quest.get('type') not in ('hunt', 'delivery')  # deliveryは旧セーブの昇格試験
                    or quest.get('guild_points') != 0):
                raise ValueError('昇格試験のセーブデータが不正です')
        if (not isinstance(quest, dict) or quest.get('type') not in ('hunt', 'delivery')
                or not isinstance(quest.get('target'), str) or quest.get('item') not in self.items
                or type(quest.get('quantity')) is not int or quest['quantity'] < 1
                or type(quest.get('reward')) is not int or quest['reward'] < 0
                or ('guild_points' in quest and (type(quest['guild_points']) is not int or quest['guild_points'] < 0))
                or not isinstance(quest.get('name'), str) or not quest['name']):
            raise ValueError('ギルド依頼のセーブデータが不正です')

    @staticmethod
    def _multiplier(value):
        if type(value) not in (int, float) or not isfinite(value) or value < 0:
            raise ValueError('ギルド依頼の倍率が不正です')
        return Decimal(str(value))

    @staticmethod
    def _base_points(definition):
        base = definition.get('guild_points')
        if type(base) is not int or base < 0:
            raise ValueError('ギルドGPの基本値が不正です')
        return base

    def quest_points(self, quest):
        """依頼の報酬GP。生成時に確定した値を使い、GPのない旧セーブの依頼だけ現在の設定から算出する。"""
        if 'guild_points' in quest:
            return quest['guild_points']
        definition = (self.enemies if quest['type'] == 'hunt' else self.items).get(quest['target'])
        if definition is None:
            return 0  # 対象の定義が消えた旧依頼はGPなしで報告できるようにする
        template = self.settings['templates'].get(quest.get('template'))
        multiplier = self._multiplier(template['points_multiplier']) if isinstance(template, dict) else Decimal(1)
        return int(Decimal(self._base_points(definition)) * quest['quantity'] * multiplier)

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
            points_multiplier = (entry['points_multiplier'] if 'points_multiplier' in entry
                                 else template['points_multiplier'])
            if (kind not in ('hunt', 'delivery') or not isinstance(limits, list) or len(limits) != 2
                    or any(type(n) is not int or n < 1 for n in limits) or limits[0] > limits[1]
                    or type(multiplier) not in (int, float) or not isfinite(multiplier) or multiplier < 0):
                raise ValueError('ギルド依頼の種類・必要数・報酬倍率が不正です')
            definition = self.enemies[target] if kind == 'hunt' else self.items[target]
            item = definition['guild_proof_item'] if kind == 'hunt' else target
            unit = definition['guild_reward_gold'] if kind == 'hunt' else definition['price']
            if item not in self.items or type(unit) is not int or unit < 0:
                raise ValueError('ギルド依頼の対象または報酬が不正です')
            base_points = self._base_points(definition)
            points_multiplier = self._multiplier(points_multiplier)
            count = self.random_count(*limits)
            buy_multiplier = self.receptionist['trade']['buy_price_multiplier'] if kind == 'delivery' else 1
            if type(buy_multiplier) not in (int, float) or not isfinite(buy_multiplier) or buy_multiplier < 0:
                raise ValueError('NPCの買い取り倍率が不正です')
            offers.append({'type': kind, 'target': target, 'item': item, 'quantity': count,
                           'reward': int(Decimal(unit) * count * Decimal(str(buy_multiplier)) * Decimal(str(multiplier))),
                           'guild_points': int(Decimal(base_points) * count * points_multiplier),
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
        progress = quest_progress(quest, self.player.inventory)
        count = progress['count']
        if not progress['done']:
            return f'必要な品が足りません（{count} / {quest["quantity"]}）'
        points = self.quest_points(quest)
        promotion = quest.get('promotion')
        if promotion is not None:
            # 保存済みの試験が今のランク・GPと食い違う場合は昇格させない（1回の試験で1ランクだけ上げる）
            if self.player.guild_rank != promotion['from']:
                return '昇格試験の対象ランクが現在のランクと一致しません。キャンセルしてください'
            required = self._promotion_rules()[promotion['to']]['required_points']
            if required is None or self.player.guild_points < required:
                return '累計GPが昇格条件を満たしていません。キャンセルしてください'
        # 通常依頼でGPが初めて昇格条件に届いたかを判定する（試験の報告・既に条件達成済みの場合は通知しない）
        was_takable = promotion is None and self.promotion_status()['can_take']
        remaining = count - quest['quantity']
        if remaining:
            self.player.inventory[quest['item']] = remaining
        else:
            del self.player.inventory[quest['item']]
        self.player.gold += quest['reward']
        self.player.guild_points += points
        self.player.active_quest = None
        if promotion is not None:
            self.player.guild_rank = promotion['to']
            return f'昇格試験達成！ {promotion["to"]}ランクに昇格し、{quest["reward"]}ゴールドを受け取りました'
        message = f'依頼達成！ {quest["reward"]}ゴールドとギルドGP {points}を受け取りました'
        status = self.promotion_status()
        if not was_takable and status['can_take']:
            message += (f'\n累計GPが{status["required_points"]}に達しました！'
                        f'受付の「昇格試験」で{status["current"]}→{status["target"]}ランクの昇格試験を受けられます')
        return message

    def cancel(self):
        if self.player.active_quest is None:
            return '受注中の依頼はありません'
        self.player.active_quest = None
        return '依頼をキャンセルしました'
