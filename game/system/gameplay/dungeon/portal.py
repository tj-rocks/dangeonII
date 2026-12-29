"""ポータル移動の履歴と生成ダンジョンの出口を管理する。"""


class PortalTravel:
    """固定マップ間と生成ダンジョンの直前の入口を管理する。"""

    def __init__(self):
        self.previous = None
        self.dungeon_returns = []

    def enter_dungeon(self, journey, explorations, position):
        """階層内の入口から別のダンジョンへ入るとき、戻り先を保持する。"""
        self.dungeon_returns.append((journey, explorations, tuple(position)))

    def leave_dungeon(self):
        """直前のダンジョン内の入口へ戻る。なければNone。"""
        return self.dungeon_returns.pop() if self.dungeon_returns else None

    def arrival_position(self, destination):
        """直前のマップに戻る場合は、そこから入った位置を返す。"""
        if self.previous is not None and destination == self.previous[0]:
            return self.previous[1]
        return None

    def remember(self, map_id, position):
        self.previous = (map_id, tuple(position))

    def dungeon_exit(self, position):
        """生成ダンジョンから直前の固定マップへ戻る出口を用意する。"""
        if self.previous is None or self.previous[0] is None:
            raise ValueError('ダンジョンへの入口が記録されていません。')
        return {tuple(position): {'destination_map': self.previous[0], 'return_position': list(position)}}
