# クラス・メソッドの役割

現在の実装を読むための案内です。クラスやメソッドを追加・変更した際は、この一覧も更新します。
`_`で始まるメソッドは内部処理、`@property`はメソッド呼び出しではなく属性として読み出す値です。
データクラスが自動生成する初期化・比較などのメソッドは省略しています。

## 全体の分担

| ファイル | 担当 |
|---|---|
| `main.py` | 起動・各機能の接続・ゲームループ |
| `system/dungeon/dungeon.py` | 地形・配置・敵ID・移動ルール・自動生成 |
| `system/combat/` | Player側と敵側の行動権、敵の同時移動予約と競合解決 |
| `system/operate.py` | キー設定・押下状態・移動指示 |
| `system/renderer.py` | 座標変換・描画・移動アニメーション・壁の透過 |
| `system/configuration.py` | YAMLの共通読み込み |
| `system/savedata/savedata.py` | 現在地など、プレイ中に変わる状態の保存 |
| `system/logs/tracing.py` | ログ出力・メソッド呼び出しの記録 |

座標の正本はDungeon内の2次元配列です。座標指定は`(x, y)`、配列参照は`[y][x]`です。
キャラクター自体には座標を持たせません。Rendererの小数座標は描画専用で、論理座標を書き換えません。
高さは`elevations[y][x]`の整数値（1=0.5マスの精度、2=1マス、4=2マス）で管理します。
階段は床の半段とは別の`StairBlock`で、1ブロックが標高を1マスつなぎます。階段マスの高さ配列は中央の標高を保持します。
ダンジョンの階層番号（将来の0〜99F）とは別の値です。現在の高台の下には入れません。

入力は`system/operate.py`、描画は`system/renderer.py`、マップ本体は`system/dungeon/`に置いています。
Rendererは自動生成処理を呼びません。同じDungeonデータを作れば、街・固定マップにも利用できます。
現在、街や固定マップのロード機能自体は未実装です。

## 1回の移動の流れ

```mermaid
flowchart TD
    A[main: イベント取得] --> B[Operate.track_event: 押下状態を記録]
    B --> C{MoveAnimation.is_active: 移動中か}
    C -->|移動中ではない| D[Operate.move_held]
    D --> E[Operate.handle_event]
    E --> F[Dungeon.move_player / move_actor]
    F --> G{移動成功か}
    G -->|成功| H[MoveAnimation.start]
    C -->|移動中| I[DungeonRenderer.draw]
    G -->|失敗または入力なし| I
    H --> I
    I --> J[MoveAnimation.position: 描画位置を補間]
    J --> K[壁面・キャラ・透過を描画]
```

移動ルールの変更はDungeon、入力の変更はOperate、見た目の変更はRendererで行います。
アイテム取得は論理座標の移動成功時に起こり、描画アニメーションの到着より先に確定します。

## main.py

| 関数 | 役割 | 戻り値 |
|---|---|---|
| `main(log_detail)` | 設定・ログ・Pygameを初期化。地形生成、初期配置、入力、移動開始、描画、FPS制御、終了を接続する | `None` |

`log_detail=None`ならYAMLの設定値を使用します。`setting.yml`の`dungeon.pattern`と`dungeon_patterns.yml`を`PatternDungeonGenerator`へ渡し、指定パターンの生成・初期配置を行います。`elevated_maze`では従来の`generation_mode`（`classic`・`descent`・`mixed`）も使用します。他のパターンは`generation_mode`に依存しません。生成・初期配置成功後に`SaveData.enter_dungeon()`で現在地フラグを保存します。移動アニメーション中もキー解放・終了を処理し、次の移動は到着後に開始します。階層階段への到達はログへ記録し、実際の階層切り替えは行いません。

## system/dungeon/dungeon.py

### データの型

| 型 | 役割・保持する値 |
|---|---|
| `Tile` | 地形の識別子。`FLOOR=0`、`WALL=1`、`VOID=2`（床が存在せず移動不可、描画しない空白） |
| `Player` | プレイヤーの名前。座標は持たない |
| `Enemy` | 敵の名前。座標とフロア内IDはDungeonで管理する |
| `Item` | アイテムの名前。座標は持たない |
| `MoveResult` | 移動結果。`moved`（成否）、`reason`（理由）、`item`（取得物または`None`）、`level_stair`（到達した階層階段または`None`） |
| `StairBlock` | 専用の階段ブロック。下端標高`base_height`と上り方向`up_direction`を持ち、上端は下端＋1マス |
| `LevelStair` | 階層移動用の下り階段。開口部から上階側への`direction`と表示踏み段数を持つ。標高用階段とは別管理 |

### Dungeon：ゲーム状態と移動ルール

| メソッド・プロパティ | 役割 | 戻り値 |
|---|---|---|
| `__init__(width, height)` | 指定サイズの地形・配置配列を作る。初期地形は全て床 | `None` |
| `width` / `height` | マップの幅・高さを読む | 整数 |
| `terrain` | 床・壁・空白の配列を読む。内部を直接変更できないようコピーを返す | 2次元配列 |
| `actors` | プレイヤー・敵の配置を読む。空きは`None`。配列はコピー | 2次元配列 |
| `enemies` | 配置中の敵をフロア内固定の数値IDから参照する。返す辞書はコピー | `dict[int, Enemy]` |
| `apply_enemy_moves(moves)` | IDごとの移動先を全件検証してから一括反映。開始時に占有されているマスと重複移動先を拒否し、失敗時は全件未反映 | `None` |
| `items` | アイテム配置を読む。空きは`None`。配列はコピー | 2次元配列 |
| `elevations` | 各床・階段中央の高さを0.5マス単位の整数で読む。配列はコピー | 2次元配列 |
| `stair_axes` | 階段ブロックから軸を導出する。`x`・`y`・階段でない場所は`None` | 2次元配列 |
| `stair_blocks` | 各マスの専用階段ブロックを読む。空きは`None`、配列はコピー | 2次元配列 |
| `level_stairs` | 階層移動階段の開口部を読む。空きは`None`、配列はコピー | 2次元配列 |
| `floor_height(x, y)` | 指定マスの高さを通常のマス単位へ変換する | `float` |
| `set_elevation(x, y, half_steps)` | 配置物のない床に高さを設定する。階段情報は解除する | `None` |
| `set_stair_block(x, y, base_height, up_direction)` | 床に専用階段を設定し、中央の標高も記録する | `None` |
| `set_level_stair(x, y, direction, visible_treads)` | 床に階層移動階段の開口部を設定する。標高用階段・配置物との重複を拒否する | `None` |
| `edge_height(x, y, dx, dy)` | 指定方向の出入口標高を調べる。階段の横面には出入口がない | `float`または`None` |
| `surface_height(x, y)` | 小数の描画位置から標高を計算する。階段の中は下端から上端へ連続変化 | `float` |
| `can_step(x, y, nx, ny)` | 地形・段差・階段の向きから1マス移動可能か調べる。キャラクター占有は考慮しない | `bool` |
| `reachable_from(start)` | 階段・標高差を含む実移動ルールで到達できる全マスを探索する。配置物は考慮しない | 座標の集合 |
| `in_bounds(x, y)` | 座標が範囲内か確認する | `bool` |
| `_check_bounds(x, y)` | 範囲外なら`ValueError`を送出する | `None` |
| `position_of(entity)` | 配列から指定オブジェクトの位置を探す。未配置ならエラー | `(x, y)` |
| `player_position` | プレイヤーの現在の論理座標を読む | `(x, y)`、未配置なら`None` |
| `set_tile(x, y, tile)` | 地形を変更する。配置物のあるマスを壁・空白にはできない。床以外へ変更すると標高・標高用階段・階層階段を解除する | `None` |
| `place(entity, x, y)` | 床に配置する。二重配置やプレイヤーの複数配置などを拒否する | `None` |
| `move_player(dx, dy)` | 配置済みプレイヤーの移動を`move_actor`へ委譲する | `MoveResult` |
| `move_actor(actor, dx, dy)` | 上下左右1マスの移動を検証し、移動元・先の配列を更新する | `MoveResult` |

移動失敗の理由は`out_of_bounds`、`wall`、`occupied`、段差による`height_blocked`。成功時は`moved`です。
隣接マス間の出入口の標高が一致すれば移動できます。階段マスは下端・上端だけに出入口があり、横入りや崖の上り下りはできません。
移動失敗時は配置を変更しません。プレイヤーだけが到達先のアイテムを取り除き、結果の`item`として受け取ります。
敵も移動APIは使えますが、現在のmainには敵の自動行動はありません。

### Room：生成した床区画

`x`、`y`は左上、`width`、`height`は床領域の幅・高さ、`elevation`は生成時に決めた区画の標高（現在の候補は1〜4）です。
区画全体を指定標高に揃え、異なる標高への接続部分では低い側の床を階段・上端の1マス踊り場へ置き換える場合があります。高低差が3なら階段ブロックを3個連ねます。

| メソッド・プロパティ | 役割 | 戻り値 |
|---|---|---|
| `center` | 部屋中央のマス座標を計算する | `(x, y)` |
| `overlaps(other, gap)` | 別の部屋と重なる、または指定間隔を確保できないか調べる | `bool` |
| `adjoins(other, min_overlap)` | 指定幅以上の共通辺で、別の床区画に隣接しているか調べる | `bool` |

### EntrancePlan：部屋と同時に確定する接続計画

`room`は高さを持つ部屋、`run`は入口から通常通路への中心線、`protected`は階段・踊り場と壁際の予約範囲、`area`は通路幅を含む進入部分、`stair_area`は階段を置いてよい座標です。全て部屋の採用前に決めます。後から置く部屋も、既存の計画と衝突できません。`DungeonGenerator.entrance_plans`には採用した全区画の計画が部屋と同じ順番で入ります。

### DungeonGenerator：地形生成と初期配置

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(...)` | マップ寸法、床区画の個数・定型サイズ・標高候補、隣接確率、通路標高、壁厚、通路幅、階段・段差の許可側、踊り場の長さ、試行上限、seedを検証する | `None` |
| `_candidate_room(rooms)` | 定型サイズと標高を選び、ランダム配置または既存区画に接する配置の候補を作る | `Room` |
| `generate()` | RNGを初期化し、計画・経路が成立するまで`layout_attempts`を上限に再生成する。配置後の間隔補正は行わない | `Dungeon` |
| `_generate_layout()` | 部屋と高さに応じた入口計画をセットで採用し、計画済みの入口へ通路を引いて標高・階段を反映する | `Dungeon` |
| `_room_cliff_allowed(first, second)` | 異標高の区画が接するとき、高い床の許可側の段差かを両区画の位置から調べる | `bool` |
| `_hidden_cliff_buffer(room)` | 通路が接すると禁止側の段差になる区画外側の1列を返す。通路より部屋が低い場合は方向を反転する | 座標の`frozenset` |
| `_plan_entrance(room, rooms, plans)` | 部屋の高さから階段・踊り場・入口までの長さを決め、他の部屋と既存計画に衝突しない候補を選ぶ。空間不足なら部屋を採用しない | `EntrancePlan`または`None` |
| `_route_corridors(dungeon, rooms)` | 部屋と同時に確定した`entrance_plans`を受け取り、別通路の幅を含めて予約領域と横の壁際を避けて入口同士を結ぶ | `None` |
| `_height_regions(dungeon)` | 同じ標高でつながる床を連結領域へ分ける | 領域番号の2次元配列と領域数 |
| `_room_stair_layouts(x, y, direction, room, terrain, elevations, start)` | 段差に平行な階段を左右両方向で検討する。上端に高い床と同標高の1マス踊り場、下端に低い床を確保する | 階段・踊り場の配置候補一覧 |
| `_stair_layout(chain, terrain, elevations, start)` | 通路の階段候補を横幅全体に拡張する。自動生成では予約範囲内だけを許可し、階段・踊り場の横から通路が合流する候補は却下する | 階段配置、設置不可なら`None` |
| `_connect_elevations(dungeon)` | 低い側に標高差と同数の階段ブロックと踊り場を確保する。通路は幅全体、部屋は段差に平行な階段と1マス踊り場で接続する。配置を変えて再試行し、全床への到達を検証する | `None` |
| `_carve(dungeon, start, end)` | 横または縦の中心線を通路幅に広げて床を掘る | `None` |
| `populate(dungeon, player_name, item_names, enemy_names)` | 最初の部屋の中心にプレイヤーを配置し、階段を除く残りの床へ敵・アイテムを重複しないよう配置する | `None` |

`populate`の前に`generate`が必要です。隣接区画は共通辺で接続し、離れた区画は許可された側の入口へ通路を引きます。通路の中心線は区画を通路半幅だけ拡張した領域を避け、BFSで既存通路へ接続します。これにより、部屋を横断した通路が禁止側だけで行き止まりになる問題を防ぎます。
区画の標高は`section_elevations`、通路は`corridor_elevation`で指定します。同標高なら直接歩け、異標高の接続には許可側だけ階段を置きます。
`max_attempts`内で指定個数を配置できない場合も、別の区画配置で再試行します。`stair_attempts`内で全床への到達を確保できない場合は`StairPlacementError`となり、`generate`が別の区画配置で再試行します。`layout_attempts`を使い切った場合もエラーです。
`StairPlacementError`は区画配置・階段用の空間不足・接続不成立を表す`ValueError`の派生クラスです。
seedを固定すると区画・標高・階段・初期配置を再現できます。

### DescentDungeonGenerator：区画を下っていく別の生成方式

`descent_generation`の設定を使います。希望マップサイズを`limits`の20〜100へ補正し、標高も8〜20かつ1区画5マス以上に収まる偶数へ補正します。標高差2なら20×20は4×4区画で標高8→6→4→2、100×100は10×10区画で20→18→…→2です。部屋の幅・高さは`room_coverage`からそれぞれ独立に選ぶ割合で変えます。1.0なら区画外周1マスを除くほぼ全面を部屋にし、広い区画には重ならない場合のみ小部屋も置きます。5〜7マスの狭い区画は幅1通路と小部屋・接続点にします。区画間は到達済み区画の境界からランダムに伸ばす全域木でつなぎ、`minimum_branches`個以上の3方向以上の分岐を保証します。標高境界の低い側に差分と同じ数の`StairBlock`を連ねます。高い床が北・西、低い床が東・南になるため、段差は見える側に限られます。同じXYに床を重ねず、既存の`Dungeon`と`DungeonRenderer`を使います。次階層への階段は最も低い標高の主部屋に置きます。

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(...)` | YAMLの希望マップサイズと標高を上限・下限・区画最小幅で補正し、区画境界・実際の通路幅を計算する。部屋の幅・高さの割合候補、進行方向、最低分岐数、再試行数、階層階段、seedも検証する | `None` |
| `_sector_elevation(column, row)` | 選ばれた進行方向と区画座標から標高を計算する | 整数 |
| `_sector_edges(count)` | 到達済み区画の境界からランダムに伸ばし、枝分かれする全域木の候補を作る | 区画ペアのリスト |
| `_carve_segment(dungeon, start, end)` | 2つの部屋の中心間を通路幅で掘る | `None` |
| `generate()` | 最低分岐数を満たす接続木を`branch_attempts`回まで試し、区画サイズに応じた部屋・通路・標高・階段を生成して全床の到達性を確認する。確定した区画間の辺は`connections`に保持する | `Dungeon` |
| `populate(dungeon, player_name, item_names, enemy_names)` | 最高標高の開始部屋に主人公を置き、敵・アイテムを階段外へ配置する | `None` |

`directions`は`east`（左から右）、`south`（奥から手前）、`corner`（左奥から右手前）から抽選します。`corner`では区画の行番号と列番号の和を最後の標高帯で止めます。`generation_mode: mixed`は、従来方式と下降方式の両方を起動ごとに使います。下降方式の`seed`を固定すると部屋・通路・階段を再現できます。希望値と採用値は`main`でログに記録します。

## system/operate.py

### OperateSettings：操作設定

`move_up`、`move_down`、`move_left`、`move_right`、`quit`にPygameのキーコードを保持します。

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `load()` | `values/operate.yml`を読み、`from_dict`へ渡す | `OperateSettings` |
| `from_dict(data)` | キー名をキーコードへ変換し、不足・不正な名前・重複割り当てを拒否する | `OperateSettings` |

### Operate：キー入力から移動指示へ

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(dungeon, settings)` | 対象マップ、操作設定、方向ベクトル、押下中のキー一覧を準備する | `None` |
| `track_event(event)` | 押下・解放を記録する。フォーカスを失ったら押下状態を解除 | `None` |
| `move_held()` | 押下中のキーのうち最後に押した方向を`handle_event`へ渡す | `MoveResult`、入力なしなら`None` |
| `is_quit_event(event)` | ウィンドウを閉じる操作、または設定された終了キーか確認する | `bool` |
| `handle_event(event)` | 移動キーのKEYDOWNを方向へ変換して`Dungeon.move_player`を呼ぶ。座標・取得物のログも出す | `MoveResult`、対象外なら`None` |

## system/renderer.py

### MoveAnimation：描画専用の移動補間

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(duration_ms)` | 1マスの移動時間を検証して保持する | `None` |
| `start(start, end, now_ms, start_height, end_height)` | 移動元・移動先・開始時刻・移動前後の高さを記録する | `None` |
| `is_active(now_ms)` | 指定時刻が移動アニメーションの途中か調べる | `bool` |
| `position(now_ms)` | 時間から小数の描画位置を線形補間する。完了後は移動先を返す | 座標、未開始なら`None` |
| `height(now_ms)` | 時間から描画用の高さを線形補間する | `float`、未開始なら`None` |

### DungeonRenderer：表示と壁の見せ方

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(screen, operate_settings)` | 描画先・設定・フォント・移動補間・透過用サーフェスを準備する | `None` |
| `_make_fade_circle()` | 中心が半透明、外側が不透明になる円形グラデーションを作る。生成後は再利用する | `pygame.Surface` |
| `_prepare_fade_mask(dungeon)` | 補間済みプレイヤー位置に円形マスクを配置する | `None` |
| `map_to_screen(x, y, dungeon, elevation)` | 整数または小数のマップ座標を、高さとカメラを考慮した画面座標へ変換する | ピクセル座標 |
| `_diamond(cx, cy)` | 床タイルのひし形の4頂点を計算する | 頂点のリスト |
| `wall_faces(terrain, x, y)` | 床の隣が壁または範囲外になっている境界を列挙する。床同士・壁内部・空白との境界には壁面を作らない | `(方向名, dx, dy)`のリスト |
| `_wall_profiles(terrain, elevations, stairs)` | 各壁面の両端の床標高を求める。階段は方向と下端・上端から傾斜を計算し、地形が同じ間は結果を再利用する | 壁面座標・方向ごとの両端標高 |
| `_wall_join_posts(profiles)` | 別の床マスの2壁面が同じ標高で直角に接する角を特定する。`_wall_ends`と共有の頂点照合で計算・キャッシュ | `(x, y, 標高, 奥行き, 透過対象, 左端判定)`のタプル列 |
| `_draw_wall_join_post(cx, cy, elevation, fade, left_corner=False)` | 別マス間の角へ設定幅の細い柱を重ねる。各段・支持部は壁色、上端は天面色とし、壁と同じ透過を使う | `None` |
| `_paint_wall_post(target, cx, cy, elevation, side)` | 柱本体の各段・支持部と、壁より高い丸い柱頭を共通描画する。壁の段境界を保ち、追加の高さは上段へ加える | `None` |
| `_draw_post_cap(target, cx, cy, side)` | 円形の柱頭を斜めから見た楕円と厚みを描く。同じ床の角・別マス間の角で共用 | `None` |
| `_draw_wall_face(cx, cy, direction, dx, dy, endpoint_heights=(0, 0), exposed_ends=(), support_depths=(0, 0), cap_ends=())` | 境界の両端標高から薄い2段の壁面と細い天端を描く。階段沿いは上端・段の境目も斜めになる。接続する角の天端は縦の輪郭に揃える。南・東の手前面だけ円形透過を適用 | `None` |
| `_draw_actor(actor, cx, cy)` | プレイヤー・敵の仮の図形、影、識別文字を描く | `None` |
| `_draw_floor(cx, cy, raised, parity, elevation=0, cliff_edges=())` | 地上・段床の上面を色分けして描く | `None` |
| `_draw_stair_block(x, y, block, dungeon)` | 1マス高の専用階段を複数の踏み段と側面で描く。段数はYAMLで指定 | `None` |
| `_draw_level_stair(cx, cy, stair)` | 床下へ続く階層移動階段の暗い開口部と踏み段を描く。設定は`level_stairs`から読む | `None` |
| `_draw_riser(cx, cy, direction, drop_pixels)` | 高い床から低い床へ落ちる南・東の側面を描く | `None` |
| `draw(dungeon, now_ms)` | カメラとマスクを更新。表示範囲の床・壁の下地を描き、壁面・アイテム・キャラを奥行き順に描画し、操作案内を表示 | `None` |

壁の当たり判定は2次元配列のままです。見た目の厚みは独立しており、現在は床の境界だけに薄い壁面を立てます。
全壁面は床から2段です。階段沿いではその2段を維持して傾斜させ、上下の床の標高を直線で結びます。最高標高への底上げは行いません。
壁マスの下地には床のマス目を描かず、円形透過は壁面の画素に適用します。
北・西の壁面は不透明、南・東の壁面は円の範囲で透過します。
段床の床・アイテム・キャラは高さぶん画面上へ移します。プレイヤーとカメラの標高は、補間したマップ位置から`surface_height`で求めます。階段へ入る前は地上、階段内は傾斜に沿い、上端では段床へつながります。
`MoveAnimation.height()`も一般的な高さ補間用に残していますが、現在のプレイヤー描画は地形の傾斜を優先します。
壁の2段は維持し、床の側面（高台の土台）とダンジョンの壁は別の描画として扱います。

## system/configuration.py

| 関数 | 役割 | 戻り値 |
|---|---|---|
| `load_settings(filename)` | プロジェクトの`values/`からYAMLを安全に読み込む。最上位が辞書でなければエラー | `dict` |

実行ディレクトリには依存しません。設定不足をコード内の既定値で補う機能はありません。

## system/savedata/savedata.py

### SaveData：現在地などの保存

保存先は`values/savedata.yml`。現在の内容は`dungeon: true`だけです。街への移動・階層の保存・現在地による操作切り替えは未実装です。

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(path)` | 保存先を指定する。省略時はプロジェクトの`values/savedata.yml` | `None` |
| `load()` | 保存したマッピングを読む。未作成なら空の辞書。不正な形式ならエラー | `dict` |
| `enter_dungeon()` | 既存のキーを残しつつ`dungeon`を`true`にして保存する | `None` |
| `_save(data)` | 同じフォルダの一時ファイルにYAMLを書き、保存先を置換する | `None` |

## system/logs/tracing.py

### DetailLogger：重大度と詳細度の制御

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `enabled(detail)` | 指定の詳細度を現在の設定で出すか調べる | `bool` |
| `emit_detail(severity, detail, message, ...)` | 詳細度を確認し、`INFO1`などのラベルを付けて記録する | `None` |
| `info1()` / `info2()` / `info3()` | 通常情報を各詳細度で出す | `None` |
| `warn1()` / `warn2()` / `warn3()` | 警告を各詳細度で出す | `None` |
| `error1()` / `error2()` / `error3()` | エラーを各詳細度で出す | `None` |

### ログの共通関数

| 関数 | 役割 | 戻り値 |
|---|---|---|
| `configure_logging(detail)` | 詳細度と出力形式を設定。ターミナルと`system/logs/game.log`へ出す。ファイルは起動ごとに上書き | `None` |
| `reset_trace_calls()` | 呼び出しログの重複抑制状態をリセットする | `None` |
| `begin_trace_frame()` | フレーム開始を記録。前フレームと今フレームの呼び出しを比較できる状態にする | `None` |
| `trace_method(method, detail)` | 呼び出し開始・引数・戻り値・例外を記録するラッパーを作る。元の戻り値・例外は呼び出し元へ伝える | ラッパー関数 |
| `trace_class(info_methods=...)` | クラスのメソッドとproperty参照へ`trace_method`を適用するデコレーターを作る | デコレーター関数 |

`trace_method`内の`wrapped`は実際の呼び出しを包み、`trace_class`内の`decorate`は対象クラスへラッパーを設定します。
`info_methods`に指定した主要メソッドはINFO1で名前、INFO2で引数・戻り値を記録。それ以外とproperty参照はINFO3です。
同一インスタンス・同一メソッドの同フレーム内および連続フレームの繰り返しは初回だけ記録します。例外は毎回記録します。

## 設定と変更箇所の対応

| 変更したいこと | 設定・実装 |
|---|---|
| キー割り当て | `values/operate.yml` → `OperateSettings` |
| 現在ダンジョンにいるか | `values/savedata.yml`の`dungeon` → `SaveData` |
| 画面サイズ・FPS・ログ初期値 | `values/setting.yml` → `main()` |
| マップ寸法・区画数・定型サイズ・通路幅・壁厚・seed | `values/setting.yml` → `DungeonGenerator` |
| 区画の標高・隣接確率・通路標高 | `values/setting.yml`の`section_elevations`・`adjacent_probability`・`corridor_elevation` |
| 高さ・階段・崖の移動制限 | `Dungeon.set_elevation()` / `set_stair_block()` / `can_step()` |
| 階段ブロック内の描画上の踏み段数 | `values/renderer.yml`の`stairs.treads_per_block` |
| 初期のプレイヤー名・敵名・アイテム名 | `values/setting.yml` → `DungeonGenerator.populate()` |
| マス移動・衝突・取得ルール | `Dungeon.move_actor()` |
| 長押し・キー解放・同時押し | `Operate.track_event()` / `move_held()` |
| 移動アニメーションの速度 | `values/renderer.yml`の`move_animation` → `MoveAnimation` |
| 床・キャラの色やサイズ | `values/renderer.yml` → `DungeonRenderer` |
| 壁の段別の高さ・色 | `values/renderer.yml`の`wall_layers` |
| 壁の見た目の薄さ | `values/renderer.yml`の`wall_cap_width_tiles` |
| 円形透過の半径・柔らかさ・透明度 | `values/renderer.yml`の`wall_occlusion` |

テストの分類と実行コマンドは[tests/README.md](../tests/README.md)、開発ルールは[AGENTS.md](../AGENTS.md)を参照してください。

階段の踏み面・縁・側面は、床と共通の`platform_even` / `platform_odd`・`grid`・`platform_side_left` / `platform_side_right`を使います。`stairs.treads_per_block`は現在2です。高い地形の画面外判定にも標高を加味します。

部屋の階段は段差に対して横向きです。階段を上った先の1マス踊り場で90度曲がり、高い床へ入ります。生成候補では方向が`None`の要素を平らな踊り場として扱い、`set_elevation`で更新します。階段の横入り許可など、移動ルールの例外は設けません。

### 主人公が地形に隠れた場合

`DungeonRenderer._player_visibility_snapshot(cx, cy)`は主人公描画直後の画素と頭・体の形を保存します（影は除外）。`_draw_occluded_player(snapshot)`は地形描画完了後に画素を比較し、後から覆われた部分だけに主人公色のシルエットを重ねます。見えている部分は変更しません。設定は`values/renderer.yml`の`player_occlusion.enabled`と`alpha`です。壁・床の当たり判定や透過対象の方向は変えません。

床側面の描画では、隣の階段の横面に出入口がない（`edge_height`が`None`）場合も標高0とは扱いません。階段上端（`base_height + 1`）まで地形があるものとして側面を短く描き、階段の踏み面への不要な重なりを減らします。横入り禁止の移動判定は維持します。これは最小の描画補正で、階段の細かな形状に合わせた側面分割は行っていません。

### 面の診断表示

`python main.py --debug-surfaces`で、その起動だけ面を色分けします。`main`の`debug_surfaces`引数が描画設定の診断フラグを有効にします。`DungeonRenderer._surface_color(kind, normal)`は通常表示では元の色、診断表示では`surface_debug.colors`の色を返します。壁＝ピンク、床側面＝オレンジ、階段側面＝紫、踏み面＝緑、床＝灰です。診断時だけ壁面の透過を止め、HUDに凡例を追加します。地形・配置・移動・描画順は変わりません。YAMLの`surface_debug.enabled`でも切り替えられます。

## system/diagnostics/stair_visibility.py

階段判定はゲーム起動と分け、地形生成・セーブデータに変更を加えません。

| クラス・メソッド | 役割 | 戻り値 |
|---|---|---|
| `pixel_counts(surface)` | 32bit描画面の色ごとの画素数を集計する | `Counter` |
| `StairVisibilityInspector.__init__(dungeon)` | 実際のタイル寸法でマップ全体が収まる描画面を作る。透過・シルエット・HUDを無効にする | `None` |
| `_surface_color(kind, normal)` | 踏み面だけ固有ID色、それ以外の地形は黒で描く | RGB色 |
| `_draw_actor(actor, cx, cy)` | 地形の評価に人物を含めないため描画しない | `None` |
| `_draw_stair_block(x, y, block, dungeon)` | 元の階段描画を使い、描画直後の踏み面の画素数を保存する | `None` |
| `inspect(dungeon, threshold)` | 地形のコピーを描き、最終画像の固有色の残量から可視率を求める | 地形コピーと結果辞書 |
| `_flights(results, blocks, threshold)` | 同じ上り方向で、幅方向または高さが連続する階段を1組へまとめて集計する | 階段組の一覧 |
| `save_overview(geometry, report, path, settings)` | 通常色のマップに判定番号・可視率を重ねる。閾値未満の階段は拡大画像も保存する | `None` |

`DungeonRenderer.draw(..., show_hud=False)`は診断用にHUDを省きます。通常起動は従来通りHUDを表示します。
`tools/check_stairs.py`の`main()`がseedごとの生成・判定・JSON/PNG出力を行います。設定は`values/stair_visibility.yml`です。
可視率は「後の地形に上書きされずに残った踏み面画素数 / 階段単体を描いた直後の踏み面画素数」です。壁は不透明として測り、カメラ位置による透過や画面端による欠けは含めません。組単位の可視率は画素数で重み付けし、マス単位の結果もJSONへ残します。生成時の段差削除にはまだ接続していません。


階段の接続側は`values/setting.yml`の`dungeon.generation.stair_sides`（現在`[east, south]`）で指定します。これは高い床から見た側です。低い床から高い床への候補ベクトルはeast→`(-1, 0)`、south→`(0, -1)`となります。部屋の横向き階段も、踏み段の向きではなく高い床への接続境界で判定します。部屋の標高は変更せず、許可側で移動できる配置だけを返します。平床間の段差も`cliff_sides`で制限します。

階段用の予約範囲は`DungeonGenerator._corridor_stair_area`で管理します。未生成の固定マップ検証では`None`とし、従来の階段接続も検証できます。自動生成では階段の必要マス数に加え、`stair_landing_length`の平らな踊り場を下端に取り、他の通路幅・横の壁際も考慮して合流を避けます。部屋を採用する前に高さから予約範囲を決め、他の部屋・計画と衝突する候補を却下します。`_layout_spacing`による生成後の間隔補正は削除しました。区画数や標高を黙って減らすことはありません。

### 移動中の床と主人公の描画順

`DungeonRenderer.draw`は床・壁・側面を常に奥行き順で描きます。主人公の標高に合わせて床を先に描く方式は、階段の出入りで奥の壁の重なりまで切り替わるため使用しません。
`_restore_player_over_floor(snapshot, cx, cy, cliff_edges=())`は、同じ高さの床が主人公の描画後に重なった場合、その床の塗りとマス目の範囲にある頭・体の画素だけを元に戻します。地形全体の描画順や、異なる標高の床・壁・段差側面による遮蔽は変えません。

### 標高の見分け方

`_floor_color(raised, parity, elevation)`は標高に応じて床を明るくします。階段の踏み面も同じ計算を使います。`_cliff_edges(terrain, elevations, stairs, x, y)`は隣の床より高い境界を返し、`_draw_floor`が通常のマス目より太い縁取りを描きます。同標高の境界・壁との境界・階段上端につながる入口には線を追加しません。Playerの画素保護は縁取りの描画範囲にも対応します。描画順・地形・移動判定は変えません。
調整値は`values/renderer.yml`の`elevation_style`です。基準標高1から1段ごとにRGBへ12を足し、加算上限36、縁取り幅3pxとしています。診断表示は従来の種類別色を優先します。

### 見えない側の平床間の段差を生成しない

`dungeon.generation.cliff_sides`は高い床から見た、低い平床が直接接してよい方向です。現在は`[east, south]`です。north・west側は高さの違う床を隣接させず、区画配置の時点で却下します。通路も幅を考慮して`_hidden_cliff_buffer`を避け、壁用の隙間を残します。踊り場も禁止側の平床間段差を作らない方向だけを採用します。床の色・縁取りは維持し、高さを消す補正は行いません。固定マップのモデル・移動APIは全方向の段差を扱えます。

### 壁の角をつなぐ描画

`wall_corners(terrain, x, y)`は同じ床の隣り合う2面が壁に接する頂点を返します。斜め先が床でも角の天面は必ずつなぎます。接続するのは壁厚の範囲だけで、床マス全体や通路開口部は塞ぎません。`draw`は壁面の共有頂点の標高を使い、奥行き順に`wall_corner`を追加します。
`_draw_wall_corner(cx, cy, vertex, first, second, elevation)`は壁面と同じ共有頂点・`wall_cap_width_tiles`の厚みで、角の天面をつなぎ、共有頂点に細い縦柱を描きます。壁面自体は既存の2段を使い、柱を外側へずらしません。壁面と角の透過は`_blit_wall_surface(target, rect, fade)`で共通化し、南・東面を含む角だけ円形透過します。マップ・当たり判定・床の配置は変えません。

### 壁が途切れる端の厚み

`_wall_ends(profiles)`は壁面の端点をマップ座標と標高で照合し、同じ高さで別の壁面につながらない端だけを返します。標高差で途切れる壁も対象です。地形のプロファイルが同じ間は結果を再利用します。
`_draw_wall_face`は`exposed_ends`のうちカメラへ向く切り口に、`wall_cap_width_tiles`と同じ幅の2段の端面を描きます。天面の外側端点と同じ座標で閉じ、壁の途中・つながる角に独立した柱を追加しません。色・透過は既存の壁設定を共有します。

壁の切り口の2段の色は、その切り口が属する壁面と揃えます。端面だけ別方向の陰影色に切り替えず、継ぎ目の色差を抑えます。

### 浮いた壁を作らない支持面

`_draw_wall_face`の`support_depths`は両端の壁の底から基準地面までの長さです。`draw`が両端の標高を渡し、下側へ支持面を描きます。切り口も同じ深さまで閉じます。色は下段の壁面と同じです。上側の2段の高さ・傾斜・天端位置は変えません。角に独立したずれた柱は作らず、既存壁面と同じ面を下へ連続させます。透過は本体と共通のマスクを使い、マップ・当たり判定は変更しません。

階段周囲の余白は`dungeon.generation.stair_clearance`（現在2マス）です。`_plan_entrance`は既存の予約範囲をこの値だけ広げ、入口から通常通路までの長さにも反映します。別の部屋・進入部・通路が階段や踊り場の近くへ寄ることを防ぎます。新しい描画・後補正処理は追加していません。

角の縦柱は`values/renderer.yml`の`wall_corner_post`で切り替え・調整します。現在は`enabled: true`、柱幅13px、柱頭は`cap_width_pixels: 17`×`cap_depth_pixels: 8`の楕円、厚みは`cap_height_pixels: 3`です。`height_offset_pixels: 8`で壁より高くし、丸柱として描きます。画面上で左端になる柱は右隣の壁面と同じ`right`色に揃え、それ以外は`color_side: left`（縦方向の壁色）を使います。壁の各段と下側の支持面に同じ段の色を使い、壁面の共有頂点に沿って地面まで描きます。同じ床マスの角は`_draw_wall_corner`、別マスの壁が直角に接する角は`_wall_join_posts`で特定して`_draw_wall_join_post`で描きます。直線の継ぎ目・標高が一致しない接点・4面の交差には柱を追加しません。柱は接する壁面の後に奥行き順で描画し、円形透過も共有します。

角の天面は面取りでつなぎます。2方向の厚みを加算した外側頂点は作らず、各壁の外縁同士を三角形で結び、左右の角が尖って張り出すのを防ぎます。壁面・切り口・下側の支持面には変更しません。

壁の天面・角・切り口の厚み方向を内向きに統一しました。従来は天面だけ縦面から外へ伸びていたため、角の面取りだけでは左右の出っ張りが残っていました。現在は縦面を外側の基準線とし、天面をその内側へ描きます。部屋全体の左端・右端で、天面が縦面の輪郭から張り出さないことを画像の画素で検証します。

`_wall_cap_ends(profiles)`は、同じ標高の共有頂点から全ての壁辺が画面の同じ横方向へ伸びる角を返します。`_wall_ends`で開放端と一緒に計算・キャッシュし、`draw`から`_draw_wall_face`の`cap_ends`へ渡します。別々の床マスに属する壁が通路の開口部でつながる角も対象です。直線の継ぎ目は左右へ辺が続くので切りません。

`_trim_wall_cap_end(points, boundary, keep_right)`は、接続する角や端面がカメラに向かない開放端で、天面を縦面の端点位置へ切り揃えます。斜めの天面も交点を補間し、縁だけが左右へ飛び出すのを防ぎます。開放端のうち端面が見える側は、既存の厚みを持つ切り口を維持します。


### PatternDungeonGenerator：起動時の地形パターン

上位処理が選んだパターン名を含む設定を受け取り、既存と同じ`Dungeon`を返します。階層番号は扱いません。

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(world, definitions)` | ダンジョン設定とパターン定義をコピーして検証。未知のパターンや不足設定を拒否する | `None` |
| `generate()` | seedを初期化し、パターンごとの生成を呼ぶ。壁なし地形の壁を空白へ変換し、全床への到達を検証。平床に初期位置と階層階段を確保する | `Dungeon` |
| `_rooms(legacy)` | 平坦な部屋・通路、または既存のclassic/descent/mixedによる立体迷宮を生成する。島と橋は隣接確率と橋幅も適用する | `Dungeon` |
| `_blank(filled)` | 外周の余白を確保し、内部が平床または未掘削の基礎マップを用意する | `Dungeon` |
| `_terraces(dungeon)` | 広い帯状の床を東または南へ低くし、帯の横幅全体に専用階段を置く。標高差分の階段と平らな踊り場を確保する | `None` |
| `_maze(dungeon)` | 深さ優先探索で分岐と行き止まりのある通路を掘る。通路幅と通路間隔はパターン設定を使う | `None` |
| `_obstacles(dungeon)` | 大きな床の内側に、互いと外周から離した壁の塊を指定個数配置する。配置不能時はエラー | `None` |
| `populate(dungeon, player_name, item_names, enemy_names)` | 生成済みマップの平床に主人公・アイテム・敵を配置。標高用階段と階層階段は除外する | `None` |

Rendererは空白に壁下地を描かず、空白に面した床にも壁面を立てません。床の側面・奥行き順・主人公の遮蔽処理は共通です。


### 島の描画専用の土台

- `Dungeon.support_depths`：床面から下へ伸びる土台の厚みを2次元配列のコピーで返す。初期値は0で、移動・標高には使わない。
- `Dungeon.set_support_depth(x, y, depth)`：床へ0以上の整数の厚みを設定する。壁・空白へ変更すると厚みも解除する。
- `PatternDungeonGenerator.generate()`：パターンの`support_depth_tiles`がある場合、床種別ごとの厚みをマップへ設定する。
- `DungeonRenderer._support_faces(terrain, elevations, depths, x, y)`：基準地面より下の支持面のうち、隣の土台に隠れない南・東面の上端・下端を列挙する。同じ厚みの部屋内部には面を作らず、薄い橋との接続部には橋の下から側面を伸ばす。
- `DungeonRenderer.draw()`：土台の厚みも画面内判定の余白に含め、支持面を通常の側面と同じ奥行き順で描く。色は既存の高台側面色を共用する。

`values/dungeon_patterns.yml`の`islands_and_bridges.support_depth_tiles`で部屋（`floor`、現在10マス）と橋（`corridor`、現在1マス）の厚みを調整する。歩ける床面の高さは変更しない。

## system/combat/turn.py：Player側と敵側の行動権

戦闘の設計方針と未実装の所作・割り込みの構想は[combat_design.md](combat_design.md)にまとめる。以下は現在実装済みの管理API。

ターン状態の正本は`TurnManager`内の変更不可な`TurnState`。行動側は`player`・`enemies`の2種類に限定し、終了処理後に必ず交互に渡す。番号は側が交代するたびに1増える通算番号（Player=1、敵=2、Player=3）。ラウンド数とは別。

| 型・メソッド | 役割 |
|---|---|
| `TurnSide` | `PLAYER="player"`、`ENEMIES="enemies"`の識別子 |
| `TurnPhase` | 入力・予約待ち、行動処理中、終了効果処理中の3段階 |
| `TurnState(turn_number, active_side, phase)` | 通算番号・行動側・段階を保持する凍結データクラス。初期段階は入力待ち |
| `TurnState.__post_init__()` | 正の整数番号、2種類の行動側、正しい段階を検証 |
| `TurnState.to_json()` / `from_json(source)` | 3項目をJSONで出力・復元。不足・余分・重複キー、不正値を拒否 |
| `_unique_object(pairs)` | JSONオブジェクトの重複キーを検出 |
| `TurnManager(state)` / `state` | 検証済み状態で開始し、読み取り専用の現在状態を公開 |
| `TurnManager._check(side, turn_number, phase)` | 側・番号・段階の一致を検証。別側、二重行動、古い要求を拒否 |
| `TurnManager.begin_action(side, turn_number)` | 入力待ちから行動処理中へ遷移 |
| `TurnManager.finish_action(side, turn_number)` | 行動処理中から終了効果処理中へ遷移 |
| `TurnManager.advance_turn(side, turn_number)` | 終了効果処理後、必ず反対側の入力待ちへ渡す。任意の相手は指定できない |
| `SaveData.save_combat_turn(state)` | 他のキーを維持して`values/savedata.yml`の`combat_turn`へ保存 |
| `SaveData.load_combat_turn()` | 保存された状態を厳格に復元。未保存なら`None`、不正値なら例外 |

```json
{"turn_number": 2, "active_side": "enemies", "phase": "resolving_action"}
```

以前の`active_actor_id`形式は受け付けない。JSONは受け渡し形式で、保存処理は`system/savedata/`に集約する。ゲームループ・敵AI・攻撃・敵の移動アニメーションとの接続、自動保存、戦闘途中からのゲーム再開は未実装。ターン状態だけの復元では移動予約は復元しない。

## system/combat/enemy_turn.py：敵の同時移動

敵は`Dungeon.place()`で初めて配置された順に数値ID（1、2、…）を取得する。IDと敵オブジェクトの対応はフロア内で固定し、移動で変えない。追加出現は次の番号を使い、既存IDは再利用しない。新しいDungeonでは1から開始する。最大10体という制限は設けない。

全敵の判断には同じ開始時点のスナップショットを渡す。敵AIが出した全敵分の予約をまとめて解決する。開始時点でPlayerまたは敵がいるマスには移動できず、入れ替え・追従も禁止。空きマスへの競合は数値IDの小さい敵を採用し、負けた敵はその場で待機する。別方向への再選択は行わない。

| 型・メソッド | 役割 |
|---|---|
| `EnemyPosition` | 敵の固定ID、開始座標、地形・標高・開始時占有状態から計算した移動可能先を保持 |
| `EnemyTurnSnapshot` | 全敵・Player位置・配置配列・地形・標高・階段を変更不可のタプルで保持 |
| `EnemyTurnSnapshot.capture(dungeon)` | 同じ時点の情報をコピーし、ID昇順の敵情報を作る |
| `EnemyMoveResult` | 敵ID、開始・確定座標、移動成否、理由を返す凍結データクラス |
| `EnemyTurn(dungeon, turns, turn_number)` | 敵側の入力待ちでのみ開始。スナップショットを取得して敵側を処理中へ遷移 |
| `EnemyTurn.snapshot` | AIへ渡す開始時点の読み取り専用情報 |
| `EnemyTurn.resolve(intents)` | 全敵分の予約を数値ID順に解決し、`Dungeon.apply_enemy_moves`で一括反映。反映後は敵側の終了効果処理へ進める。欠落・不正な予約、古いターン、途中の盤面変更、二重実行は拒否 |

`intents`は`{敵ID: (移動先x, 移動先y) または None}`。全敵分が必須で、`None`は待機。移動不能な予約は`blocked`として待機し、競合負けは`destination_conflict`。敵0体でも空の予約を解決できる。入力の提出順で優先順位は変わらない。全検証を通すまで配置を変更しない。

```python
from system.combat import EnemyTurn, TurnManager, TurnState

turns = TurnManager(TurnState(1, "player"))
turns.begin_action("player", 1)
# 上位側がPlayerの行動を実行する。
turns.finish_action("player", 1)
turns.advance_turn("player", 1)

enemy_turn = EnemyTurn(dungeon, turns, 2)
# AIは全員このsnapshotを参照して予約を作る。以下は全員待機の例。
intents = {enemy.enemy_id: None for enemy in enemy_turn.snapshot.enemies}
results = enemy_turn.resolve(intents)
# 全敵の結果確定と終了効果・演出の完了後にPlayerへ戻す。
turns.advance_turn("enemies", 2)
```

## マス移動と独立時間の戦闘試遊（`--combat-demo`）

### `system/combat/demo.py`

- `DemoActor`：整数マス座標・向き・HP、攻撃開始からの小数経過時間、移動待ち、命中済み、回避・無敵の残り時間を保持する。
- `CombatDemo.__init__`：選択した敵パターンと設定を検証し、敵味方・観察先・接近歩数・反撃成功数・命中通知を初期化する。`finished`は決着を判定する。
- `phase`：各技の所要時間から構え・溜め・攻撃・残心を返す。設定の`tick_ms`は時間の倍率で、行動開始を揃える周期ではない。
- `attack`：攻撃・回避中の再行動を拒否し、攻撃を開始する。Playerの通常移動待ち時間は攻撃を妨げない。敵の待機は維持する。
- `move`：攻撃・回避中の移動を拒否し、向きと整数マス位置を更新する。Playerの間隔は`renderer.yml: move_animation.duration_ms`、敵は`combat.yml`の`move_ms`を時間単位へ変換した間隔。待ち時間中も自由状態なら向きだけ変更できる。
- `dodge`：入力方向（未入力なら現在の向き）へ1マス回避し、回避・無敵時間を開始する。攻撃中のキャンセル、回避中の再行動、範囲外・敵マスへの移動は禁止。
- `attack_cells`：方向と射程から整数マスの攻撃範囲を返す。
- `step(delta_ms)`：経過ミリ秒で各キャラの所作を独立に進める。次の所作・移動待ち・無敵終了ごとに`_advance`を呼び、長いフレームでも状態変化を飛ばさない。引数省略時は設定の時間単位1つを進める検証用。
- `_enemy_action`：観察時のPlayer位置を保持し、設定歩数だけ接近して再観察する。攻撃を開始したら構え中も方向を固定する。
- `_advance`：命中と時間経過を解決する。1攻撃につき命中は1回、無敵中は被弾しない。同時命中は相打ちを認める。敵味方とも相手の残心中に命中すると攻撃側の`recovery_damage`を適用し、それぞれの反撃成功数と通知を更新する。
- `run_combat_demo`：毎フレーム、経過時間→入力→長押し移動→描画を接続する。通常移動直後の攻撃も入力を受けた時点で開始する。既存`TurnManager`とは独立し、保存データを変更しない。

### 入力・描画

- `system/operate.py: CombatDemoOperate.__init__`：移動・攻撃・回避・再開・終了のキーを読み込み、重複を検証する。
- `CombatDemoOperate.track`：押下・解放と各コマンドを処理する。フォーカス喪失時に長押し状態を解除する。
- `system/renderer.py: CombatDemoRenderer.__init__`：日本語フォントと描画設定、敵味方の`MoveAnimation`管理を準備する。
- `CombatDemoRenderer.draw`：整数の論理位置を変えず、敵味方の描画位置だけを`MoveAnimation`で補間する。再開時には補間状態を初期化する。盤面・攻撃範囲・向き・HP、頭上の所作、秒数つき4所作バー・進捗、命中通知・反撃成功数・操作案内を表示する。残心では攻撃範囲を表示しない。

調整先：`setting.yml: combat_demo`は所作・敵の観察と接近・ダメージ、`renderer.yml: move_animation / combat_demo`は移動補間・表示、`operate.yml: combat_demo`はキー。
キャンセル・専用パリイ／カウンター技は未実装の将来候補。

### 攻撃のかち合い

`CombatDemo._resolve_clash`は双方が攻撃フェーズにあり、互いの攻撃が届く場合、攻撃フェーズ開始からの経過時間を比較する。先に攻撃フェーズへ入った側を優先し、後の側を命中済みとして残りの持続中もダメージを抑止する。所作自体は残心まで続ける。同時開始は相打ち。`_advance`は通常の命中処理より先にこの判定を行い、勝敗を通知する。攻撃入力の早さではなく、構え・溜めを経て攻撃判定が発生した早さで比較する。

### 敵パターンと名前付きフェーズ設定

- `CombatDemo._resolve_settings(config, combat_settings)`：`combat.yml`のPlayerと`enemy_pattern`で指定された敵データを検証する。名前つき`phases_ms.prepare / charge / attack / recovery`と観察・移動・待機のミリ秒を、内部の小数時間単位へ変換する。未知の敵・行動方式や不足した所作を既定値で補わずエラーにする。任意の`combat_settings`引数は詳細テスト用。
- `__init__`はこの変換結果から個別の名前・HP・射程・通常ダメージ・残心反撃ダメージ・行動方式を初期化する。`enemy_counter_count`も保持する。
- `_enemy_action`は`approach_and_attack`（観察位置へ接近して攻撃）と`bait_and_punish`（攻撃範囲から離れて振り終わりを待ち、残心を狙う）を設定に従って実行する。
- `_resolve_clash`は互いの向きが逆向きで、正面へ互いに届く場合だけ優先判定する。
- `_advance`は攻撃側に応じた通常／残心反撃ダメージを選ぶ。Playerの成功数は`counter_count`、敵は`enemy_counter_count`に記録する。
- `CombatDemoRenderer.draw`は選択した敵名と敵味方の反撃成功数を表示する。

選択は`values/setting.yml: combat_demo.enemy_pattern`、各敵・Playerの技と敵行動設定は`values/combat.yml`。試遊は引き続き敵1体。


## 複数敵の戦闘試遊（現在の`--combat-demo`起動経路）

### `system/combat/battle.py`

- `positive`：必須の整数設定を検証する。既定値による補完はしない。
- `BattleAttack.from_dict`：4フェーズの名前付きミリ秒・威力・残心加算値・射程・カウンター可否・追従フェーズを検証し、技データにする。
- `BattleAction`：選択した技、開始時刻、サイクルID、対象ごとの命中済みID、かち合い負け・中断状態を保持する。`active_at`は攻撃判定の発生予定時刻。
- `BattleActor`：マップ配置物を参照し、HP・防御・向き・所作・移動と回避の終了時刻・AI・移動描画用イベントを持つ。座標の正本は保持しない。
- `BattleSession.__init__`：YAMLの戦闘シーンをDungeonへ構築し、Playerと複数敵を作る。`_create_actor`は各設定・初期配置・技の順番を検証する。
- `actors`：Playerと全敵を返す。`finished`：Player死亡または全敵撃破を判定する。
- `position`：Dungeonから整数座標を取得する。撃破済み敵のみ描画用の最終位置を返す。
- `phase`：各攻撃の開始時刻とミリ秒経過から現在所作を返す。`can_act`：所作・回避中の再行動を拒否する。
- `notify`：試遊の結果メッセージと発生時刻を記録する。`face`：行動可能時にPlayerの向きを更新する。
- `attack`：技を選択して新しいサイクルIDで開始する。Playerの通常移動待ちは攻撃を妨げない。
- `attack_cells`：向きと射程から攻撃範囲を返す。壁の先へ攻撃を通さない。
- `_record_move`：移動イベントの開始位置・時刻・所要時間・通し番号を記録する。`move`：通常の4方向移動をDungeon経由で実行する。
- `select_evade_target`：こちらを狙う構え・溜め中の敵を、発動予定・距離・ID順で選ぶ。Q/E/Shiftでは正面と未使用権を条件に加える。
- `evade`：正面への後退・横・斜め回避と、矢印方向への回避を実行する。成功した技術回避だけ`敵ID＋サイクルID`の使用権を消費する。矢印回避は別管理。
- `move_player`：狙われていれば矢印方向へ回避、それ以外は通常移動を行う。
- `_targets`：敵味方の命中対象を返す。`_finish_actions`：残心終了時の所作と回避権を解放し、敵の次回判断時刻を設定する。
- `_point_towards`：位置関係から4方向を選ぶ。`_track_attacks`：許可された所作だけ敵の狙いを更新する。
- `_enemy_decisions`：観察・接近・隙待ち・技選択を敵ごとに行う。同時刻の移動は開始時占有とID順予約で解決する。
- `_is_side`：防御側の向きと攻撃元の位置から真横を判定する。背後は現在の承認済み設定では通常扱い。
- `_resolve_hits`：同時刻の命中候補を収集し、正面のかち合い・防御・側面・残心加算を解決する。弱攻撃が溜め中に命中すると敵を攻撃判定なしの残心へ移す。撃破された敵の配置と回避履歴を解除する。
- `_next_event`：次の所作境界・敵判断・無敵終了・要求終了時刻を返す。`step`：実経過ミリ秒を受け、各境界まで独立した行動時間を進める。描画フレームの分割数で結果を変えない。

### 既存モジュールとの接続

- `Dungeon.evade_actor`：通常移動とは分離した回避移動。斜めは両方の直交経路の床・標高・占有を検証してから1回で配列へ反映する。通過角のアイテムは取得せず、到着先のイベントだけ返す。
- `Dungeon.remove_actor`：撃破された配置物を配列から取り除く。敵IDの採番履歴は維持する。
- `BattleOperate.__init__`：キーとシーン切替キーを読み、重複を拒否する。`track`：単発攻撃・回避・シーン操作と矢印の押下状態を管理する。キーリピートで単発操作を再発火させず、フォーカス喪失時は押下を解除する。
- `BattleRenderer.__init__`：マップの回転角と日本語HUDを準備する。`map_to_screen`と`_tile_corners`はマス中心と四隅を同じ角度で画面へ投影する。`_depth`は投影後の奥行きを計算し、地形とキャラの描画順に使う。
- `BattleRenderer._actor_position`：移動イベントと`MoveAnimation`から描画位置だけを補間する。`_draw_actor`：向き・所作・対象枠・撃破を描く。`_text`：設定フォントで文字を描く。`_draw_hud`：各敵のHP・技・4段階の受付進捗・回避使用済み・操作・結果を描く。`draw`：盤面・予兆・奥行き順のキャラ・HUDを組み立て、シーン変更時は補間を初期化する。
- `run_combat_demo`：F1/F2/F3とRで戦闘シーンを作り直す。通常探索と保存データから独立する。4段階の入力と描画は下記の試遊仕様を参照。
- 旧`CombatDemo`・`CombatDemoOperate`・`CombatDemoRenderer`と旧YAML項目は1体試作の比較テスト用に残す。前節の旧起動経路の記述はこの現在の起動経路に置き換わる。

### 設定とテスト

`combat.yml: battle`が技・AI・回避・固定シーン、`operate.yml: battle`が入力、`renderer.yml: battle / move_animation`が描画と通常移動時間。
詳細検証は`tests/full/test_battle.py`、従来の移動回帰2件は増やさず維持する。


### Shiftのその場回避（斜め移動から変更）

- `BattleSession.evade('stationary')`は正面の敵の構え・溜め中に受付する。座標・向きを変えず、`guarded_attacks`へ`敵ID＋攻撃サイクルID`を登録し、共有の`used_evades`を消費する。通常移動の待ち時間は開始を妨げないが、攻撃中・回避動作中は開始できない。
- `guarded_attacks`は対象の攻撃が来るまで有効。`_resolve_hits`は対象からPlayerへの命中を1回だけ受け流し、`avoided_attacks`と技の命中済みIDへ記録し、`evade_count`を加算する。他の敵の命中には影響しない。成功した攻撃とのかち合いでPlayerを負け扱いにしない。
- `_finish_actions`と撃破処理は、共有使用権・準備中・受け流し済みの3種類の履歴を解放する。カウンター成立時は不要になった準備だけを解除し、共有使用権は残心終了まで維持する。
- `BattleOperate`の単発コマンドは`diagonal`から`stationary`へ変更。`stationary_aliases`をYAMLから読み、左右のShiftを同じ操作にする。重複検証には別名キーも含める。
- `run_combat_demo`は`stationary`をその場回避へ渡す。`BattleRenderer`は準備中を頭上と敵のHUDへ、成功回数を上部へ表示し、操作案内は設定されたキー名から組み立てる。
- `combat.yml: battle.evasion.stationary_lock_ms`は入力拘束時間（現在120ms）。防御の有効期間は固定秒数ではなく対象の攻撃サイクルで決まる。
- 旧`evade('diagonal')`と`Dungeon.evade_actor`の斜め処理は比較検証用に残し、現行のキーには割り当てない。


### Space・Shiftの統合操作と防御

- `BattleOperate.__init__`は独立した強攻撃キーを廃し、`strong: {modifier: stationary, key: weak}`と`shift_tap_ms`を検証する。
- `reset`は矢印・左右Shift・押下開始時刻・強攻撃への使用履歴を解除する。シーン切替・再開・フォーカス喪失から呼ぶ。
- `guard_deadline`は長押しになる時刻、`guard_requested(now_ms)`は現在長押しされているかを返す。
- `track(event, now_ms)`はShift押下では攻撃を出さず、最後のShift解放時に短押しなら`stationary`を返す。長押し後やShift＋Space使用後には回避を返さない。Space単独は`weak`、Shift押下中のSpaceは`strong`。
- `run_combat_demo`は長押しまでの残り時間を`set_guard`へ渡し、`step`が開始境界を処理する。入力後も防御状態を同期し、フォーカス喪失時の防御残りを防ぐ。
- `BattleSession.set_guard(held, delay_ms)`は長押し要求と開始予定時刻を保持する。`_next_event`は防御開始の境界も処理する。`guarding`は長押し要求があり、攻撃・回避中ではない場合だけ真になる。
- `_resolve_hits`は防御側がPlayerで防御中、かつ攻撃元が正面なら、最終ダメージへ防御倍率を掛けて端数を切り上げる。防御の最低ダメージも適用し、イベントの`guarded`と`guard_count`を記録する。側面・背後は軽減しない。
- `BattleRenderer`は防御状態・防御成功数と、短押し／長押し／同時押しの案内を表示する。従来のZ強攻撃の割り当ては現在の入力から外す。
- 設定は`operate.yml: battle.shift_tap_ms / strong`と`combat.yml: battle.guard.damage_multiplier / minimum_damage`。


### 回避は溜め・攻撃、カウンターは溜めに限定

- `BattleAttack.from_dict`は必須の`impact_delay_ms`を検証し、0以上・攻撃フェーズ長未満の整数ミリ秒を保持する。
- `BattleAction.impact_at`は`active_at`（攻撃フェーズ開始）へ命中遅延を加えた絶対時刻。
- `select_evade_target(..., stationary=True)`は`evasion.stationary_phases`（現在charge・attack）を使用し、命中済み・抑止済みの攻撃を除外する。Q/Eと矢印の受付設定は変えない。
- `evade('stationary')`は構え中に使用権を消費せず拒否する。溜め・攻撃中でも命中前だけ準備できる。
- `_resolve_hits`は`impact_at`に到達した攻撃だけで命中とその場回避を解決する。カウンターは溜め中への弱攻撃命中のまま。かち合いは`active_at`基準を維持する。
- `_next_event`は命中予定時刻も境界に含める。大きい経過時間やフレーム分割でも命中時点を飛ばさない。
- `BattleRenderer`の対象枠はShift受付の対象を示し、頭上に「攻撃・命中前」、攻撃バーに命中時点の縦線を表示する。


### Space長押しでN秒後に溜め攻撃（Player強攻撃を置き換え）

- Playerの技を`weak`と`charged`へ変更。敵の`strong`は維持する。`_create_actor`は`charged.phases_ms.charge`の明示参照`remaining_hold`を、`charge_input.hold_ms - prepare`で計算して技を構築する。Nが構え以下ならエラー。
- `BattleSession.press_attack`はSpace押下で`charged`を開始し、そのサイクルを`held_attack_cycle`に記録する。押しっぱなしの再発動を拒否する。
- `release_attack(tap_ms)`は短押し解放で通常攻撃へ移り、それ以上N秒前の解放は確認済みの`release_policy: cancel`で溜め失敗にする。発動後は解放しても所作を中断せず、追加の通常攻撃も出さない。
- `cancel_attack_input`はフォーカス喪失時に未発動の溜めと入力サイクルを解除する。発動済みの攻撃は中断しない。
- `BattleOperate`は`attack_tap_ms`を読み、Space押下を`attack_press`、解放を`attack_release`として返す。リピートと重複KEYDOWNを抑止する。Shiftとの同時押しを強攻撃へ変換する処理は廃止し、Shift解放時の回避抑止だけを維持する。
- `reset`はSpaceの押下状態も解除する。`track`はフォーカス喪失で`focus_lost`を返す。
- `run_combat_demo`は上記の押下・解放・フォーカス喪失を戦闘へ渡し、短押し境界がN未満であることを検証する。
- `BattleRenderer`は溜め中の残り秒数を頭上に出し、Space短押し／長押しの操作を表示する。旧Shift＋Space強攻撃の案内は外す。
- Nは`combat.yml: battle.charge_input.hold_ms`、途中解放は`release_policy`（現在cancel）、短押し境界は`operate.yml: battle.attack_tap_ms`で指定する。強攻撃キーに関する前節はこの現在仕様に置き換わる。


### Playerの構え時点からの回避・敵へ向いたステップ

- `select_evade_target`は命中済み・抑止済みの攻撃を回避種別によらず除外する。`stationary_phases`と`arrow_phases`はprepare・charge・attackを指定可能にし、現在は3つとも受付する。
- `evade('arrow')`は対象の敵へ向かう前進を通常の`move`へ渡す。それ以外の後退・左右移動は対象の敵へ正面を向けたまま実行し、結果をバックステップ／サイドステップとして表示する。
- `move_player`は狙われている時に上記を選び、対象がなければ進行方向へ向き直る従来のマス移動を使う。
- `evade('stationary')`は構え時点からその場回避を受付する。カウンターは溜め中への通常攻撃命中だけ、防御は長押しのまま。
- `BattleRenderer`とREADMEの案内を構えからの回避に更新する。敵AIは変更しない。

## 独立PixelLab素材生成ツール（ゲームからは呼び出さない）

`system/pixellab/tool.py`。設定は`values/pixellab.yml`、手順・API調査は`docs/pixellab.md`。

| クラス・関数 | 役割・呼び出し |
|---|---|
| `read_png` | PNGの復号・透過・非空検証 |
| `make_plan` | 入力→送信パラメータ・消費見積・キャッシュキー。通信しない |
| `PixelLab.__init__` | 環境変数→公式SDK Clientの認証設定 |
| `PixelLab.request` | タイムアウト付きv2 HTTP、再試行なし |
| `PixelLab.balance` | request→v2残高・認証確認 |
| `PixelLab.generate` | 送信前記録→POST→ジョブ保存→有限ポーリング→キャラクター詳細取得。既存ジョブ再開 |
| `place` | 元ドットを拡縮せず透過キャンバスへ足元合わせ |
| `export` | 公開URL取得・元PNGキャッシュ→place→方向別保存→validate |
| `validate` | 全8方向のPNG・RGBA・寸法・透過・底中央基準を検証 |
| `preview` | 方向ラベル付き一覧PNG |
| `cache_lock` | 同一入力設定の並列生成を排他制御 |
| `main` | CLI→設定・.env→任意の残高確認→ドライラン。明示execute時のみbalance→generate→export→preview |

`system/pixellab/prepare.py`の`prepare(source, destination)`は、ユーザー承認済みの
スクリーンショット前処理。外周につながる暗い背景を透過し、最大連結成分を残して
周囲のノイズを除去する。`values/pixellab.yml`の`preprocess`に従い整数倍率で
等方縮小し、`place`で足元を揃える。元画像を維持し、透過原寸・入力PNG・確認用画像を保存する。

`system/pixellab/pygame_sample.py`はゲームから独立したPygame読み込みサンプル。
`load_sprites`はdisplay初期化後に全方向を検証してconvert_alpha付きで読み込む。
`draw_at_feet`は保存済み足元基準を任意の画面座標へ合わせてblitする。
`main`は設定に従う原寸一覧ビューアで、ウィンドウを閉じると終了する。

`PixelLab.main`は`--config`でvalues内の設定YAMLを選択可能。
`values/pixellab_32x64.yml`は32×64・足元(16,60)・別出力hero_32x64用。

`prepare`は`config_filename`で前処理設定を選択可能。
`pygame_sample.load_sprites`も設定名を受け取り、サンプル`main`は`--config`を渡す。
32×64版は`pixellab_32x64.yml`を指定する。

## 実験キャラクターの独立移動デモ

`system/pixellab/movement_demo.py`は`values/pixellab_demo.yml`で見た目・速度を設定する。
`project`は床の座標をクォータービュー画面へ投影、`move`は画面方向の入力を等速化して
逆投影し、床範囲内へ制限する。`main`は既存operate.ymlのキー設定を読み、
押下状態を毎フレーム確認し、フォーカス喪失時は停止、床→影→キャラ→操作案内を描く。
方向画像は画面方向に対応し、歩行アニメーションはない。`--smoke-test PATH`で一枚描画し終了する。
ゲーム本体からは呼び出さない。

## ダンジョン主人公のスプライト表示

`system/renderer.py`の`PlayerSprites`は生成ツールやSDKに依存せず、Pygameだけで8方向PNGを読む。
`__init__`はrenderer.ymlのplayer_spriteを検証して画像と輪郭シルエットを保持する。
`face_move`はマップベクトル(dx,dy)を画面ベクトル(dx-dy,dx+dy)へ投影して方向を選ぶ。
`rect`は足元座標から画像の配置矩形を返す。
`MoveAnimation.direction`は最後の移動ベクトルを返す。
`DungeonRenderer.__init__`は設定有効時にPlayerSpritesを作り、`draw`は移動方向を反映する。
`_draw_actor`は主人公のみスプライトで描き、敵と影は従来どおり。
`_player_visibility_snapshot`は主人公画像のアルファ輪郭を使うため、隠れた部分のシルエットと
同標高床による上書き復元にも対応する。地形の描画順・マップデータ・移動ルールは変えない。


## PixelLab 4方向アニメーション素材出力

`system/pixellab/animation_batch.py`と`system/pixellab/animation_export.py`。
設定は`values/pixellab_v2_animation.yml`。ゲームからは呼び出さない。

| 関数 | 役割 |
|---|---|
| `AnimationBatch.encode` / `decode` | PNGとAPI用base64を変換 |
| `AnimationBatch.submit` | POST前に排他的記録を作成し、既存結果を再利用。返答不明時は再送しない |
| `AnimationBatch.jobs` | ジョブ状態をGETしてキャッシュ。完了済みは再問い合わせしない |
| `AnimationBatch.main` | prepare/character/animate/downloadの段階実行 |
| `AnimationExport.read_frame` | 完全透明画素と可視画素を持つRGBA PNGを検証 |
| `AnimationExport.load_clips` | group IDで対象4方向クリップを特定し、認証なしの公開HTTPS GETで取得・キャッシュ |
| `AnimationExport.pad_clips` | クリップのキャンバス単位で同一余白を追加。コマ内の動きを維持 |
| `AnimationExport.export` | 4コマ原本・選択3コマ・24コマシート・一覧・GIF・manifestを保存 |
| `AnimationExport.main` | 設定読込とキャッシュロックの下でexportを実行 |


`AnimationExport.export`は`directions`（API名）と`display_directions`（画面上の向き）を
対応付け、出力フォルダ・ラベル・manifestには画面上の向きを使う。
metadata検索とAPIキャッシュはAPI名を保持する。今回の対応はsouth→SE、west→SW、east→NE、north→NW。

AnimationExport.exportは選択コマ数に応じてfinalN・2N列のシート・NコマGIFを出力する。4コマ版設定はvalues/pixellab_v2_animation_4frames.yml、出力はassets/characters/hero_v2_animation_4frames/。


### 主人公4方向アニメーション（2026-11-16）

`PlayerSprites.__init__`はrenderer.ymlのplayer_spriteからidle/walk各4コマ、方向マッピング、
原寸・表示寸法・足元基準を読み込み、全コマの画像と遮蔽用シルエットを事前生成する。
`face_move`は従来どおり整数マップベクトルを画面方向へ変換する。
`update(now_ms, moving)`は待機/歩行を選び、切替時だけ位相をリセットし、経過時間から
同じコマの画像・シルエットを同時更新する。連続移動中はタイルを跨いでも位相を維持する。
`DungeonRenderer.draw`は移動補間のactive状態でupdateを呼び、その後の描画・遮蔽判定に使う。
原寸176×176をnearest-neighborで88×88へ表示し、原寸足元(88,150)は表示(44,75)。
設定animation.enabled=falseならdirection.png形式の静止画像を読み込める。


### Spaceによる4段階戦闘試遊

- `BattleReactionOperate.__init__`と`track`はキー設定を検証し、十字キーの押下状態とSpaceの新規押下を記録する。`Operate.held_direction`は最後に押した移動方向を返す。
- `BattleSession.reaction_durations`と`reaction_phase`は既存の攻撃時間から構え・溜め・振りかぶり・間の受付時間を計算する。
- `BattleSession.reaction_target`は主人公の正面を`_is_in_front`で判定し、射程内に主人公を捉えている未使用の攻撃を命中予定時刻と敵ID順で選ぶ。振りかぶり中は主人公の弱攻撃の射程か、`_can_counter_step`で1マスの踏み込みが成立するかを確認する。正面判定は従来の回避選択と防御にも使う。`react`は対象の`BattleAction.reaction`に最初の反応を記録する。
- `BattleSession._resolve_hits`は攻撃に記録された回避を命中時に適用する。`_apply_hits`は通常命中と即時カウンターのダメージ・撃破・中断を処理する。
- `run_combat_demo`は4段階試遊を起動し、Spaceを`press_space`、十字キーを通常移動に渡す。反応専用の試遊では隙待ち型も射程内から攻撃を始める。
- `BattleRenderer._state_label`と`_draw_hud`は受付段階・使用済み表示・操作を描く。`draw`は反応対象を強調する。


- `BattleSession._threatens_player`は正面の敵から届く進行中の攻撃を検出する。`press_space`は脅威があれば`react`へ渡し、それ以外では`_start_attack_input`を使う。構え中の`react`も同じ処理で溜めを始める。試遊の`_resolve_hit_priority`は実際に命中した攻撃から先着・相打ちを判断し、`_interrupt_attack`で後続の攻撃を残心へ移す。強攻撃の溜めは射程差や向きに関係なく被弾で中断し、`_interrupt_attack`はその入力の保持も解除する。カウンターも同じ中断処理を使う。
- `BattleReactionOperate.track`はSpaceの解放とフォーカス喪失も通知する。`run_combat_demo`は`release_attack`と`cancel_attack_input`へ渡す。`_create_actor`は試遊用の弱攻撃の予備動作時間を読み込む。


## キャラメイク試作

- `run_character_maker`は独立したPygame画面と入力ループを起動する。
- `CharacterMaker.__init__`は素材マニフェストと選択肢、表示設定を読み、保存したパーツIDを検証して復元する。`_layer`は指定方向の透過PNGを読み込み、キャンバス寸法を確認して保持する。
- `CharacterMaker.compose`は体、任意の胴装備、顔、任意の髪の順に合成する。目元の座標差分は描画用の顔コピーに適用し、反転方向にも対応する。
- `CharacterMaker.handle_event`は向き・顔・髪・胴装備の選択と保存を操作する。`_select`は構成を切り替えると比較を閉じる。`draw`は構成とコマごとの合成画像を再利用し、足元の基準に置く。`_text`は日本語の案内とボタンを描く。
- `CharacterMaker._save`は構成IDを`SaveData.save_character`へ渡す。`SaveData.load_character`は構成を読み出し、保存時には既存のセーブ項目を保持する。胴装備のない旧セーブは装備なしで表示する。
- `CharacterMaker._idle_body`は待機時だけYAMLで指定した範囲内の肩の上端を動かす。`compose`は待機中の顔と髪を固定し、`draw`はYAMLの待機コマの周期で合成済みの画像を切り替える。
- `CharacterMaker._draw_idle_comparison`は右下向きの髪ありと髪なしを同じ倍率で並べる。`handle_event`で比較表示を開閉する。
- `CharacterMaker._can_preview_run`は走り素材がある体と向きを判定する。走り用の体・顔・髪・装備の組み合わせと向きが揃った場合のみ再生する。`handle_event`で再生を切り替え、`draw`で経過時間からループするコマを選ぶ。移動プレビューは設定の表示名を使い、装備込みの完成絵をそのまま描く。
- `CharacterMaker._parts`は設定に登録されたパーツIDを検証し、`_current_parts`は選択中の構成を取り出す。`_open_target`は主人公とNPCの間で編集内容を切り替え、未保存の選択を同じセッション内で保持する。
- `CharacterMaker._new_npc`は未使用IDを採番し、`_next_npc`は登録済みのNPCを巡回する。`_draw_target_picker`は編集対象を表示し、`_save`は編集中の対象に応じて保存先を選ぶ。
- `SaveData._check_character`は保存形式を検証する。`load_npcs`はNPCのIDと構成を読み、`save_npc`は指定IDの構成だけを書き換える。
- `CharacterMaker._compatible_parts`と`_available_options`は体に合う顔・髪・胴装備へ絞り込む。`_select`で体を変更すると対応パーツの初期値へ切り替わり、`_sync_pages`が選択中のパーツのページを表示する。
- `CharacterMaker._parts`は旧パーツIDを現在の対応IDとして読み込む。基本の革装備は体のPNGに含まれ、胴装備の追加レイヤーを必要としない。
