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
画面に表示されたキーで操作します。初期設定は矢印キーで移動、Escで終了です。`game/value/setting.yml` の `dungeon.zoom` で探索画面の倍率を調整できます。画面左上の操作表示のサイズと、ウィンドウの大きさはそのままです。

## テスト

```bash
python -m pip install -r test/requirements-dev.txt

# 通常・CI用（ユースケースと基本回帰）
python -m pytest -c test/pytest.ini test/use_cases test/regression -v

# 全数用
python -m pytest -c test/pytest.ini test -v
```

## 構成

```text
main.py                         起動コマンドの入口
game/
  main.py                       探索のゲームループ
  assets/                       ゲーム用の画像素材
  system/
    operate.py                  キー設定と入力
    renderer.py                 描画と移動アニメーション
    character_appearance.py     主人公・NPCの外見素材
    gameplay/
      exploration.py            主人公の探索の進行
      dungeon/                  地形と移動、生成、初期配置
      combat/                   戦闘ルールと固定試遊シーン
      enemy/                    敵の行動選択
    configuration.py            YAML読み込み
    logs/                       ログ
  save/
    save_logic.py               保存と読み込み
    savedata.yml                主人公・NPCの外見などのセーブ
  value/                        ゲームと描画の設定
tool/                           キャラメイク、武器調整、階段診断
test/                           自動テスト
tmp_sprites/                    Aseprite原稿
docs/                           設計とクラス・メソッド一覧
```

設定は`game/value/setting.yml`、`game/value/operate.yml`、`game/value/renderer.yml`で変更します。
`game/save/savedata.yml`は起動時にダンジョン滞在フラグを保存するため更新されます。
ログファイルは`game/system/logs/game.log`へ出力され、起動ごとに上書きされます。

詳しくは[役割一覧](docs/class_methods.md)、[テスト手順](test/README.md)、[開発ルール](AGENTS.md)を参照してください。
仮想環境・キャッシュ・実行ログ・ローカルのバックアップZIPはGit管理に含めません。


## 階段の見え方を判定する

```bash
python tool/check_stairs.py --seeds 0 1 42
```

生成結果は変えず、壁の透過・主人公を除いた状態で踏み面の可視率を測ります。
`artifacts/stair_visibility/`にseed別JSON、番号付き全体画像、見えにくい階段の拡大画像を出します。
赤は完全に隠れる、黄は可視率が閾値未満、緑は閾値以上です。既定の閾値は35%で、`game/value/stair_visibility.yml`から変更できます。
これは描画順に沿った画素の計測です。プレイヤーが階段だと認識できるかは画像で確認し、段差をなくす基準を決めます。地形の平坦化はまだ行いません。


## 地形パターンの切り替え

`game/value/setting.yml`の`dungeon.pattern`を書き換えて起動します。階層の対応表は不要です。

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

解説とパターン別の調整は`game/value/dungeon_patterns.yml`にあります。共通の広さ・区画数・サイズ・seed等は従来の`game/value/setting.yml`を使います。`obstacle_hall`では区画数とサイズを障害物の個数とサイズに使います。`terraces`では標高候補を高い順に帯状に配置し、帯の幅はマップ幅（south指定時は高さ）から算出します。

高低差なしのパターンも高さ配列を持ち、`flat_elevation`の同じ標高を使います。空白は歩けず、落下しません。壁のない地形では外周に空白の余白を確保します。階層ごとのパターン指定と階層切り替えは未実装です。

### 戦闘の試遊

```bash
.venv/bin/python main.py --combat-demo
```

通常起動は、キャラメイクで保存した主人公で固定の村から始まります。開始位置の北にある光る石のマスに入ると、生成ダンジョンへ移動します。設定した距離の平床に敵が湧き、矢印で移動、Spaceで攻撃・回避・カウンターができます。Xは直接攻撃を始め、現在の設定では1.2秒長押しすると強攻撃になります。敵を倒した後も同じマップで探索を続けられます。主人公から上下左右の距離で20マスを超えた敵は消え、空いた枠には通常の増援間隔の2.5秒後に近くにフグーが1体湧きます。敵を倒した場合は、最後の撃破から3秒以上空けて増援を出します。上限は `game/value/enemies.yml` の `encounter.respawn` の基準値に、階層の深さに応じた増加数を足して決めます。通常起動は深さ0から始まります。同ファイルの `encounter` で出現と反応の距離を調整します。初期配置と増援は、主人公から同じ高さの床を歩いて10〜15マスの空き床を使います。敵は同じ高さで主人公との上下左右の距離が6マス以内になると動き始めます。出現候補がない場合は増援の次の機会を待ちます。`--combat-demo`は固定の戦闘マップを35度振った見下ろし視点で起動し、保存データは変更しません。

敵の個体設定は `game/value/enemies.yml` の `enemy_defaults`、`families`、`enemies` の順に上書きします。初期配置と増援は敵IDで指定します。個体の `sprite` が画像セットを選び、`hue_shift_deg` は色相を度数で回します。`null` は原色を使います。技と行動の基本設定は `battle_profile` で戦闘設定から選びます。

戦闘試遊の回転角は `game/value/renderer.yml` の `battle.map_rotation_degrees` で調整できます。

十字キーで4方向に移動し、Spaceで正面へ攻撃します。正面の敵から攻撃を受ける範囲にいるときは、敵の所作に応じた反応になります。

| 敵の動き | Spaceの反応 |
|---|---|
| 構え | 敵がこちらの攻撃をかわして反撃 |
| 溜め | 敵は即座に斬撃へ進み、主人公は回避を始める |
| 斬撃 | 命中前に1回押すとカウンター |
| 残心 | 短押しで弱攻撃、長押しで強攻撃 |

Spaceで反応する対象は、主人公の正面にいて攻撃が届く敵。カウンターは斬撃の命中前に受け付ける。溜め中に回避を選んだ場合は、その攻撃には回避を続ける。複数の候補では命中予定の早い敵を優先する。通常攻撃が互いに届くときは、実際に先に命中した側が相手の攻撃を中断し、同時なら相打ちになる。

短押しはSpaceを離すと弱攻撃に入り、試遊では30ms後に判定が出ます。長押しは1.2秒で強攻撃が発動します。短押しの受付時間（現在180ms）を過ぎて溜め切る前に離すと中断します。溜め中に被弾した場合も中断します。

カウンターは主人公の弱攻撃が届けばその場で成立する。正面2マス先の敵には、間のマスへ通常移動できる場合に限って1マス踏み込む。壁や段差、別の敵で塞がっていれば踏み込めない。

回避またはカウンターの後、Spaceをいったん離し、最初の押下から230ms以内にもう一度押すと、後ろの空き平床へ1マスバックステップします。回避だけなら半マス引いて元へ戻ります。Spaceで回避を始めてから半マス引くまでは他の敵の攻撃も回避します。Shiftを押しながら方向キーを1回押すと、その場で向きだけを変えます。押し直しの受付が切れるか、Shiftを離した時点で向きが変わります。受付内に同じ方向キーをもう1回押すと、元の向きのまま空き平床へ1マスステップします。Shiftステップには無敵時間がありません。最初に押した方向キーだけをダブルタップの受付対象にし、ステップ中は着地まで次の操作を受け付けません。ダブルタップ受付中は対応するキーだけを受け付けます。受付終了後も行動中であれば、新しいキー入力は行動が終わるまで受け付けません。通常攻撃の入力では、ダブルタップすると正面の空き平床へダッシュし、着地後に弱攻撃を出します。ダブルタップの受付時間は `game/value/setting.yml` の `battle_input.double_tap_ms` で共通です。ダッシュとバックステップの距離は `game/value/player.yml` の `combat_movement` で調整できます。

F1〜F3で練習シーンを切り替え、Rで再挑戦、Escで終了します。F5/F6で戦闘試遊を減速・加速できます。初期速度は0.5倍で、主人公の各段階は画面上部のタイムラインで確認できます。速度の候補と初期値は`game/value/setting.yml`の`battle_playtest`で調整できます。

振りかぶりと間の合計時間は、各技の溜め時間に `game/value/combat.yml` の `battle.reaction.windup_fraction` を掛けた値です。その末尾の `battle.reaction.gap_fraction`（現在33%）を間に割り当てます。敵が攻撃を始めるとその攻撃への反応受付が閉じます。

## 主人公の描画素材

ゲーム本編は `game/assets/characters/man` のパーツを `game/value/renderer.yml` の設定で合成します。

`.venv/bin/python tool/character_maker.py` で主人公とNPCの髪・目・胴装備・肩・配色を選び、4方向の待機・歩行を確認できます。**Player** の **Save** は次回のダンジョン起動に反映されます。**NPC** ではIDを入力して **Save** すると、同じIDで後から開けます。保存済みNPCは **Saved NPCs** の一覧で選ぶと読み込めます。胴装備ごとのパーツ構成は `game/value/character_appearance.yml` で定義します。腕は歩行、脚は歩行・攻撃の画像を使い、胴・頭・目・髪・肩は共通画像を使います。

戦闘時の剣の長さと剣・腕の角度は、`python -m tool.sword_tuner` で4方向それぞれをプレビューしながら調整できます。**Linked** では4方向をまとめて調整し、**Individual** では選んだ方向だけを調整できます。**Screen hand** の Auto / Left / Right で、選んだ向きについて画面から見た持ち手を指定できます。手動指定中の斬撃・残心は、選んだ腕を分割パーツから描きます。**Sword layer** の Auto / Top / Bottom で、同じ向きの剣を腕と身体に対してどこに重ねるかも選べます。**Save** で変更した値を `game/value/renderer.yml` の `direction_tuning` に反映します。腕の角度は待機・構え・溜め・斬撃・残心で調整できます。溜めでは構えと同じ腕と手元を使います。剣の角度は所作ごとに保存され、Arm offsetで構えからの腕角度の差を調整できます。Strikeの腕と剣の角度はWeakとChargedで共通で、Chargedには剣跡が出ます。斬撃・残心では共通の腕を回し、攻撃用の脚を組み合わせます。剣も手元に追従します。

## 村マップ制作ツール

```bash
.venv/bin/python -m tool.village_editor
```

`setting.yml` の `start_map` に指定したマップを開き、右側でブラシを選んでマスをクリックします。床・壁・空白・標高はドラッグでも塗れます。階段の上り方向と標高は右側のボタンか左右キーで切り替えます。NPCはIDを入力するか、キャラメイクで保存済みのIDを選び、床に配置します。

地形と標高は `[y][x]` の二次元配列です。座標は `[x, y]` で保存します。NPCの初期座標は村マップにあり、NPCの外見はキャラメイク側のIDと対応します。SaveでYAMLに書き込み、Undoで前の編集に戻せます。

床のPNGは `game/assets/texture/floor/`、壁のPNGは `game/assets/texture/wall/` に入れます。**Floor** または **Wall** を押すと対応する画像が表示され、選んだ画像と地形をクリックやドラッグで同時に配置できます。**Default** はテクスチャなしの床・壁を配置します。画像は `textures[y][x]` に相対パスで保存します。

店内は独立した固定マップです。村の武器屋の入口は `destination_map: weapon_shop` を参照します。店内の出口は `destination_map: village` と `destination_portal: weapon_shop` を指定し、村側の武器屋に設定した `return_position` に戻します。店内も `.venv/bin/python -m tool.village_editor --map game/value/maps/weapon_shop.yml` で編集できます。

入口や出口は **Portal** を押し、右側の行き先を選んで床をクリックします。直前のマップに戻るときは、入ってきた入口と同じマスに着きます。

**Pillar** では `game/assets/texture/pillar/` のPNGを一覧から選び、編集中のマップの角柱にまとめて適用できます。Saveで `pillar_texture` に保存します。**Default** は描画設定の共通値に戻します。

村の広さは右上の **Width − / ＋** と **Height − / ＋** で1マスずつ変更します。左上を基準に既存の地形を残し、右や下に広げた部分は床になり、四方を壁で囲んだマップでは外周の壁が新しい端へ移ります。主人公、NPC、階段、建物、入口や帰還地点が範囲外になる縮小はできません。Saveで保存し、Undoで元のサイズと地形に戻せます。

**Building** では `game/assets/buildings/` の透過PNGを選び、**− / ＋** で建物が占有する正方形の一辺を指定します。左上のマスをクリックで配置し、**Erase building** を押して建物をクリックするか、建物を右クリックして取り除きます。建物の手前に入口マスを置いてから建物を配置すると、その入口に画像の玄関を合わせます。

マップ上部の **Plan** は平面編集、**Quarter** はゲームと同じクォータービューでのプレビューです。保存前の床、壁、屋根つき建物もプレビューできます。

**Quarter** では建物の画像を直接クリックして、**Angle − / ＋** で1度ずつ回転できます。**Plan** では **Building** を選んで建物の範囲をクリックすると、大きさ指定の下の角度ボタンで調整できます。建物を選んでいないときは、次に置く建物の角度を指定します。回転は外観だけに適用され、保存先は建物ごとの `rotation_degrees` です。

**Portal** で **Erase portal** を押して入口をクリックするか、入口のマスを右クリックすると削除できます。**Undo** で戻せます。削除した入口を別マップの出口が参照している場合は、到着先マップの開始地点に戻ります。

建物の玄関は、建物の範囲内で外の床に接するマスへ **Portal** を置けます。その1マスだけ通行でき、外観の玄関もそのマスに合います。

Planの **Area** をオンにすると、床・壁・空白・標高を矩形範囲で編集できます。ブラシを選んでドラッグし、範囲の内側をクリックで適用、外側をクリックかEscでキャンセルします。範囲の変更はUndo一回で戻せます。

テクスチャの Aseprite 原本（`.aseprite` / `.ase`）は対応する素材フォルダに置き、ゲームとエディタの起動時に更新分を隣の `.sprite.png` へ自動で書き出します。エディタの **Reload sprites** や `.venv/bin/python -m tool.export_texture_sprites` でも更新できます。配布時は書き出したPNGで動作します。1コマは静止、複数コマは `renderer.yml` の `texture_frame_duration_ms` 間隔でループします。水とマグマは `game/assets/texture/overlay/river.aseprite` と `magma.aseprite` を書き出した素材が既定です。建物と装飾の原本は `game/assets/buildings/` に置きます。本体と装飾はそれぞれのコマ数でループします。

**Void** ブラシの素材一覧には `game/assets/texture/void/` の画像が表示されます。選んだ素材はマス単位で保存され、Void は通行不可のままです。

**Overlay** ブラシでは `game/assets/texture/overlay/` の画像を床や Void に重ねられます。`Z` は下地からの高さ、`%` は不透明度です。ひし形と三角形のボタンで、1マス全体または半マスの形を選べます。画像を選んで範囲を確定すると配置され、**Erase** を選ぶと重ねた画像だけを外せます。

段差の側面には、上の床と同じテクスチャを暗くして表示します。個別に指定する場合は素材を `game/assets/texture/elevation/` に置き、Elevation で画像を選んで高い側の床を範囲選択・確定します。標高0の岸にも貼れます。Default を選んで高さを変えずに確定すると、側面の指定を解除します。階段は **Stair** ブラシで `game/assets/texture/stair/` のPNGを選んで個別に置けます。**Default** の階段に共通画像を使う場合は `renderer.yml` の `textures.stairs` に指定します。

上部の **Maps** から既存マップをクリックして開けます。新しく作るときは **New map ID** に名前を入力して **Create**。12×10の固定マップが同じフォルダに保存され、ほかのマップのPortal候補に出ます。編集中の変更はSaveしてからマップを切り替えます。

**Elevation** では段差の側面に個別の画像も指定できます。`game/assets/texture/elevation/` にPNGを入れ、ブラシで高さと画像を選んで床を塗ります。**Default** を選ぶと、上の床を暗くした表示に戻ります。

128×128の建物画像は、4×4ガイドの手前の角を占有範囲の手前の角に合わせて描きます。素材の基礎をガイドに合わせて描いてください。看板などをはみ出させたいときは、建物の設定に `decorations: [{sprite: sign.png, offset: [0, 0]}]` を追加し、PNGを `game/assets/buildings/` に置きます。オフセットは元画像の左上からのピクセル数です。同じキャンバスで書き出した画像なら `[0, 0]` を使えます。
