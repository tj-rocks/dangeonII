# テストの実行

プロジェクトルートで開発用依存をインストールします。

```bash
python -m pip install -r test/requirements-dev.txt
```

普段の確認とCIでは、ユースケースと基本回帰を実行します。

```bash
python -m pytest -c test/pytest.ini test/use_cases test/regression -v
```

| 分類 | 自動で確認すること |
| --- | --- |
| ダンジョン | 全設定パターンで生成・初期配置が成立し、開始位置からすべての床に到達できる |
| Player | 方向キーで四方向へ歩ける。段差・壁・奈落で止まる。攻撃の4段階でYAMLに沿ったポーズを描く |
| 敵 | 設定された敵が湧いてYAMLの色で描かれる。攻撃が4段階進み、Playerが回避・カウンターできる。敵を倒して探索を再開できる |

Playerの見た目は実ウィンドウで目視します。待機・歩行時の武器や装備、攻撃の4段階のつながりを確認します。自動テストの描画確認はダミー画面で動き、実際の画面を開く必要はありません。

生成時の接続失敗ではパターン・シード・開始位置・未到達座標を表示します。通常のゲームログで確認する場合は `python main.py --log-detail 3` を使います。

開発中は、変更したファイルに関係するテストだけを実行できます（対応表は `test/scope.yml`）。

```bash
python -m tool.run_tests game/value/guild.yml   # 指定した変更に応じて選ぶ
python -m tool.run_tests                        # 未コミットの差分から選ぶ
python -m tool.run_tests --list                 # 実行せず対象だけ見る
python -m tool.run_tests --full                 # 全数
```

詳細な検証も含めて実行する場合は、`test` 全体を指定します。

```bash
python -m pytest -c test/pytest.ini test -v
```

詳細だけを調べる場合は `test/full`、基本回帰2件だけを調べる場合は `test/regression` を指定します。
