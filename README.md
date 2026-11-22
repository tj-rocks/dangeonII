# dangeonII

Python・Pygameで制作している、2Dクオータービューのダンジョン探索ゲームと、その制作基盤です。

## 現在の機能

- 2次元配列による地形・キャラクター・アイテムの座標管理
- 定型サイズの床区画と通路のランダム生成（離れた配置・隣接配置に対応）
- 1マス単位の移動と、長押し・滑らかな描画補間
- 床区画ごとのランダムな標高1〜4と、高低差に応じた連続階段（各ブロック2段・床と共通素材）での上り下り
- 高い床の右・下側だけに階段・平床間の段差を生成。上・左側には低い床を直接接触させず、許可側へ通路を回す
- 部屋の高さ・入口・階段・踊り場をセットで配置し、確定した入口同士を通路で結ぶ。階段のスペースが足りない部屋候補は配置しない
- 薄い2段の壁面と、手前の壁への円形グラデーション透過
- YAMLによるキー割り当て・描画設定・現在地フラグの保存
- 詳細度を切り替えられるメソッド呼び出しログ

階層移動、村、上下を両方歩ける中二階、完成した画像素材はまだ実装していません。
現在の高台は下に入れない構造です。

## 起動

Python 3.10以上が必要です。現在はmacOS・Python 3.13で動作確認しています。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Windowsでの仮想環境有効化は`.venv\Scripts\activate`です。
画面に表示されたキーで操作します。初期設定は矢印キーで移動、Escで終了です。

## テスト

```bash
python -m pip install -r tests/requirements-dev.txt

# 回帰用（CI対象）
python -m pytest -c tests/pytest.ini tests/regression -v

# 全数用
python -m pytest -c tests/pytest.ini tests -v
```

## 構成

```text
main.py                  起動とゲームループ
system/
  operate.py             キー設定と入力
  renderer.py            描画と移動アニメーション
  dungeon/dungeon.py     マップ・配置・移動ルール・生成
  savedata/savedata.py   現在地などの保存
  logs/tracing.py        ログ
  configuration.py      YAML読み込み
values/                  ゲーム・操作・描画の設定とセーブデータ
tests/                   回帰用・全数用テスト
docs/class_methods.md    クラス・メソッドの役割一覧
```

設定は`values/setting.yml`、`values/operate.yml`、`values/renderer.yml`で変更します。
`values/savedata.yml`は起動時にダンジョン滞在フラグを保存するため更新されます。
ログファイルは`system/logs/game.log`へ出力され、起動ごとに上書きされます。

詳しくは[役割一覧](docs/class_methods.md)、[テスト手順](tests/README.md)、[開発ルール](AGENTS.md)を参照してください。
仮想環境・キャッシュ・実行ログ・ローカルのバックアップZIPはGit管理に含めません。


## 階段の見え方を判定する

```bash
python tools/check_stairs.py --seeds 0 1 42
```

生成結果は変えず、壁の透過・主人公を除いた状態で踏み面の可視率を測ります。
`artifacts/stair_visibility/`にseed別JSON、番号付き全体画像、見えにくい階段の拡大画像を出します。
赤は完全に隠れる、黄は可視率が閾値未満、緑は閾値以上です。既定の閾値は35%で、`values/stair_visibility.yml`から変更できます。
これは描画順に沿った画素の計測です。プレイヤーが階段だと認識できるかは画像で確認し、段差をなくす基準を決めます。地形の平坦化はまだ行いません。


## 地形パターンの切り替え

`values/setting.yml`の`dungeon.pattern`を書き換えて起動します。階層の対応表は不要です。

```yaml
dungeon:
  pattern: flat_maze
```

| 指定名 | 地形 |
|---|---|
| `flat_maze` | 平坦な迷宮 |
| `elevated_maze` | 立体迷宮（既存の`generation_mode`も使用） |
| `open_plaza` | 開けた広場 |
| `terraces` | 段丘 |
| `sky_walkways` | 空中回廊 |
| `islands_and_bridges` | 島と橋 |
| `obstacle_hall` | 大部屋と障害物 |
| `narrow_labyrinth` | 細道の迷路 |

解説とパターン別の調整は`values/dungeon_patterns.yml`にあります。共通の広さ・区画数・サイズ・seed等は従来の`values/setting.yml`を使います。`obstacle_hall`では区画数とサイズを障害物の個数とサイズに使います。`terraces`では標高候補を高い順に帯状に配置し、帯の幅はマップ幅（south指定時は高さ）から算出します。

高低差なしのパターンも高さ配列を持ち、`flat_elevation`の同じ標高を使います。空白は歩けず、落下しません。壁のない地形では外周に空白の余白を確保します。階層ごとのパターン指定と階層切り替えは未実装です。

### 戦闘の試遊

```bash
.venv/bin/python main.py --combat-demo
```

通常起動は既存の探索モードです。`--combat-demo`は固定の戦闘マップを35度振った見下ろし視点で起動し、保存データは変更しません。

戦闘試遊の回転角は `values/renderer.yml` の `battle.map_rotation_degrees` で調整できます。

十字キーで4方向に移動し、Spaceで正面へ攻撃します。正面の敵から攻撃を受ける範囲にいるときは、敵の所作に応じた反応になります。

| 敵の動き | Spaceの反応 |
|---|---|
| 構え | 弱・強攻撃。先に命中した側が相手の攻撃を中断 |
| 溜め | その場で回避 |
| 振りかぶり | 回避しながらカウンター |
| 間 | 効果なし |
| 残心 | 弱・強攻撃。敵の次の攻撃が先に命中すれば敵が優先 |

Spaceで反応する対象は、主人公の正面にいて攻撃が届く敵。同じ攻撃への反応は最初の1押しだけを受け付け、間で押しても使用済みになる。複数の候補では命中予定の早い敵を優先する。通常攻撃が互いに届くときは、実際に先に命中した側が相手の攻撃を中断し、同時なら相打ちになる。

短押しはSpaceを離すと弱攻撃に入り、試遊では30ms後に判定が出ます。長押しは1.2秒で強攻撃が発動します。短押しの受付時間（現在180ms）を過ぎて溜め切る前に離すと中断します。溜め中に被弾した場合も中断します。

カウンターは主人公の弱攻撃が届けばその場で成立する。正面2マス先の敵には、間のマスへ通常移動できる場合に限って1マス踏み込む。壁や段差、別の敵で塞がっていれば踏み込めない。

F1〜F3で練習シーンを切り替え、Rで再挑戦、Escで終了します。

振りかぶりと間の合計時間は、各技の溜め時間に `values/combat.yml` の `battle.reaction.windup_fraction` を掛けた値です。その末尾の `battle.reaction.gap_fraction`（現在33%）を間に割り当てます。敵が攻撃を始めるとその攻撃への反応受付が閉じます。


## キャラメイク試作

```bash
.venv/bin/python main.py --character-maker
```

革装備を着た新主人公の待機を斜め４方向で表示します。髪はクリックで着脱できます。左右キーでも向きを変えられます。

「髪あり・なしを比較」で右下向きの待機を並べて確認できます。右下向きで髪ありを選ぶと、「手ぶらの移動を試す」で、革装備の主人公が手ぶらで移動する４コマを再生します。

「構成を保存」は体・顔・髪・胴装備のIDを `values/savedata.yml` の `character` に保存し、次回起動時に復元します。以前の「装備なし」は、現在の基本外見である革装備として読み込みます。

「NPCを追加」で新しいNPCを作り、「構成を保存」で `values/NPC.yml` に保存します。「NPC切替」で保存したNPCを順に開き、「主人公」で主人公の編集へ戻れます。

パーツの設定は `values/character_maker.yml` に置きます。基本の服は体の素材に描き込んであります。
