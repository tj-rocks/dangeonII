"""敵の共通値・種族・個体を重ね、出現と描画で使う設定を返す。"""

from math import isfinite


def resolve_enemies(settings: dict) -> dict:
    """個体の明示値（nullを含む）で種族と共通値を上書きする。"""
    result = {}
    for enemy_id, individual in settings['enemies'].items():
        family = settings['families'][individual['inherits']]
        enemy = {**settings['enemy_defaults'], **family, **individual}
        detection = enemy['detection_range_tiles']
        lost = enemy['lose_sight_range_tiles']
        if (type(detection) is not int or type(lost) is not int or detection < 0 or lost < detection):
            raise ValueError(f'{enemy_id}: 感知距離は0以上、見失う距離は感知距離以上にしてください')
        hue = enemy['hue_shift_deg']
        if hue is not None and not (type(hue) is int or type(hue) is float and isfinite(hue)):
            raise ValueError(f'{enemy_id}.hue_shift_degは有限の数値かnullにしてください')
        result[enemy_id] = enemy
    return result
