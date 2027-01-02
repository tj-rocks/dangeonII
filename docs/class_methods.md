# クラス・メソッドの役割

起動・探索・戦闘の主な呼び出しの流れは [基礎システムのシーケンス図](sequence_overview.md) を参照。

現在の実装を読むための案内です。クラスやメソッドを追加・変更した際は、この一覧も更新します。
`_`で始まるメソッドは内部処理、`@property`はメソッド呼び出しではなく属性として読み出す値です。
データクラスが自動生成する初期化・比較などのメソッドは省略しています。

## 全体の分担

| ファイル | 担当 |
|---|---|
| `main.py` | 起動・各機能の接続・ゲームループ |
| `game/system/gameplay/dungeon/dungeon.py` | 地形・配置・敵ID・移動ルール・自動生成 |
| `game/system/gameplay/combat/` | Player側と敵側の行動権、敵の同時移動予約と競合解決 |
| `game/system/operate.py` | キー設定・押下状態・移動指示 |
| `game/system/renderer.py` | 座標変換・描画・移動アニメーション・壁の透過 |
| `game/system/configuration.py` | YAMLの共通読み込み |
| `game/save/save_logic.py` | 現在地など、プレイ中に変わる状態の保存 |
| `game/system/logs/tracing.py` | ログ出力・メソッド呼び出しの記録 |

座標の正本はDungeon内の2次元配列です。座標指定は`(x, y)`、配列参照は`[y][x]`です。
キャラクター自体には座標を持たせません。Rendererの小数座標は描画専用で、論理座標を書き換えません。
高さは`elevations[y][x]`の整数値（1=0.5マスの精度、2=1マス、4=2マス）で管理します。
階段は床の半段とは別の`StairBlock`で、1ブロックが標高を1マスつなぎます。階段マスの高さ配列は中央の標高を保持します。
ダンジョンの階層番号（将来の0〜99F）とは別の値です。現在の高台の下には入れません。

入力は`game/system/operate.py`、描画は`game/system/renderer.py`、マップ本体は`game/system/gameplay/dungeon/`に置いています。
Rendererは自動生成処理を呼びません。同じDungeonデータを作れば、街・固定マップにも利用できます。
現在、街や固定マップのロード機能自体は未実装です。

## 1回の移動の流れ

```mermaid
flowchart TD
    A[main: イベント取得] --> B[Operate.track_event: 押下状態を記録]
    B --> C[Operate.held_direction: 移動方向を取得]
    C --> D[Exploration.move: 次回移動時刻を確認]
    D --> F[Dungeon.move_player / move_actor]
    F --> G{移動成功か}
    G -->|成功| H[MoveAnimation.start]
    G -->|入力なし・待機中・失敗| I[DungeonRenderer.draw]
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

`log_detail=None`ならYAMLの設定値を使用します。通常プレイではポータルのダンジョン定義を`DungeonJourney`で読み込み、階層ごとに生成・初期配置します。移動アニメーションが完了した後に階層階段の行き先へ切り替え、生成・初期配置後に`SaveData.enter_dungeon()`で滞在フラグを保存します。移動アニメーション中もキー解放・終了を処理します。

## game/system/gameplay/dungeon/dungeon.py

### データの型

| 型 | 役割・保持する値 |
|---|---|
| `Tile` | 地形の識別子。`FLOOR=0`、`WALL=1`、`VOID=2`（床が存在せず移動不可、描画しない空白） |
| `Player` | プレイヤーの名前。座標は持たない |
| `Enemy` | 敵の名前。座標とフロア内IDはDungeonで管理する |
| `Item` | アイテムの名前。座標は持たない |
| `MoveResult` | 移動結果。`moved`（成否）、`reason`（理由）、`item`（取得物または`None`）、`level_stair`（到達した階層階段または`None`） |
| `StairBlock` | 専用の階段ブロック。下端標高`base_height`と上り方向`up_direction`を持ち、上端は下端＋1マス |
| `LevelStair` | 階層移動用の上り・下り階段。`direction`・表示踏み段数・`kind`に加え、1辺のマス数`size`と左上マス`origin`を持ち、`cells`で占有する全マスを返す。size×sizeの全マスが同じインスタンスを指す。標高用階段とは別管理 |

### Dungeon：ゲーム状態と移動ルール

| メソッド・プロパティ | 役割 | 戻り値 |
|---|---|---|
| `__init__(width, height)` | 指定サイズの地形・配置配列を作る。初期地形は全て床 | `None` |
| `width` / `height` | マップの幅・高さを読む | 整数 |
| `terrain` | 床・壁・空白の配列を読む。内部を直接変更できないようコピーを返す | 2次元配列 |
| `actors` | プレイヤー・敵の配置を読む。空きは`None`。配列はコピー | 2次元配列 |
| `items` | アイテム配置を読む。空きは`None`。配列はコピー | 2次元配列 |
| `elevations` | 各床・階段中央の高さを0.5マス単位の整数で読む。配列はコピー | 2次元配列 |
| `stair_blocks` | 各マスの専用階段ブロックを読む。空きは`None`、配列はコピー | 2次元配列 |
| `level_stairs` | 階層移動階段の開口部を読む。空きは`None`、配列はコピー | 2次元配列 |
| `floor_height(x, y)` | 指定マスの高さを通常のマス単位へ変換する | `float` |
| `set_elevation(x, y, half_steps)` | 配置物のない床に高さを設定する。階段情報は解除する | `None` |
| `set_stair_block(x, y, base_height, up_direction)` | 床に専用階段を設定し、中央の標高も記録する | `None` |
| `set_level_stair(x, y, direction, visible_treads, kind=..., size=1)` | (x, y)を左上とするsize×sizeの床へ上り・下りの階層移動階段を設定する。全マスが同標高の床で、標高用階段・別の階層階段・配置物・オブジェクト・建物と重ならない場合だけ受け付ける。`set_tile`で一部が床でなくなると階段全体を外す | `None` |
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

### generation.py の DungeonGenerator：地形生成と初期配置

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

### generation.py の DescentDungeonGenerator：区画を下っていく別の生成方式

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

## game/system/operate.py

### OperateSettings：操作設定

`move_up`、`move_down`、`move_left`、`move_right`、`quit`にPygameのキーコードを保持します。

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `load()` | `game/value/operate.yml`を読み、`from_dict`へ渡す | `OperateSettings` |
| `from_dict(data)` | キー名をキーコードへ変換し、不足・不正な名前・重複割り当てを拒否する | `OperateSettings` |

### Operate：キー入力から移動指示へ

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(settings)` | 操作設定、方向ベクトル、押下中のキー一覧を準備する | `None` |
| `track_event(event)` | 押下・解放を記録する。フォーカスを失ったら押下状態を解除 | `None` |
| `held_direction` | 押下中のキーのうち最後に押した方向を返す | 方向ベクトル、入力なしなら`None` |
| `is_quit_event(event)` | ウィンドウを閉じる操作、または設定された終了キーか確認する | `bool` |

## game/system/gameplay/exploration.py

- `Exploration.__init__`は主人公の探索中のマップと1マスの移動時間を受け取る。`move`は入力から受け取った方向を`Dungeon.move_player`に渡し、成功時だけ次回移動時刻を更新する。描画は返った移動結果を受けて補間を始める。
- `Exploration._start_battle`は生成済みのマップと配置済みキャラを戦闘へ渡す。`step`は戦闘時間を進め、`take_move`は通常移動と踏み込みを一度だけ描画へ伝える。敵が全滅した後は同じマップの通常移動を使う。

## game/system/renderer.py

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
| `_wall_profiles(terrain, elevations, stairs, level_wall_tops=False)` | 各壁面の両端の床標高を求める。階段は方向と下端・上端から傾斜を計算し、地形が同じ間は結果を再利用する | 壁面座標・方向ごとの両端標高 |
| `_wall_join_posts(profiles)` | 別の床マスの2壁面が直角に接する角を特定し、段違いなら高い側の標高を使う。`_wall_ends`と共有の頂点照合で計算・キャッシュ | `(x, y, 標高, 奥行き, 透過対象, 左端判定)`のタプル列 |
| `_draw_wall_join_post(cx, cy, elevation, fade, left_corner=False)` | 別マス間の角へ設定幅の細い柱を重ねる。各段・支持部は壁色、上端は天面色とし、壁と同じ透過を使う | `None` |
| `_paint_wall_post(target, cx, cy, elevation, side)` | 柱本体の各段・支持部と、壁より高い丸い柱頭を共通描画する。壁の段境界を保ち、追加の高さは上段へ加える | `None` |
| `_draw_post_cap(target, cx, cy, side)` | 円形の柱頭を斜めから見た楕円と厚みを描く。同じ床の角・別マス間の角で共用 | `None` |
| `_draw_wall_face(cx, cy, direction, dx, dy, endpoint_heights=(0, 0), exposed_ends=(), support_depths=(0, 0), cap_ends=(), texture_index=0, raised_ends=None, texture_support=False)` | 境界の両端標高から薄い2段の壁面と細い天端を描く。階段沿いは上端・段の境目も斜めになる。接続する角の天端は縦の輪郭に揃える。南・東の手前面だけ円形透過を適用 | `None` |
| `_draw_actor(actor, cx, cy, pose, color)` | プレイヤー・敵の描画、影、識別文字を描く | `None` |
| `_draw_floor(cx, cy, raised, parity, elevation=0, cliff_edges=(), texture_kind="floor", texture_index=0, brightness=1, *, show_grid=True)` | 地上・段床の上面を色分けして描く | `None` |
| `_draw_stair_block(x, y, block, dungeon)` | 1マス高の専用階段を複数の踏み段と側面で描く。段数はYAMLで指定 | `None` |
| `_draw_level_stair(cx, cy, stair)` | 階層移動階段の画像を、左上マスの座標から範囲全体の1枚としてsize倍に拡大して描く（マスごとに重ねない） | `None` |
| `_level_stair_image(stair)` | `level_stairs.images`から読んだ画像を(種類, size)ごとに拡大して保持し返す | `Surface` |
| `_level_stair_rect(cx, cy, stair)` | 左上マスの画面座標から見た階段画像の画面上の範囲。`draw`が画面に掛かるか判定する | `Rect` |
| `_level_stair_depth(stair)` | 階段の絵の奥行き。範囲で最も手前のマスの床より後。階段上の人物はこれより手前に描く | `float` |
| `_draw_riser(cx, cy, direction, drop_pixels)` | 高い床から低い床へ落ちる南・東の側面を描く | `None` |
| `draw(dungeon, now_ms)` | カメラとマスクを更新。表示範囲の床・壁の下地を描き、壁面・アイテム・キャラを奥行き順に描画し、操作案内を表示 | `None` |

壁の当たり判定は2次元配列のままです。見た目の厚みは独立しており、現在は床の境界だけに薄い壁面を立てます。
全壁面は床から2段です。階段沿いではその2段を維持して傾斜させ、上下の床の標高を直線で結びます。最高標高への底上げは行いません。
壁マスの下地には床のマス目を描かず、円形透過は壁面の画素に適用します。
北・西の壁面は不透明、南・東の壁面は円の範囲で透過します。
段床の床・アイテム・キャラは高さぶん画面上へ移します。プレイヤーとカメラの標高は、補間したマップ位置から`surface_height`で求めます。階段へ入る前は地上、階段内は傾斜に沿い、上端では段床へつながります。
`MoveAnimation.height()`も一般的な高さ補間用に残していますが、現在のプレイヤー描画は地形の傾斜を優先します。
壁の2段は維持し、床の側面（高台の土台）とダンジョンの壁は別の描画として扱います。

## game/system/configuration.py

| 関数 | 役割 | 戻り値 |
|---|---|---|
| `load_settings(filename)` | プロジェクトの`game/value/`からYAMLを安全に読み込む。最上位が辞書でなければエラー | `dict` |

実行ディレクトリには依存しません。設定不足をコード内の既定値で補う機能はありません。

## game/save/save_logic.py

### SaveData：現在地などの保存

保存先は`game/save/savedata.yml`。ダンジョン滞在フラグと主人公・NPCの外見を保存します。街への移動・階層の保存・現在地による操作切り替えは未実装です。

| メソッド | 役割 | 戻り値 |
|---|---|---|
| `__init__(path)` | 保存先を指定する。省略時はプロジェクトの`game/save/savedata.yml` | `None` |
| `load()` | 保存したマッピングを読む。未作成なら空の辞書。不正な形式ならエラー | `dict` |
| `enter_dungeon()` | 既存のキーを残しつつ`dungeon`を`true`にして保存する | `None` |
| `_save(data)` | 同じフォルダの一時ファイルにYAMLを書き、保存先を置換する | `None` |

## game/system/logs/tracing.py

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
| `configure_logging(detail)` | 詳細度と出力形式を設定。ターミナルと`game/system/logs/game.log`へ出す。ファイルは起動ごとに上書き | `None` |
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
| キー割り当て | `game/value/operate.yml` → `OperateSettings` |
| 現在ダンジョンにいるか | `game/save/savedata.yml`の`dungeon` → `SaveData` |
| 画面サイズ・FPS・ログ初期値 | `game/value/setting.yml` → `main()` |
| マップ寸法・区画数・定型サイズ・通路幅・壁厚・seed | `game/value/setting.yml` → `DungeonGenerator` |
| 区画の標高・隣接確率・通路標高 | `game/value/setting.yml`の`section_elevations`・`adjacent_probability`・`corridor_elevation` |
| 高さ・階段・崖の移動制限 | `Dungeon.set_elevation()` / `set_stair_block()` / `can_step()` |
| 階段ブロック内の描画上の踏み段数 | `game/value/renderer.yml`の`stairs.treads_per_block` |
| 初期のプレイヤー名・敵名・アイテム名 | `game/value/setting.yml` → `DungeonGenerator.populate()` |
| マス移動・衝突・取得ルール | `Dungeon.move_actor()` |
| 長押し・キー解放・同時押し | `Operate.track_event()` / `held_direction` |
| 移動アニメーションの速度 | `game/value/player.yml`の`walk.duration_ms` → `MoveAnimation` |
| 床・キャラの色やサイズ | `game/value/renderer.yml` → `DungeonRenderer` |
| 壁の段別の高さ・色 | `game/value/renderer.yml`の`wall_layers` |
| 壁の見た目の薄さ | `game/value/renderer.yml`の`wall_cap_width_tiles` |
| 円形透過の半径・柔らかさ・透明度 | `game/value/renderer.yml`の`wall_occlusion` |

テストの分類と実行コマンドは[test/README.md](../test/README.md)、開発ルールは[AGENTS.md](../AGENTS.md)を参照してください。

階段の踏み面・縁・側面は、床と共通の`platform_even` / `platform_odd`・`grid`・`platform_side_left` / `platform_side_right`を使います。`stairs.treads_per_block`は現在2です。高い地形の画面外判定にも標高を加味します。

部屋の階段は段差に対して横向きです。階段を上った先の1マス踊り場で90度曲がり、高い床へ入ります。生成候補では方向が`None`の要素を平らな踊り場として扱い、`set_elevation`で更新します。階段の横入り許可など、移動ルールの例外は設けません。

### 主人公が地形に隠れた場合

`DungeonRenderer._player_visibility_snapshot(cx, cy, pose)`は主人公描画直後の画素と頭・体の形を保存します（影は除外）。`_draw_occluded_player(snapshot)`は地形描画完了後に画素を比較し、後から覆われた部分だけに主人公色のシルエットを重ねます。見えている部分は変更しません。設定は`game/value/renderer.yml`の`player_occlusion.enabled`と`alpha`です。壁・床の当たり判定や透過対象の方向は変えません。

`build_fixed_map` はマップの `allow_half_tile_steps` を読み込みます。村の `Dungeon.can_step` は平らな床同士なら半マスの標高差を上り下りできます。階段との接続は従来どおり出入口の高さが一致する場合だけ通れます。

床側面の描画では、隣の階段の横面に出入口がない（`edge_height`が`None`）場合も標高0とは扱いません。階段上端（`base_height + 1`）まで地形があるものとして側面を短く描き、階段の踏み面への不要な重なりを減らします。横入り禁止の移動判定は維持します。これは最小の描画補正で、階段の細かな形状に合わせた側面分割は行っていません。

### 面の診断表示

`python main.py --debug-surfaces`で、その起動だけ面を色分けします。`main`の`debug_surfaces`引数が描画設定の診断フラグを有効にします。`DungeonRenderer._surface_color(kind, normal)`は通常表示では元の色、診断表示では`surface_debug.colors`の色を返します。壁＝ピンク、床側面＝オレンジ、階段側面＝紫、踏み面＝緑、床＝灰です。診断時だけ壁面の透過を止め、HUDに凡例を追加します。地形・配置・移動・描画順は変わりません。YAMLの`surface_debug.enabled`でも切り替えられます。

## tool/stair_visibility.py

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
`tool/check_stairs.py`の`main()`がseedごとの生成・判定・JSON/PNG出力を行います。設定は`game/value/stair_visibility.yml`です。
可視率は「後の地形に上書きされずに残った踏み面画素数 / 階段単体を描いた直後の踏み面画素数」です。壁は不透明として測り、カメラ位置による透過や画面端による欠けは含めません。組単位の可視率は画素数で重み付けし、マス単位の結果もJSONへ残します。生成時の段差削除にはまだ接続していません。


階段の接続側は`game/value/setting.yml`の`dungeon.generation.stair_sides`（現在`[east, south]`）で指定します。これは高い床から見た側です。低い床から高い床への候補ベクトルはeast→`(-1, 0)`、south→`(0, -1)`となります。部屋の横向き階段も、踏み段の向きではなく高い床への接続境界で判定します。部屋の標高は変更せず、許可側で移動できる配置だけを返します。平床間の段差も`cliff_sides`で制限します。

階段用の予約範囲は`DungeonGenerator._corridor_stair_area`で管理します。未生成の固定マップ検証では`None`とし、従来の階段接続も検証できます。自動生成では階段の必要マス数に加え、`stair_landing_length`の平らな踊り場を下端に取り、他の通路幅・横の壁際も考慮して合流を避けます。部屋を採用する前に高さから予約範囲を決め、他の部屋・計画と衝突する候補を却下します。`_layout_spacing`による生成後の間隔補正は削除しました。区画数や標高を黙って減らすことはありません。

### 移動中の床と主人公の描画順

`DungeonRenderer.draw`は床・壁・側面を常に奥行き順で描きます。主人公の標高に合わせて床を先に描く方式は、階段の出入りで奥の壁の重なりまで切り替わるため使用しません。
`_restore_actor_over_floor(snapshot, cx, cy, cliff_edges=())`は、同じ高さの床がキャラクターの描画後に重なった場合、その床の塗りとマス目の範囲にある頭・体の画素だけを元に戻します。`_marker_visibility_snapshot`は仮マーカーの頭と体を保存します。敵は同じ高さの床に対して足元の影も復元し、主人公の遮蔽シルエットには影を含めません。地形全体の描画順や、異なる標高の床・壁・段差側面による遮蔽は変えません。

### 標高の見分け方

`VillageEditor._select_texture` はOverlay画像をクリック順に複数選択し、`_paint_overlay` は画像の順番、高さの差、不透明度、`OVERLAY_SHAPES` の形を保存する。`build_fixed_map` はそれを盤面に渡し、`DungeonRenderer._draw_surface_overlay` は共通のコマ間隔で画像を切り替えて透過合成する。`_liquid_surfaces` も現在のコマを液体判定に使い、PlanとQuarterは現在のコマを表示する。

Overlayは地形と同じ奥行き順で描き、主人公との上下の指定は持たない。`DungeonRenderer._command_order` が全ての描画物を奥行き順に並べる。

`DungeonRenderer._liquid_surfaces` は `void_surfaces` で液体に設定された素材を Void と Overlay から集める。`_queue_liquid_drops` は同じ液体の高低差を検出し、両方の液面が共有する辺に落下面を配置する。手動の三角形は `TexturePalette.draw` が投影済みの素材に適用する。`_draw_liquid_drop` が落下面を下向きに投影して `_rounded_liquid_outline` で角を丸める。液体ごとに色を指定でき、`hide_cliff_outline` が有効な液体に接する境目は `_cliff_edges` が縁取りの対象から除く。

`Tile.minimum_elevation` と `Tile.clamp_elevation` が標高の範囲を定義し、`Dungeon.set_elevation`・`build_fixed_map`・エディタの範囲調整が共通で使う。床は0以上、Void は負の標高も許可する。壁の高さは隣り合う床を基準とする。描画では床と Void の座標を同じ標高配列から投影し、低い Void に面する床の手前側に高低差の側面を描く。

`build_fixed_map` は Void の `black`・`water`・`magma` と、エディタで選んだ素材パスを盤面に登録します。`split_texture_ref` は素材名の前につく `horizontal:` または `vertical:` を読み、旧形式の `water_reversed` も左右反転として扱います。`DungeonRenderer.draw` は Void を色で描き、`void_surfaces` に指定したアニメーション素材がある場合は現在のコマを重ねます。`TexturePalette.draw` は画像を投影する前に90度単位の回転と指定方向への反転を行い、向き別にキャッシュします。

`build_fixed_map` は `show_floor_grid` を盤面に渡します。村では `_draw_floor` と `_restore_actor_over_floor` が床のマス目線を省き、段差の縁取りは使います。

`_floor_color(raised, parity, elevation)`は標高に応じて床を明るくします。階段の踏み面も同じ計算を使います。`_cliff_edges(terrain, elevations, stairs, x, y)`は隣の床より高い境界を返し、`_draw_floor` は `_draw_cliff_outline` で境界に細い半透明線を合成します。太さと透明度は `elevation_style.edge_width` と `edge_opacity` で指定します。同標高の境界・壁との境界・階段上端につながる入口には線を追加しません。Playerの画素保護は縁取りの描画範囲にも対応します。描画順・地形・移動判定は変えません。
調整値は`game/value/renderer.yml`の`elevation_style`です。基準標高1から1段ごとにRGBへ12を足し、加算上限36、縁取り幅3pxとしています。診断表示は従来の種類別色を優先します。

### 見えない側の平床間の段差を生成しない

`dungeon.generation.cliff_sides`は高い床から見た、低い平床が直接接してよい方向です。現在は`[east, south]`です。north・west側は高さの違う床を隣接させず、区画配置の時点で却下します。通路も幅を考慮して`_hidden_cliff_buffer`を避け、壁用の隙間を残します。踊り場も禁止側の平床間段差を作らない方向だけを採用します。床の色・縁取りは維持し、高さを消す補正は行いません。固定マップのモデル・移動APIは全方向の段差を扱えます。

### 壁の角をつなぐ描画

`wall_corners(terrain, x, y)`は同じ床の隣り合う2面が壁に接する頂点を返します。斜め先が床でも角の天面は必ずつなぎます。接続するのは壁厚の範囲だけで、床マス全体や通路開口部は塞ぎません。`draw`は壁面の共有頂点の標高を使い、奥行き順に`wall_corner`を追加します。
`_draw_wall_corner(cx, cy, vertex, first, second, elevation)`は壁面と同じ共有頂点・`wall_cap_width_tiles`の厚みで、角の天面をつなぎ、共有頂点に細い縦柱を描きます。壁面自体は既存の2段を使い、柱を外側へずらしません。壁面と角の透過は`_blit_wall_surface(target, rect, fade)`で共通化し、南・東面を含む角だけ円形透過します。マップ・当たり判定・床の配置は変えません。

### 壁が途切れる端の厚み

`build_fixed_map` はマップごとの `level_wall_tops` を盤面に渡します。村では `DungeonRenderer._wall_profiles` が `_level_wall_profiles` を呼び、階段沿いを除くつながった壁面の天端をグループ内の最高位置に揃えます。補正で高くなった壁の支持面には、その壁に指定されたテクスチャを使います。床の高さと移動判定は変わりません。

`_wall_ends(profiles)`は壁面の端点をマップ座標と標高で照合し、同じ高さで別の壁面につながらない端だけを返します。同じ頂点で高さの異なる壁が接する場合は、隣の壁より上に出る高さも記録します。地形のプロファイルが同じ間は結果を再利用します。
`_draw_wall_face`は`exposed_ends`のうちカメラへ向く切り口に、`wall_cap_width_tiles`と同じ幅の2段の端面を描きます。段違いの継ぎ目では、隣の壁より上に出る部分だけに端面を描きます。天面の外側端点と同じ座標で閉じ、壁の途中・つながる角に独立した柱を追加しません。色・透過は既存の壁設定を共有します。

壁の切り口の2段の色は、その切り口が属する壁面と揃えます。端面だけ別方向の陰影色に切り替えず、継ぎ目の色差を抑えます。

### 浮いた壁を作らない支持面

`_draw_wall_face`の`support_depths`は両端の壁の底から基準地面までの長さです。`draw`が両端の標高を渡し、下側へ支持面を描きます。隣接する壁がない切り口も同じ深さまで閉じます。色は下段の壁面と同じです。上側の2段の高さ・傾斜・天端位置は変えません。角に独立したずれた柱は作らず、既存壁面と同じ面を下へ連続させます。透過は本体と共通のマスクを使い、マップ・当たり判定は変更しません。

階段周囲の余白は`dungeon.generation.stair_clearance`（現在2マス）です。`_plan_entrance`は既存の予約範囲をこの値だけ広げ、入口から通常通路までの長さにも反映します。別の部屋・進入部・通路が階段や踊り場の近くへ寄ることを防ぎます。新しい描画・後補正処理は追加していません。

角の縦柱は`game/value/renderer.yml`の`wall_corner_post`で切り替え・調整します。現在は`enabled: true`、柱幅13px、柱頭は`cap_width_pixels: 17`×`cap_depth_pixels: 8`の楕円、厚みは`cap_height_pixels: 3`です。`height_offset_pixels: 8`で壁より高くし、丸柱として描きます。画面上で左端になる柱は右隣の壁面と同じ`right`色に揃え、それ以外は`color_side: left`（縦方向の壁色）を使います。壁の各段と下側の支持面に同じ段の色を使い、壁面の共有頂点に沿って地面まで描きます。同じ床マスの角は`_draw_wall_corner`、別マスの壁が直角に接する角は`_wall_join_posts`で特定して`_draw_wall_join_post`で描きます。段違いで二つの壁だけが直角に接する場合は、高い側の壁に柱頭を合わせます。直線の継ぎ目や4面の交差には柱を追加しません。柱は接する壁面の後に奥行き順で描画し、円形透過も共有します。

角の天面は面取りでつなぎます。2方向の厚みを加算した外側頂点は作らず、各壁の外縁同士を三角形で結び、左右の角が尖って張り出すのを防ぎます。壁面・切り口・下側の支持面には変更しません。

壁の天面・角・切り口の厚み方向を内向きに統一しました。従来は天面だけ縦面から外へ伸びていたため、角の面取りだけでは左右の出っ張りが残っていました。現在は縦面を外側の基準線とし、天面をその内側へ描きます。部屋全体の左端・右端で、天面が縦面の輪郭から張り出さないことを画像の画素で検証します。

`_wall_cap_ends(profiles)`は、同じ標高の共有頂点から全ての壁辺が画面の同じ横方向へ伸びる角を返します。`_wall_ends`で開放端と一緒に計算・キャッシュし、`draw`から`_draw_wall_face`の`cap_ends`へ渡します。別々の床マスに属する壁が通路の開口部でつながる角も対象です。直線の継ぎ目は左右へ辺が続くので切りません。

`_trim_wall_cap_end(points, boundary, keep_right)`は、接続する角や端面がカメラに向かない開放端で、天面を縦面の端点位置へ切り揃えます。斜めの天面も交点を補間し、縁だけが左右へ飛び出すのを防ぎます。開放端のうち端面が見える側は、既存の厚みを持つ切り口を維持します。


### generation.py の PatternDungeonGenerator：起動時の地形パターン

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

`game/value/dungeon_patterns.yml`の`islands_and_bridges.support_depth_tiles`で部屋（`floor`、現在10マス）と橋（`corridor`、現在1マス）の厚みを調整する。歩ける床面の高さは変更しない。

## 複数敵の戦闘試遊（現在の`--combat-demo`起動経路）

### `game/system/gameplay/combat/battle.py`

- `positive`：必須の整数設定を検証する。既定値による補完はしない。
- `BattleSession` は命中・側面・残心・カウンターの成立を判定して `DamageCalculator.calculate` に渡す。計算クラスは敵味方共通で攻撃力に受け手の最大HPの指定割合を加え、受け手の軽減率を適用する。側面は軽減を無視する。カウンター成立時は軽減後の値に `counter_damage_multiplier` を掛けてから切り捨てる。通常の命中は軽減後に切り捨て、残心の固定加算はその後に足す。
- `BattleSession._apply_hit` は装備スキルがある攻撃の会心と背後・側面を判定し、`_apply_equipment_skills` はノックバック・スタン・自動カウンター・ライフスティールを抽選する。スキルの数と性能は装備の集計値を使い、会心の基準確率・倍率と重複時の倍率は `equipment_combat_skills.yml` で管理する。スタン期限は `can_act`・`_enemy_decisions`・`_actor_event_times` で扱う。魔法の火炎ダメージには武器スキルを適用しない。
- `BattleSession._enemy_decisions` は装備の感知範囲補正を敵が主人公を初めて発見する距離へ加算し、追跡中の見失い距離は変更しない。`Exploration.step` は `Exploration._regenerate` で生存中の装備の自然回復を経過時間に応じて蓄積する。回復速度は `regeneration.yml` で指定し、全快時は端数を繰り越さない。
- `BattleAttack.from_dict`：4フェーズの名前付きミリ秒・最大HPダメージ割合・残心加算値・射程・追従フェーズを検証し、技データにする。
- `BattleAction`：選択した技、開始時刻、サイクルID、対象ごとの命中済みID、かち合い負け・中断状態を保持する。`active_at`は攻撃フェーズの開始予定時刻。`phase_at`は指定時刻の所作を返す。
- `BattleActor`：マップ配置物を参照し、HP・攻撃力・軽減率・向き・所作・次回移動可能時刻・AI・移動描画用イベントを持つ。座標の正本は保持しない。
- `BattleSession.__init__`は配置済みの`BattleScene`を受け取り、`_create_actor`でHP・向き・技を検証して戦闘状態を作る。シーン名から起動する場合は`load_battle_scene`に固定マップの準備を渡す。
- `actors`：Playerと全敵を返す。`finished`：Player死亡または全敵撃破を判定する。
- `position`：Dungeonから整数座標を取得する。撃破済み敵のみ描画用の最終位置を返す。
- `phase`：各攻撃の開始時刻とミリ秒経過から現在所作を返す。`can_act`：行動中の再行動を拒否する。
- `notify`：試遊の結果メッセージと発生時刻を記録する。
- `attack`：技を選択して新しいサイクルIDで開始する。Playerの通常移動待ちは攻撃を妨げない。
- `attack_cells`：向きと射程から壁の手前までを攻撃範囲として返す。敵の攻撃は味方の手前で止まる。
- `_record_move`：移動イベントの開始位置・時刻・所要時間・通し番号を記録する。`move`：通常の4方向移動をDungeon経由で実行する。
- `_targets`：敵味方の命中対象を返す。`_finish_actions`：残心終了時の所作と反応履歴を解除し、敵の次回判断時刻を設定する。
- `_track_attacks`は追従を許可した所作だけ、`point_towards`で敵の狙いを更新する。
- `_enemy_decisions`は行動可能な敵の指示を`choose_enemy_action`から受け取り、移動と技を実行する。同時刻の移動は開始時の占有とID順の予約で解決する。`BattleSession.move`は敵の移動先を予約し、`_advance_enemy_moves`は`BattleActor.move_midpoint_at`で敵の占有マスを切り替え、到着時刻までは攻撃開始を待つ。`_next_event`は中間と到着の両方を処理時刻に含める。`reserved_enemy_cells`は移動・踏み込み・増援の空き判定で使う。`enemy_draw_position`は敵の描画位置だけを補間し、探索と戦闘デモが共用する。探索の敵は指定距離と同じ標高で行動を始める。
- `_is_side`：防御側の向きと攻撃元の位置から真横を判定する。背後は現在の承認済み設定では通常扱い。
- `_resolve_hits`：同時刻の命中候補を収集し、側面・残心加算を計算する。`_resolve_hit_priority`は実際の命中順に従い、競り負けた技を中断する。`_apply_hits`はHPを減らし、撃破された敵をマップから外す。
- `_next_event`：次の所作境界・敵判断・無敵終了・要求終了時刻を返す。`step`：実経過ミリ秒を受け、各境界まで独立した行動時間を進める。描画フレームの分割数で結果を変えない。

### 固定シーンと敵の行動選択

- `game/system/gameplay/combat/scene.py`の`load_battle_scene`は試遊用の地形を作り、`_place_actor`でキャラを配置して`BattleScene`にまとめる。
- `game/system/gameplay/enemy/ai.py`の`choose_enemy_action`は戦闘状態を参照し、待機・移動方向・使用する技を選ぶ。探索時は`_dungeon_approach`で壁・段差・他のキャラクターを避け、主人公までの最短経路の一歩を選ぶ。`ally_blocks_player`は手前の味方を検出し、`point_towards`は向く方向を選ぶ。
- `game/system/gameplay/dungeon/spawn.py`の`spawn_floor`は各ジェネレーターの予約条件を受け、生成済みの床へ主人公・敵・アイテムを置く。各`populate`が現在の初期配置順と条件を渡す。`enemy_spawn_range`は敵の最小・最大配置距離を返す。`_nearby_flat_cells`は同じ高さの床を歩いた距離がその範囲に入るマスを探し、敵の初期配置と増援に使う。
- `BattleSession._create_actor`は `recovery_ms` がある敵の全技にその残心時間を適用する。
- `_create_actor`は `prepare_tracks_target` を技の構え中の追従に反映し、任意の`feint`設定の確率・残心時間を検証する。`_track_attacks` は指定された段階に向きだけを変える。`_resolve_enemy_prepares` は構え終了時に `EnemyAI.should_cancel_prepare` を一度呼び、フェイントなら同じBattleActionを斬撃なしで既存の残心フェーズへ進める。残心の長さは`enemies.yml`の`feint.recovery_ms`、確率は`feint.probability`。元の技の残心設定は変更せず、その動作だけのspecを置き換える。攻撃音は出さない。
- `BattleSession.attack`は `prepare_timing` がある敵の攻撃開始時に `EnemyAI.choose_prepare_ms` で構えの長さを選ぶ。敵の個体設定に `charge_range_ms` があるとき、`EnemyAI.choose_charge_ms`から範囲内の一様乱数を受け取り、その攻撃サイクルの溜め時間に設定する。`ChargePhaseRules.late_start_ms` は決定した時間と `combat.yml` の `charge_split` から回避開始境界を算出し、`BattleAction` に保存する。
- `resolve_enemies`は敵共通・種族・個体の順で設定を上書きする。通常起動の初期配置と増援は個体ID付きの`Enemy`を用い、`spawn_floor`は敵オブジェクトと従来の名前指定を受け取る。`Exploration._enemy_spawn`は個体の設定を戦闘プロファイルに重ねて初期戦闘と増援に渡す。
- `enemy_spawn_limit`は`game/value/enemies.yml`の基準数と階層の深さから同時生存上限を返す。通常起動の初期配置と`Exploration._try_respawn`が共用する。`reinforcement_cell`が主人公の近くの空き平床を選び、`BattleSession.spawn_enemy`が主人公の状態と戦闘時刻を引き継いで敵を追加する。`Exploration._despawn_distant_enemies`は遠く離れた敵を`BattleSession.despawn_enemy`経由で盤面と戦闘から外す。`_try_respawn`は通常の増援時刻と最後の撃破後のクールタイムが両方空いてから配置する。

### 既存モジュールとの接続

- `Dungeon.remove_actor`：撃破された配置物を配列から取り除く。敵IDの採番履歴は維持する。
- `BattleRenderer.__init__`：マップの回転角と日本語HUDを準備する。`map_to_screen`と`_tile_corners`はマス中心と四隅を同じ角度で画面へ投影する。`_depth`は投影後の奥行きを計算し、地形とキャラの描画順に使う。
- `BattleRenderer._actor_position`は主人公を`_player_move_position`と`MoveAnimation`で補間し、敵は`BattleSession.enemy_draw_position`を使う。`AttackStepAction.position`で敵味方の踏み込みと残心を描画位置に反映する。`_draw_actor`は向き・所作・対象枠・撃破を描く。`_draw_player_sprite`は`BattlePlayerSprite.draw`を呼ぶ。共通の`draw`は移動中の歩行、被弾・回避の姿勢、溜め中の点滅を選び、武器の描画を`WeaponAction.draw`へ渡す。片手剣を無効にしたときも共通パーツと攻撃用の脚を合成する。
- `WeaponAction`は描画と踏み込み完了割合を武器ごとのクラスに要求する。`OneHandedSwordAction`は`game/value/renderer.yml`の`battle.player_sprite.one_handed_sword`を読み、WALKの1コマ目で構え、踏み込みで`step_frame`に切り替える。弱攻撃と即時カウンターには`weak_swing`を使う。
- `OneHandedSwordAction._load_poses`は体と武器腕のパーツを所作ごとに合成する。`_attachment_point`は肩と手元を表示寸法に換算し、`_lean_body`と`WaistSinkEffect.apply`は足元を基準に姿勢を変形する。`_make_sword`は剣の画像を作り、`_weapon_pose`は肩から腕を回して剣を手元に合わせる。SW・NWの重なり順やNWの腕コマは設定で指定する。`_manual_arm_part`は画面から見た左右を素材の腕に変換する。手動指定では`_load_poses`と`_load_walk_grips`が同じ持ち手を使う。
- NWの構えでは、`_load_poses`が`free_arm_rotation`を渡し、`PlayerSprites._compose_layered_frame`が左腕を肩の座標を支点に回してから重ねる。`body_lean_excluded_directions`に含まれる向きは、上半身を前方へずらさずに合成する。
- `OneHandedSwordAction.draw`は斬撃と残心の合成画像全体を足元を支点に回す。`player.yml`の`attack.strike.tilt_degrees`で向きごとの角度を指定する。溜めは全方向で構えと同じ分割パーツ・肩・手元を使い、`_weapon_pose`が`charge_arm_offset_degrees`を構えの腕角度に加える。溜めの剣角度は`charge_angle_degrees`を選び、構えの値と独立して保存する。斬撃は弱・強で同じ腕と剣のポーズを使い、調整ツールのStrikeは共通設定を編集する。通常攻撃と強攻撃の両方に`SlashEffect.draw`で剣の通過位置に沿った軌跡を描く。
- 歩行中は`BattlePlayerSprite.draw`が歩行コマを描き、`WeaponAction.draw_walk`へ手持ち武器の描画を渡す。`OneHandedSwordAction._load_walk_grips`はコマごとの手元に上下動と左右反転を反映する。剣の角度は`walk.mirror_angle_folders`に含まれる背面素材でさらに反転し、`_draw_sword`は歩行と攻撃で共通の剣を描く。
- `OneHandedSwordAction._swing_angle`は`animate_swing`が有効なとき、踏み込み後の進行度に合わせて溜め・斬撃・残心の角度を補間する。`_weapon_pose`は腕を肩から回して、剣も回転後の手元に合わせる。`renderer.yml`の`slash_effect.enabled`が有効なら、踏み込み後の経過時間と手元を`SlashEffect.draw`に渡す。剣跡の色・寸法・表示時間は同じ設定で調整する。
- `tool.sword_tuner.run_sword_tuner`は`python -m tool.sword_tuner`で武器の調整画面を開く。`SwordTuner.handle_event`は向き・所作・技・持ち手・剣の重なり順とスライダーを操作し、`draw`は`OneHandedSwordAction`と`PlayerSprites`で現在値を描く。`_save_values`は編集した設定値だけをYAMLへ反映する。省略時はrenderer.ymlの片手剣設定が対象、prefix=()ではshields.ymlなどのルートから指定する。コメント保持・保存前の外部変更検出・一時ファイルからの置換を共通で扱う。
- `battle_sprite_assets`は戦闘試遊と武器調整画面で共通の装備設定を読み、髪・胴体と攻撃時の上半身を選ぶ。
- `SwordTuner._controls`は選択方向の`direction_tuning`を表示する。`_slider_values`と`_set_slider`は連動時に全方向へ同じ変更量を適用し、個別時は選択方向だけを更新する。`OneHandedSwordAction`は方向別に剣の長さと剣・腕の角度を選び、剣の画像を長さごとに共有する。
- 片手剣は`player.yml`の`attack.prepare`・`attack.charge`・`attack.recovery`の各`crouch_pixels`で腰と手元の高さを調整する。斬撃開始時は元の高さに戻る。溜め・斬撃・残心には5コマ目を使う。
- SE・SWの構えでは、`_weapon_pose`が剣を持つ腕を前へ向け、回転後の手元に剣を合わせる。5コマ目は胴体と武器腕を別々に書き出し、`drawn_arm_angles_degrees`で溜め・斬撃・残心の腕を肩から回す。剣の手元も同じ角度で回す。
- `OneHandedSwordAction._load_poses` は共通の上半身・歩行用の腕・攻撃用の脚を合成し、`draw` が腕と剣の角度を適用する。
- `BattleRenderer._text`は文字を描き、`_draw_hud`はHP、技、4所作の進捗、操作、結果を表示する。`draw`は盤面・予兆・キャラ・HUDを組み立て、描画位置を奥行き順と表示で共有する。シーン変更時は補間を初期化する。
- `run_combat_demo`：F1/F2/F3とRで戦闘シーンを作り直す。通常探索と保存データから独立する。所作に応じた入力と描画は下記の試遊仕様を参照。

### 設定とテスト

`combat.yml: battle`が技・AI・回避・固定シーン、`operate.yml: battle`が入力、`renderer.yml: battle`が描画、`player.yml`が主人公の移動・呼吸・攻撃姿勢。
詳細検証は`test/full/test_battle.py`、従来の移動回帰2件は増やさず維持する。


## ダンジョン主人公のスプライト表示

`game/system/renderer.py`の`PlayerSprites`は前後のパーツ画像を合成し、反転設定と合わせて画面上の8方向へ割り当てる。
`__init__`はrenderer.ymlのplayer_spriteを検証し、合成した画像と遮蔽シルエットを保持する。
`face_move`はマップベクトル(dx,dy)を画面ベクトル(dx-dy,dx+dy)へ投影して方向を選ぶ。
`rect`は足元座標から画像の配置矩形を返す。
`MoveAnimation.direction` は最後の移動または向き変更のベクトルを返す。`face` は障害物で移動できなかった際に位置を変えず向きだけ更新し、通常移動は `start` が移動方向へ更新する。戦闘中は `BattleSession.move` が移動不能な場合も行動可能なら方向を更新する。

`MoveAnimation.terrain_height` は平床同士の半マス段差を移動時間に沿って補間し、階段への出入りでは従来どおり階段面の高さを返す。`DungeonRenderer.draw` はその高さを主人公とカメラに使うため、論理座標を変えず画面の高さも滑らかに動く。

`MoveAnimation.floor_restore_heights` と `half_step_face` は直近に通過した半マス段差の床と手前側面を特定する。`DungeonRenderer.draw` はその床と側面が主人公や影を上書きしたとき、`_restore_actor_over_floor` と `_restore_actor_over_riser` で重なった画素を復元する。両メソッドは `_restore_actor_in_mask` を共有する。移動後に立ち止まったときも段差の境界でちらつかず、壁などによる遮蔽の判定には影を含めない。
`DungeonRenderer.__init__`は設定有効時に`player_sprite.parts`から`PlayerSprites`を作る。`draw`は移動方向を反映する。
魚系の `attack_motion` は `EnemySprites._attack_motion` で描画設定に対応づける。`attack_position` は `AttackStepAction.position` を使い、溜め中の後退、攻撃時の踏み込み、残心での復帰を描画座標に反映する。射程2以上の敵は `BattleSession._record_enemy_lunge` が斬撃開始時に射線内の主人公までの距離を記録する。魚系の描画は `AttackStepAction.position` の開始オフセットを使い、命中判定の直前 `lunge_ms` でその距離を踏み込んで、残心で戻る。敵のカウンターは探索と戦闘試遊で共通の踏み込みを使い、反撃の命中時に `battle.attack_step_tiles` の位置まで出て残心で戻る。`battle_pose` は溜め中の点滅を重ねる。溜めを回避で切り上げた場合は `BattleAction.charge_elapsed_ms` を使い、途中まで引いた位置から踏み込む。

`EnemyDefeatEffect.visible` は `renderer.yml` の点滅間隔と表示時間で撃破演出の表示を切り替える。`EnemySprites.defeat_pose` は点灯時に共通の被弾色を使った画像を返す。探索は盤面から取り除かれた敵も撃破位置で奥行き順に描画し、戦闘試遊も同じ点滅後に敵を消す。

探索と戦闘試遊は共通の `EnemySprites` を使う。`__init__` は描画設定と敵の個体設定を読み込む。`_load_variant` は個体が指定した素材を読み込み、色相変更を適用してから反転画像を用意する。`pose` は向き・攻撃段階・被弾状態から画像を選び、点滅画像は初めて使う際に作成する。足元基準で描画位置を返す。フグーは通常時に前後とも toge レイヤーを除いた画像を使い、構えから残心までは toge 付きの画像を使う。前向きの攻撃画像は原画の2枚目から書き出す。探索では `_marker_visibility_snapshot` がスプライトと影の画素を保持し、同じ高さの床が重なったときに復元する。

`_draw_actor`は主人公のスプライトを地形と同じ奥行き順で描く。`_battle_player_pose`は保存された外見を使い、主人公の武器付き待機・歩行と、攻撃・カウンターを`BattlePlayerSprite.draw`で合成する。通常起動では敵のいないフロアでも武器を描く。ダンジョンの移動補間が歩行中かどうかを決める。`DungeonRenderer.draw`は回避成立時に`EvadeEffect.position`で主人公の描画位置だけを後方にずらし、元へ戻す。カメラと当たり判定は移動補間・論理座標を使う。被弾時は`DungeonRenderer.draw`が`HitFlashEffect.position`で敵味方の描画位置を半マスずらして戻す。主人公と敵はスプライトの輪郭を色替えして点滅させる。攻撃時も保存されたパーツを組み合わせて所作を描く。
`_player_visibility_snapshot`は主人公画像のアルファ輪郭を使うため、隠れた部分のシルエットと
同標高床による上書き復元にも対応する。地形の描画順・マップデータ・移動ルールは変えない。
`DungeonRenderer._scale_scene_pixels`は探索倍率に合わせて地形の寸法を調整する。タイルはウィンドウの解像度に直接描き、`_battle_player_pose`は合成したキャラクター画像だけを拡大する。`draw`は操作表示を通常サイズで重ねる。


### 主人公4方向アニメーション（2026-11-16）

`PlayerSprites.__init__`は`renderer.yml`からコマ数、原寸、足元基準、方向割り当て、表示寸法を読み、`player.yml`から歩行・待機の呼吸設定を読み、画像と遮蔽用シルエットを事前生成する。

`PlayerSprites._compose_layered_frame`は前後の歩行で胴体の1コマ目を共有する。歩行用の合成では`player.yml`の`walk.breathing.offsets_y`に従い、胴体・腕・頭・目・髪を同じ量だけ上下させる。左右の脚は各コマの原画位置で、`draw_order_by_folder`に従って重ねる。戦闘時も共通の上半身と歩行用の腕を使い、斬撃と残心には攻撃用の脚を組み合わせる。

`draw_order_by_folder` は前向き・後ろ向きとも右腕・体・左腕の順で、男性・女性とも共通で使う。腕の素材は男女とも同じ左右のフォルダに配置する。

通常起動と`main.py --preview-walk`は同じ`player_sprite.parts`を使う。歩行コマ間隔は`player.yml`の`walk.breathing.frame_duration_ms`、通常・試遊とも移動時間は`walk.duration_ms`を使用し、SPEEDの補正を適用する。`PlayerSprites._compose_layered_frame`は`game/assets/characters/man/<パーツ>/<front|back>/`から、設定のパーツ名とコマ番号に対応するPNGを読み、描画順に重ねる。歩行時の左右反転は`walk_flip_sources`で指定し、下操作（画面SW）はSE、上操作（画面NE）はSWを反転する。待機時は各方向の歩行1コマ目と、`PlayerSprites._squash_upper_half`で下半分を固定したまま上半分を縮めたコマを交互に表示する。縮める原寸ピクセル数は`player.yml`の`idle.breathing.squash_pixels`で指定し、遮蔽用シルエットは各コマに合わせる。`PlayerSprites.update`が移動中に設定された歩行コマを切り替える。
`face_move`は従来どおり整数マップベクトルを画面方向へ変換する。
`update(now_ms, moving)`は待機/歩行を選び、切替時だけ位相をリセットし、経過時間から
同じコマの画像・シルエットを同時更新する。連続移動中はタイルを跨いでも位相を維持する。
`DungeonRenderer.draw`は移動補間のactive状態でupdateを呼び、その後の描画・遮蔽判定に使う。
原寸64×128をnearest-neighborで34×68へ表示し、原寸足元(32,124)は表示(17,66)。
`animation.enabled=false`のときは各方向の最初の待機コマを使う。


### Spaceのタイミングで反応が変わる戦闘試遊

- `BattleReactionOperate.__init__`と`track`はキー設定を検証し、十字キーの押下状態と戦闘キーの新規押下を記録する。通常起動では `game/value/operate.yml` の `battle.exploration_attack` を直接攻撃キーとして追加し、`game.main` が `BattleSession.press_attack` に渡す。最初に押した戦闘キーの解放で攻撃入力を完了する。`Operate.held_direction`は最後に押した移動方向を返す。`BattleReactionOperate.held_direction`はShift中の通常移動を止め、`track`は同じ方向キーの2回目で`step_with_fixed_facing`へ送る操作を返す。
- `KeyInputPolicy`は新規キー入力を拒否する基本ルール。`AllowedKeysPolicy`は継承して指定されたキーだけを通す。`KeyInputGate`は状態ごとのルールを適用し、すべての状態で許可されたキーだけを通す。`BattleReactionOperate.restrict_keys`は戦闘行動中の方向入力を保持し、それ以外の制限開始時には方向入力を破棄する。ステップの予約は制限開始時に破棄し、`release_keys`は指定された状態の制限だけを外す。`update_input_lock`はダブルタップ受付中はSpaceだけを許可し、受付後も`BattleSession.space_action_pending`が続く場合は基本ルールに切り替える。`blocking_states`は入力を拒否した状態名を返し、`track`は拒否したキーと状態をWARNログに記録する。Shift中に方向キーを押すと、`track`は同じ方向キーだけをステップ候補として通す。`_expire_step_tap`は受付終了時に単押しの向きを確定する。`take_turn`は受付時間の終了やShift解放で確定した向きを`BattleSession.face_player`へ一度だけ渡し、占有マスを動かさず向きを変える。`lock_step_until_landing`は成立した移動の着地までキーを止める。`BattleSession.fixed_step_pending`が着地を判定する。
- `DungeonRenderer._draw_player_health` は画面左上に現在HP・最大HPと比率バーを描く。戦闘中は `BattleActor` の値を参照し、戦闘外では起動側から受け取る。既存の操作案内はバーの下に配置する。
- `BattleSession.reaction_phase`は斬撃の命中直前までの反応受付を返す。HUDは`BattleAttack.phases_ms`の所作時間を直接表示する。
- `BattleSession.reaction_target`は主人公の正面を`_is_in_front`で判定し、射程内に主人公を捉えている未使用の攻撃を命中予定時刻と敵ID順で選ぶ。溜め中は主人公の弱攻撃の射程か、`_can_counter_step`で1マスの踏み込みが成立するかを確認する。`react`は対象の`BattleAction.reaction`に最初の反応を記録する。
- `BattleSession._resolve_hits`は攻撃に記録された回避を命中時に適用する。`last_evade_at`に成立時刻を記録し、`BattlePlayerSprite.draw`が足元を固定した回避姿勢を選ぶ。`EvadeEffect.progress`は表示の残り時間を判定し、`EvadeEffect.position`は成立時の向きを基準に主人公を描画上だけ半歩後退させて戻す。`EvadeEffect.draw`は主人公の左右に広がって消える残光を描く。`_apply_hits`は通常命中と即時カウンターのダメージ・撃破・中断を処理する。被弾側の命中時刻と向きを記録する。`HitFlashEffect`は被弾したキャラの表示色を点滅させ、描画位置を後退させて戻す。`HitFlashEffect.is_flashing`は敵味方で点灯するタイミングを共通化し、`tint`は主人公の合成済みスプライトを輪郭に沿って点滅色にする。`BattleRenderer._draw_battle_marker`は被弾中に`WaistSinkEffect.apply`で腰を沈める。主人公の被弾姿勢と回避姿勢もこの縮小処理を使う。また、即時カウンターには描画専用の所作を記録する。`BattlePlayerSprite.visual_action`は通常の所作とこの描画専用所作を選ぶ。`BattleSession.visual_time_ms`で決着後も斬撃と残心の表示を完了させる。
- `BattleSession.player_evade_invulnerable`はSpace回避の開始から半マス到達までを判定し、`_resolve_hits`はその間に届いた別の攻撃も回避済みにする。`step_with_fixed_facing`は向きを維持して空き平床へ移動し、回避時刻を設定しない。
- `BattleAction.recovery_at`は残心の開始時刻を返す。`BattleSession._resolve_hits`は敵の残心中に届いた主人公の攻撃を`_enemy_recovery_evade`へ渡す。回避処理はその一撃を処理済みにし、回避の時刻と向きを記録する。`DungeonRenderer.draw`と`BattleRenderer._actor_position`は敵の回避時刻と向きから`EvadeEffect`で後退を描く。
- `press_space`は回避・カウンター後のダブルタップを受け付ける。`_can_backstep`は後ろが通行可能な空き平床か調べ、`_finish_backstep`は回避の半マス到達またはカウンターの踏み込み完了後に移動を適用する。`backstep_origin`は回避の描画を移動補間へつなぐ。`_flat_maneuver_path`はダッシュ・後退・Shiftステップの全経路を検証し、`_move_maneuver`は `combat_movement.duration_ms_per_tile` と移動距離から補間時間を決め、途中のアイテムを記録する。カウンターの踏み込みにも同じ設定を使い、通常歩行は `walk.duration_ms` を使う。通常時のダブルタップは`_dash_attack`で踏み込み後の弱攻撃を開始し、単発なら`_finish_dash_weak`が弱攻撃を出す。
- `run_combat_demo`は `setting.yml` の敵1体のシーンで戦闘試遊を起動し、Spaceを`press_attack`、Shiftを`press_guard`・`release_guard`、十字キーを通常移動に渡す。戦闘の判定は本編と同じ `BattleSession` を使い、`training` 指定時だけ命中でHPを減らさない。
- `BattleRenderer` は本編と同じタイル寸法・ズーム・投影角で戦闘試遊を描き、主人公と敵の表示サイズにもズームを反映する。
- `BattleRenderer._state_label`と`_draw_hud`は受付段階・使用済み表示・操作を描く。`draw`は反応対象を強調する。


- `BattleSession._threatens_player`は正面の敵から届く進行中の攻撃を検出する。`press_space`は脅威があれば`react`へ渡し、それ以外では`_start_attack_input`を使う。構え中の`react`は主人公の攻撃を中断し、敵が`reaction.retreat_ms`だけ後退してから斬撃を開始する。後退と踏み返しは`AttackStepAction`が描画位置に反映する。溜め中は敵を即座に斬撃へ進め、`_begin_evade`で主人公の半マス後退を同時に始める。回避の頂点と復帰時間は`combat.yml`で管理する。回避硬直中はSpaceによる後退を受け付けない。`EvadeEffect.progress`は同じ到達時刻で描画を補間する。斬撃中に最初のSpaceを押した場合は、命中前に`_counter`が射程と踏み込み先を確認して即時カウンターする。試遊の`_resolve_hit_priority`は実際に命中した攻撃から先着・相打ちを判断し、`_interrupt_attack`で後続の攻撃を残心へ移す。強攻撃の溜めは射程差や向きに関係なく被弾で中断し、`_interrupt_attack`はその入力の保持も解除する。カウンターも同じ中断処理を使う。
- `BattleSession.player_staggered`は主人公の最後の被弾から `player.yml` の `hit_stun_ms` までを判定する。`attack` と `_counter` はこの期間の主人公の新規攻撃を受け付けない。
- `BattlePlayerSprite.draw`はひるみ中に`hit_flash.stagger_waist_sink_pixels`の深い姿勢を選ぶ。`HitFlashEffect.draw_sparks`は探索と戦闘デモで主人公の被弾時に火花を描く。
- `BattleReactionOperate.track`はSpaceの解放とフォーカス喪失も通知する。`run_combat_demo`は`release_attack`と`cancel_attack_input`へ渡す。弱攻撃の予備動作時間は`game/value/combat.yml`の技設定に置く。
- `BattleReactionOperate.track`は減速・加速キーを通知する。`run_combat_demo`は`setting.yml`の`battle_playtest`で選んだ倍率を経過時間に掛けてから`BattleSession.step`へ渡す。`BattleRenderer._draw_hud`は倍率と主人公の所作タイムラインを表示する。

## キャラクター構成の保存

- `SaveData.load_player_growth` はセーブの能力成長値を読み込む。通常起動は `Exploration` 経由で `BattleSession` に渡し、 `player.yml` の攻撃力と軽減率の基本値に加算する。軽減率の成長値は百分率の加算で、合計は100%まで。旧セーブと戦闘デモは成長値なしで基本値を使う。
- `SaveData.load_character`と`save_character`は主人公の構成を読み書きし、保存時には既存のセーブ項目を保持する。
- `SaveData._check_character`は頭部IDと任意のヒゲIDを含む保存形式と、髪IDを使う旧形式を検証する。`load_npcs`はNPCのIDと構成を読み、`save_npc`は指定IDの構成だけを書き換える。

### キャラクターの外見編集

- `game/system/character_appearance.py`の`CharacterAppearance.__init__`は `equipment.yml` の装備画像と前後にそろった髪素材を確認する。`resolve`は旧セーブの素材IDを現行IDに合わせ、`sprite_parts`は装備の画像と配色を描画へ渡す。`tint_body`は指定した色相範囲の色を、明暗とアルファを保って置換する。
- `CharacterMaker.handle_event`は主人公・NPCの選択、素材切替、保存済みNPCの閲覧を受け付ける。`draw`は`PlayerSprites`で4方向の待機・歩行を描き、`SaveData.save_character`と`save_npc`が外見を保存する。通常起動の`main`は主人公の外見を`DungeonRenderer`へ渡す。

## 固定村マップ制作ツール

- `load_fixed_map` と `save_fixed_map` は固定マップYAMLを読み書きし、`build_fixed_map` で地形・標高・階段を共通の `Dungeon` に変換して、主人公・NPC・入口・帰還地点の配置を検証する。NPCと入口には外部データを参照するIDを持たせる。
- `build_fixed_map` は NPC の配置を `Npc` として `Dungeon.place` に渡す。村エディタは NPC ブラシで選んだ配置を `_apply_candidate` で検証する。本編とエディタは `SaveData.load_npcs` で外見を読み、`DungeonRenderer.draw` は同じIDの待機スプライトを描画する。
- `refresh_map_sprites` はゲームと村エディタの起動時に地形・建物・アイテムの更新素材を確認する。失敗した素材は起動側へ通知し、書き出し済みの画像は保持する。
- `export_texture_sprites` は更新された Aseprite 原本を横並びの `.sprite.png` へ書き出す。`VillageEditor._reload_textures` は全コマを読み、`_validate_texture_frame_choice` は `renderer.yml` のコマ数別の重みを検証する。`_oriented_texture` は Overlay 以外の複数コマ素材を配置ごとに抽選し、反転とコマ番号を保存する。`parse_texture_ref` は保存されたパス・反転・コマ番号を取り出し、`split_texture_ref` はパスと反転を返す。`TexturePalette.draw` は保存コマを固定表示し、番号のない従来素材と Overlay は時刻に対応する画像を選ぶ。床の投影結果は向き・コマごとに再利用する。`DungeonRenderer.draw` は `items.yml` の画像の先頭コマを `renderer.yml` の `item_size` に縮小してマス上に描画する。
- `NpcActivity.step` は `npcs.yml` のNPCごとの歩行設定を読み込んだ散歩状態を進める。範囲は初期位置からの上下左右のマス距離で、入口・帰還地点を避けて `Dungeon.move_actor` で移動する。 `DungeonRenderer.start_npc_move` は移動の見た目を補間する。戦闘のないマップで Space を押すと `NpcActivity.interact` が隣接NPCを選んで散歩を一時停止し、 `DungeonRenderer.face_npc` が主人公の方へ向ける。
- `build_fixed_map` はテクスチャ配列の相対PNGパスを `Dungeon.set_floor_texture` または `set_wall_texture` に渡す。`DungeonRenderer.draw` は指定画像を `TexturePalette.draw` で床面または壁面へ投影する。画像指定の削除は通行判定に影響しない。マップの `floor_brightness_by_elevation` は標高配列の値ごとに床上面の倍率を設定し、`_draw_floor` が下地とテクスチャに適用する。
- `texture_sprite.editor_texture_paths` はテクスチャのルート（`game/assets/texture`）を受け取り、原稿フォルダを除いて `village/` 以下だけを対象にする。村用には `village/common/`・`village/nature/`・`village/water/`、建築用には `village/common/` と `village/building/` のPNGを列挙する。`dungeon/` は含めない。素材の参照は `game/assets/texture/` からの相対パス（例 `village/common/wood/wood3.sprite.png`）で保存する。`VillageEditor._reload_textures` は村用一覧を読み直す。`_draw_texture` は画像をブラシとグリッドに表示する。
- `VillageEditor.__init__` は固定マップと保存済みNPCのIDを読み込み、`handle` が入力を処理する。`_paint` は選択した地形または配置物を編集し、`_undo` は前の状態を復元する。`_save` は検証を通ったYAMLを保存し、`draw` はグリッドと配置を描画する。`run_village_editor` はツールの画面とイベントループを開始する。

- 通常起動の `game.main.main` は `start_map` の固定マップを読み込み、入口マスへの歩行補間の完了時に `_generate_dungeon` を呼ぶ。ダンジョンの盤面・探索・入力・描画を切り替え、配置完了後に保存する。`DungeonRenderer._draw_village_portal` は入口の仮オブジェクトを地形と同じ奥行き順で描く。
- `game.main._load_fixed_area` は固定マップと移動先の一覧を読み込み、入口IDを指定された場合は到着側の帰還座標を主人公の開始座標に使う。メインループは歩行補間完了時に固定マップ間の移動かダンジョン生成を実行する。
- `game/system/gameplay/dungeon/portal.py` の `PortalTravel` は実行中の直前の移動元マップと入口を保持し、直前のマップへの帰還位置と生成ダンジョンの出口を返す。ロード後はマップYAMLの移動先入口を使う。
- `BattleReactionOperate` は戦闘中のSpaceを攻撃、Shiftの押下・解放を防御として渡す。`BattleAction.is_late_charge` は溜め後半を判定し、`BattleSession.press_guard` は狙われた敵の溜め後半から攻撃命中前ならドッジを確定する。溜め中は `_release_enemy_attack` が敵の攻撃を開始し、命中を回避の頂点に同期して通常の残心へ進める。攻撃中は開始済みの攻撃を継続する。`EnemySprites.attack_position` は同期した攻撃を対応する命中時刻に合わせて描く。`release_guard` は防御を解除し、`_build_hit_results` は命中前に開始した正面防御と敵の状態別反応を判定する。`ChargeWarningEffect` は溜め前半をゆっくり、後半を速く明滅させ、`EvadeEffect` はドッジと防御を本編・試遊共通で描く。
- `BattleSession.press_attack` は主人公へ届く敵の攻撃フェーズ中、命中前のSpaceで `_counter` を実行する。それ以外は通常攻撃を開始し、敵の溜め中の命中は `_build_hit_results` がダメージを軽減し、`_resolve_hit_priority` が敵の攻撃を中断する。軽減率は `combat.yml` の `charge_damage_reduction_percent` を使い、敵プロファイルの同名キーで上書きできる。主人公が残心中に被弾した場合は `_resolve_hit_priority` が残心を解除し、被弾硬直へ移る。
- `HitFlashEffect.draw_sparks` は本編と戦闘試遊の主人公・敵に共通の命中火花を描き、`renderer.yml` の `battle.hit_flash.sparks` で調整する。
- `BattleSession._begin_evade` は主人公・敵の回避時刻と方向、効果音を共通に記録する。敵の回避と回避からのカウンターにも、`EvadeEffect` が主人公と同じ色・時間の残光を描き、試遊ではキャラクターの前面に重ねる。線の太さは `renderer.yml` の `stroke_width_pixels` で調整する。
- `VillageEditor._apply_candidate` はリサイズ・建物・Portal・範囲編集の候補を検証し、変更が成立した場合に編集データと Undo 履歴を更新する。
- `VillageEditor._portal_destinations` は同じフォルダの固定マップと村の生成ダンジョンを一覧に出す。`_place_portal` は選択した行き先をクリックした床に配置し、入口と同じマスを帰還地点として記録する。メインループは往路の入口を覚え、直前の固定マップへ戻るときにそのマスへ配置する。
- `DungeonRenderer._paint_wall_post` は `wall_corner_post.texture` の画像を柱本体へ縦に投影する。同じ処理を壁の角と別マス間の直角の継ぎ目で共用する。
- `DungeonRenderer._draw_wall_cap_texture` は壁の上面・角と柱頭へ壁上段の素材を暗くして切り抜く。固定マップでは隣の壁素材を使い、柱の素材が指定されている場合は柱頭にその素材を使う。明るさは `renderer.yml` の `wall_cap_brightness` で調整し、素材がない場合は元の天面色を使う。
- `VillageEditor._select_texture` は Pillar の選択をマップ全体の `pillar_texture` に記録する。`build_fixed_map` が盤面に渡し、`DungeonRenderer.draw` は角柱と壁の継ぎ目の柱にその画像を使う。
- `VillageEditor._resize_map` は地形・標高・テクスチャの配列を同じサイズに変更し、配置が新しい範囲に収まることを検証する。`_extend_enclosed_map` は拡張時に閉じた外周の壁を新しい端へ移す。`_update_grid` はリサイズと Undo のあとに描画と入力のグリッドを更新する。
- `build_fixed_map` は建物の画像、範囲、玄関の表示位置を読み、`Dungeon.place_building` が範囲を登録する。マス合わせされた建築ビルダー素材は PNG の `ground_cells` を反転も反映して通行不可とし、入口と個別の基礎設定を優先する。マス情報がない素材は基礎設定で通行を制御する。`DungeonRenderer._building_pose` は外観画像を玄関の位置に合わせ、`draw` が奥行き順で描画する。`_actor_in_front_of_obstacle` と `_actor_in_front_of_building` は主人公とNPCを共通の処理で判定し、`_draw_building` は手前にいるキャラクターの画素を保持する。`VillageEditor.draw` は建物の範囲を枠で示す。
- `VillageEditor._native_building_size` は PNG の基礎情報または画像規格から原寸の幅・奥行きを得る。`handle` は Building をクリックした起点から `_place_building` でそのサイズを配置し、`_align_selected_building` は既存の建物を原寸へ合わせる。新しい配置は角度と上下反転を固定し、`build_fixed_map` が範囲・手前の基準マス・平坦な地面を検証する。既存の自由配置データは従来どおり扱う。`_erase_building` は指定マスを占める建物を取り除く。
- `MapObject` は `assets/texture/village/exterior`（`OBJECT_ROOT`）の画像名、左上座標、矩形サイズを持つ飾り。旧データのサイズ省略時は1×1マス。`build_fixed_map` と `Dungeon.place_object` は全範囲が同じ高さの床で、建物や他のObjectに重ならないことを検証し、`_building_blocks` は全範囲を通行不可として扱う。`DungeonRenderer._object_pose` は `renderer.yml` の `map_objects` と配置サイズから画像を等比拡縮し、範囲の中心に足元を合わせる。`VillageEditor._place_object` は範囲選択と反転設定を保存し、`_erase_object` は範囲内のどこからでも消去する。範囲の切り取りはObject全体を含む必要がある。
- `VillageEditor._quarter_preview` は編集内容が変わらない間は固定マップの盤面を再利用し、アルファチャンネルなしの32ビット面に本編と同じズームで描画して、同じ投影座標から選択用の床面を記録する。`_quarter_frame_point` と `_view_point` はクリックをマス座標に戻し、Plan と同じブラシ操作へ渡す。`_draw_quarter_selection` は選択中のマスと標高変更後の輪郭を描く。`_pan_quarter_key` は矢印キーを `_set_quarter_center` で盤面内の視点に変換し、`DungeonRenderer.draw` の `view_center` に渡す。`update_map_pan` は平面とクオータービューの矢印キー長押しを扱う。
- `VillageEditor._draw_editor` は Plan の地形・標高描画をキャッシュし、マップ・表示位置・選択中のブラシ・仮標高・アニメーションが変わったときに再描画する。`_reload_sprites` は素材の更新時にキャッシュを破棄する。
- `VillageEditor.handle` は範囲選択中もテクスチャの選択とページ切り替えを受け付け、選択範囲を保持する。範囲内への再クリックで選択した素材を適用する。
- `VillageEditor._quarter_preview` は盤面・カメラ・画面寸法が変わらない間、タイル選択用画像と座標を再利用する。アニメーションの更新時に全マスの選択画像を再作成しない。
- `VillageEditor.handle` の Wall メニューは `Erase wall` で壁消去を切り替える。`_finish_area` は選択範囲内の壁マスだけを床に戻し、他の地形や配置を維持する。変更は Undo に対応する。
- `VillageEditor._apply_candidate` は地形の変更で壁ではなくなったマスを `conversation_pass_through` から外してからマップを検証する。壁と会話設定は一緒に Undo できる。
- 固定マップの `void_boundary_walls` は床と Void の境界に描画専用の囲い壁を立てる。既存マップでは省略時に無効で、`void_wall_texture` に囲い壁の素材を指定できる。`build_fixed_map` は設定を検証し、`DungeonRenderer.wall_faces`・`_wall_profiles` が通常の壁と同じ角、柱、透過を生成する。`MapShadowCache.patches` は囲い壁も影の障害物として扱う。村エディタは Void の `Void walls` で有効・無効を切り替え、Wall の `Set void wall texture` で選択中の素材を記録する。移動判定や既存の内壁マスは変更しない。
- `DungeonRenderer.draw` はマップ端と Void 境界の囲い壁に `void_wall_texture` を使う。未指定なら配置済みの壁で最も多い素材を使い、素材がない場合は通常の壁色・素材設定を使う。
- `VillageEditor._apply_all_wall_textures` は Wall パレットで選択した素材をすべての壁マス、囲い壁、柱に設定する。床や壁以外のマスは変更せず、変更全体を Undo できる。
- `VillageEditor._select_quarter_building` はプレビュー座標を描画時の建物画像に逆変換して、透過部分を除いて選択する。`VillageEditor._adjust_building_rotation` は選択中の建物の `rotation_degrees` を更新し、Quarterを再描画させる。`DungeonRenderer._building_pose` は画像を回転しても玄関の支点が同じマスに合うよう描画矩形を補正する。
- `VillageEditor._flip_choices` と `_toggle_flip` は地形素材・Void・柱・階段・建物の上下・左右反転を排他的に切り替える。選択中のボタンを再度押すと反転を解除する。Random は配置確定時にマスや配置物ごとに向きを選び、決まった向きを保存する。`_oriented_texture` が素材参照に向きを保存する。建物は `flip_x` と `flip_y` を使い、`DungeonRenderer._building_pose` が装飾を含めて鏡映してから回転する。
- `VillageEditor._erase_portal` は選択した入口を編集データから外し、Undo用に変更前を保存する。`_load_fixed_area` は帰還先の入口が削除されている場合に開始地点を使う。
- `VillageEditor._erase_npc` は指定マスのNPC配置だけを削除し、Undoで元に戻せる。NPCツールの Remove NPC または右クリックから使う。
- `VillageEditor._paint` は建物内の基礎を配置・消去し、`build_fixed_map` は `Dungeon.set_building_foundation` に渡す。通常基礎は歩行不可、歩行可能基礎と階段基礎は歩ける。高さは元の地形からの半マス差で、階段の出入口と補間高さは既存の地形移動ルールを使う。`Dungeon.can_step` は基礎と地形を検証する。建物内のPortalは `Dungeon.open_building_entrance` が外へ到達できるか検証し、`VillageEditor._place_portal` が外観の玄関を合わせる。
- `VillageEditor._paint_ground` は範囲選択した床・壁・Void を更新する。`_with_side_frames` は複数コマ素材の標高差側面に抽選用の種と設定時の重みを保存し、`side_texture_ref` が段ごとの固定コマを再現する。`DungeonRenderer._draw_riser` は各段にそのコマを描く。Reload sprites は設定を読み直して `_reroll_map_textures` を呼び、選択範囲またはマップ全体の地形・側面・階段の複数コマ素材を再抽選し、まとめて Undo に登録する。柱はマップ全体の再抽選時に更新する。Overlay は対象外。Elevation は `_adjust_area_elevation` が選択中のマウスホイールで床と Void の高さを半マスずつ仮調整し、`_reset_area_elevation` は選択範囲の高さを0に仮設定する。`_finish_area` が範囲内クリックで編集を確定し、範囲外クリックまたは Escape で仮調整を捨てる。Plan は床・Void・階段の標高を `elevation_style.plan_preview` の明暗で表示する。Overlay 選択中は上面の高さを色分けする。`_elevation_readout` は Plan・Quarter 両方でカーソル下の標高、階段の上下端、Overlay の上面を表示する。
- `VillageEditor._paint_ground` でVoidを指定すると、元のマスの標高を保持したままVoidとテクスチャを設定する。
- `VillageEditor._erase_area` は選択範囲を標高0の素の床に戻し、範囲内の階段・NPC・入口・アイテム・地表や側面の画像と、範囲にかかる建物を取り除く。開始地点は残す。`_adjust_zoom` は平面とクオータービューの倍率を変更し、平面は `_pan_plan_key`、クオータービューは `_pan_quarter_key` により矢印キーで表示範囲を変える。消去は範囲内クリックで確定し、Undoで戻せる。
- `VillageEditor._move_area_cursor` は範囲選択中に矢印キーで選択マスを動かし、Shiftを押している間はその開始マスを起点に選択範囲を広げる。範囲変更時は未確定のElevation調整を破棄する。PlanとQuarterでは移動先のマスを強調表示する。
- `VillageEditor._plan_elevation_regions` は平面図で同じ表示標高の連続領域と標高が異なるマス間の境界を求める。`_draw_plan_elevations` は領域ごとに標高を一つ表示し、境界線を引く。未確定の高さとOverlayの表示高さも反映し、色や線幅は `renderer.yml` の `elevation_style.plan_preview` に置く。
- `VillageEditor._select_cut_area` は建物を途中で切らない範囲を移動元として選び、`_draw_cut_preview` は移動元と貼り付け先を表示する。`_paste_cut_area` は地形・標高・画像と範囲内の配置を移動し、移動先を上書きする。開始地点や入口の帰還位置も必要に応じて移動し、マップ外や一部だけの建物に重なる配置は拒否する。範囲確定までは元のデータを変えず、Escapeでキャンセルでき、移動後はUndoで戻せる。
- `DungeonRenderer.draw` はVoid上面も床と同じ奥行き順で描画し、標高があるVoidを後から別の床が不適切に覆わないようにする。`_queue_risers` は床とテクスチャ付きVoidの南・東の段差を側面描画へ渡す。`_draw_riser` は側面に床またはVoidの画像を暗くして投影し、床に専用画像があればそちらを使う。高さ1マスごとに画像を繰り返し、半マス分は画像の上半分を使う。`TexturePalette.draw` は投影の高さ割合もキャッシュし、反転した画像にも適用する。`_draw_stair_block` は `StairBlock.texture` が指定された階段に個別画像を描く。村エディタのStairブラシが画像パスを階段の配置情報に保存する。
- `VillageEditor._map_paths` は開けるマップとPortal候補の共通一覧を返す。`_open_map` は編集対象を切り替え、`_create_map` は外周に壁を置いた固定マップを同じフォルダに作成する。`save_fixed_map` の作成専用指定は同名ファイルを保護する。
- `VillageEditor._finish_area` は Elevation で高さだけを変え、Vertical では側面画像を `elevation_textures` に記録する。`build_fixed_map` は `Dungeon.set_elevation_texture` で標高0を含む床に側面画像を登録し、`DungeonRenderer._draw_riser` は個別画像を優先する。`_clear_area_textures` は範囲内の地形・階段・側面画像を解除し、地形や標高、Overlay を残す。`_reload_sprites` は範囲選択を保持し、`_reroll_map_textures` に選択範囲または全体を渡す。柱はマップ共通のため全体再抽選のみ対象にする。
- `VillageEditor._select_texture` は選択中の建物がある場合に外観画像を置き換え、Quarterの描画を更新する。建物を選択していない場合は次の配置画像を選ぶ。
- `DungeonRenderer._building_pose` は `renderer.yml` の `building_grid` に登録された画像寸法と基礎を使って建物を占有範囲に合わせ、本体と装飾のコマを合成し、向き・配置・コマの組み合わせごとに再利用する。既存の128×128に加えて、256×256・256×512は4×4、512×512は8×8を原寸の基礎とし、Quarterも同じ合成結果を使う。`texture_export._export_sprite` は建物テンプレートのガイドレイヤーをゲーム画像から除外する。
- `SaveData.load_game_progress` / `save_game_progress` は1以上のゲーム進行を読み書きし、未保存時は `setting.yml` の `initial_game_progress` を使う。`game.main.main` は進行を描画へ渡し、`DungeonRenderer._building_pose` は全建物の本体を進行と同じ番号のコマで表示する。コマ数を超える場合は最終コマを使い、装飾は従来どおり再生する。実行中に進行を変更する際は保存と `renderer.game_progress` の更新を行う。
- `BuildingPainter.render` は接地する建物ブロックの位置を `building_grid.ground_cells` に記録し、PNG と Aseprite の設定へ引き継ぐ。`load_building_grid` は接地位置を検証する。`ContactShadowCache.patches` と `_make_patches` は接地形状を投影し、外周のぼかした影を地面のマス単位に切り分けてキャッシュする。`DungeonRenderer.draw` は建物と同じ標高の床だけに影を奥行き順で重ね、床上の主人公などの画素を保持する。旧画像は配置範囲を接地形状に使う。`VillageEditor.handle` は Quarter の Shadow ボタンでプレビューの影を切り替え、`_quarter_preview` が描画へ反映する。
- `BuildingPainter.render` は建物ブロックの天面で同じ高さに続くマスの境界線を省き、外周や段差の縁に輪郭を描く。プレビューと書き出しで共通。
- `BuildingModel` は壁側面・壁天面・床・屋根のテクスチャ回転をそれぞれ90度単位で保存し、`load_data` は旧データの省略値を0度として検証する。`BuildingBuilder.action` の各回転ボタンが値を切り替え、`BuildingPainter.render` が各面の画像投影に反映する。
- `BuildingPainter.render` の矩形屋根は左右それぞれの斜面を棟の先まで平面として延長し、素材の1マスを投影してから斜面の範囲で切り取る。奇数幅で棟がマスの途中を通る場合も、反対側の勾配でテクスチャを折り曲げない。
- `BuildingModel.resize` は幅・奥行きを個別に変更し、建築・庭・煙突を範囲外に残す縮小を拒否する。`to_data` と `load_data` は両寸法を保存し、旧データは正方形として読む。`BuildingPainter.render` は長方形の手前角とキャンバスを計算し、`building_footprint` は素材の正方形・長方形の基礎情報を共通形式にする。`DungeonRenderer._building_pose` と接地影・投影影は幅・奥行きを使って同じマスに合わせる。
- `BuildingPainter.render` は建物の影に使う高さも基礎情報に記録し、`load_building_grid` が検証する。`MapShadowCache.patches` は標高・階段・薄い壁・建物形状を指定方向にたどって床に落ちる影を求め、地形や建物が変わるまで結果を再利用する。`_building_cells` は接地ブロックの輪郭と囲まれた室内から建物の影の範囲を求め、`_pattern` は床マス内の薄い影を生成して共有する。`DungeonRenderer.draw` は床と同じ奥行きで影を合成し、主人公などの画素を保持する。階段上の受け影は未対応。古い建物の高さは設定値を使う。
- `DungeonRenderer._building_pose` はガイドに合わせた建物の下部だけ、基礎の手前2辺を越える画素を透過させてから、装飾を重ねる。

### 音楽・効果音

- `build_fixed_map` は各マップYAMLの `bgm` を `Dungeon.bgm` に登録する。`game.main.main` は初回マップ読み込みとエリア移動時にその曲を `Music.bgm` へ渡し、未指定なら停止する。曲は `game/assets/music/bgm/` 内のファイル名で指定する。
- `game.main.main` は `npcs.yml` の外見を既定に使い、セーブ済みの外見を優先する。
- `Music.sound` は `game/assets/music/sound` の指定音源を一度再生する。読み込み済みの音源は再利用する。

- `PlayerState` はプレイ中のHP・最大HP・攻撃力・軽減率を保持し、`take_damage` と `heal` でHPを更新する。本編は同じ状態をマップ移動後も共有し、戦闘とHUDが参照する。戦闘デモは独立した初期状態を作る。

- `DialogueWindow` はNPCのセリフを保持し、画面下の半透明ウインドウへ名前と文章を描画する。Spaceで次のセリフへ進み、最後で閉じる。本編は会話中の入力を `BattleReactionOperate.restrict_keys` で制限する。セリフは `npcs.yml`、ウインドウの表示設定は `dialogue.yml` に置く。

- `NpcEvent.execute` は会話で選ばれたNPCイベントを実行し、宿泊時は料金を確認して所持金を減らし `PlayerState.heal` でHPを回復する。所持金不足時は設定されたセリフを返す。選択肢と返答は `npcs.yml` に置き、`DialogueWindow` は最後のセリフと同時に選択肢を表示し、十字キーでの選択と送りを担当する。

- `BattleSession.take_sound_events` は攻撃・命中・回避・カウンター・敵の撃破の音声イベントを一度だけ取り出す。`Music.battle_sounds` はイベント名を `music.yml` の素材へ対応させて再生し、本編と戦闘デモが共用する。会話の選択・セリフ送りは本編が `Music.sound` を呼ぶ。

- 村の `dungeon_1` はダンジョン生成を起動する。生成した入口の主人公初期位置に村へのポータルを設け、踏み直すと入場元の入口に戻る。`Exploration` は増援スポーン時に入口マスを除外する。

- `Music` は効果音を起動時に読み込み、`music.yml` の先頭カット時間を再生用データに適用する。`BattleSession` は攻撃フェーズの指定ミリ秒前に音声イベントを発行し、本編は地形描画より前に再生を指示する。

- 敵の状態にかかわらず、方向キーは通常移動として処理する。Shift防御中は単押しで向きを変え、同じ方向のダブルタップで向きを保って1マス移動する。`BattleReactionOperate.track` が共通の入力判定を行い、`BattleSession.step_with_fixed_facing` が平床への移動を実行する。

- `CharacterAppearance.sprite_parts` は胴と髪の選択、性別ごとの `display_scale` を外見に反映する。`PlayerSprites` は縦横比と足元の基準を保って拡縮し、`BattlePlayerSprite` も同じサイズを使う。腕は全装備で共通の画像を使う。

- `tool/character_maker.py` は直接実行時に `run_character_maker` を起動する。既存のメイン起動オプションからも同じ関数を呼ぶ。

- 宿泊成功時に `NpcEvent.execute` は成功結果を返す。本編は `SaveData.save_player_state` でHP・所持金・マップ・座標を保存し、`FadeTransition` で暗転・復帰する。宿泊の保存開始前と暗転中は `DialogueWindow.draw` がセーブ中のメッセージを表示する。宿泊音の再生中はBGMと会話操作を一時停止し、復帰時に再開する。`SaveData.load_player_state` は次回起動時に保存状態を復元する。

- キャラメイカーはNPC選択時にID入力を開始する。ID欄はTEXTINPUTを受け付け、届かない環境では同フレームのキー入力を使う。入力欄は日本語対応フォントで描き、長いIDは末尾が見えるよう表示する。

- `CharacterAppearance` は前向きの目の画像から選択肢を作り、キャラメイカーの `face` に保存する。`PlayerSprites._compose_layered_frame` は選択された目を前向きに重ね、後ろ向きは既存の画像を使う。戦闘中も選択した目を表示する。

- `CharacterAppearance` はセーブの `equipment` を使って `equipment.yml` の胴・フード・肩の画像を選び、共通の腕・脚・目や選択した髪を重ねる。フードを指定した装備では髪の位置にフードを表示する。旧セーブの `body` と旧装備ID、肩の個別指定も読み込む。`SaveData._equipment_key` は新規保存時に旧 `body` キーを `equipment` に揃える。腕と脚は前後それぞれ `walk` に歩行用、脚のみ `attack` に攻撃用の画像を置く。戦闘デモと武器調整ツールも同じ装備定義を使う。`buff` と `skill` は定義のみで、能力値への適用は未実装。

- `CharacterMaker` の Saved NPCs はセーブ済みIDを一覧表示し、選択したIDの外見を読み込む。8件を超える場合はホイールでスクロールする。

- `Menu` は `items.yml` の `item_category`（`menu.yml` の `item_categories` のどれか、全アイテム必須）で一覧を分け、`_item_ids` は通常アイテムだけ、`_event_items` と `_draw_event_list`、`_enter_events` は「イベント」項目（`content: event_list`。`menu.yml` の順序は アイテム→装備→ステータス→依頼→イベント で、既存項目の順序・操作は変えない）に討伐の証などを表示する。通常アイテム欄と同様に `events` モードで項目選択・上下スクロールにより全件を見られ、選択中の説明を下部に表示する。閲覧専用で使用・消費の操作はなく、空でも入れて「もどる」・左キーで戻れる（空なら `event_list.none` を表示）。分類は見た目だけで所持品辞書とセーブ形式は変えない。`Menu` は `menu.yml` の構成から左メニューと右の詳細を表示し、選択・使用確認を扱い、使用を `ItemEvent.use` に依頼する。使用確認中は右側にアイテム画像・説明・確認を表示し、画像の大きさは `menu.yml` の `item_image_size` で調整する。はい・いいえの選択後に一覧へ戻す。`_enter_items` は所持アイテムがある場合だけ一覧の操作へ移る。最後のアイテムを使用した後はメニュー選択へ戻る。`_back` は確認からアイテム一覧、一覧からメニュー選択へ一段戻り、最初の画面ではメニューを閉じる。各階層の戻るボタンは十字キーで選んで決定するかクリックして操作する。操作キーは `operate.yml` の menu・移動・reaction を使い、表示中は本編の移動と進行を止める。
- `Notification.notify` はメッセージと任意の画像を期限付きで登録し、`draw` は画面右上に並べて表示期限が過ぎた通知を消す。取得時に本編から呼び出し、操作やゲームの進行は止めない。表示設定は `notification.yml` に置く。
- `ItemEvent.acquire` は `player.yml` の `inventory_slots` を上限に、アイテム1個を1枠として取得し、成功・メッセージを返す。本編の `_collect_items` は移動時の取得結果を通知し、成功時は取得音を再生し、空きがなければ移動経路の元のマスへ戻す。`MoveResult.item_positions` は通常移動や踏み込みで触れた各アイテムの位置を保持する。メニューは同じ種類も個別に表示する。
- `ItemEvent.use` は `items.yml` の `event` に対応する登録済みメソッドを呼び、使用できた場合に所持品を消費する。`use_heal_portion` は `Buff.heal` に回復を依頼する。`Buff.heal` は `PlayerState.heal` を使い、実際に回復したかを返す。共通の回復処理として将来魔法からも利用できる。
- `PlayerState` は主人公のDEX・SPDも保持する。`PlayerStatusRules.hit_percent` は `player.yml` の基準DEXと命中率から通常攻撃の命中率を求め、`BattleSession._resolve_hits` が抽選する。カウンターは抽選せず必中。`walk_duration_ms` はSPDを歩行時間へ換算し、探索と戦闘中の通常歩行に適用する。初期値・換算値は `player.yml` で管理し、成長値は従来の `player_growth` に加算できる。
- `items.yml` はアイテム名・画像・説明・イベント・回復量を定義する。`effect` は将来の演出用で、現在は `null` とする。村の固定配置は `build_fixed_map` が配置し、本編は拾ったアイテムと取得済み配置を `PlayerState` に記録する。宿泊セーブ時に所持品と取得済み配置も保存し、再起動後も復元する。

### 屋外ダンジョンの生成

`PatternDungeonGenerator.generate` は `outdoor` を選ぶと `OutdoorDungeonGenerator` を呼び、共通の `Dungeon` を受け取る。`OutdoorDungeonGenerator.__init__` は屋外パターンの地形・画像設定と生成seedを受け取り、`generate` は `DescentDungeonGenerator` で高さのある広場と接続路を生成する。壁は移動できないVoidに置き換え、広場・道・階段に指定テクスチャを設定する。元の生成器による到達可能性の確認と、パターン共通の配置・到達確認を使う。設定は `game/value/dungeon_patterns.yml` の `outdoor_village`、使用パターンは `game/value/setting.yml` の `dungeon.pattern` で選ぶ。

### 建物の基礎合わせツール

`tool/building_align.py` の `process_directory` は入力フォルダのPNG・Asepriteを一括処理する。`estimate_base_points` は透明背景から基礎の3点を推定し、`inverse_transform` が建物の垂直方向を保つ変換を求め、`aligned_image` が基礎の角度を調整する。`image_exceeds_canvas` で素材が切れる場合はキャンバスを拡張する。`read_frames` と `save_frames` はコマ数を維持し、表示用の基礎情報をPNGに保存する。`texture_sprite.load_building_grid` と `DungeonRenderer._building_pose` が基礎情報を読み、余白を含む画像も正しい占有マスへ配置する。起動は `.venv/bin/python tool/building_align.py`。

### ブロック建築ツール

`tool/building_builder.py` は単独で動く建築ツール。`BuildingModel.set_block` は１マスまたは半マス高のブロックを設定・削除し、`block_at`・`material_at` は指定高度のブロック、`top_block`・`column_height` は最上段と上端高度を返す。`add_block_on_top`・`remove_top_block` は選択した高さで追加・ブロック単位で削除し、`half_segments` は隣接面と描画用に半マス単位へ展開する。`set_wall_height` は既存の開口を保持しつつ壁の各列の高さを揃え、`paint_wall_area` は指定範囲に共通高さの壁を置く。`add_area_on_top` は選択範囲に一括で１段積み、`remove_area_top` は選択範囲の各最上段を削除し、`clear_area` は全段を削除する。`resize` は煙突も含め範囲内に収まるサイズ変更を行う。`place_chimney` は屋根上の矩形、テクスチャ、屋根頂点からの高さを記録する。`chimney_rectangles` は同じ高さと素材で隣接する煙突を描画用の矩形にまとめ、笠石と穴を連続させる。`roof_geometry` は上端が最も高いブロックの範囲と最上端から切妻屋根と三角壁の範囲・高さを決め、低いテラスは含めない。`l_roof_sections` はブロックの位置・高さが変わった時だけ最高段の形から `_compute_l_roof_sections` でL字の２つの矩形を検出し、`l_roof_height` は交差する切妻面の上側から接合部の高さを求める。`SurfaceDecoration` は面への画像投影を共通化し、`LineDecoration` は半マスまたは1マスの線、`ExteriorDecoration` は矩形範囲に１枚貼る画像装飾を表す。`BuildingModel.place_exterior` / `erase_exterior` は壁・三角壁上への配置と画像単位の削除を行い、`exterior_matches` は旧形式の面名を解決する。`overlay_faces` はL字の壁面・屋根の各斜面・三角壁を個別の選択面として列挙する。`wall_face_span` は面の実際の左右端を求め、`overlay_texture_at` は面固有の装飾と旧形式の装飾を方眼へ反映する。`to_data` / `load_data` は編集データを変換・検証する。`BuildingPainter.render` は村と同じタイル比率でブロック・屋根・煙突を描き、L字では二つの切妻面の交差を計算して屋根範囲と谷線を決め、外側の三角壁を描く。凹角が手前のL字では棟の交点より奥に伸びる屋根面を描かず、屋根の装飾も表示範囲に合わせる。L字の屋根面は先に描いた壁のオーバーレイを覆い、その後に屋根自身の装飾を重ねる。設定された軒の張り出し・屋根の厚み・軒下を表現し、屋根の厚みを共通頂点の範囲に収めて三角壁の斜辺との二重線を避ける。`export` は基礎情報付き透過PNGを書き出す。`sunlight_layers` は照明なしの建物・装飾と日光の差分を別レイヤーに分ける。`export_aseprite` は建物・装飾・日光を別レイヤーのAsepriteとPNGに出力し、配置基準を`.building.yml`に保存する。`BuildingBuilder` は完成イメージと屋根・オーバーレイ各面の当たり判定を建築データ・表示サイズごとに保持し、内容やテクスチャが変わった時だけ再描画する。平面・面編集の方眼もデータと選択面が同じ間は再利用する。壁の明度処理は壁周辺だけを走査する。面へのテクスチャ投影は必要な範囲だけを処理する。平面図で左クリックすると壁の形状を１段追加し、右クリックで最上段を削除する。庭モードでは高さを１マス・半マスから選べる。ドラッグ範囲選択とマウスホイールで一括操作する。クリックによる選択解除、屋根クリックによるテクスチャ設定、保存メニューから名前付き・上書き保存、読込画面から一覧の読込・確認後の新規作成を扱い、保存時にAseprite・PNG・再編集用YAMLをまとめて作成する。`new_project` は未保存の空の建物へ切り替える。`project_paths` は名前の重複確認に使い、`remember_project` / `restore_last_project` は最後の建物を次回起動時に復元する。保存先が未指定の上書き保存は未使用名を自動で付ける。名前入力はTEXTINPUTとKEYDOWNの両方に対応する。従来の project.yml も選択できる。`find_textures`、`refresh_texture_changes`、`reload_textures` はtextureフォルダの素材を自動更新する。`select_texture` と `texture_layout` はスクロール可能な画像一覧と選択を扱う。素材IDは壁全体・個別の壁面・庭・床・屋根・棟・屋根の厚み・壁の切り口・三角壁に保存する。建築ブロックは形状を保存し、壁全体の設定と横モードの個別の壁面設定は別々に管理する。屋根の表面テクスチャは90度単位の回転と左右・上下反転を指定でき、厚みのテクスチャも屋根メニューから設定できる。回転と反転は建物データに保存する。屋根の厚さは選択肢から調整して建物データに保存し、初期値と選択肢は `game/value/building_builder.yml` の `roof` で管理する。棟はオーバーレイとして屋根の向きと軒に追従し、高さを平らから半円まで変更できる。形状の初期値・選択肢は `game/value/building_builder.yml` の `roof.ridge` で管理する。床は基礎全体の標高0にマスごとに投影し、削った壁の足元の水平面にも同じ位置の床テクスチャを使う。床が未指定なら従来どおり描く。床の指定は建物データに保存し、プレビューと書き出しに反映する。`BuildingPainter` は壁面にブロックごとの輪郭線を引かず、テクスチャの1コマ目を各面に投影し、屋根・三角壁・屋根の端は1マスごとに繰り返し、軒の端を切り取る。軒の長さは編集データに保存し、裏側は壁より奥に暗い灰色で描いて柱を隠さない。初期サイズ・高さ・素材色は `game/value/building_builder.yml`、投影寸法は `game/value/renderer.yml` を参照する。

`BuildingModel.overlay_bounds` は壁２面・屋根２面・三角壁の半マス方眼を求め、`paint_overlay_line` / `erase_overlay` はテクスチャ付きの縦横線を配置・削除する。`overlay_cell_key` は壁の装飾を座標と地面からの高さに固定する。装飾は `to_data` / `load_data` でブロックと別に保存する。`BuildingBuilder` はオーバーレイモードの面選択と方眼操作を扱い、`BuildingPainter.render` は各装飾を壁面・三角壁・屋根面へ投影してPNGにも反映する。方眼の分割数は `building_builder.yml` の `overlay_subdivisions` で設定する。

`texture_export.export_texture_sprites` は各テクスチャの asperite 内の原本を親フォルダのPNGへ、buildings/aseprite の原本を buildings 直下の配置用PNGへ更新する。`texture_export._export_sprite` は建築ツールが出力した `.building.yml` があれば基礎情報をPNGへ引き継ぎ、Aseprite編集後も同じ位置で配置できるようにする。

`BuildingBuilder.find_textures` は共通・建築用の素材を列挙する。`cycle_texture_category` は素材一覧を全種類または素材フォルダごとに切り替える。`select_texture_group` は建築・画像装飾のモードを切り替え、どちらでも共通の素材を選べる。`reload_textures` は自動更新と Reload sprites ボタンから呼ばれ、選択中の種類を保って素材を書き出し直し、画像とプレビューのキャッシュを更新する。

`village/building/exterior/` の画像も `ExteriorDecoration` として保存・削除し、ほかの画像と同じように選択した面へ投影する。

`BuildingBuilder.event` と `confirm_dialog` は読込一覧で選択した編集用YAMLの削除確認と削除を扱う。現在の保存先や次回の読込先に該当すればその指定を解除し、PNGとAsepriteは削除しない。

`BuildingPainter.render` は壁全体に指定した画像をブロックの露出上面にも使い、削り口の横面・水平面には深さの全範囲を覆う座標で素材を投影する。

`BuildingModel.garden_model` は壁とは別の庭ブロック配列を積み上げ操作に渡す。`to_data` と `load_data` は庭を独立して保存・復元し、`resize` は庭を含め範囲を検証する。`BuildingBuilder` の庭モードは平面図で庭を編集し、半マスは庭だけに置く。`BuildingPainter.render` は庭も完成画像に描き、屋根や壁装飾の計算には含めない。

`BuildingPainter.render` は庭と壁を半マス単位の占有状態で合わせ、隣接面を隠し、床上の奥行き順に描く。同じ位置で重なった場合は壁を優先する。壁面の画像・繰返し装飾は隣の庭ハーフブロックより手前のレイヤーに描き、建築ブロックが塞ぐ面は描かない。

`BuildingBuilder.side_block` は南・東の断面と半マス方眼から既存ブロックを探す。`paint_side` は選択した面の素材を `BuildingModel.wall_surfaces` に記録する。`wall_material_at` は壁全体の素材と面ごとの指定を解決し、`to_data` / `load_data` は形状だけのブロックと面の素材を分けて保存・復元する。`BuildingPainter.render` は面・切り口に指定された素材を使う。柱や梁は独立したオーバーレイで扱う。

`BuildingBuilder.overlay_cell_scale` はオーバーレイの半マス・1マス方眼を内部の半マス数へ変換する。`BuildingModel.paint_overlay_line` は線または矩形の範囲に画像を繰り返し、1マス画像を四つの半マスと切り取り位置として保存し、`erase_overlay` と読込・保存もその位置を扱う。`BuildingPainter.render` と `BuildingBuilder.grid_texture` は切り取り位置から画像全体をつなぎ、既存の半マス装飾とも混在させる。

`BuildingModel.recess_at` は壁面やL字外周面に対応する削り深さを返す。`BuildingPainter.render` は繰返し画像と1枚画像を各位置の深さへ移し、1枚画像は深さごとのマスクで元の画像位置を保って投影する。三角壁の画像も同様に削り面へ追従する。

`BuildingBuilder._update_buttons` と `draw` は右側に壁・屋根・三角壁・棟／梁・床を区分して表示し、軒と屋根の向きを屋根欄にまとめる。`action` の `overhang_down` / `overhang_up` は `overhang_options` の範囲で軒の長さを変更する。

`BuildingModel.set_recess_area` は壁と三角壁の半マス方眼の各領域に指定深さの切り込みを記録し、`BuildingPainter.render` は面と切り口、装飾の奥行きへ反映する。`BuildingBuilder.selected_texture` は左右・上下・ランダム反転を配置時に確定する。`BuildingModel.to_data` / `load_data` は切り込みと確定した反転を保存し、旧データも読み込む。屋根の三角壁は軒先の輪郭でクリップし、屋根面の外へはみ出さない。 建築・オーバーレイ・削る・太陽光・煙突の各モードを切り替えられる。オーバーレイは面を選び、方眼で範囲を指定し、1枚貼りと繰返しを切り替える。L字の各面は個別のIDで保存し、従来の共通面も読み込む。`sync_overlay_faces` は形状に応じて選択肢を更新する。線装飾と画像装飾は同じ面に重ねられ、画像装飾を線の上へ描く。それぞれを独立して消去できる。1枚貼りは `game/assets/texture/village/common/` または `village/building/` から選び、壁面・三角壁・屋根の方眼で指定した範囲へ１枚を投影して建物データへ保存する。三角壁では画像を三角形の範囲で切り、L字の各三角壁を個別に扱う。`select_texture_group` は編集モードの素材一覧を初期化し、`action` の `overlay_paste_mode` は同じオーバーレイ画面で1枚と繰返しを切り替える。煙突は平面図の矩形で配置し、複数の煙突を矩形選択した場合は選択された各煙突の高さを一括で増減できる。煙突の側面は屋根の傾斜との交点で切り、棟をまたぐ場合は斜面ごとに分ける。煙突の上に同素材の笠石と開口を描き、その寸法と穴の色は `game/value/building_builder.yml` の `chimney_cap` で管理する。太陽光は南面・東面・屋根の明暗別に明度を調整し、テクスチャと装飾にも適用する。屋根の向きに応じて南東からの光に合わせて明暗を割り当て、設定は編集データに保存する。南面と東面の初期明度を揃えることで左右反転にも対応する。旧標準値の建物データは南東の初期値へ移行し、個別設定は維持する。初期値と調整幅は `game/value/building_builder.yml` の `sunlight` で管理する。切り込みの切り口には指定された素材を優先し、未指定なら残った隣の面の装飾やブロックの素材を投影し、`building_builder.yml` の `recess_shadow` で指定した半透明色を重ねる。
### 武器・盾の装備

`PlayerState.create` は `player.yml` の初期装備を適用し、`PlayerState.equip` は所持している装備IDを検証して能力補正を反映する。`Menu._enter_equipment`・`_equipment_event`・`_draw_equipment` は鎧・盾・武器・魔法（杖）のカテゴリ、所持一覧、画像と性能、装備・解除・破棄の操作を提供する。`PlayerState.discard_equipment` は装備中の破棄を拒否し、保存失敗時は `restore_discarded_equipment` で所持順と個体を戻す。`game.main.main` は装備変更時に保存と描画更新を行う。

`SaveData.save_equipment` は装備ID・生成武器の所持一覧・魔法の残回数を同時に保存し、既存の主人公状態がある場合は装備変更後のHPも同時に更新する。位置などの他のデータを保ち、一時ファイルからの置換でまとめて反映する。

`SaveData.load_equipment` は独立した保存を優先し、以前の `player_state.equipment` も読み取る。所持装備は `owned_equipment` に保存し、旧セーブでは既存の装備候補と装備中の品を所持扱いに移行する。

`DungeonRenderer._battle_player_pose` は装備IDから画像設定を渡し、`OneHandedSwordAction._load_equipment_image` / `_load_weapon_image` はPNGと持ち手を読み、片手剣の動作で回転する。`_draw_shield` は反対側の手付近に盾を重ねる。武器画像は右向きで、`grip` は画像内の持ち手、`image_blade_length` は画像内の刃の長さをピクセルで指定する。盾画像も `grip` で持ち手を指定する。画像は `game/` からの相対パス。仮画像は `game/assets/equipment/` に置き、画像と持ち手を一緒に差し替えられる。

盾の `hand_anchors` は主人公の64×128キャンバス上で8方向の取り付け位置を指定する。`OneHandedSwordAction._draw_shield` は剣の回転や位置から独立して盾を体の横に描き、攻撃中の上下移動に追従させる。

`OneHandedSwordAction._make_shield_view` は `shields.yml` の `perspective` に従って盾の幅・傾き・左右反転と持ち手を方向別に変換し、生成結果を再利用する。`draw_walk` は歩行コマの上半身の上下動に盾を合わせる。`draw_walk` と `draw` は通常、盾を体や武器より先に描く。`game/value/renderer.yml` の `battle.player_sprite.one_handed_sword.shield_top_directions`（SW・NW）では、体・腕・剣の後に盾を最上層として描く。

`BattlePlayerSprite.draw` は回避の進行に合わせて主人公を足元中心に後ろへ傾け、装備も一緒に回転する。方向ごとの最大角度は `battle.evade_effect.tilt_degrees` で設定する。

### 装備調整ツール

`tool/equipment_tuner.py`。起動は`python main.py --equipment-tuner`または`python -m tool.equipment_tuner`。
設定は`game/value/equipment_tuner.yml`。剣の長さ・位置・レイヤーは`renderer.yml`、盾の方向別持ち手は`shields.yml`へ保存する。

| クラス・関数 | 役割・流れ |
| --- | --- |
| `EquipmentTuner.__init__` | 描画・装備カタログ・UI設定を読み、編集履歴とPlayerSpritesを作る |
| `_rebuild` | 編集中の設定と実際の装備PNGをOneHandedSwordActionへ渡す。ゲームと共通描画 |
| `change` | 変更前後の値を項目ごとに記録し、プレビューを再構築 |
| `fields` / `sliders` / `_slide` | 装備種別の数値編集項目とスライダー位置・値を管理。アクセサリ追加時も同じ項目形式を使用可能 |
| `buttons` / `select` | 向き・所作・装備種別・再生・レイヤー・装備画像・保存・リセットを選択 |
| `save` | `_save_values`で変更項目だけを各YAMLへ保存。保存済みの履歴を消去 |
| `handle_event` | マウス、Space、Ctrl/Cmd+Sを処理。フォーカス喪失時はドラッグ解除 |
| `text` / `draw` | 拡大プレビュー・持ち手マーカー・操作欄を描く。歩行・攻撃も実際の描画処理を使用 |
| `run_equipment_tuner` | 専用ウィンドウのイベント・描画ループ。Escで終了 |

`OneHandedSwordAction._draw_sword`は向き別`position_offset`を描画位置へ加える。初期値[0,0]で既存の手元・腕・剣の位置を維持する。盾のTop/Bottomは既存の`shield_top_directions`へ反映する。武器位置補正は表示ピクセル単位、盾の持ち手は原稿64×128キャンバス座標。アクセサリの実装は将来追加。

盾の角度調整: `EquipmentTuner.fields`はShield angleを公開し、方向別`shields.yml`の`perspective.rotation_degrees`を編集・保存する。`OneHandedSwordAction._make_shield_view`は既存の幅・shear・鏡映の後、持ち手を透明キャンバスの中心に移して回転する。変換後の中心をgripとして返し、持ち手のワールド位置を維持する。角度は有限の-180〜180度、正は時計回り。初期0度で既存の見た目・位置を維持する。

装備調整画面では盾の向きごとに `shear`（傾き）、`width_scale`（見かけの幅）、`rotation_degrees`（角度補正）を独立して変更できる。`EquipmentTuner._slide` は傾きと幅を小数で扱い、`shields.yml` に保存する。位置と持ち手の基準は従来どおり維持する。

短押し攻撃の描画: `BattlePlayerSprite.__init__`は`operate.yml`の`battle.attack_tap_ms`を読み、`draw`は入力保持中かつ短押し判定時間内のprepare/chargeを通常姿勢に置き換える。弱攻撃のprepare/chargeとrecoveryも通常姿勢に置き換え、斬撃だけを表示する。長押し判定後の溜め姿勢・点滅は維持する。描画のみの変更で、攻撃開始・命中・硬直・回避・カウンターの時間は変更しない。

フェイント後も通常の残心と同じ処理を使う。`BattleSession._enemy_recovery_evade`で届いた追撃を回避し、`_finish_actions`で残心終了後のwait_msへ進む。専用のカウンター待ち状態は持たない。`EnemySprites.attack_position`は`reaction='feint'`の残心では踏み込みの位置補間を行わず、その場に描く。残心中の回避は既存のEvadeEffectを使う。

### ダンジョンメーカー

`tool/dungeon_maker.py`。起動は`python main.py --dungeon-maker [ID]`または`python -m tool.dungeon_maker`。
UI設定・上限・色は`game/value/dungeon_maker.yml`。ダンジョン定義は`game/value/dungeons/<ID>.yml`（1ダンジョン1ファイル、付属例`sample_dungeon.yml`）。
定義は`name`・`max_floor`・`ranges`（`floors`・`pattern`・`terrain`・`textures`）で、階層範囲は1〜max_floorを隙間・重なりなしで覆う。`pattern`は`dungeon_patterns.yml`のID、`terrain`は幅・高さ・部屋数・部屋寸法・隣接確率（広がり）・通路幅・壁厚・標高候補・通路標高、`textures`は`renderer.yml`と同じ5種類（floor・corridor・wall_upper・wall_lower・stairs）の`game/`相対画像パス配列。ゲーム本体は未接続で、現状はツールの保存・プレビューのみ。

| クラス・関数 | 役割・流れ |
| --- | --- |
| `used_terrain` | 生成方式（rooms・legacy・outdoor・open・terraces・obstacles・maze）が実際に参照する地形項目を返す。パターンで固定済みの通路幅・隣接確率は除く。UIの「（未使用）」表示に使う |
| `initial_window_size` / `zoomed_window_size` | 論理画面（`window`）の縦横比を保ったウィンドウ寸法。前者は起動時にディスプレイの`window_zoom.screen_fraction`までへ縮小、後者はCtrl/Cmd+「+/-」の倍率変更（`min_scale`〜ディスプレイいっぱい） |
| `TERRAIN_LABELS` / `SLOT_LABELS` / `CHANGE_LABELS` | 地形項目・素材部位・変更箇所の日本語表示名。UIと変更箇所の一覧で共通に使う |
| `dungeon_directory` / `list_dungeons` / `texture_catalog` | 保存先、保存済みID一覧、選べる`*.sprite.png`（`texture_root`＝`assets/texture/dungeon`内のみ。asperite/除外。村用素材は選べない）を返す |
| `DungeonDocument.__init__` / `check_structure` | 定義の構造・型・上限・範囲連続性・パターン名・テクスチャ実在（`texture_root`外は拒否）を検証。不正はValueError。既定値で補わない |
| `DungeonDocument.new` / `load` | 新規（`setting.yml`のdungeon設定を初期値にする）／ファイルから読み込み |
| `DungeonDocument.world_for` / `generator_for` | 階層範囲を`setting.yml`のdungeonへ重ねた`PatternDungeonGenerator`用world設定に展開（立体迷宮は`classic`）。生成器の構築で既存の検証も通す |
| `DungeonDocument.validate` | 構造・生成範囲・固定最終階の階段を検証。保存前に必ず実行 |
| `range_for_floor` / `set_max_floor` / `split` / `merge` / `set_end` | 階層範囲の編集。常に連続性を保つ。最後の範囲の終了はmax_floor固定 |
| `set_pattern` / `adjust` / `set_section_size` / `add_section_size` / `remove_section_size` / `toggle_elevation` / `toggle_texture` / `clear_textures` | 地形・テクスチャの編集。数値は`limits`内に丸め、通路幅は奇数のまま増減、標高候補は最低1つ残す |
| `to_data` / `to_text` / `modified` | YAML化と未保存判定（保存済みテキストとの比較） |
| `DungeonDocument.changed_keys` / `changed_defaults` / `change_summary` | 保存済みの内容（`source_data`）と比べた変更箇所。範囲ごとの`terrain.width`・`textures.floor`などのキー、共通設定のキー、画面下部に出す日本語の一覧を返す。表示専用で保存内容は変えない。新規は`['新規（未保存）']` |
| `DungeonDocument.save` | 明示保存。検証→別IDの既存ファイルは拒否→読込後のディスク変更は拒否→一時ファイルから`os.replace`で置換 |
| `DungeonDocument._saved_ranges` | 保存済みデータを現在の範囲と同じ形式（共通設定を展開）にする。差分比較用 |
| `render_overview` | 標高の濃淡・階段・階層階段・壁・開始位置の全体マップを整数ピクセルで描く |
| `DungeonMaker.__init__` | UI設定・日本語フォント（`renderer.yml`の`battle.font_path`、大きさは`dungeon_maker.yml`の`font`）・画像一覧を読み、ダンジョンを開く（なければ新規）して最初のプレビューを生成。実ウィンドウ`window`を渡すと論理画面を拡大縮小して表示する |
| `DungeonMaker.view_transform` / `to_logical` / `present` | 論理画面（`window`設定の寸法）と実ウィンドウの倍率・余白、マウス位置の変換、拡大縮小して表示。部品の座標は常に論理画面のもの |
| `DungeonMaker.state_report` | 保存状態（新規・未保存・保存済み）・プレビュー状態（最新・古い・失敗）・次に押す操作・変更箇所を返す。画面下部の状態欄に使う |
| `DungeonMaker.layout_issues` | 表示中の部品が画面外・重なり・文字の見切れ（`data`指定の可変文字列は除く）を起こしていないかを調べる。レイアウトのテスト用 |
| `DungeonMaker.request_quit` | 終了してよいか。未保存の変更があれば1回目は警告だけし、同じ操作の2回目で終了 |
| `DungeonMaker.fit` / `paragraph` / `display_label` | 幅に収まらない文字の省略、文字単位の折り返し描画、変更●・未使用の表示名 |
| `DungeonMaker.regenerate` | 選択範囲の生成階または固定最終階をプレビューし、全体マップと3Dを更新する。失敗はメッセージ表示だけで画面を維持 |
| `DungeonMaker.render_view` | ゲーム共通の`DungeonRenderer`で生成階の素材・再生設定または固定マップの配置を描く。描画器を再利用しアニメ素材を更新する |
| `DungeonMaker.controls` | 描画とクリック判定に使う部品一覧。ファイル操作・階層範囲・タブ・保存/再生成の操作列と、地形・素材・再生・BGM/敵・出現・最終階の各タブを扱う。タブ内部は旧基準の座標で組み`TAB_SHIFT`だけ下げる。各部品は`tip`（ホバー時の説明）・`changed`（保存済みからの変更●）・`data`（可変文字列）を持てる |
| `edit` | 編集後にプレビューを「古い」状態にし、次に押す操作を案内する（自動再生成はしない） |
| `open_file` / `step_file` / `new_document` / `reload` / `_guard` | ファイル切替・新規・再読込。未保存の変更は同じ操作の2回目で破棄 |
| `save` | `DungeonDocument.save`を呼び結果を表示。保存は明示操作（保存ボタン・Ctrl/Cmd+S）だけ |
| `handle_event` / `_click` / `commit_id` | キー（ID入力・矢印のパン・Ctrl/Cmd+S/R）、ホイール（階層範囲・各一覧）、クリック、全体マップクリックによる表示位置移動 |
| `draw` / `text` | 左に編集部品、右に3Dプレビュー（古い・失敗は枠色と案内帯）と全体マップ・凡例、下に状態欄（保存・プレビュー・次の操作・変更箇所・メッセージ・ヒント）を描く |
| `resize_window` | Ctrl/Cmd+「+/-」でウィンドウを拡大縮小する（縦横比は論理画面のまま） |
| `run_dungeon_maker` | リサイズ可能な専用ウィンドウのループ。論理画面へ描いて拡大縮小して表示し、マウス位置を論理座標へ直す。F11で全画面、Escで終了（未保存の変更があれば2回目で終了。ID入力中・一覧表示中はその取り消し） |

### 制作ツール一覧

`tool/tool_launcher.py`。`main.py --tools`または`python -m tool.tool_launcher`で起動。`game/value/tool_launcher.yml`に画面とツールの起動関数を定義する。
`ToolLauncher.__init__`は一覧の重複を検証し、`open_window`は各ツールの終了後にpygame画面を再作成する。`rectangles`は項目領域、`handle_event`はクリック・上下キー・Enter・Escを処理し、`launch`は選択した起動関数を呼んで終了・例外時にも一覧へ戻す。`draw`は一覧と状態を描き、`run_tool_launcher`がループを管理する。

`tool/dungeon_debug.py`の`DungeonDebug`はダンジョンYAMLと階を選び、`DungeonJourney`で一階だけ生成し`DungeonRenderer`で明るく描く。`load_floor`が生成と素材適用、`change_dungeon`・`change_floor`が選択切替、`pan`が視点移動、`draw_overview`が全体図、`draw`が配置された敵・床のアイテム・敵候補・依頼中の討伐証を表示する。`handle_event`がキーとクリックを処理し、`run_dungeon_debug`がループを管理する。セーブデータは読み書きしない。画面設定は`game/value/dungeon_debug.yml`。

`DungeonRenderer.set_equipment`は武器ID・盾ID、装備中の表示状態、戦闘用スプライトのキャッシュ破棄をまとめて更新する。`game.main.main`の`create_renderer`と装備変更時はこのメソッドを呼び、描画側の内部キャッシュを直接変更しない。

`DungeonJourney`はダンジョン定義から階を生成・保持し、`floor`が階ごとの盤面・階段・素材・敵設定を返す。`enter`と`use_stair`は上下の移動先と階段を避けた到着位置を確定する。最終階の固定マップも同じ階層として扱い、1F上りは村への帰還を通知する。`game.main.main`は移動アニメーションの完了後に階を切り替え、各階の`Exploration`を保持する。`LevelStair`と`Dungeon.set_level_stair`は上り・下りを区別し、`DungeonRenderer._draw_level_stair`は対応する画像を描く。`DungeonRenderer.set_dungeon_textures`は床・通路・壁・柱の素材を本編と`DungeonMaker.render_view`に共通で反映する。`SaveData.leave_dungeon`は村への帰還時にダンジョン滞在フラグを解除する。
`floor_world`は階層の地形設定を生成器の設定へ展開し、本編と`DungeonDocument.world_for`で共用する。`DungeonDocument._check_floor_content`は階層共通・個別のBGMと敵IDを検証する。`Exploration._try_respawn`は階層の敵リストから増援を選ぶ。
`resolve_floor_range`はダンジョン共通の地形・素材設定に階層範囲の指定を重ね、本編とダンジョンメーカーで共用する。`DungeonDocument.to_data`は地形・素材の共通値との差分を保存し、BGM・敵・再生方式の明示指定は維持する。`PortalTravel.enter_dungeon`・`leave_dungeon`は階層内から別のダンジョンへ入ったとき、元の階層・探索状態・入口の帰還位置を積み重ねて復元する。`build_fixed_map`と`VillageEditor._place_portal`はポータルの`destination_dungeon`を扱う。
`build_fixed_map`は固定マップの`level_stairs`から通行可能な階層階段を設置する（任意の`size`は省略で従来の1マス、指定時は`position`を左上とするsize×size。`tutorial_gateway.yml`の上りは`size: 1`）。`DungeonJourney._build_fixed`は上り階段の全マスとポータルを読み取る。

階層移動階段の大きさ: 探索階の上り・下りは`setting.yml`の`dungeon.generation.level_stair.size`（現在1）で管理する。`DungeonJourney._choose_stairs`は同標高の平らなsize×size範囲のうち、始点を含まず、範囲を階段にしても残りの床へ階段を踏まずに到達でき、外に隣接する床がある場所だけを上り・下りに選ぶ（下りは上りから遠い順に調べ、離れた配置→重ならない配置の順で採用）。`DungeonJourney._walk`が階段を避けた到達判定、`_stair_cells`・`stair_cells`が種類ごとの全マスを返す。`JourneyFloor.stairs`は全マスを登録し、どのマスを踏んでも移動する。到着先は`_nearest_safe_cell`が階段の全マスから最寄りの安全な床を探し、階段の上には出さない。敵・アイテムの初期配置は階段マスと周囲を除外する。階段形式の指定がない別方式の生成器（descent・legacy）は従来どおり1マス。生成した地形に候補が無い場合は`StairSpaceError`を出し、`_build_generated`が`layout_attempts`を上限に区画配置から作り直す（初回は従来のseed、再試行は`seed + 階層 + 試行番号×1000033`で、seed指定時も再現可能。seed未指定は毎回乱数）。上限まで置けなければ`StairSpaceError`で終了し、`level_stair.size`・`layout_attempts`の不正や固定階の不正は再試行せずエラーにする。`DungeonRenderer.draw`は階段の左上マスが探索範囲外でも画像が画面に掛かる階段を1回だけ描く（奥行きは従来の`_level_stair_depth`）。`VillageEditor._place_portal`・`_erase_portal_at`はポータル欄から階層階段の設置・削除を扱い、複数マス階段は`_level_stair_cells`が返す全マスのどれを指しても階段全体を対象にする（`_paint_ground`・`_erase_area`の範囲指定も同様）。平面図にも表示する。
`TexturePalette`は生成地形ごとに`texture_playback`の`first`（1枚目）または`animate`（時間で再生）を使う。`DungeonRenderer.set_dungeon_textures`は階層範囲の設定で共通値を上書きし、`DungeonDocument._check_floor_content`もその値を検証する。固定マップの指定済みコマやOverlayの再生は従来どおり扱う。
`DungeonDocument.set_default_content`・`set_default_playback`は共通値を編集しつつ階層ごとの明示指定を維持する。`set_bgm`・`toggle_enemy`・`set_playback`・`inherit`は選択範囲の上書きと継承を管理する。`check_fixed_map`・`fixed_map_catalog`は固定最終階に使えるマップを検証・列挙し、`set_fixed_map`で選択する。
`BattleSession._enemy_decisions`は探索中の各`BattleActor.player_detected`を敵ごとの感知距離と見失い距離で更新する。`choose_enemy_action`は追跡中、見失い距離を探索範囲として経路を探す。`resolve_enemies`は両距離を検証し、`Exploration`は消去距離との整合を確認する。
`validate_spawn_settings`は階層の初期数・上限・再出現・重みを検証する。`DungeonJourney._build_generated`は初期の敵を重みに従って抽選し、`Exploration._try_respawn`も同じ重みを使う。`resolve_floor_range`は共通と階層別の`spawn`・敵ごとの重みを合成する。`DungeonDocument`の`merged_spawn`・`set_spawn`・`set_spawn_weight`は共通／階層別の出現設定を管理し、`DungeonMaker._spawn_controls`で編集する。

`SaveData._check_equipment`は新旧の保存形式で共通する装備情報の検証を担当し、`load_equipment`と`load_player_state`の両方から使う。`DungeonRenderer.draw`は階層階段配列を描画開始時に一度取得し、各床マスで再コピーしない。

`BattleAction.windup_ms`は構えと溜めの合計、`strike_end_ms`は残心開始までの合計を返す。`BattleSession._clear_dash_input`はダッシュ攻撃用のタップと弱攻撃予約をまとめて解除し、反応・ダッシュ成立・攻撃開始・入力取消・予約完了から呼ぶ。

`MoveAnimation.matches_terrain`は移動両端の座標・高さが現在のダンジョンと一致するか検証し、`DungeonRenderer.draw`はその結果を半マス段差の描画復元に使う。移動アニメーションの内部座標を描画側で直接参照しない。

`BattleActorFactory`は戦闘参加者の設定検証と構築を担当する。`BattleSession._create_actor`→`BattleActorFactory.create`→`build_attacks`の順で、主人公のchargedは`_resolve_charged`で溜め時間を確定し、敵は`validate_enemy_profile`で行動・攻撃・フェイント設定を検証する。生成済みの参加者の行動と時間管理は引き続き`BattleSession`が担当する。

`DungeonRenderer._player_effect_position`は主人公の描画位置に回避・後退・被弾の効果を順に適用し、`draw`から呼ばれる。カメラ位置は効果適用前の移動位置を使う。

戦闘進行の分割: `BattleSession.press_space`は後退予約を`_schedule_backstep`、攻撃への反応を`_react_to_threat`へ委譲する。`_resolve_hits`は`_collect_hit_candidates`で候補と回避を処理し、`_build_hit_results`で命中・ダメージを確定し、優先順を解決してから`_apply_hits`を呼ぶ。`_apply_hits`は`_apply_hit`で各命中を記録し、最後に`_register_defeats`で敵を盤面から除く。`_next_event`は`_actor_event_times`からキャラごとの次の時刻を集める。乱数とイベントの処理順は維持する。

`equipment.yml`の`woman_pilgrim_armor`は女性用巡礼服のbodyとshoulderを前後それぞれ指定する。`CharacterAppearance.sprite_parts`が装備の画像パスを`outfit_sources`に渡し、`PlayerSprites._compose_layered_frame`が肩を指定の描画順で重ねる。各素材は追加されたAseprite原稿の1コマ目からキャンバス座標を維持して書き出す。

女性用の服と肩のパターン2・3は前後を別素材として保持し、`equipment.yml` の服と `character_appearance.yml` の肩から個別に選べる。`CharacterAppearance.sprite_parts` は個別に選ばれた肩を装備付属の肩より優先する。


キャラクターメーカーの男女切り替え: `character_appearance.yml`の`gender_defaults`は性別ごとの素材フォルダ、初期服と肩候補を定める。`CharacterAppearance.__init__`は性別ごとの前後に共通する髪と前面の目を列挙し、`resolve`は保存済みの`gender`に対応する候補を解決する。旧セーブに性別がない場合は`default_gender`を使う。`sprite_parts`は選択した性別のフォルダと装備画像を合成側へ渡す。`CharacterMaker._select`はMan/Womanで選択を切り替え、`_fields`は性別に対応する髪・目・肩の候補を表示する。`SaveData._check_character`は性別を含む外見を受け入れる。女性の前後素材は各Asepriteのキャンバス座標を保持し、歩行・攻撃の部位フォルダへ配置する。

`equipment.yml` の各装備は `gender` を指定し、`CharacterAppearance.__init__` はその性別の素材フォルダに画像があることを検証する。`CharacterMaker._fields` は選んだ性別の装備だけを表示し、`resolve` は異なる性別の保存済み装備をその性別の初期装備へ戻す。

NPCの会話距離: `NpcActivity.__init__`は`npcs.yml`の`movement.interaction_distance_tiles`（共通）と各NPCの`interaction_distance_tiles`（個別）を検証する。`interact`は近い距離・正面方向を優先して直線上を確認し、段差のある床とマップの`conversation_pass_through`に指定された壁マスを越える。間にいるキャラクター、通常の壁、空白、建物やオブジェクトは遮る。`build_fixed_map`は会話を通す壁マスを検証し`Dungeon.conversation_pass_through`に登録する。移動の当たり判定は変更しない。ギルド受付嬢はカウンター越しの2マス、共通値は1マス。

ギルド依頼: `GuildRequests` は `guild.yml` の納品・討伐候補と必要数の範囲、`enemies.yml` または `items.yml` の単価から依頼を作る。同時受注は1件で、`PlayerState.active_quest` に対象・必要数・確定報酬を保存する。`GuildMenu` は通常メニューと同じ表示設定とキーで受注・報告・キャンセルを扱い、変更後の保存に失敗した場合は状態を戻す。`BattleSession._register_defeats` は、受注中が通常の討伐依頼または昇格試験（どちらも `type: hunt`）で、倒した敵のID（`Exploration._enemy_spawn` が戦闘プロファイルの `enemy_id` に入れる）が依頼の `target` と一致する時だけ、その敵の `guild_proof_item` を落とす候補にする。判定は `BattleSession._guild_proof_shortfall` が `guild.proof_quest_shortfall` で行い、必要数から「所持品＋現在と戻れる親ダンジョンの探索済み全階の未回収＋配置待ち」を引いた不足分が正の時だけ追加する。探索済み階の一覧は `game.main.main` の `floor_battles()`（現在の `journey_explorations` と `PortalTravel.dungeon_returns` の親ダンジョンの戦闘）を `Exploration(floor_battles=...)` 経由で `BattleSession.floor_battles` に渡し、各戦闘を重複なく1回ずつ数える。配置待ちは `(位置, 証, 敵ID, 受注した依頼)` で持ち、受注した依頼が現在の `active_quest` と同一のものだけ数えるので、キャンセル後の再受注で古い保留が混ざらない。同時撃破・階移動・再訪でも過剰に出ない。依頼なし・納品依頼・無関係な敵・必要数到達後は出さない。`_place_guild_drops` は倒した位置か近くの空き床へ置き、空きがなければ保留する。保留は自分自身を除いて不足分を再確認し、キャンセル・報告・再受注・必要数到達で不要になったものは破棄する。保留は倒した階の `BattleSession` が持ち続け、その階へ戻った時に置く。戻れる親ダンジョンの証は子ダンジョンでも数え、破棄したダンジョンの証は数えず、行方不明の証で不足が隠れない。証と納品物は既存の `ItemEvent` と持ち物で管理し、報告時に必要数を消費して報酬を渡す。`SaveData.save_player_state` は受注状態も保持し、`game.main.main` は依頼中にダンジョンから固定マップへ戻った際に進捗を保存する。受付嬢との接触時は `game.main.main` が挨拶後にギルドメニューを開く。

`NpcSequence.start` は `npcs.yml` の `sequence` を検証し、`next_step` は `dialogue`、`choices`、登録済み `method` を順番に返す。`game.main._advance_npc_sequence` は会話・選択肢またはメニューを開始し、会話終了・メニュー終了後に次の要素へ進める。`NpcEvent.execute` は選択肢の `method`（旧形式の `event` も可）から宿泊などの処理を呼ぶ。未知のメソッドは実行せずエラーにする。従来の `dialogue` と `choices` 形式も引き続き扱う。

`GuildRequests.refresh_offers` は各依頼の `reward_multiplier` を基本単価と必要数に掛け、端数を切り捨てて報酬を確定する。倍率は0以上の有限数とし、受注済み依頼には保存済み報酬を使う。

`guild.yml` の `templates` に通常・緊急などのラベルと倍率を定義し、各依頼は `template` で選ぶ。依頼個別の `reward_multiplier` があればテンプレートの倍率より優先する。`GuildMenu.draw` は依頼枠のラベルを表示し、旧セーブのラベルなし依頼も扱う。

ギルドランクとGP: `PlayerState.guild_rank`（`guild.yml` の `ranks` のどれか、初期は `initial_rank`＝F）と `guild_points`（累積GP）を持つ。`enemies.yml` の `guild_points`（討伐1体）と `items.yml` の `guild_points`（納品1個）を基本値とし、`GuildRequests.refresh_offers` が基本値×必要数×`points_multiplier`（依頼個別、省略時はテンプレートの倍率、端数切り捨て）を `guild_points` として依頼に確定する。受注済みの依頼には保存された値を使う。`GuildRequests.quest_points` は `guild_points` を持たない旧セーブの依頼だけ、現在の基本値・必要数・保存済み `template` の倍率（テンプレートがなければ1倍）から算出し、対象の定義がなければ0とする。`GuildRequests.report` は報酬ゴールドと同時に `guild_points` を加算する。`GuildMenu._apply` はゴールドとGP・ランクを含めて保存し、失敗時は一緒に戻す。`GuildMenu.draw` は現在のランク・GPと各依頼のGPを表示する。`SaveData.save_player_state` はランクとGPを `player_state` に保存し、`load_player_state` は存在する場合のみ検証する（旧セーブはキーなしで初期値を使う）。昇格は次の「昇格試験」で行い、GPだけでは自動昇格しない。

依頼の進捗表示: `guild.quest_progress` が受注中の依頼の進捗（kind=hunt/delivery/promotion、持ち物の所持数、必要数、達成）を返す共通判定で、討伐依頼・昇格試験は拾って持ち物に入った討伐の証、納品依頼は所持品の数で数える（落ちて未回収の証は数えない）。`GuildRequests.report` と `GuildMenu.draw` と通常メニューが同じ関数を使い、判定差を作らない。通常 `Menu` は `menu.yml` の項目「依頼」（`content: quest_status`）で `Menu._draw_quest_status` を呼び、依頼名（ラベル・種類）・対象・進捗（証／品の所持数 / 必要数）・状態（進行中／達成・受付へ報告）を `active_quest` と持ち物から描画ごとに読むため、受注・報告・キャンセル直後に反映される。受注なしは「受注中の依頼はありません」を表示する。文言・種類名は `menu.yml` の `quest_status` で管理し、旧セーブの依頼（ラベルなし・納品型の昇格試験）も扱う。保存や選択操作は変更しない。

昇格試験: `guild.yml` の `ranks` は `[F, E, D, C, B, A, S, SS]`（Fで開始、SSは定義のみ）。`promotion` は全ランクをキーに、昇格先ごとの累計GP条件 `required_points`（F=2000〜S=128000、初期Fは昇格先にならず2000GPなしで開始）と暫定の試験内容 `exam`（`label`・討伐する敵ID `enemy`・`quantity`・`reward_gold`。現在は全ランク共通でフグー3体、報酬100G。証は敵の `guild_proof_item` を参照し、通常の討伐依頼と同じ扱い）を持つ。`required_points` と `exam` が両方 `null` のランク（SS）へは昇格できない。GPは消費しない。`GuildRequests._promotion_rules` が設定全体（キー・型・存在する品・数・不整合）を検証して返し、`GuildRequests.__init__` が起動時に呼ぶ。`GuildRequests.promotion_status` は現在ランクの次ランクへの条件・現在GP・試験・受験可否（GP≥条件）を返し、最上位や未定ならtargetなし。`GuildRequests.accept_promotion` は条件達成時のみ、通常依頼と同じ `active_quest`（1件枠）へ討伐型（`type: hunt`、`target` は試験の敵ID、`item` は敵の `guild_proof_item`）の依頼（`guild_points: 0`、`promotion: {from, to}` で判別）を作る。旧セーブの受注済み昇格試験（`type: delivery`・証の納品型）は `guild.migrate_legacy_promotion` が読み込み時（`game.main.main` と `GuildRequests.__init__`）にその場で討伐型へ変換する（敵は試験の敵、なければ同じ証を持つ最初の敵。決められなければ納品型のまま所持品だけで報告でき、証は落ちない）。変換結果は次回のセーブで保存され、実セーブは読み込みだけでは書き換えない。`GuildRequests.report` は通常どおり品の消費・ゴールドを処理し、`promotion` があれば現在ランクが `from`・GPが条件以上かを確認した上で `guild_rank` を `to` の1ランクだけ上げる（複数ランク分のGPがあっても1回の試験で1ランク。次の試験は再度受注）。確認に失敗した場合は何も変更しない。`GuildRequests._validate_quest` は `promotion` の形式（隣り合うランク・納品型）も検証し、`promotion` のない既存・旧セーブの依頼はそのまま扱う。`GuildMenu` は4項目目「昇格試験」で `GuildRequests.promotion_status` の条件・GP・試験内容を表示し、決定で `accept_promotion` を実行する。受注・報告・キャンセルは `GuildMenu._apply` がランク・GP・ゴールド・持ち物・依頼を一括保存し、失敗時はすべて元へ戻す。昇格条件の通知: `GuildRequests.report` は通常依頼の報告で累計GPが初めて次ランクの条件に届いた時（報告前は未達、報告後に達成）だけ、達成メッセージの後ろに改行して「累計GPが○○に達しました！受付の「昇格試験」でX→Yランクの昇格試験を受けられます」を付ける。既に条件を満たしている状態や試験の報告では付けず、自動昇格もしない。`GuildMenu.draw` は `message` の改行と右ペイン幅で折り返し、下端から上へ積んで表示する。セーブ失敗時は `_apply` が状態を戻して「セーブできませんでした」だけを表示するため、案内は出ない。

階層ランク: ダンジョンYAMLの `defaults.weapon_rank`（`guild.yml` の `ranks` のどれか）を共通値とし、`ranges` 各要素の `weapon_rank` があれば階層単位で優先する（`resolve_floor_range` が継承を解決）。将来の武器生成用で、現在は参照だけを提供し、武器生成や立入制限には使わない。`DungeonJourney._check_ranges` が解決後の値を検証し、`DungeonJourney.weapon_rank(floor)` が固定階を含む指定階のランクを返す。`DungeonDocument.check_structure` も同じ検証を行い、defaultsにも範囲にも無ければエラーにする。新規ダンジョンの共通値は `dungeon_maker.yml` の `defaults.weapon_rank`。ダンジョンメーカーはContentタブの「Weapon rank」で共通値（Shared defaults）と階層ごとの上書き（Selected floors。inheritで共通値へ戻す）を編集でき（`DungeonDocument.set_weapon_rank`・`set_default_content('weapon_rank', …)`、UIは `_set_weapon_rank`）、保存時も範囲の明示値だけを `ranges` に残す。敵の指定方式は変更しない。

出現ランク範囲: `weapons.yml` と `items.yml` の各定義は `min_rank`・`max_rank`（`guild.yml` の `ranks` の順序で両端を含む。現在の値は暫定）を必須で持つ。`game/system/gameplay/rank_candidates.py` が共通処理で、`rank_index` がランクの位置（未知・文字列以外はエラー）、`rank_range` が1定義の型・不足・未知ランク・逆転（min が max より上）の検証、`candidates_for_rank` が階層ランクに合う定義IDを定義ファイル順で返す（不正な定義が1つでもあればエラー）。`weapon_candidates`・`item_candidates` はそれぞれ `weapons.yml`・`items.yml` に対する呼び出し口。武器の生成機構は未実装で、武器は候補の選択までを提供し、生成・配置には使わない。道具は固定データで性能を自動生成しない。`items.yml` の各道具は通常ランダム配置の対象かを示す `random_spawn`（bool必須、不足・型違いはエラー）を持ち、現在は回復ポーション・魔力回復薬が `true`、討伐の証 `fuguu_proof` が `false`。内部の `_random_spawn_flags` が全道具の値を検証し、`_random_candidates` がランク範囲内かつ `true` の道具IDを返す。`item_candidates` と `filter_items_for_rank` は `_random_candidates` を使うため `false` の道具は返さず、取り除く。討伐報酬（`guild_proof_item`）・固定マップの明示配置はこのフラグを参照しない。`filter_items_for_rank` は `DungeonJourney._build_generated` が `setting.yml` の `dungeon.items` から展開した通常アイテムの初期配置リストに適用し、階層の `weapon_rank` の範囲外または `random_spawn: false` のアイテムを数を保ったまま取り除く（除外時は `warn1`）。敵のドロップ証・イベント・固定マップの配置は対象外。セーブデータは変更しない。

アイテムの `items.yml` の `price` は基準価格で、NPCの `npcs.yml` の `trade.buy_price_multiplier` はNPCによる買い取り倍率、`sell_price_multiplier` は主人公への販売倍率を表す。`GuildRequests.refresh_offers` は納品依頼に基準価格・受付嬢の買い取り倍率・必要数・依頼倍率を掛けて報酬を決める。討伐依頼には引き続き敵の `guild_reward_gold` と依頼倍率を使う。売買の操作は未実装。

敵の共通出現距離は `game/value/enemy_common.yml`、出現する敵と数・重みはダンジョンYAMLの階層設定で管理する。`spawn.build_encounter` は両者と敵カタログを検証して探索用の設定を組み立てる。敵の感知距離・見失う距離は `enemies.yml` の共通・種族・個体設定で指定する。

`DungeonMaker.show_file_picker` は保存済みYAMLを再検索して一覧表示し、`choose_file` は未保存編集の確認後に `open_file` で選択したダンジョンを開く。`file_picker_controls`・`scroll_files`・`close_file_picker`・`_draw_file_picker` が一覧の操作と描画を担う。

`TexturePalette.draw` は `repeat` で投影面内の素材の横・縦の繰り返し回数を指定できる。`DungeonRenderer._draw_wall_face` は `renderer.yml` の `wall_texture_repeat` を壁面に適用し、生成ダンジョンと固定マップで共通に使う。

`BattleReactionOperate` は戦闘中の攻撃・回避・被弾・ステップによる操作制限中も方向キーの押下と解放を記録する。`held_direction` は制限中とShift中には移動を返さず、制限解除後に押し続けた方向へ移動を再開する。メニューやフォーカス喪失では押下状態を破棄する。本編と戦闘試遊は同じ入力処理を使う。

`BattleSession.dodge_recovery_pending` はドッジ後の硬直を判定する。硬直中は攻撃・移動を受け付けず、`press_guard` で回避可能な別の攻撃がある場合に次のドッジを開始する。`press_attack` のカウンターは主人公の正面の敵だけを対象とする。本編と戦闘試遊は同じ戦闘ロジックを使う。

`BattleSession.press_guard` は Shift 押下時刻を記録し、`combat.yml` の `guard.dodge_input_interval_ms` 以上空いた押下だけでドッジを判定する。間隔内の押下も次の起点になる。防御の自動復帰（`allow_dodge=False`）は時刻を更新しない。

攻撃・回避の調整: `SwordTuner` はセーブ済み主人公の外見と武器・盾を読み、Actionで一連の通常／溜め攻撃、Swordで姿勢、Swingで振りパターン、Slashで剣跡、Evadeで防御・ドッジをプレビュー・編集する。再生・停止・コマ送りと4方向の切り替えに対応し、変更を `renderer.yml`・`player.yml`・`weapon_actions.yml` の該当設定へ保存する。`BattlePlayerSprite.draw` は描画専用の乱数で攻撃ごとに振りを1種類選び、その攻撃中は固定する。`OneHandedSwordAction._weapon_pose` は腕と剣を補間し、`SlashEffect.draw` は振り中の手元と剣先の軌道に沿う。`EvadeEffect.draw` は lines・afterimage・none を共通描画し、残像はスプライトの背後に重ねる。`BattleSession` のドッジ判定時間は `combat.yml` の `dodge_peak_delay_ms`・`dodge_return_ms` で管理し、エフェクト時間の変更から独立する。

`SwordTuner._swing_controls` は開始・中間・終了のいずれか1姿勢だけを選び、剣と腕の2つの角度を表示する。`OneHandedSwordAction._weapon_angles` は本編とツール共通の角度を計算し、`SwordTuner._swing_angle` は選択方向の画面上の向きから保存用補正へ変換する。Preview swingで連続再生し、Next: Slashで同じ動きの剣跡を調整する。振りパターンの補正は全方向で共通。

振りの回転方向: `OneHandedSwordAction._weapon_angles` は基準と補正を合成した開始・中間・終点の実角度を求め、`_swing_angle` でそれらを順に補間する。各振りパターンの `sword_rotation`・`arm_rotation` は向きごとに自動・時計回り・反時計回りを指定し、剣跡も同じ角度を使う。`SwordTuner` は選択中の向きについて両方を編集・保存する。

振り順の選択: `SwingPatternSelector.next_index` は `swing_selection` が `sequence` なら設定順、`shuffle` なら全パターンを一巡するまで重複させず、巡の境目でも同じ振りを連続させない。`select_for` は同じ攻撃の描画中は選択を維持する。`BattlePlayerSprite.draw` は実際の斬撃表示時に選び、短押し判定中など見えない仮の動作では消費しない。`DungeonRenderer` は装備変更によるスプライト再生成時も選択状態を引き継ぐ。`SwordTuner` は同じ選択器をプレビューに使い、武器種ごとの出順を `weapon_actions.yml` に保存する。

攻撃時の踏み込み: `DungeonRenderer._player_effect_position` と戦闘Tryの `BattleRenderer._actor_position` は共通の `AttackStepAction.position` で斬撃時に主人公を前へ出し、残心で戻す。アクション調整画面の `SwordTuner.draw` も同じ処理をプレビューする。距離は `renderer.yml` の `battle.attack_step_tiles` で指定し、論理座標や射程は変えない。

回転の切り替え: 各 `swing_variants` の `motion` は `rotate` または `fixed` を指定する。`OneHandedSwordAction._weapon_angles` は `fixed` では剣と腕の角度を開始時の角度に固定する。`SwordTuner` はパターンごとに回転の有無を切り替え、固定角度を編集・保存する。

突きエフェクト: `ThrustEffect.draw` は剣先と角度から三角形の光を描き、時間とともに縮めて消す。`OneHandedSwordAction.draw` は各 `swing_variants` の `effect` で既存の剣跡か突きを選び、装備の持ち手補正と刃の長さから剣先を求める。`renderer.yml` の `thrust_effect` で表示の有無、長さ、幅、時間、色を管理する。`SwordTuner` の軌跡画面は振りパターンごとにエフェクトを切り替え、共通の描画設定を編集する。効果は攻撃フェーズ中だけ表示する。

魔法: `BattleReactionOperate.track` は `operate.yml` の `magic_next` で `magic_next`、Shift＋攻撃キーで `magic_cast` を返し、通常攻撃の押下・解放と区別する。`MagicSystem` は `magic.yml` の順序・効果・最大使用回数を読み、`select_next` で選択し、`cast` で吹き飛ばし・障壁・回復・レミーラ・火炎の動作を開始する。火炎は敵がいなくても発動して回数を消費し、吹き飛ばしの対象なしなど発動失敗時は回数を消費しない。`Exploration` は敵の有無に関係なく `MagicSystem` を持ち、障壁をプレイヤー・敵・NPCの移動、敵の攻撃経路と増援位置から除外する。`step` は障壁と照明の時間を進める。火炎の命中と撃破は `BattleSession._apply_hits` を使う。`PlayerState` は選択と残数を保持し、`restore_magic_uses` と `ItemEvent.use_magic_recovery` で回復薬を処理する。`SaveData.load_magic` / `save_magic` は残数と選択を保存・復元し、回復時のHPと薬の所持数も更新する。`MagicEffect` は共通エフェクトを描き、`MagicUI` は探索と戦闘Tryに選択・残数・障壁・照明を描画する。`setting.yml` の `peaceful_maps` では `game.main` が魔法を禁止し、装備データを保持したまま武器画像をしまう。戦闘Tryはゲームのセーブを変更しない。

`load_magic_config` は魔法の順序・名前・残数上限と、距離・時間・威力・回復量を検証する。`PlayerState` と `MagicSystem` は同じ検証済み設定を使う。

魔法の動作: `MagicSystem.sync_equipment` は杖枠の装備に応じて `weapon_actions.yml` の魔法時間を適用し、杖なしでは `magic.yml` の基本時間を使う。`MagicSystem.cast` は選択・向きとその段階時間を固定して構えを開始する。`phase` は構え・ため・攻撃・残心を返し、`advance` は戦闘と魔法の時刻を境界ごとに進める。攻撃開始時に対象を再検証し、効果・エフェクト・残数消費を一度だけ確定する。発動前の被弾や死亡で中断した場合は消費しない。`effect_serial` と `resolution_serial` は本編へ発動・中断を通知し、発動時に `SaveData.save_magic` を呼ぶ。`cancel` は階段・ポータル遷移時に未完了動作を解除し、`set_phase_override` は武器種ごとの段階時間を検証して設定する。`BattlePlayerSprite.draw` は既存の4段階の主人公ポーズを魔法にも使い、武器の剣跡を表示しない。探索と戦闘Tryで同じ処理を使う。

火炎の範囲: `MagicSystem._fire_area` は主人公の前方を `magic.yml` の `range_tiles` × `width_tiles` で走査し、各列を壁・高低差・障壁などで遮る。`MagicSystem.cast` は範囲内の敵へ主人公の攻撃力を基準に `damage_percent` を適用し、既存の防御・撃破処理を使う。命中マスを含む描画対象は `last_effect.cells` に保持する。`FireExplosionEffect.draw` は `renderer.yml` の `battle.magic_effects.fire_explosion` に従い、`MagicUI` が探索と戦闘Tryの各マスに共通描画する。

武器種: `BattleActorFactory.build_attacks` は `weapons.yml` の `weapon_type` に対応する `weapon_types.yml` から構え・残心倍率と弱／溜め攻撃の射程を適用する。`BattleSession._weapon_distance_damage` は攻撃者と対象のマス距離に対応するダメージ割合を、通常命中とカウンターに適用する。`BattleSession.sync_weapon` は装備変更時に進行中の攻撃を解除してから攻撃仕様を更新し、`Exploration.step` は保存済み階層への再訪時にも同期する。戦闘Tryは保存された装備で戦闘仕様と画像を選ぶ。`BattlePlayerSprite` は `weapon_actions.yml` の武器種ごとの `attack.swing_variants` と `swing_selection` を使う。装備なしは `renderer.yml` の基準設定を使う。`weapon_blade_scale` と `OneHandedSwordAction` は武器の `blade_length_scale` を画像・剣先エフェクト・描画領域に反映する。

武器種別の魔法姿勢: `BattlePlayerSprite` は装備の武器種に対応する `weapon_actions.yml` の4段階の姿勢補正を `OneHandedSwordAction.draw` に渡す。通常斬撃の振り補正は魔法へ混ぜない。`SwordTuner` の魔法タブは武器種と段階を選び、武器・腕の角度、沈み、傾き、時間を編集・通し再生し、同じ設定ファイルへ保存する。杖変更時は本編・戦闘Tryの魔法時間と描画を同期し、詠唱中の場合は中断する。

武器種別の通常攻撃: `weapons.yml` の `weapon_type` から `weapon_actions.yml` の同名の `attack` を選ぶ。`SwordTuner` の動作・振り・軌跡タブは武器種を切り替え、それぞれの振りの開始・中間・終点、回転、エフェクト種別、選択順を編集・再生・保存する。`SwingPatternSelector` は同じ武器種での描画再生成時だけ選択状態を引き継ぎ、別の武器種への持ち替え時は選び直す。

先端光: `TipGlowEffect.draw` は武器先端に発光を描き、`renderer.yml` の `tip_glow` で色・半径・表示時間を管理する。`OneHandedSwordAction.draw` は通常攻撃の振りの `effect` が `glow` のときに描く。魔法は `MagicSystem.cast_effect_elapsed_ms` で発動成功からの経過時間を取得し、`BattlePlayerSprite.draw` が武器種の `magic.tip_glow_enabled` に従い攻撃・残心中に同じ描画を使う。`SwordTuner` は軌跡タブで剣跡・突き・先端光を選び共通設定を編集し、魔法タブで武器種別に先端光を切り替える。

杖の独立装備: `PlayerState.equip` は武器・盾と独立した `staff_id` を管理し、`Menu` は装備画面の杖枠に杖だけを表示する。`SaveData.load_equipment` は旧セーブで武器枠に入っている杖を読み込み時に杖枠へ移し、`save_equipment` と `save_player_state` は3枠を保存する。`DungeonRenderer.set_equipment` と `BattleRenderer` は通常武器と杖を `BattlePlayerSprite` に渡し、魔法中だけ杖の `OneHandedSwordAction` を表示する。杖がない場合も魔法は使え、魔法中は素手で表示する。

武器パーツの下書き: `tool/weapon_parts_sketch.py`は刀身・鍔・柄を各10パターン、基準画像（34×17px）上で`PartCanvas`に描き、4倍に拡大して`game/assets/equipment/aseprite/sword.aseprite`へ書き出す。刀身・鍔・柄を別レイヤー（柄が最前面）、1パターンを1フレームとし、フレームごとのタグに3つのパターン名を付け、持ち手と刀身の中心線を示す`Guide (hide before export)`レイヤーを持つ。`render_part`は種別ごとの画像を返し、`export_parts`はAseprite CLIのLuaスクリプトで書き出す。`contact_sheet`は組み合わせの確認用に3枚を重ねる。色・パターン数・寸法は`game/value/weapon_parts.yml`に置く。下書きは手直し前提で、ゲームの描画には使わない。

`tool/weapon_parts_preview.py`は`sword.aseprite`の刀身・鍔・柄の各10パターンを切り替えて確認するツール。`PartsLibrary.load`がAsepriteのCLIでレイヤー別・フレーム別にPNGを書き出して読み込み（タグ名「NN 刀身・鍔・柄」からパターン名を取得）、`changed`でファイルの更新時刻を比べる。`WeaponPartsPreview`は列のクリック・キーでパターンを選び、`composite`で重ねた画像を拡大・実寸表示する。`poll`が保存を検知して自動で`reload`し、「読み込み」ボタン（R）でも再読み込みできる。設定は`weapon_parts.yml`の`preview`。
`WeaponPartsPreview`は選択中の組み合わせをPNGにして`OneHandedSwordAction`へ持たせ（`rebuild_action`、刃長は`blade_length_4x`で4倍絵から算出）、`draw_hand`で向き・姿勢（待機〜振り）別に実ゲームと同じ描画を表示する。
発光オーバーレイ: `weapon_parts.yml`の`overlays`（`mask`は刀身全体`blade`か`発光`レイヤー`glow`）を`WeaponPartsPreview.lit_surface`が既存の絵へ重ねる。マスク内を発光色へ寄せる乗算＋弱い加算で色付けし、`halo`が真なら縮小・拡大でぼかした後光を加算合成する。強さは`pulse`で明滅させ、手持ち表示（`rebuild_action`）には最大強度の色付けを焼き込む。`tool/weapon_parts_sketch.py`の`glow_draft`は刀身の中心線を発光マスクの下書きとして作り、`export_parts`が「発光」レイヤーへ書き出す。
武器種の切り替え: `weapon_parts.yml`の`weapon_types`（剣・槍・斧棍棒・杖・短剣）が、武器種ごとのスプライト名・パーツ名・使う色セット・見本の武器（`reference_weapon`）を持つ。パーツのスロットは共通で、`blade`=先端側、`guard`=中間（柄・軸）、`hilt`=根元側の順に重ねる。`tool/weapon_parts_patterns.py`が槍・斧棍棒・杖の各10パターン（先端・柄/軸・石突）を描き、短剣の刀身は`weapon_parts_sketch.py`の`dagger_blade_patterns`、鍔と柄は剣と共通。`PartsLibrary(config, weapon)`は武器種ごとの.asepriteを読み込み、`WeaponPartsPreview.set_weapon`が選択と色を武器種ごとに覚えて切り替える。手持ち表示は見本の武器（斧棍棒は`training_axe`）の戦闘設定を引き継ぎ、刃長の倍率だけ4倍絵から求める。`python -m tool.weapon_parts_sketch`は、まだ無い武器種の原稿だけを書き出す（手直し済みの原稿は上書きしない）。

### 複数コマ素材の使い方（生成ダンジョン）
`TexturePalette`は生成地形（床・通路・壁上段・壁下段・階段）の素材が複数コマのとき、`texture_playback`のモード（`TEXTURE_PLAYBACK_MODES`）でコマを選ぶ。`first`=1コマ目を固定、`animate`=時間で順に切替、`random`=マスごとに抽選して固定、`alternate`=マスごとに交互（2コマなら市松）。`random`は村の配置と同じ`renderer.yml`の`texture_frame_choice`（コマ数ごとの重み。`validate_frame_choice`を村エディタと共用）で、マス座標から決まる値を選ぶ。マス座標は`TextureCell`（値は従来どおりx+yで、座標`cell`を持つ）で`DungeonRenderer`の床・壁・階段の描画から渡す。柱は共通の1本なので`first`・`animate`のみ（`PILLAR_PLAYBACK_MODES`）。ダンジョンメーカーの「再生」タブで床・通路・壁・階段ごとに継承／固定／アニメ／ランダム／交互を選べる。`refresh_texture_sources`は素材フォルダ（`texture_root`）の`asperite/`にあるAseprite原稿を`.sprite.png`へ書き出し（既存の`export_texture_sprites`）、メーカーの起動時と「再読込」で素材一覧へ取り込む。

### 壁の土台の素材と床の区切り線（生成ダンジョン）
`TexturePalette.KINDS`に`wall_base`を追加した。壁の足元から基準地面まで伸びる土台の面（`DungeonRenderer._draw_wall_face`の支持面）に素材を貼る。高い床の側面（崖）は従来どおり床・通路の素材で、`wall_base`とは別指定。`wall_base`は任意の指定で、空なら従来の壁色の単色。ダンジョンメーカーの素材・再生タブに「壁の下」として並ぶ。生成ダンジョンの床の区切り線は`dungeon_patterns.yml`の`show_floor_grid`（現在false）で消し、`PatternDungeonGenerator.generate`が`Dungeon.show_floor_grid`へ反映する。固定マップと村は各マップのYAMLの指定を使う。

### 暗闇の視界・発見の記録・ミニマップ
- `game/value/light.yml`（視界）と`minimap.yml`（ミニマップ）で調整する。主人公から`full_radius`まで完全に見え、`dim_radius`まで薄暗く、その先は暗闇。境目は`blend_tiles`でなだらかにつなぐ。距離はマス数で、`vertical_ratio`が0.5なら地面の円（等角投影で楕円に見える）、1.0なら画面上の真円。
- `LightSettings`（`game/system/gameplay/light.py`）はlight.ymlを検証して持ち、`radii(source_id)`で光源の補正（`sources`のカンテラ・たいまつなど。`PlayerState.light_source_id`で指定）を足した半径を返す。`LightField`は距離`distance`・明るさ`brightness`・段階`level`を返し、描画と発見判定で同じ式を使う。
- `ExploredMemory`は階ごとに持つ発見の記録（`Exploration.memory`）。`observe(dungeon, field, revealed)`が、発見範囲（`discover`でfull/dim）の地形`seen`・敵`enemies`（最後に見たマス）・アイテム`items`を記録する。見えている場所から居なくなった敵・拾われたアイテムの記録は消す。`revealed`なら階の全体を現在の状態で記録する。
- `DarknessOverlay`（`renderer.py`）は`DungeonRenderer.draw(light=LightField)`で、主人公の周りを残して暗闇を重ねる（HUDには重ねない）。`light`を渡さなければ暗くしない（ダンジョンメーカーのプレビューは暗くしない）。`Dungeon.dark`は生成パターンの`dark`（`dungeon_patterns.yml`）で決まり、村と固定マップは暗くしない。
- `MiniMapView`（`renderer.py`）は`ExploredMemory`を画面右上へ描く。階全体が表示枠に収まるよう縮小し、発見済みの床・階段と現在位置・敵・アイテムの印を描く。色と透過度は`minimap.yml`で設定する。
- レミーラ（`MagicSystem`の`light`）は`floor_revealed`を立て、その階では全情報をミニマップに表示し暗闇を解除する（階ごとの`MagicSystem`が持つため他の階には効かない）。`magic.yml`の`light.duration_ms`は光の輪の演出の長さだけ。

### 主人公を画面に出す大きさで直接組み立てる（ズーム）
`BattlePlayerSprite(..., zoom)`は、武器・盾を持った主人公を、基準の大きさ（34×68）で組み立てて引き伸ばすのではなく、NPCと同じく画面に出す大きさ（`display_size`の最大公約数単位を`round(単位×zoom)`にした整数サイズ）で直接組み立てる。実際の拡大率は`pixel_scale`で、設定中のピクセル単位の値（`PIXEL_SETTING_KEYS`: 刃の長さ・位置補正・構えの傾き・沈み込み・斬撃/突きの大きさなど）は`scale_pixels`でこの倍率に拡大した写しを使う。角度・時間・キャンバス座標（手や肩の位置）は変えない（体の拡大に合わせて自動で換算される）。盾の絵は同じ倍率で拡大し、持ち手の位置もそろえる。`DungeonRenderer._battle_player_pose`は組み立て済みの絵をそのまま返す。ズーム1のときは従来と同じ。戦闘デモの`BattleRenderer`は従来どおり引き伸ばす。


## 生成武器と装備デバッグ

- `weapon_generation.generate_weapon`はランク・系統・武器種から武器1本を抽選し、個体ID付きの辞書を返す。予算・重み・デメリット・スキルは`game/value/weapon_generation.yml`で管理する。`DungeonJourney`が生成階の床に置き、`game.main._collect_items`が取得時に所持品へ加えて保存する。
- `PlayerState.add_generated_weapon`・`weapon_definition`は生成武器を個体IDで所持・参照する。`equip`は装備変更のたびに`_apply_equipment_bonuses`で武器・盾・鎧の補正とスキルを再集計する。`magic_capacity`は装備のMP補正を含む魔法の最大使用回数を返す。
- `SaveData.save_equipment`・`load_generated_weapons`は所持している生成武器を`weapon_instances`に保存・検証する。
- `Menu._draw_equipment` は選択した装備の画像・ランク・基準攻撃・補正・スキルを表示する。表示名と寸法は `menu.yml` で管理する。
- `BattleEquipmentDebug`（`combat/equipment_debug.py`）は戦闘試遊（`python main.py --combat-demo`）でF7を押すと開く。`generate`で武器を生成して装備し、`handle_event`・`_change`で生成条件と装備を切り替え、`refresh`で戦闘・魔法・描画へ反映し、`draw`で能力とスキルを表示する。セーブは変更しない。
- 装備の破棄: 装備一覧で品物を選んで「捨てる」を選ぶと確認を出し、「はい」で所持品から取り除く。装備中の品は先に外す。`game.main.main` が保存し、失敗時は `Menu.restore_discarded` で戻す。

## テストの選択実行

- `tool/run_tests.py`の`changed_files`がgitの差分を集め、`select`が`test/scope.yml`に従って対象を決め、`main`がpytestを起動する。分類にないファイルや共通部分の変更は全数になる。
