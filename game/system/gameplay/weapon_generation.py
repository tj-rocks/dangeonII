"""ランクの予算を使い、武器個体の能力を取得時に抽選する。"""

from copy import deepcopy
from random import Random
from uuid import uuid4

from game.system.configuration import load_settings


def generate_weapon(rank, archetype, weapon_type, rng=None):
    """武器の抽選結果を独立した保存可能な辞書として返す。"""
    config = load_settings('weapon_generation.yml')
    ranks = load_settings('guild.yml')['ranks']
    if rank not in ranks or set(config['ranks']) != set(ranks):
        raise ValueError('武器ランクが不正です')
    if archetype not in config['archetypes'] or weapon_type not in config['weapon_types']:
        raise ValueError('武器の系統または武器種が不正です')
    rng = Random() if rng is None else rng
    rank_config = config['ranks'][rank]
    family = config['archetypes'][archetype]
    unit = config['stat_units']
    weights = family['weights']
    if (set(weights) != set(unit) or any(type(value) is not int or value <= 0 for value in weights.values())
            or type(rank_config['budget']) is not int or rank_config['budget'] < 0
            or type(rank_config['base_attack']) is not int or rank_config['base_attack'] < 0
            or not family['penalties'] or any(key not in unit for key in family['penalties'])
            or not family['skills'] or any(key not in config['skills'] for key in family['skills'])):
        raise ValueError('武器生成の予算・重み・系統設定が不正です')
    points = dict.fromkeys(unit, 0)
    available = rank_config['budget']
    if rng.random() < config['penalty_probability']:
        penalty = rng.choice(family['penalties'])
        penalty_points = rng.randint(1, config['max_penalty_points'])
        points[penalty] -= penalty_points
        available += penalty_points
    else:
        penalty = None
    choices = [key for key in unit if key != penalty]
    for _ in range(available):
        key = rng.choices(choices, weights=[weights[key] for key in choices], k=1)[0]
        points[key] += 1
    skill = None
    if ranks.index(rank) >= ranks.index(config['skill_min_rank']):
        skill_id = rng.choice(family['skills'])
        skill = {'id': skill_id, 'count': 1, **deepcopy(config['skills'][skill_id])}
    visual_id = config['weapon_types'][weapon_type]['visual']
    visual = deepcopy(load_settings('weapons.yml')[visual_id])
    return {**visual, 'id': f'weapon_{uuid4().hex}', 'rank': rank, 'archetype': archetype,
            'weapon_type': weapon_type, 'visual': config['weapon_types'][weapon_type]['visual'],
            'name': f"{family['name']}の{config['weapon_types'][weapon_type]['name']}",
            'base_attack': rank_config['base_attack'], 'budget': rank_config['budget'],
            'points': points, 'bonuses': {key: value * unit[key] for key, value in points.items()},
            'skill': skill}
