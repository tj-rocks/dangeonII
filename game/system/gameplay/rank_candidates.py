"""武器・道具の出現ランク範囲を検証し、階層ランクに合う候補を返す。

各定義は`min_rank`と`max_rank`を持つ。比較は`guild.yml`の`ranks`の並び順で行い、両端を含む。
ここは候補を選ぶだけで、武器の生成や性能の自動決定は行わない。
"""

from game.system.configuration import load_settings


def _ranks() -> list[str]:
    ranks = load_settings('guild.yml')['ranks']
    if (not isinstance(ranks, list) or not ranks or any(type(r) is not str for r in ranks)
            or len(set(ranks)) != len(ranks)):
        raise ValueError('guild.ymlのranksは重複しない文字列の一覧にしてください')
    return ranks


def rank_index(rank: str, ranks: list[str] | None = None) -> int:
    """ranksの順序での位置。未知のランクや文字列以外はValueError。"""
    ranks = _ranks() if ranks is None else ranks
    if type(rank) is not str or rank not in ranks:
        raise ValueError(f'ランクはguild.ymlのranksから指定してください: {rank!r}')
    return ranks.index(rank)


def rank_range(definition_id: str, definition: dict, ranks: list[str] | None = None) -> tuple[int, int]:
    """定義のmin_rank・max_rankを検証し、ranks上の位置(最小, 最大)を返す。"""
    ranks = _ranks() if ranks is None else ranks
    if not isinstance(definition, dict):
        raise ValueError(f'{definition_id}: 定義はマッピングにしてください')
    positions = []
    for key in ('min_rank', 'max_rank'):
        if key not in definition:
            raise ValueError(f'{definition_id}: {key}がありません')
        try:
            positions.append(rank_index(definition[key], ranks))
        except ValueError as error:
            raise ValueError(f'{definition_id}の{key}が不正です: {definition[key]!r}') from error
    if positions[0] > positions[1]:
        raise ValueError(f'{definition_id}: min_rank({definition["min_rank"]})がmax_rank'
                         f'({definition["max_rank"]})より上です')
    return positions[0], positions[1]


def candidates_for_rank(definitions: dict, rank: str) -> list[str]:
    """階層ランクが出現範囲に入る定義IDを、定義ファイルの順で返す。

    範囲が不正な定義が1つでもあれば、対象外でもValueErrorにする。
    """
    ranks = _ranks()
    floor_position = rank_index(rank, ranks)
    ranges = {key: rank_range(key, value, ranks) for key, value in definitions.items()}
    return [key for key, (low, high) in ranges.items() if low <= floor_position <= high]


def weapon_candidates(rank: str) -> list[str]:
    """weapons.ymlから階層ランクに出現できる武器IDを返す。"""
    return candidates_for_rank(load_settings('weapons.yml'), rank)


def _random_spawn_flags(definitions: dict) -> dict[str, bool]:
    """全道具のrandom_spawnを検証して返す。不足・bool以外はValueError。"""
    flags = {}
    for key, value in definitions.items():
        if not isinstance(value, dict) or 'random_spawn' not in value:
            raise ValueError(f'{key}: random_spawnがありません')
        if type(value['random_spawn']) is not bool:
            raise ValueError(f'{key}: random_spawnはtrue/falseにしてください: {value["random_spawn"]!r}')
        flags[key] = value['random_spawn']
    return flags


def _random_candidates(definitions: dict, rank: str) -> list[str]:
    """階層ランクに合い、かつrandom_spawnがtrueの道具IDを定義ファイル順で返す。"""
    flags = _random_spawn_flags(definitions)
    return [key for key in candidates_for_rank(definitions, rank) if flags[key]]


def item_candidates(rank: str) -> list[str]:
    """items.ymlから階層ランクに出現でき、通常のランダム配置対象（random_spawn: true）の道具IDを返す。"""
    return _random_candidates(load_settings('items.yml'), rank)


def filter_items_for_rank(item_ids: list[str], rank: str) -> list[str]:
    """指定された道具IDのうち、階層ランクに出現でき通常ランダム配置対象のものだけを元の順で返す。

    未知の道具IDはValueError。数や順序は変えず、範囲外とrandom_spawn: falseを取り除くだけ。
    """
    definitions = load_settings('items.yml')
    unknown = sorted({name for name in item_ids if name not in definitions})
    if unknown:
        raise ValueError(f'items.ymlに無い道具です: {unknown}')
    allowed = set(_random_candidates(definitions, rank))
    return [name for name in item_ids if name in allowed]
