"""変更したファイルに応じて実行するテストを選ぶ。

python -m tool.run_tests              未コミットの変更から自動で選ぶ
python -m tool.run_tests FILE ...     指定したファイルの変更として選ぶ
python -m tool.run_tests --smoke      回帰とユースケースだけ
python -m tool.run_tests --full       全数
python -m tool.run_tests --list       実行せず、選んだ内容だけ表示する
"""
import argparse
import os
import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_scope():
    return yaml.safe_load((ROOT / 'test/scope.yml').read_text(encoding='utf-8'))


def changed_files():
    """HEADとの差分と未追跡ファイル。"""
    def git(*args):
        result = subprocess.run(['git', *args, '-z'], cwd=ROOT, capture_output=True, check=True)
        return [name for name in result.stdout.decode('utf-8').split('\0') if name]

    return sorted(set(git('diff', '--name-only', 'HEAD') + git('ls-files', '--others', '--exclude-standard')))


def _matches(name, patterns):
    return any(fnmatch(name, pattern) for pattern in patterns)


def select(files, scope, test_files):
    """(全数が必要な理由, 実行対象) を返す。理由があるときの対象は['test']。"""
    categories = scope['categories'].values()
    picked = set()
    for name in files:
        if _matches(name, scope['full']):
            return f'共通部分の変更: {name}', ['test']
        if _matches(name, scope['ignore']):
            continue
        if name.startswith('test/'):
            if name in test_files:
                picked.add(name)
            elif name.startswith('test/full/') and name.endswith('.py'):
                continue  # 削除されたテスト
            continue
        hits = [category for category in categories if _matches(name, category['sources'])]
        if not hits:
            return f'分類にないファイルの変更: {name}', ['test']
        for category in hits:
            picked.update(path for path in test_files
                          if _matches(Path(path).stem.removeprefix('test_'), category['tests']))
    if not picked and all(_matches(name, scope['ignore']) for name in files):
        return None, []
    # どの分類にも入っていないテストは、取りこぼさないよう常に含める。
    picked.update(path for path in test_files
                  if not any(_matches(Path(path).stem.removeprefix('test_'), c['tests']) for c in categories))
    always = [path for path in scope['always']]
    return None, always + sorted(path for path in picked if not _matches(path, [f'{p}/*' for p in always]))


def main():
    parser = argparse.ArgumentParser(description='変更内容に応じたテストを実行する')
    parser.add_argument('files', nargs='*', help='変更したファイル（省略時はgitの差分）')
    level = parser.add_mutually_exclusive_group()
    level.add_argument('--smoke', action='store_true', help='回帰とユースケースだけ')
    level.add_argument('--full', action='store_true', help='全数')
    parser.add_argument('--list', action='store_true', help='選んだ内容を表示して終了')
    args = parser.parse_args()
    scope = load_scope()
    if args.full:
        targets = ['test']
    elif args.smoke:
        targets = scope['always']
    else:
        files = [Path(os.path.abspath(name)).relative_to(ROOT).as_posix() for name in args.files] or changed_files()
        test_files = {path.relative_to(ROOT).as_posix() for path in (ROOT / 'test/full').glob('test_*.py')}
        reason, targets = select(files, scope, test_files)
        if reason:
            print(reason, flush=True)
    if not targets:
        print('テスト対象の変更はありません')
        return 0
    print('\n'.join(targets), flush=True)
    if args.list:
        return 0
    env = {**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'}
    return subprocess.call([sys.executable, '-m', 'pytest', '-c', 'test/pytest.ini', *targets, '-q'],
                           cwd=ROOT, env=env)


if __name__ == '__main__':
    sys.exit(main())
