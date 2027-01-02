"""変更箇所に応じたテスト選択。"""
from tool.run_tests import load_scope, select

FILES = {'test/full/test_battle.py', 'test/full/test_guild.py', 'test/full/test_new_area.py'}


def test_selection_depends_on_changed_place():
    scope = load_scope()
    assert select(['docs/class_methods.md'], scope, FILES) == (None, [])
    reason, targets = select(['game/value/guild.yml'], scope, FILES)
    assert reason is None and 'test/full/test_guild.py' in targets and 'test/full/test_battle.py' not in targets
    assert 'test/full/test_new_area.py' in targets  # 未分類のテストは常に実行
    assert select(['game/system/configuration.py'], scope, FILES)[1] == ['test']
    assert select(['game/new_module.py'], scope, FILES)[1] == ['test']
