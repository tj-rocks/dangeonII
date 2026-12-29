"""アイテムや魔法から使う共通の状態変化。"""


class Buff:
    def heal(self, target, amount):
        """HPを回復し、実際に回復したかを返す。"""
        previous_hp = target.hp
        target.heal(amount)
        return target.hp > previous_hp
