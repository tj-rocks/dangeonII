# 現行処理の棚卸し

現在の処理を、ファイルとソース上の位置から確認できる一覧。責務を分類するときの元にする。

対象はPython 45ファイル。クラス 42件、関数・メソッド 297件、テスト定義 143件、直接実行分岐 2件を載せた。pytestの収集結果は 298ケース。YAML 9ファイルの最上位設定も 52件載せた。

非公開メソッド、プロパティ、名前付きの入れ子関数も含む。匿名の処理は親の行に含める。更新・呼出欄は実装で目立つものを載せる。画像や原稿は読み込み処理の行から追える。

## 起動時に選べる操作

| 入り口 | 動作 |
|---|---|
| `python main.py` | 生成ダンジョンで探索する。 |
| `python main.py --preview-walk` | 探索画面でキャラの歩行を試す。 |
| `python main.py --combat-demo` | 固定シーンで戦闘・回避・カウンターを試す。 |
| `python main.py --sword-tuner` | 向きと所作を選び、剣と腕を調整する。 |
| `python main.py --character-maker` | 主人公とNPCの外見を調整して保存する。 |
| `--log-detail 1/2/3 / --debug` | ログの詳細度を指定する。 |
| `--debug-surfaces` | 探索画面の壁・側面・階段を診断表示する。 |

## 責務の分け方

責務の列は、現在の処理を整理するときの行き先を示す。複数の責務がある行は、処理の境界を見直す候補になる。

| 責務 | 判断すること |
|---|---|
| ゲーム進行 | 入力を受けて探索・戦闘を進め、結果を描画や次の処理に渡す。 |
| ダンジョン生成 | 床・壁・標高・階段を作り、到達できる地形を決める。 |
| ダンジョン状態 | マスの占有と位置、移動できるかを決める。 |
| 初期配置 | 地形ができたあと、主人公・敵・NPC・アイテムの配置先を選ぶ。 |
| 主人公・敵AI・NPC | 各自の状態と選ぶ行動を扱う。敵AIは進む・攻撃する・待つを選ぶ。 |
| 戦闘 | 敵味方が共通で使う技の進行、射程、命中、HP、回避、カウンターを決める。 |
| 操作・描画 | キーをゲームの指示に変える。確定した状態と足運びを画面に描く。 |
| 共通外見 | 主人公・NPCで共通の髪、装備、配色の組み立てを扱う。 |
| 保存・制作ツール | 保存と読み込みを扱う。キャラメイクや武器調整はゲーム本体の外から同じ素材と描画を使う。 |

`generate` と `populate` は、現在は同じジェネレーターのメソッドでも、分類は生成と初期配置に分かれる。`choose_enemy_action` が敵の行動を選び、`BattleSession._enemy_decisions` がその指示を実行する。探索では `Operate.held_direction` が移動方向を返し、`Exploration.move` がマス移動を実行する。

## 命名規則

Pythonのファイル名・フォルダ名・関数名は `snake_case`、クラス名は `UpperCamelCase` を基本とする。例は `character_appearance.py` と `CharacterAppearance`、`battle.py` と `BattleSession`。YAMLを新設するときは `player.yml` や `character_appearance.yml` のように小文字を使う。素材は既存の名前と参照を使う。


## ソースにある全定義

### main.py

実行: python main.py。ウィンドウを選択して矢印キーで操作。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| 直接実行時の処理 | 起動分岐 | ゲーム進行 | `__name__ == '__main__'` | 呼出 `argparse.ArgumentParser`、`parser.add_argument`、`parser.add_mutually_exclusive_group`、`modes.add_argument`、`parser.parse_args`、`run_combat_demo`、`run_sword_tuner`、`run_character_maker` | [8行](../main.py#L8) |

### game/__init__.py

ゲーム本体と実行データ。 パッケージ初期化のみ。

### game/main.py

実行: python main.py。ウィンドウを選択して矢印キーで操作。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `main` | 処理 | ゲーム進行 | 設定を読み、ダンジョン生成・配置・セーブ・入力・描画を接続し、メインループを進める。 | 更新 `renderer.config`／呼出 `load_settings`、`configure_logging`、`pygame.init`、`pygame.display.set_mode`、`pygame.display.set_caption`、`pygame.time.Clock`、`PatternDungeonGenerator`、`logger.info1` | [14行](../game/main.py#L14) |

### game/save/__init__.py

現在地などのセーブデータ。 公開する名前 `SaveData`。

### game/save/save_logic.py

設定と分けて、プレイ中に変化する状態をYAMLへ保存する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `SaveData` | クラス | 保存 | — | `__init__`、`load`、`enter_dungeon`、`load_character`、`_check_character`、`save_character`、`load_npcs`、`save_npc`、`_save` | [14行](../game/save/save_logic.py#L14) |
| `SaveData.__init__` | 処理 | 保存 | — | 更新 `self.path`／呼出 `Path`、`with_name`、`resolve` | [15行](../game/save/save_logic.py#L15) |
| `SaveData.load` | 処理 | 保存 | — | 呼出 `self.path.exists`、`self.path.open`、`yaml.safe_load` | [18行](../game/save/save_logic.py#L18) |
| `SaveData.enter_dungeon` | 処理 | 保存 | — | 更新 `data`／呼出 `self.load`、`self._save` | [27行](../game/save/save_logic.py#L27) |
| `SaveData.load_character` | 処理 | 保存・主人公 | 保存された主人公の外見を読む。 | 呼出 `get`、`self.load` | [32行](../game/save/save_logic.py#L32) |
| `SaveData._check_character` | 処理 | 保存 | — | 呼出 `character.keys`、`character.values` | [36行](../game/save/save_logic.py#L36) |
| `SaveData.save_character` | 処理 | 保存・主人公 | 外見を検証し、他のセーブ項目を維持して主人公の外見を保存する。 | 更新 `data`／呼出 `self._check_character`、`self.load`、`self._save` | [44行](../game/save/save_logic.py#L44) |
| `SaveData.load_npcs` | 処理 | 保存・NPC | IDをキーとするNPCの外見を読み、保存形式を検証する。 | 呼出 `get`、`self.load`、`entries.values`、`self._check_character` | [50行](../game/save/save_logic.py#L50) |
| `SaveData.save_npc` | 処理 | 保存・NPC | 指定IDのNPCの外見を保存し、既存の他の項目を保持する。 | 更新 `entries`／呼出 `self._check_character`、`self.load`、`data.setdefault`、`self._save` | [58行](../game/save/save_logic.py#L58) |
| `SaveData._save` | 処理 | 保存 | — | 呼出 `NamedTemporaryFile`、`Path`、`yaml.safe_dump`、`stream.flush`、`os.fsync`、`stream.fileno`、`os.replace`、`temporary.unlink` | [69行](../game/save/save_logic.py#L69) |

### game/system/__init__.py

ゲームの処理をまとめるパッケージ。 パッケージ初期化のみ。

### game/system/character_appearance.py

前後の素材と色設定から主人公・NPCの見た目を組み立てる。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `CharacterAppearance` | クラス | 共通外見 | — | `__init__`、`colors`、`resolve`、`sprite_parts`、`tint_body` | [10行](../game/system/character_appearance.py#L10) |
| `CharacterAppearance.__init__` | 処理 | 共通外見 | 前後でそろう髪と胴装備を探し、既定の素材を確認する。 | 更新 `self.parts`、`self.config`、`self.options`／呼出 `load_settings`、`Path`、`path.stem.removesuffix`、`glob` | [11行](../game/system/character_appearance.py#L11) |
| `CharacterAppearance.colors` | 処理 | 共通外見 | — | 呼出 `self.config.get` | [27行](../game/system/character_appearance.py#L27) |
| `CharacterAppearance.resolve` | 処理 | 共通外見 | 保存された旧素材IDと配色を現在の選択肢に合わせる。 | 更新 `result`／呼出 `self.options.items`、`saved.get`、`self.config.get`、`self.colors` | [31行](../game/system/character_appearance.py#L31) |
| `CharacterAppearance.sprite_parts` | 処理 | 共通外見 | 選んだ胴装備・髪・配色を描画用の設定へ渡す。 | 更新 `parts`／呼出 `self.resolve` | [44行](../game/system/character_appearance.py#L44) |
| `CharacterAppearance.tint_body` | 処理 | 共通外見 | 布の赤系の画素だけを色相置換し、明暗と透過を引き継ぐ。 | 更新 `color.hsva`、`color.a`／呼出 `image.get_height`、`image.get_width`、`image.get_at`、`image.set_at` | [53行](../game/system/character_appearance.py#L53) |

### game/system/configuration.py

実行ディレクトリに依存せずプロジェクトのvaluesから読み込む。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `load_settings` | 処理 | 設定 | — | 呼出 `path.open`、`yaml.safe_load` | [9行](../game/system/configuration.py#L9) |

### game/system/gameplay/__init__.py

ゲーム進行・ダンジョン・戦闘とキャラクターの処理。 パッケージ初期化のみ。

### game/system/gameplay/combat/__init__.py

戦闘処理と戦闘試遊。 パッケージ初期化のみ。

### game/system/gameplay/combat/battle.py

複数敵が独立した時間で行動する、描画から独立したマス戦闘。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `positive` | 処理 | 戦闘 | — | 戻り値 `value` | [21行](../game/system/gameplay/combat/battle.py#L21) |
| `BattleAttack` | クラス | 戦闘 | — | `name`、`phases_ms`、`damage`、`recovery_bonus`、`reach`、`tracking_phases`、`impact_delay_ms` | [28行](../game/system/gameplay/combat/battle.py#L28) |
| `BattleAttack.from_dict` | 処理 | 戦闘 | — | 呼出 `positive`、`cls`、`PHASE_KEYS.index` | [38行](../game/system/gameplay/combat/battle.py#L38) |
| `BattleAction` | クラス | 戦闘 | — | `spec`、`started_ms`、`cycle`、`hit_ids`、`suppressed`、`interrupted`、`reaction` | [58行](../game/system/gameplay/combat/battle.py#L58) |
| `BattleAction.impact_at` | 処理 | 戦闘 | — | 戻り値 `self.active_at + self.spec.impact_delay_ms` | [68行](../game/system/gameplay/combat/battle.py#L68) |
| `BattleAction.active_at` | 処理 | 戦闘 | — | 戻り値 `self.started_ms + sum(self.spec.phases_ms[:2])` | [72行](../game/system/gameplay/combat/battle.py#L72) |
| `BattleAction.phase_at` | 処理 | 戦闘 | 指定時刻の所作番号を返し、終了後は-1を返す。 | 戻り値 `index`、`-1` | [75行](../game/system/gameplay/combat/battle.py#L75) |
| `BattleActor` | クラス | 戦闘 | — | `actor_id`、`entity`、`name`、`hp`、`max_hp`、`defense`、`direction`、`attacks`、`profile`、`action` | [87行](../game/system/gameplay/combat/battle.py#L87) |
| `BattleSession` | クラス | 戦闘 | 位置の正本はDungeon。戦闘状態・攻撃サイクルはキャラごとに保持。 | `__init__`、`_create_actor`、`actors`、`finished`、`position`、`phase`、`visual_time_ms`、`reaction_phase`、`_threatens_player`、`press_space` | [117行](../game/system/gameplay/combat/battle.py#L117) |
| `BattleSession.__init__` | 処理 | ゲーム進行・戦闘 | 配置済みの盤面からHP・攻撃・時計・反応履歴を初期化する。 | 更新 `self.settings`、`self.motion`、`self.scene_name`、`self.scene_title`、`self.world`／呼出 `load_settings`、`positive`、`load_battle_scene`、`self._create_actor`、`self.enemies.append` | [120行](../game/system/gameplay/combat/battle.py#L120) |
| `BattleSession._create_actor` | 処理 | 戦闘 | 配置済みキャラに対してHP・防御・技・向き・敵の行動を検証し、戦闘状態を作る。 | 更新 `phases`、`data`、`attacks`／呼出 `positive`、`profile.items`、`BattleAttack.from_dict`、`attacks.keys`、`BattleActor` | [162行](../game/system/gameplay/combat/battle.py#L162) |
| `BattleSession.actors` | 処理 | 戦闘 | — | 戻り値 `[self.player, *self.enemies]` | [198行](../game/system/gameplay/combat/battle.py#L198) |
| `BattleSession.finished` | 処理 | 戦闘 | 主人公が倒れたか、敵が全滅したかを判定する。 | 戻り値 `self.player.hp <= 0 or all((e.hp <= 0 for e in self.enemies))` | [202行](../game/system/gameplay/combat/battle.py#L202) |
| `BattleSession.position` | 処理 | 戦闘 | 生存中の座標をDungeonから読み、撃破後は最後にいたマスを返す。 | 呼出 `self.world.position_of` | [205行](../game/system/gameplay/combat/battle.py#L205) |
| `BattleSession.phase` | 処理 | 戦闘 | — | 呼出 `actor.action.phase_at` | [210行](../game/system/gameplay/combat/battle.py#L210) |
| `BattleSession.visual_time_ms` | 処理 | ゲーム進行・描画 | 決着後も残っている描画の時間を進める。 | 戻り値 `self.time_ms + self._finished_elapsed_ms` | [214行](../game/system/gameplay/combat/battle.py#L214) |
| `BattleSession.reaction_phase` | 処理 | 戦闘 | 敵の構えから斬撃の命中直前までのSpace受付段階を返す。 | 呼出 `self.phase` | [218行](../game/system/gameplay/combat/battle.py#L218) |
| `BattleSession._threatens_player` | 処理 | 戦闘 | — | 呼出 `self.phase`、`self._is_in_front`、`self.position`、`self.attack_cells` | [226行](../game/system/gameplay/combat/battle.py#L226) |
| `BattleSession.press_space` | 処理 | 戦闘 | 正面から狙われていれば反応し、それ以外では通常攻撃を始める。 | 呼出 `self.can_act`、`self._threatens_player`、`self.react`、`self._start_attack_input` | [232行](../game/system/gameplay/combat/battle.py#L232) |
| `BattleSession._start_attack_input` | 処理 | 戦闘 | — | 呼出 `self.press_attack`、`self.notify` | [240行](../game/system/gameplay/combat/battle.py#L240) |
| `BattleSession._can_counter_step` | 処理 | 戦闘 | 2マス先の敵に対し、間の1マスだけ踏み込めるか判定する。 | 呼出 `self.position`、`self.world.can_step` | [246行](../game/system/gameplay/combat/battle.py#L246) |
| `BattleSession.reaction_target` | 処理 | 戦闘 | 主人公の正面から届く未使用の攻撃を、命中予定時刻と敵ID順に選ぶ。 | 呼出 `self.attack_cells`、`self.reaction_phase`、`self._threatens_player`、`self.position`、`self._can_counter_step`、`candidates.append` | [255行](../game/system/gameplay/combat/battle.py#L255) |
| `BattleSession.react` | 処理 | 戦闘 | 最初のSpace押下で対象の攻撃に対する反応を確定する。 | 更新 `action.started_ms`、`action.reaction`／呼出 `self.can_act`、`self.reaction_target`、`self.reaction_phase`、`self.attack`、`self._interrupt_attack`、`self.notify`、`self.position`、`self.attack_cells` | [273行](../game/system/gameplay/combat/battle.py#L273) |
| `BattleSession.notify` | 処理 | 戦闘・描画 | — | 更新 `self.message`、`self.message_at` | [303行](../game/system/gameplay/combat/battle.py#L303) |
| `BattleSession.can_act` | 処理 | 戦闘 | — | 戻り値 `not self.finished and actor.hp > 0 and (actor.action is None)` | [306行](../game/system/gameplay/combat/battle.py#L306) |
| `BattleSession.attack` | 処理 | 戦闘 | 攻撃サイクルを更新し、選んだ攻撃を開始する。 | 更新 `self.counter_motion`、`actor.cycle`、`actor.action`、`actor.target`／呼出 `self.can_act`、`BattleAction` | [309行](../game/system/gameplay/combat/battle.py#L309) |
| `BattleSession.press_attack` | 処理 | 戦闘 | Space押下で溜め動作へ入り、離すまで自動再発動を許可しない。 | 更新 `self.held_attack_cycle`／呼出 `self.attack` | [323行](../game/system/gameplay/combat/battle.py#L323) |
| `BattleSession.release_attack` | 処理 | 戦闘 | 短押しは通常攻撃。溜め途中の解放はYAMLの指定に従う。 | 更新 `self.held_attack_cycle`、`self.player.action`／呼出 `positive`、`self.phase`、`self.attack`、`self.notify` | [332行](../game/system/gameplay/combat/battle.py#L332) |
| `BattleSession.cancel_attack_input` | 処理 | 戦闘 | フォーカス喪失時、未発動の押しっぱなしだけを解除する。 | 更新 `self.player.action`、`self.held_attack_cycle`／呼出 `self.phase`、`self.notify` | [358行](../game/system/gameplay/combat/battle.py#L358) |
| `BattleSession.attack_cells` | 処理 | 戦闘 | 壁までの床を返す。敵の攻撃は味方の手前まで届く。 | 呼出 `self.position`、`self.world.floor_height`、`self.world.in_bounds`、`result.append` | [366行](../game/system/gameplay/combat/battle.py#L366) |
| `BattleSession._record_move` | 処理 | 戦闘・描画 | 移動元・開始・所要時間・通し番号・次回行動可能時刻を記録する。 | 更新 `actor.move_serial`、`actor.move_from`、`actor.move_at`、`actor.move_duration`、`actor.ready_at` | [390行](../game/system/gameplay/combat/battle.py#L390) |
| `BattleSession.move` | 処理 | 戦闘・ダンジョン状態 | マス移動をDungeonに依頼し、向きと移動の開始時刻・待ち時間を更新する。 | 更新 `actor.direction`／呼出 `self.can_act`、`self.position`、`self.world.move_actor`、`self._record_move` | [396行](../game/system/gameplay/combat/battle.py#L396) |
| `BattleSession._targets` | 処理 | 戦闘 | — | 戻り値 `self.enemies if actor is self.player else [self.player]` | [411行](../game/system/gameplay/combat/battle.py#L411) |
| `BattleSession._finish_actions` | 処理 | 戦闘 | — | 更新 `actor.action`、`actor.think_at`／呼出 `self.phase` | [414行](../game/system/gameplay/combat/battle.py#L414) |
| `BattleSession._track_attacks` | 処理 | 敵AI・戦闘 | — | 更新 `enemy.direction`／呼出 `self.phase`、`point_towards`、`self.position` | [421行](../game/system/gameplay/combat/battle.py#L421) |
| `BattleSession._enemy_decisions` | 処理 | 戦闘・ダンジョン状態 | 同時刻の判断は開始時の占有を参照し、移動先をID順に予約する。 | 更新 `enemy.target`、`enemy.think_at`、`enemy.attack_index`／呼出 `self.position`、`self.world.floor_height`、`choose_enemy_action`、`self.attack`、`intents.append`、`self.move`、`reserved.add` | [426行](../game/system/gameplay/combat/battle.py#L426) |
| `BattleSession._is_in_front` | 処理 | 戦闘 | — | 呼出 `self.position` | [457行](../game/system/gameplay/combat/battle.py#L457) |
| `BattleSession._is_side` | 処理 | 戦闘 | — | 呼出 `self.position` | [464行](../game/system/gameplay/combat/battle.py#L464) |
| `BattleSession._resolve_hits` | 処理 | 戦闘 | 開始状態から候補を集める。同時命中は反映順に依存させない。 | 更新 `self.evade_count`、`self.last_evade_at`、`self.last_evade_direction`／呼出 `self.phase`、`self._targets`、`self.position`、`self.attack_cells`、`actor.action.hit_ids.add`、`self.notify`、`candidates.append`、`self._is_side` | [471行](../game/system/gameplay/combat/battle.py#L471) |
| `BattleSession._resolve_hit_priority` | 処理 | 戦闘 | 強攻撃の溜めを被弾で中断し、相互射程の攻撃は先着を優先する。 | 呼出 `self.phase`、`self._interrupt_attack`、`self.position`、`self.attack_cells` | [503行](../game/system/gameplay/combat/battle.py#L503) |
| `BattleSession._interrupt_attack` | 処理 | 戦闘 | — | 更新 `action.suppressed`、`action.interrupted`、`self.held_attack_cycle`、`action.started_ms` | [519行](../game/system/gameplay/combat/battle.py#L519) |
| `BattleSession._apply_hits` | 処理 | 戦闘・ダンジョン状態 | 命中・HP・被弾・カウンターを記録し、倒れた敵の位置と反応履歴を更新する。 | 更新 `other.hp`、`other.last_hit_at`、`other.last_hit_direction`、`self.side_count`、`self.recovery_count`／呼出 `actor.action.hit_ids.add`、`self.events.append`、`self._interrupt_attack`、`BattleAction`、`self.notify`、`self.position`、`self.world.remove_actor` | [527行](../game/system/gameplay/combat/battle.py#L527) |
| `BattleSession._next_event` | 処理 | 戦闘 | — | 呼出 `times.append` | [557行](../game/system/gameplay/combat/battle.py#L557) |
| `BattleSession.step` | 処理 | ゲーム進行・戦闘 | 時間の境界ごとに所作・敵判断・命中を進め、決着後も描画用の時間を進める。 | 更新 `self.time_ms`、`self._finished_elapsed_ms`／呼出 `isfinite`、`self._finish_actions`、`self._track_attacks`、`self._enemy_decisions`、`self._resolve_hits`、`self._next_event` | [577行](../game/system/gameplay/combat/battle.py#L577) |

### game/system/gameplay/combat/demo.py

マス移動と、キャラごとに独立した攻撃フェーズを試す。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `run_combat_demo` | 処理 | ゲーム進行 | クォータービューの複数敵試遊。探索とは独立し、保存データを変更しない。 | 呼出 `load_settings`、`isfinite`、`speeds.index`、`configure_logging`、`pygame.init`、`pygame.display.set_mode`、`pygame.display.set_caption`、`BattleRenderer` | [7行](../game/system/gameplay/combat/demo.py#L7) |

### game/system/gameplay/combat/scene.py

固定の試遊シーンを読み込み、戦闘に渡す盤面と参加者を用意する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `BattleSpawn` | クラス | 初期配置 | — | `entity`、`profile`、`direction`、`delay_ms` | [9行](../game/system/gameplay/combat/scene.py#L9) |
| `BattleScene` | クラス | 初期配置 | — | `name`、`title`、`world`、`player`、`enemies`、`engagement_radius` | [17行](../game/system/gameplay/combat/scene.py#L17) |
| `load_battle_scene` | 処理 | 初期配置 | — | 呼出 `Dungeon`、`world.set_tile`、`_place_actor`、`BattleScene` | [26行](../game/system/gameplay/combat/scene.py#L26) |
| `_place_actor` | 処理 | 初期配置 | — | 呼出 `entity_type`、`world.place`、`BattleSpawn` | [45行](../game/system/gameplay/combat/scene.py#L45) |

### game/system/gameplay/dungeon/__init__.py

ダンジョンのデータと移動ルール。 公開する名前 `Dungeon`、`Enemy`、`Item`、`LevelStair`、`MoveResult`、`Player`、`StairBlock`、`Tile`、`DescentDungeonGenerator`、`DungeonGenerator`、`EntrancePlan`、`PatternDungeonGenerator`、`Room`、`StairPlacementError`。

### game/system/gameplay/dungeon/dungeon.py

描画から独立したダンジョン。座標は (x, y)、配列へのアクセスは [y][x]。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `Tile` | クラス | ダンジョン状態 | 床・壁・空白の地形種別を定義する。 | — | [10行](../game/system/gameplay/dungeon/dungeon.py#L10) |
| `Player` | クラス | 主人公 | — | `name` | [17行](../game/system/gameplay/dungeon/dungeon.py#L17) |
| `Enemy` | クラス | 敵 | — | `name` | [22行](../game/system/gameplay/dungeon/dungeon.py#L22) |
| `Item` | クラス | ダンジョン状態 | — | `name` | [27行](../game/system/gameplay/dungeon/dungeon.py#L27) |
| `MoveResult` | クラス | ダンジョン状態 | — | `moved`、`reason`、`item`、`level_stair` | [32行](../game/system/gameplay/dungeon/dungeon.py#L32) |
| `StairBlock` | クラス | ダンジョン状態 | 1マスの高さを接続する専用ブロック。床の半段とは別の地形情報。 | `base_height`、`up_direction` | [42行](../game/system/gameplay/dungeon/dungeon.py#L42) |
| `LevelStair` | クラス | ダンジョン状態 | 階層移動用の下り階段。標高用のStairBlockとは別の地形情報。 | `direction`、`visible_treads` | [49行](../game/system/gameplay/dungeon/dungeon.py#L49) |
| `Dungeon` | クラス | ダンジョン状態 | 地形・キャラクター・アイテムを同じサイズの2次元配列で管理。 | `__init__`、`width`、`height`、`terrain`、`floor_kinds`、`support_depths`、`set_support_depth`、`set_floor_kind`、`actors`、`items` | [56行](../game/system/gameplay/dungeon/dungeon.py#L56) |
| `Dungeon.__init__` | 処理 | ダンジョン状態 | 地形・標高・階段・キャラ・アイテム用の配列を作る。 | 更新 `self._width`、`self._height`、`self._terrain`、`self._actors`、`self._items` | [63行](../game/system/gameplay/dungeon/dungeon.py#L63) |
| `Dungeon.width` | 処理 | ダンジョン状態 | — | 戻り値 `self._width` | [84行](../game/system/gameplay/dungeon/dungeon.py#L84) |
| `Dungeon.height` | 処理 | ダンジョン状態 | — | 戻り値 `self._height` | [88行](../game/system/gameplay/dungeon/dungeon.py#L88) |
| `Dungeon.terrain` | 処理 | ダンジョン状態 | — | 戻り値 `[row[:] for row in self._terrain]` | [92行](../game/system/gameplay/dungeon/dungeon.py#L92) |
| `Dungeon.floor_kinds` | 処理 | ダンジョン状態 | — | 戻り値 `[row[:] for row in self._floor_kinds]` | [96行](../game/system/gameplay/dungeon/dungeon.py#L96) |
| `Dungeon.support_depths` | 処理 | ダンジョン状態 | 床面から下へ伸ばす描画専用の土台の厚み（マス単位）。 | 戻り値 `[row[:] for row in self._support_depths]` | [100行](../game/system/gameplay/dungeon/dungeon.py#L100) |
| `Dungeon.set_support_depth` | 処理 | ダンジョン状態 | — | 更新 `self._support_depths`／呼出 `self._check_bounds` | [104行](../game/system/gameplay/dungeon/dungeon.py#L104) |
| `Dungeon.set_floor_kind` | 処理 | ダンジョン状態 | — | 更新 `self._floor_kinds`／呼出 `self._check_bounds` | [110行](../game/system/gameplay/dungeon/dungeon.py#L110) |
| `Dungeon.actors` | 処理 | ダンジョン状態 | — | 戻り値 `[row[:] for row in self._actors]` | [117行](../game/system/gameplay/dungeon/dungeon.py#L117) |
| `Dungeon.items` | 処理 | ダンジョン状態 | — | 戻り値 `[row[:] for row in self._items]` | [121行](../game/system/gameplay/dungeon/dungeon.py#L121) |
| `Dungeon.elevations` | 処理 | ダンジョン状態 | — | 戻り値 `[row[:] for row in self._elevations]` | [125行](../game/system/gameplay/dungeon/dungeon.py#L125) |
| `Dungeon.stair_blocks` | 処理 | ダンジョン状態 | — | 戻り値 `[row[:] for row in self._stair_blocks]` | [129行](../game/system/gameplay/dungeon/dungeon.py#L129) |
| `Dungeon.level_stairs` | 処理 | ダンジョン状態 | — | 戻り値 `[row[:] for row in self._level_stairs]` | [133行](../game/system/gameplay/dungeon/dungeon.py#L133) |
| `Dungeon.floor_height` | 処理 | ダンジョン状態 | — | 呼出 `self._check_bounds` | [136行](../game/system/gameplay/dungeon/dungeon.py#L136) |
| `Dungeon.set_elevation` | 処理 | ダンジョン状態 | — | 更新 `self._elevations`、`self._stair_blocks`／呼出 `self._check_bounds` | [140行](../game/system/gameplay/dungeon/dungeon.py#L140) |
| `Dungeon.set_stair_block` | 処理 | ダンジョン状態 | — | 更新 `self._stair_blocks`／呼出 `self.set_elevation`、`StairBlock` | [150行](../game/system/gameplay/dungeon/dungeon.py#L150) |
| `Dungeon.set_level_stair` | 処理 | ダンジョン状態 | 階層移動階段の開口部を床へ設定する。 | 更新 `self._level_stairs`／呼出 `self._check_bounds`、`LevelStair` | [156行](../game/system/gameplay/dungeon/dungeon.py#L156) |
| `Dungeon.edge_height` | 処理 | ダンジョン状態 | マスの出入口の標高。階段の横面には出入口がない。 | 戻り値 `self._elevations[y][x] / 2`、`block.base_height + 1`、`block.base_height` | [171行](../game/system/gameplay/dungeon/dungeon.py#L171) |
| `Dungeon.surface_height` | 処理 | ダンジョン状態 | 移動中の位置に対応する標高。階段内では斜面として連続する。 | 呼出 `floor`、`self._check_bounds` | [182行](../game/system/gameplay/dungeon/dungeon.py#L182) |
| `Dungeon.can_step` | 処理 | ダンジョン状態 | 直交する床の出入口標高が一致するか判定する。 | 呼出 `self.in_bounds`、`self.edge_height` | [193行](../game/system/gameplay/dungeon/dungeon.py#L193) |
| `Dungeon.reachable_from` | 処理 | ダンジョン状態 | 配置物を除いた、階段・段差ルール上の到達範囲。 | 呼出 `self.in_bounds`、`deque`、`queue.popleft`、`self.can_step`、`seen.add`、`queue.append` | [205行](../game/system/gameplay/dungeon/dungeon.py#L205) |
| `Dungeon.in_bounds` | 処理 | ダンジョン状態 | — | 戻り値 `0 <= x < self.width and 0 <= y < self.height` | [218行](../game/system/gameplay/dungeon/dungeon.py#L218) |
| `Dungeon._check_bounds` | 処理 | ダンジョン状態 | — | 呼出 `self.in_bounds` | [221行](../game/system/gameplay/dungeon/dungeon.py#L221) |
| `Dungeon.position_of` | 処理 | ダンジョン状態 | 配列でキャラまたはアイテムを探し、マス座標を返す。 | 戻り値 `(x, y)` | [225行](../game/system/gameplay/dungeon/dungeon.py#L225) |
| `Dungeon.player_position` | 処理 | ダンジョン状態 | — | 呼出 `self.position_of` | [234行](../game/system/gameplay/dungeon/dungeon.py#L234) |
| `Dungeon.set_tile` | 処理 | ダンジョン状態 | — | 更新 `self._terrain`、`self._elevations`、`self._stair_blocks`、`self._level_stairs`、`self._support_depths`／呼出 `self._check_bounds`、`Tile` | [237行](../game/system/gameplay/dungeon/dungeon.py#L237) |
| `Dungeon.place` | 処理 | ダンジョン状態 | 床と空き状況を検証して配置し、主人公・敵のIDを登録する。 | 更新 `grid`、`self._player`／呼出 `self._check_bounds` | [250行](../game/system/gameplay/dungeon/dungeon.py#L250) |
| `Dungeon.move_player` | 処理 | ダンジョン状態 | — | 呼出 `self.move_actor` | [267行](../game/system/gameplay/dungeon/dungeon.py#L267) |
| `Dungeon.move_actor` | 処理 | ダンジョン状態 | 上下左右の地形・標高・占有を検証して移動し、アイテム取得と階層階段を返す。 | 更新 `self._actors`、`self._items`／呼出 `self.position_of`、`self.in_bounds`、`MoveResult`、`self.can_step` | [272行](../game/system/gameplay/dungeon/dungeon.py#L272) |
| `Dungeon.remove_actor` | 処理 | ダンジョン状態 | 配置物をマスから取り除く。 | 更新 `self._actors`、`self._player`／呼出 `self.position_of` | [301行](../game/system/gameplay/dungeon/dungeon.py#L301) |

### game/system/gameplay/dungeon/generation.py

地形、標高、階段を組み立てるダンジョン生成。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `Room` | クラス | ダンジョン生成 | — | `x`、`y`、`width`、`height`、`elevation` | [14行](../game/system/gameplay/dungeon/generation.py#L14) |
| `Room.center` | 処理 | ダンジョン生成 | — | 戻り値 `(self.x + self.width // 2, self.y + self.height // 2)` | [22行](../game/system/gameplay/dungeon/generation.py#L22) |
| `Room.overlaps` | 処理 | ダンジョン生成 | — | 戻り値 `self.x < other.x + other.width + gap and self.x + self.width + gap > other.x and (self.y < other.y + other.height +` | [25行](../game/system/gameplay/dungeon/generation.py#L25) |
| `Room.adjoins` | 処理 | ダンジョン生成 | — | 戻り値 `(self.x + self.width == other.x or other.x + other.width == self.x) and overlap_y >= min_overlap or ((self.y + self` | [31行](../game/system/gameplay/dungeon/generation.py#L31) |
| `EntrancePlan` | クラス | ダンジョン生成 | 部屋の採用前に決める、通路への接続計画。 | `room`、`run`、`protected`、`area`、`stair_area` | [41行](../game/system/gameplay/dungeon/generation.py#L41) |
| `StairPlacementError` | クラス | ダンジョン生成 | 区画配置に階段用の空間が不足している。 | — | [50行](../game/system/gameplay/dungeon/generation.py#L50) |
| `DungeonGenerator` | クラス | ダンジョン生成 | 定型サイズ・標高を持つ床区画を配置し、通路と階段で接続する。 | `__init__`、`_candidate_room`、`generate`、`_generate_layout`、`_place_level_stair`、`_room_cliff_allowed`、`_hidden_cliff_buffer`、`_plan_entrance`、`_route_corridors`、`_height_regions` | [55行](../game/system/gameplay/dungeon/generation.py#L55) |
| `DungeonGenerator.__init__` | 処理 | ダンジョン生成 | — | 更新 `self.cliff_sides`、`self.stair_directions`、`self.width`、`self.height`、`self.section_count`／呼出 `level_stair.get`、`frozenset`、`Random` | [58行](../game/system/gameplay/dungeon/generation.py#L58) |
| `DungeonGenerator._candidate_room` | 処理 | ダンジョン生成 | — | 呼出 `self.random.choice`、`self.random.random`、`self.random.randint`、`Room` | [116行](../game/system/gameplay/dungeon/generation.py#L116) |
| `DungeonGenerator.generate` | 処理 | ダンジョン生成 | 区画・通路・標高・階段を作り、到達条件を満たすマップを返す。 | 更新 `self.random`、`self.rooms`、`self.entrance_plans`／呼出 `Random`、`self._generate_layout`、`StairPlacementError` | [135行](../game/system/gameplay/dungeon/generation.py#L135) |
| `DungeonGenerator._generate_layout` | 処理 | ダンジョン生成 | — | 更新 `self.rooms`、`self.entrance_plans`／呼出 `self._candidate_room`、`room.overlaps`、`room.adjoins`、`self._plan_entrance`、`rooms.append`、`plans.append`、`StairPlacementError`、`Dungeon` | [147行](../game/system/gameplay/dungeon/generation.py#L147) |
| `DungeonGenerator._place_level_stair` | 処理 | ダンジョン生成 | 最後に採用した部屋の中央付近へ階層移動階段を1つ置く。 | 呼出 `StairPlacementError`、`dungeon.set_level_stair` | [204行](../game/system/gameplay/dungeon/generation.py#L204) |
| `DungeonGenerator._room_cliff_allowed` | 処理 | ダンジョン生成 | 高さの違う部屋が接するとき、高い床の見える側か調べる。 | 呼出 `first.adjoins` | [217行](../game/system/gameplay/dungeon/generation.py#L217) |
| `DungeonGenerator._hidden_cliff_buffer` | 処理 | ダンジョン生成 | 通路が接すると見えない段差になる、部屋の外側1列を返す。 | 呼出 `frozenset`、`vectors.items`、`cells.update` | [232行](../game/system/gameplay/dungeon/generation.py#L232) |
| `DungeonGenerator._plan_entrance` | 処理 | ダンジョン生成 | 部屋の高さから階段長を決め、部屋・既存の接続計画と衝突しない候補を選ぶ。 | 呼出 `self._room_cliff_allowed`、`self._hidden_cliff_buffer`、`union`、`frozenset`、`footprint`、`options.append`、`EntrancePlan`、`self.random.choice` | [251行](../game/system/gameplay/dungeon/generation.py#L251) |
| `DungeonGenerator._plan_entrance.footprint` | 処理 | ダンジョン生成 | — | 呼出 `frozenset` | [264行](../game/system/gameplay/dungeon/generation.py#L264) |
| `DungeonGenerator._route_corridors` | 処理 | ダンジョン生成 | 部屋と一緒に確定した入口計画を、区画を横断しない通路で結ぶ。 | 更新 `self._corridor_stair_area`、`parents`／呼出 `union`、`StairPlacementError`、`reserved.update`、`self._hidden_cliff_buffer`、`footprint`、`deque`、`queue.popleft`、`queue.append` | [297行](../game/system/gameplay/dungeon/generation.py#L297) |
| `DungeonGenerator._route_corridors.footprint` | 処理 | ダンジョン生成 | — | 戻り値 `{(x + ox, y + oy) for x, y in points for ox in range(-radius, radius + 1) for oy in range(-radius, radius + 1)}` | [307行](../game/system/gameplay/dungeon/generation.py#L307) |
| `DungeonGenerator._height_regions` | 処理 | ダンジョン生成 | — | 更新 `labels`／呼出 `deque`、`queue.popleft`、`dungeon.in_bounds`、`queue.append` | [343行](../game/system/gameplay/dungeon/generation.py#L343) |
| `DungeonGenerator._room_stair_layouts` | 処理 | ダンジョン生成 | 段差に平行な階段と、高い床へ横に曲がれる1マス踊り場を作る。 | 呼出 `layouts.append` | [363行](../game/system/gameplay/dungeon/generation.py#L363) |
| `DungeonGenerator._stair_layout` | 処理 | ダンジョン生成 | 通路の階段を横幅全体へ広げる。 | 呼出 `lanes.extend` | [392行](../game/system/gameplay/dungeon/generation.py#L392) |
| `DungeonGenerator._connect_elevations` | 処理 | ダンジョン生成 | — | 呼出 `self._height_regions`、`dungeon.in_bounds`、`extend`、`candidates.setdefault`、`self._room_stair_layouts`、`self._stair_layout`、`append`、`StairPlacementError` | [451行](../game/system/gameplay/dungeon/generation.py#L451) |
| `DungeonGenerator._connect_elevations.score` | 処理 | ダンジョン生成 | — | 呼出 `dungeon.in_bounds` | [519行](../game/system/gameplay/dungeon/generation.py#L519) |
| `DungeonGenerator._carve` | 処理 | ダンジョン生成 | — | 呼出 `dungeon.set_tile` | [537行](../game/system/gameplay/dungeon/generation.py#L537) |
| `DungeonGenerator.populate` | 処理 | 初期配置 | — | 呼出 `spawn_floor` | [543行](../game/system/gameplay/dungeon/generation.py#L543) |
| `DescentDungeonGenerator` | クラス | ダンジョン生成 | 区画内に部屋と通路を作り、区画ごとの標高を階段で接続する。 | `__init__`、`_sector_elevation`、`_sector_edges`、`_carve_segment`、`generate`、`populate` | [551行](../game/system/gameplay/dungeon/generation.py#L551) |
| `DescentDungeonGenerator.__init__` | 処理 | ダンジョン生成 | — | 更新 `self.requested_width`、`self.requested_height`、`self.requested_elevation`、`self.width`、`self.height`／呼出 `level_stair.get`、`Random` | [554行](../game/system/gameplay/dungeon/generation.py#L554) |
| `DescentDungeonGenerator._sector_elevation` | 処理 | ダンジョン生成 | — | 戻り値 `self.start_elevation - index * self.elevation_step` | [627行](../game/system/gameplay/dungeon/generation.py#L627) |
| `DescentDungeonGenerator._sector_edges` | 処理 | ダンジョン生成 | 到達済み区画の境界からランダムに伸ばし、枝分かれする木を作る。 | 呼出 `frontier.pop`、`self.random.randrange`、`visited.add`、`edges.append`、`frontier.extend` | [633行](../game/system/gameplay/dungeon/generation.py#L633) |
| `DescentDungeonGenerator._carve_segment` | 処理 | ダンジョン生成 | — | 呼出 `dungeon.set_tile`、`dungeon.set_floor_kind` | [653行](../game/system/gameplay/dungeon/generation.py#L653) |
| `DescentDungeonGenerator.generate` | 処理 | ダンジョン生成 | 下降型ダンジョンの区画・高低差・階段を生成する。 | 更新 `self.random`、`self.direction`、`degrees`、`self.connections`、`incoming`／呼出 `Random`、`self.random.choice`、`Dungeon`、`dungeon.set_tile`、`self._sector_edges`、`degrees.values`、`StairPlacementError`、`self._sector_elevation` | [663行](../game/system/gameplay/dungeon/generation.py#L663) |
| `DescentDungeonGenerator.populate` | 処理 | 初期配置 | — | 呼出 `spawn_floor` | [789行](../game/system/gameplay/dungeon/generation.py#L789) |
| `PatternDungeonGenerator` | クラス | ダンジョン生成 | 階層に依存せず、指定されたパターンから共通のDungeonを生成する。 | `__init__`、`generate`、`_rooms`、`_blank`、`_terraces`、`_maze`、`_obstacles`、`populate` | [798行](../game/system/gameplay/dungeon/generation.py#L798) |
| `PatternDungeonGenerator.__init__` | 処理 | ダンジョン生成 | — | 更新 `self.world`、`self.pattern_id`、`self.pattern`、`self.flat_elevation`、`self.settings`／呼出 `deepcopy`、`DungeonGenerator`、`Random` | [801行](../game/system/gameplay/dungeon/generation.py#L801) |
| `PatternDungeonGenerator.generate` | 処理 | ダンジョン生成 | 生成方式を選び、始点・全床への到達性・階層階段を確定する。 | 更新 `self.start`、`self.generated`、`self.random`／呼出 `Random`、`self._rooms`、`self._blank`、`self._terraces`、`self._obstacles`、`self._maze`、`dungeon.set_tile`、`dungeon.set_support_depth` | [822行](../game/system/gameplay/dungeon/generation.py#L822) |
| `PatternDungeonGenerator._rooms` | 処理 | ダンジョン生成 | — | 更新 `self.start`、`settings`／呼出 `self.random.choice`、`DescentDungeonGenerator`、`generator.generate`、`DungeonGenerator` | [873行](../game/system/gameplay/dungeon/generation.py#L873) |
| `PatternDungeonGenerator._blank` | 処理 | ダンジョン生成 | — | 呼出 `Dungeon`、`dungeon.set_elevation`、`dungeon.set_tile` | [897行](../game/system/gameplay/dungeon/generation.py#L897) |
| `PatternDungeonGenerator._terraces` | 処理 | ダンジョン生成 | — | 呼出 `dungeon.set_stair_block`、`dungeon.set_elevation` | [909行](../game/system/gameplay/dungeon/generation.py#L909) |
| `PatternDungeonGenerator._maze` | 処理 | ダンジョン生成 | — | 呼出 `dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.set_floor_kind`、`carve`、`stack.pop`、`self.random.choice`、`visited.add`、`stack.append` | [938行](../game/system/gameplay/dungeon/generation.py#L938) |
| `PatternDungeonGenerator._maze.carve` | 処理 | ダンジョン生成 | — | 呼出 `dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.set_floor_kind` | [947行](../game/system/gameplay/dungeon/generation.py#L947) |
| `PatternDungeonGenerator._obstacles` | 処理 | ダンジョン生成 | — | 呼出 `self.random.choice`、`self.random.randint`、`Room`、`room.overlaps`、`dungeon.set_tile`、`rectangles.append`、`StairPlacementError` | [969行](../game/system/gameplay/dungeon/generation.py#L969) |
| `PatternDungeonGenerator.populate` | 処理 | 初期配置 | 開始マスと空き平床に、主人公・敵・アイテムを配置する。 | 呼出 `spawn_floor` | [989行](../game/system/gameplay/dungeon/generation.py#L989) |

### game/system/gameplay/dungeon/spawn.py

生成後の床へ主人公・敵・アイテムを初期配置する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `spawn_floor` | 処理 | 初期配置 | ジェネレーターごとの予約条件を使い、従来の順で配置する。 | 呼出 `random.shuffle`、`_nearby_flat_cells`、`dungeon.place`、`Player`、`candidates.extend`、`Item`、`candidates.pop`、`Enemy` | [11行](../game/system/gameplay/dungeon/spawn.py#L11) |
| `_nearby_flat_cells` | 処理 | 初期配置 | 距離内にある、開始地点と同じ平床でつながった候補を返す。 | 呼出 `deque`、`dungeon.floor_height`、`queue.popleft`、`nearby.add`、`dungeon.can_step`、`seen.add`、`queue.append` | [44行](../game/system/gameplay/dungeon/spawn.py#L44) |

### game/system/gameplay/enemy/__init__.py

敵の行動選択。 パッケージ初期化のみ。

### game/system/gameplay/enemy/ai.py

敵の状況を読み、移動方向か使用する技を選ぶ。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `point_towards` | 処理 | 敵AI | — | 戻り値 `current`、`(1 if dx > 0 else -1, 0) if abs(dx) >= abs(dy) else (0, 1 if dy > 0 else -1)` | [11行](../game/system/gameplay/enemy/ai.py#L11) |
| `ally_blocks_player` | 処理 | 敵AI | — | 呼出 `battle.position`、`point_towards` | [19行](../game/system/gameplay/enemy/ai.py#L19) |
| `choose_enemy_action` | 処理 | 敵AI | 次の観察時刻と狙いを更新し、選んだ指示を戦闘側へ返す。 | 更新 `enemy.think_at`、`enemy.target`、`enemy.direction`、`enemy.approach_left`／呼出 `battle.position`、`ally_blocks_player`、`battle.phase`、`point_towards`、`battle.attack_cells` | [35行](../game/system/gameplay/enemy/ai.py#L35) |

### game/system/gameplay/exploration.py

探索の進行を管理し、入力の指示からマス移動を実行する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `Exploration` | クラス | ゲーム進行 | — | `__init__`、`_start_battle`、`step`、`move`、`take_move` | [11行](../game/system/gameplay/exploration.py#L11) |
| `Exploration.__init__` | 処理 | ゲーム進行 | — | 更新 `self.dungeon`、`self.move_duration_ms`、`self.ready_at`、`self.battle`、`self._move_serial`／呼出 `self._start_battle` | [12行](../game/system/gameplay/exploration.py#L12) |
| `Exploration._start_battle` | 処理 | ゲーム進行 | — | 呼出 `load_settings`、`BattleSpawn`、`BattleScene`、`positive`、`BattleSession`、`logger.info1` | [22行](../game/system/gameplay/exploration.py#L22) |
| `Exploration.step` | 処理 | ゲーム進行 | — | 呼出 `self.battle.step`、`logger.info1` | [38行](../game/system/gameplay/exploration.py#L38) |
| `Exploration.move` | 処理 | ゲーム進行 | — | 更新 `self.ready_at`、`self._pending_move`／呼出 `self.battle.move`、`self.dungeon.move_player`、`logger.info3` | [46行](../game/system/gameplay/exploration.py#L46) |
| `Exploration.take_move` | 処理 | ゲーム進行 | 移動とカウンターの踏み込みを、描画と到達処理へ一度だけ渡す。 | 更新 `self._move_serial`、`self.ready_at`、`self._pending_move`／呼出 `logger.info2` | [65行](../game/system/gameplay/exploration.py#L65) |

### game/system/logs/__init__.py

ログの出力処理とログファイル。 パッケージ初期化のみ。

### game/system/logs/tracing.py

重大度(INFO/WARN/ERROR)と詳細度(1/2/3)を独立して管理する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `DetailLogger` | クラス | ログ | — | `enabled`、`emit_detail` | [10行](../game/system/logs/tracing.py#L10) |
| `DetailLogger.enabled` | 処理 | ログ | — | 戻り値 `detail <= self.detail` | [13行](../game/system/logs/tracing.py#L13) |
| `DetailLogger.emit_detail` | 処理 | ログ | — | 呼出 `self.enabled`、`self.log` | [16行](../game/system/logs/tracing.py#L16) |
| `reset_trace_calls` | 処理 | ログ | — | 呼出 `_previous_calls.clear`、`_current_calls.clear` | [44行](../game/system/logs/tracing.py#L44) |
| `begin_trace_frame` | 処理 | ログ | 前フレームから続く同じメソッドは再出力しない。 | 呼出 `_previous_calls.clear`、`_previous_calls.update`、`_current_calls.clear` | [49行](../game/system/logs/tracing.py#L49) |
| `configure_logging` | 処理 | ログ | — | 更新 `logger.detail`／呼出 `reset_trace_calls`、`logger.removeHandler`、`handler.close`、`resolve`、`Path`、`log_dir.mkdir`、`logging.StreamHandler`、`logging.FileHandler` | [56行](../game/system/logs/tracing.py#L56) |
| `trace_method` | 処理 | ログ | — | 呼出 `inspect.signature`、`id`、`_current_calls.add`、`logger.info1`、`logger.enabled`、`signature.bind`、`bound.apply_defaults`、`join` | [74行](../game/system/logs/tracing.py#L74) |
| `trace_method.wrapped` | 処理 | ログ | — | 呼出 `id`、`_current_calls.add`、`logger.info1`、`logger.enabled`、`signature.bind`、`bound.apply_defaults`、`join`、`_repr.repr` | [78行](../game/system/logs/tracing.py#L78) |
| `trace_class` | 処理 | ログ | 通常メソッドは2、頻繁な描画・座標参照は3で記録する。 | 呼出 `items`、`vars`、`inspect.isfunction`、`trace_method` | [107行](../game/system/logs/tracing.py#L107) |
| `trace_class.decorate` | 処理 | ログ | — | 呼出 `items`、`vars`、`inspect.isfunction`、`trace_method` | [109行](../game/system/logs/tracing.py#L109) |

### game/system/operate.py

Pygameのキー入力をゲームへの指示に変換する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `OperateSettings` | クラス | 操作 | — | `move_up`、`move_down`、`move_left`、`move_right`、`quit` | [11行](../game/system/operate.py#L11) |
| `OperateSettings.load` | 処理 | 操作 | — | 呼出 `cls.from_dict`、`load_settings` | [19行](../game/system/operate.py#L19) |
| `OperateSettings.from_dict` | 処理 | 操作 | — | 更新 `codes`／呼出 `pygame.key.key_code`、`codes.values`、`cls` | [23行](../game/system/operate.py#L23) |
| `Operate` | クラス | 操作 | — | `__init__`、`track_event`、`held_direction`、`is_quit_event` | [41行](../game/system/operate.py#L41) |
| `Operate.__init__` | 処理 | 操作 | 方向と終了キー、長押し状態を用意する。 | 更新 `self.settings`、`self.directions`、`self._held_keys`／呼出 `OperateSettings.load` | [42行](../game/system/operate.py#L42) |
| `Operate.track_event` | 処理 | 操作 | 移動中もキーの押下・解放を記録。最後に押した方向を優先する。 | 呼出 `self._held_keys.clear`、`self._held_keys.append`、`self._held_keys.remove` | [52行](../game/system/operate.py#L52) |
| `Operate.held_direction` | 処理 | 操作 | — | 戻り値 `self.directions[self._held_keys[-1]] if self._held_keys else None` | [63行](../game/system/operate.py#L63) |
| `Operate.is_quit_event` | 処理 | 操作 | ウィンドウ終了イベントと設定された終了キーを判定する。 | 戻り値 `event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == self.settings.quit)` | [66行](../game/system/operate.py#L66) |
| `BattleReactionOperate` | クラス | 操作 | 方向キーの長押しと、反応キーの新規押下を受け付ける。 | `__init__`、`track` | [72行](../game/system/operate.py#L72) |
| `BattleReactionOperate.__init__` | 処理 | 操作 | 戦闘・シーン・速度キーの重複と短押し時間を検証する。 | 更新 `self.movement`、`self.attack_tap_ms`、`self.reaction_key`、`self.restart_key`、`self.slower_key`／呼出 `Operate`、`load_settings`、`pygame.key.key_code` | [75行](../game/system/operate.py#L75) |
| `BattleReactionOperate.track` | 処理 | 操作 | 方向キーを記録し、反応・解放・再挑戦・シーン・速度の指示を返す。 | 更新 `self._reaction_held`／呼出 `self.movement.track_event`、`self.movement.is_quit_event`、`pygame.key.get_pressed`、`self.scene_keys.index` | [92行](../game/system/operate.py#L92) |

### game/system/renderer.py

マップ座標を画面座標に変換して描画する。ゲーム状態は変更しない。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `battle_sprite_assets` | 処理 | 共通外見・描画 | 戦闘試遊と武器調整画面に同じ装備素材を選ぶ。 | 呼出 `pose.split`、`sword.items` | [26行](../game/system/renderer.py#L26) |
| `PlayerSprites` | クラス | 描画 | 方向別の待機・歩行コマと同一コマの遮蔽シルエットを保持する。 | `__init__`、`_squash_upper_half`、`_compose_layered_frame`、`face_move`、`update`、`rect` | [43行](../game/system/renderer.py#L43) |
| `PlayerSprites.__init__` | 処理 | 描画 | 前後の素材から方向別の待機・歩行画像と遮蔽マスクを作る。 | 更新 `self.direction`、`self.anchor`、`self.durations`、`self.frame_counts`、`self.frames`／呼出 `self.DIRECTIONS.values`、`direction_map.values`、`frame_sources.keys`、`frame_sources.values`、`flipped_sources.keys`、`direction_map.keys`、`flipped_sources.values`、`self._compose_layered_frame` | [49行](../game/system/renderer.py#L49) |
| `PlayerSprites._squash_upper_half` | 処理 | 描画 | 原寸の上半分だけを縮め、下半分との境目に揃える。 | 呼出 `image.get_size`、`image.subsurface`、`pygame.transform.scale`、`image.copy`、`result.fill`、`upper.get_rect`、`result.blit` | [125行](../game/system/renderer.py#L125) |
| `PlayerSprites._compose_layered_frame` | 処理 | 共通外見・描画 | パーツのキャンバス座標を保ち、Asepriteと同じ順に重ねる。 | 呼出 `resolve`、`Path`、`pygame.Surface`、`frame.rsplit`、`settings.get`、`get`、`walk_offsets.get`、`combat_legs.rsplit` | [137行](../game/system/renderer.py#L137) |
| `PlayerSprites.face_move` | 処理 | 描画 | マップの移動ベクトルを投影して画面方向の画像を選ぶ。 | 更新 `self.direction` | [187行](../game/system/renderer.py#L187) |
| `PlayerSprites.update` | 処理 | 描画 | 待機・歩行を切り替え、経過時間から表示画像と遮蔽形状を同時に選ぶ。 | 更新 `self.action`、`self._started_ms`、`self.frame_index`、`self.images`、`self.shapes`／呼出 `self.frames.items`、`self.masks.items` | [195行](../game/system/renderer.py#L195) |
| `PlayerSprites.rect` | 処理 | 描画 | — | 呼出 `self.images.get_rect` | [209行](../game/system/renderer.py#L209) |
| `TexturePalette` | クラス | 描画 | 画像配列の選択・面への投影・投影結果の再利用。 | `__init__`、`draw` | [213行](../game/system/renderer.py#L213) |
| `TexturePalette.__init__` | 処理 | 描画 | — | 更新 `self.cache_size`、`self.images`、`self.cache`／呼出 `OrderedDict`、`p.strip`、`Path`、`self.images.append`、`pygame.image.load` | [218行](../game/system/renderer.py#L218) |
| `TexturePalette.draw` | 処理 | 描画 | — | 更新 `self.cache`／呼出 `pygame.Surface`、`source.get_width`、`source.get_height`、`projected.set_at`、`source.get_at`、`self.cache.popitem`、`self.cache.move_to_end`、`target.blit` | [236行](../game/system/renderer.py#L236) |
| `MoveAnimation` | クラス | 描画 | — | `__init__`、`start`、`is_active`、`position`、`height`、`direction` | [271行](../game/system/renderer.py#L271) |
| `MoveAnimation.__init__` | 処理 | 描画 | — | 更新 `self.duration_ms`、`self._start`、`self._end`、`self._started_ms`、`self._start_height` | [272行](../game/system/renderer.py#L272) |
| `MoveAnimation.start` | 処理 | 描画 | — | 更新 `self._start`、`self._end`、`self._started_ms`、`self._start_height`、`self._end_height` | [281行](../game/system/renderer.py#L281) |
| `MoveAnimation.is_active` | 処理 | 描画 | — | 戻り値 `self._end is not None and now_ms - self._started_ms < self.duration_ms` | [288行](../game/system/renderer.py#L288) |
| `MoveAnimation.position` | 処理 | 描画 | — | 呼出 `self.is_active` | [291行](../game/system/renderer.py#L291) |
| `MoveAnimation.height` | 処理 | 描画 | — | 戻り値 `None`、`self._start_height + (self._end_height - self._start_height) * progress` | [302行](../game/system/renderer.py#L302) |
| `MoveAnimation.direction` | 処理 | 描画 | 最後に開始した移動の整数ベクトル。未移動ならNone。 | 戻り値 `None`、`(self._end[0] - self._start[0], self._end[1] - self._start[1])` | [309行](../game/system/renderer.py#L309) |
| `AttackStepAction` | クラス | 描画 | 敵味方共通の踏み込みと残心を描画座標だけに反映する。 | `__init__`、`position` | [316行](../game/system/renderer.py#L316) |
| `AttackStepAction.__init__` | 処理 | 描画 | — | 更新 `self.distance_tiles`／呼出 `isfinite` | [319行](../game/system/renderer.py#L319) |
| `AttackStepAction.position` | 処理 | 描画 | — | 戻り値 `origin`、`(x + dx * distance, y + dy * distance)` | [324行](../game/system/renderer.py#L324) |
| `EvadeEffect` | クラス | 描画 | 回避成立時に、主人公の左右に短い残光を描く。 | `__init__`、`progress`、`position`、`draw` | [347行](../game/system/renderer.py#L347) |
| `EvadeEffect.__init__` | 処理 | 描画 | — | 更新 `self.config`、`self.surface`／呼出 `pygame.Surface` | [350行](../game/system/renderer.py#L350) |
| `EvadeEffect.progress` | 処理 | 描画 | — | 戻り値 `None`、`elapsed / duration if 0 <= elapsed < duration else None` | [354行](../game/system/renderer.py#L354) |
| `EvadeEffect.position` | 処理 | 描画 | 回避の前半で後退し、残りの時間で元の描画位置へ戻す。 | 戻り値 `origin`、`(x - dx * distance, y - dy * distance)` | [361行](../game/system/renderer.py#L361) |
| `EvadeEffect.draw` | 処理 | 描画 | — | 呼出 `image.fill`、`image.get_rect`、`pygame.draw.line`、`target.blit` | [372行](../game/system/renderer.py#L372) |
| `SlashEffect` | クラス | 描画 | 剣の手元を中心に、先細りの剣跡を短時間描く。 | `__init__`、`draw` | [388行](../game/system/renderer.py#L388) |
| `SlashEffect.__init__` | 処理 | 描画 | — | 更新 `self.config`、`self.surface`／呼出 `pygame.Surface` | [391行](../game/system/renderer.py#L391) |
| `SlashEffect.draw` | 処理 | 描画 | — | 呼出 `self.surface.get_rect`、`radians`、`cos`、`sin`、`points.append`、`self.surface.fill`、`pygame.draw.polygon`、`target.blit` | [397行](../game/system/renderer.py#L397) |
| `HitFlashEffect` | クラス | 描画 | 命中した時刻から、被弾したキャラの表示色を短く点滅させる。 | `__init__`、`color_at`、`is_flashing`、`is_active`、`tint`、`position` | [425行](../game/system/renderer.py#L425) |
| `HitFlashEffect.__init__` | 処理 | 描画 | — | 更新 `self.duration_ms`、`self.interval_ms`、`self.flash_color`、`self.retreat_tiles`、`self.waist_sink_pixels` | [428行](../game/system/renderer.py#L428) |
| `HitFlashEffect.color_at` | 処理 | 描画 | — | 呼出 `self.is_flashing` | [437行](../game/system/renderer.py#L437) |
| `HitFlashEffect.is_flashing` | 処理 | 描画 | — | 呼出 `self.is_active` | [440行](../game/system/renderer.py#L440) |
| `HitFlashEffect.is_active` | 処理 | 描画 | — | 戻り値 `hit_at is not None and 0 <= now_ms - hit_at < self.duration_ms` | [444行](../game/system/renderer.py#L444) |
| `HitFlashEffect.tint` | 処理 | 描画 | 合成済みのスプライトを輪郭に沿って点滅色で描く。 | 呼出 `to_surface`、`pygame.mask.from_surface` | [447行](../game/system/renderer.py#L447) |
| `HitFlashEffect.position` | 処理 | 描画 | — | 呼出 `self.is_active` | [453行](../game/system/renderer.py#L453) |
| `WaistSinkEffect` | クラス | 描画 | 下半身を足元の線に揃えて縦に縮める。 | `apply` | [467行](../game/system/renderer.py#L467) |
| `WaistSinkEffect.apply` | 処理 | 描画 | — | 呼出 `body.get_size`、`pygame.Surface`、`lowered.blit`、`body.subsurface`、`pygame.transform.scale` | [471行](../game/system/renderer.py#L471) |
| `DungeonRenderer` | クラス | 描画 | — | `__init__`、`_draw_texture`、`_make_fade_circle`、`_prepare_fade_mask`、`map_to_screen`、`_diamond`、`wall_faces`、`wall_corners`、`_surface_color`、`_wall_profiles` | [485行](../game/system/renderer.py#L485) |
| `DungeonRenderer.__init__` | 処理 | 描画 | — | 更新 `self.screen`、`self.config`、`self.textures`、`self.colors`、`self.move_animation`／呼出 `load_settings`、`TexturePalette`、`resolve`、`Path`、`sprite_parts`、`CharacterAppearance`、`MoveAnimation`、`PlayerSprites` | [486行](../game/system/renderer.py#L486) |
| `DungeonRenderer._draw_texture` | 処理 | 描画 | — | 呼出 `self.textures.draw` | [525行](../game/system/renderer.py#L525) |
| `DungeonRenderer._make_fade_circle` | 処理 | 描画 | — | 呼出 `pygame.Surface`、`circle.fill`、`pygame.draw.circle` | [529行](../game/system/renderer.py#L529) |
| `DungeonRenderer._prepare_fade_mask` | 処理 | 描画 | — | 呼出 `self._fade_mask.fill`、`self.map_to_screen`、`self._fade_mask.blit`、`self._fade_circle.get_rect` | [542行](../game/system/renderer.py#L542) |
| `DungeonRenderer.map_to_screen` | 処理 | 描画 | マス中心の画面座標。論理座標は常に整数のまま管理する。 | 呼出 `self.screen.get_width`、`self.screen.get_height` | [549行](../game/system/renderer.py#L549) |
| `DungeonRenderer._diamond` | 処理 | 描画 | — | 戻り値 `[(cx, cy - hh), (cx + hw, cy), (cx, cy + hh), (cx - hw, cy)]` | [565行](../game/system/renderer.py#L565) |
| `DungeonRenderer.wall_faces` | 処理 | 描画 | — | 呼出 `faces.append` | [570行](../game/system/renderer.py#L570) |
| `DungeonRenderer.wall_corners` | 処理 | 描画 | 隣り合う2つの壁面がある角を必ずつなぐ。 | 呼出 `self.wall_faces`、`result.append` | [582行](../game/system/renderer.py#L582) |
| `DungeonRenderer._surface_color` | 処理 | 描画 | 診断表示のときだけ面の種類ごとの色を返す。 | 戻り値 `debug['colors'][kind] if debug['enabled'] else normal` | [593行](../game/system/renderer.py#L593) |
| `DungeonRenderer._wall_profiles` | 処理 | 描画 | 床標高から壁の両端を求め、階段上では連続した斜面にする。 | 更新 `profiles`、`self._wall_profile_source`、`self._wall_profile_cache`／呼出 `self.wall_faces` | [598行](../game/system/renderer.py#L598) |
| `DungeonRenderer._wall_ends` | 処理 | 描画 | 共有頂点から、開放端と天面を輪郭へ切り揃える端を求める。 | 更新 `self._wall_end_source`、`self._wall_end_cache`、`self._wall_cap_end_cache`、`self._wall_join_post_cache`／呼出 `profiles.items`、`append`、`joins.setdefault`、`joins.items`、`ends.append`、`cap_ends.append`、`posts.append`、`ends.items` | [621行](../game/system/renderer.py#L621) |
| `DungeonRenderer._wall_join_posts` | 処理 | 描画 | 別の床マスに属する壁が直角につながる位置を返す。 | 呼出 `self._wall_ends` | [662行](../game/system/renderer.py#L662) |
| `DungeonRenderer._draw_wall_join_post` | 処理 | 描画 | 共有頂点へ細い柱を重ね、別マスの壁の継ぎ目を閉じる。 | 呼出 `pygame.Rect`、`pygame.Surface`、`self._paint_wall_post`、`self._blit_wall_surface` | [667行](../game/system/renderer.py#L667) |
| `DungeonRenderer._paint_wall_post` | 処理 | 描画 | 柱本体と、壁より高い丸い柱頭を同じ座標系で描く。 | 呼出 `pygame.draw.rect`、`self._surface_color`、`self._draw_post_cap` | [682行](../game/system/renderer.py#L682) |
| `DungeonRenderer._draw_post_cap` | 処理 | 描画 | 円形の柱頭を斜めから見た楕円と、その厚みを描く。 | 呼出 `pygame.Rect`、`self._surface_color`、`pygame.draw.ellipse`、`roof.move`、`pygame.draw.rect` | [702行](../game/system/renderer.py#L702) |
| `DungeonRenderer._wall_cap_ends` | 処理 | 描画 | 接続する壁面が共有する左右の輪郭端を返す。 | 呼出 `self._wall_ends` | [714行](../game/system/renderer.py#L714) |
| `DungeonRenderer._trim_wall_cap_end` | 処理 | 描画 | 壁の縦輪郭から天面だけが飛び出さないように切る。 | 呼出 `clipped.append` | [719行](../game/system/renderer.py#L719) |
| `DungeonRenderer._draw_wall_face` | 処理 | 描画 | — | 呼出 `self._diamond`、`self._trim_wall_cap_end`、`pygame.Rect`、`pygame.Surface`、`pygame.draw.polygon`、`self._surface_color`、`local`、`self._draw_texture` | [734行](../game/system/renderer.py#L734) |
| `DungeonRenderer._blit_wall_surface` | 処理 | 描画 | 壁面と角を同じ円形透過マスクで合成する。 | 呼出 `pygame.Surface`、`mask.fill`、`mask.blit`、`target.blit`、`self.screen.blit` | [793行](../game/system/renderer.py#L793) |
| `DungeonRenderer._draw_wall_corner` | 処理 | 描画 | 既存壁面の共有頂点に天端と細い縦柱を合わせる。 | 呼出 `self._diamond`、`pygame.Rect`、`pygame.Surface`、`pygame.draw.polygon`、`self._surface_color`、`local`、`self._paint_wall_post`、`self._blit_wall_surface` | [804行](../game/system/renderer.py#L804) |
| `DungeonRenderer._draw_actor` | 処理 | 描画 | 主人公の合成画像、または敵のマーカーと影を描く。 | 呼出 `pygame.draw.ellipse`、`move`、`pygame.Rect`、`self.screen.blit`、`sprites.rect`、`pygame.draw.rect`、`pygame.draw.circle`、`self.small_font.render` | [835行](../game/system/renderer.py#L835) |
| `DungeonRenderer._player_visibility_snapshot` | 処理 | 描画 | 主人公の形と、遮蔽物が重なる前の画素を保存する。影は含めない。 | 呼出 `sprites.rect`、`full.clip`、`self.screen.get_rect`、`pygame.Surface`、`shape.blit`、`copy`、`self.screen.subsurface`、`move` | [853行](../game/system/renderer.py#L853) |
| `DungeonRenderer._draw_occluded_player` | 処理 | 描画 | 後から重なった地形の裏に、隠れた部分だけシルエットを描く。 | 呼出 `pygame.Surface`、`shape.get_at`、`self.screen.get_at`、`original.get_at`、`overlay.set_at`、`self.screen.blit` | [874行](../game/system/renderer.py#L874) |
| `DungeonRenderer._restore_player_over_floor` | 処理 | 描画 | 同じ標高の床が覆った主人公の画素だけを戻す。地形の描画順は変えない。 | 呼出 `pygame.Rect`、`floor_rect.inflate_ip`、`rect.clip`、`pygame.Surface`、`self._diamond`、`pygame.draw.polygon`、`pygame.draw.line`、`mask.get_at` | [887行](../game/system/renderer.py#L887) |
| `DungeonRenderer._floor_color` | 処理 | 描画 | 床と階段に共通の、標高に応じた明るさを返す。 | 戻り値 `tuple((min(255, round(channel + gain)) for channel in color))` | [914行](../game/system/renderer.py#L914) |
| `DungeonRenderer._cliff_edges` | 処理 | 描画 | 隣の床より高い、歩いて通過できない境界だけを返す。 | 呼出 `edges.append` | [923行](../game/system/renderer.py#L923) |
| `DungeonRenderer._draw_floor` | 処理 | 描画 | — | 呼出 `self._floor_color`、`self._diamond`、`pygame.draw.polygon`、`self._surface_color`、`self._draw_texture`、`pygame.draw.line` | [938行](../game/system/renderer.py#L938) |
| `DungeonRenderer._draw_stair_block` | 処理 | 描画 | — | 呼出 `treads.append`、`self.map_to_screen`、`pygame.draw.polygon`、`self._surface_color`、`self._draw_texture`、`self._floor_color` | [950行](../game/system/renderer.py#L950) |
| `DungeonRenderer._draw_level_stair` | 処理 | 描画 | 床下へ続く暗い開口部と、見えている踏み段を描く。 | 呼出 `pygame.draw.polygon`、`pygame.draw.line` | [981行](../game/system/renderer.py#L981) |
| `DungeonRenderer._support_faces` | 処理 | 描画 | 基準地面より下の土台で、隣の土台に隠れない南・東面を返す。 | 呼出 `faces.append` | [1000行](../game/system/renderer.py#L1000) |
| `DungeonRenderer._draw_riser` | 処理 | 描画 | — | 呼出 `self._diamond`、`pygame.draw.polygon`、`self._surface_color` | [1014行](../game/system/renderer.py#L1014) |
| `DungeonRenderer.draw` | 処理 | 描画 | カメラと移動補間を更新し、地形・キャラを奥行き順に描いて遮蔽表示を重ねる。 | 更新 `self.camera`、`self.camera_height`／呼出 `pygame.time.get_ticks`、`self.move_animation.is_active`、`self.player_sprites.face_move`、`self.player_sprites.update`、`self.move_animation.position`、`dungeon.surface_height`、`self._prepare_fade_mask`、`self.screen.fill` | [1021行](../game/system/renderer.py#L1021) |
| `WeaponAction` | クラス | 描画 | 戦闘描画が武器ごとの動作に求めるインターフェース。 | `plant_fraction`、`draw`、`draw_walk` | [1185行](../game/system/renderer.py#L1185) |
| `WeaponAction.plant_fraction` | 処理 | 描画 | 踏み込み完了位置の割合を描画側へ渡す契約。 | — | [1189行](../game/system/renderer.py#L1189) |
| `WeaponAction.draw` | 処理 | 描画 | 指定した方向・所作・進行度で武器付きのキャラを描画する契約。 | — | [1191行](../game/system/renderer.py#L1191) |
| `WeaponAction.draw_walk` | 処理 | 描画 | 現在の歩行コマに合わせて武器を描画する契約。 | — | [1195行](../game/system/renderer.py#L1195) |
| `OneHandedSwordAction` | クラス | 描画 | 片手剣の構え・振り・残心を、体と腕のパーツから描く。 | `__init__`、`_load_walk_grips`、`draw_walk`、`draw`、`_load_poses`、`_lean_body`、`_attachment_point`、`_make_sword`、`_weapon_pose`、`_swing_angle` | [1198行](../game/system/renderer.py#L1198) |
| `OneHandedSwordAction.__init__` | 処理 | 描画 | — | 更新 `self.config`、`self.plant_fraction`、`self._swing_end`、`self._canvas`、`self._size`／呼出 `directional.get`、`self._direction_tuning.values`、`self._make_sword`、`SlashEffect`、`self._load_walk_grips`、`image.get_width`、`self._sword_images.values`、`pygame.Surface` | [1201行](../game/system/renderer.py#L1201) |
| `OneHandedSwordAction._load_walk_grips` | 処理 | 描画 | 歩行コマの手元を上下動・左右反転込みで表示座標に換算する。 | 更新 `grips`、`point.x`／呼出 `parts.items`、`flip_sources.get`、`frame.rsplit`、`get`、`offsets.get`、`self._attachment_point`、`grips.append` | [1239行](../game/system/renderer.py#L1239) |
| `OneHandedSwordAction.draw_walk` | 処理 | 描画 | — | 呼出 `self._draw_sword`、`pygame.Vector2` | [1262行](../game/system/renderer.py#L1262) |
| `OneHandedSwordAction.draw` | 処理 | 描画 | 所作に応じて武器・腕・胴体・傾き・剣跡を合成する。 | 呼出 `self._body_tilt.get`、`destination.fill`、`destination.get_rect`、`image.copy`、`image.set_alpha`、`self._weapon_pose`、`destination.blit`、`arm.get_rect` | [1266行](../game/system/renderer.py#L1266) |
| `OneHandedSwordAction._load_poses` | 処理 | 描画 | 向きと所作別の上半身・脚・腕・手元を準備する。 | 更新 `bodies`、`arms`／呼出 `PlayerSprites._compose_layered_frame`、`pygame.transform.scale`、`pygame.transform.flip`、`resolve`、`Path`、`pygame.image.load`、`image.get_size`、`parts.items` | [1321行](../game/system/renderer.py#L1321) |
| `OneHandedSwordAction._load_poses.compose` | 処理 | 描画 | — | 呼出 `PlayerSprites._compose_layered_frame`、`pygame.transform.scale`、`pygame.transform.flip` | [1328行](../game/system/renderer.py#L1328) |
| `OneHandedSwordAction._load_poses.load_drawn` | 処理 | 描画 | — | 呼出 `resolve`、`Path`、`pygame.image.load`、`image.get_size` | [1337行](../game/system/renderer.py#L1337) |
| `OneHandedSwordAction._load_poses.place_drawn` | 処理 | 描画 | — | 呼出 `pygame.transform.scale`、`pygame.transform.flip` | [1344行](../game/system/renderer.py#L1344) |
| `OneHandedSwordAction._lean_body` | 処理 | 描画 | 腰より上を前方にずらし、肩にも同じずれを適用する。 | 呼出 `body.get_size`、`pygame.Surface`、`leaned.blit` | [1406行](../game/system/renderer.py#L1406) |
| `OneHandedSwordAction._attachment_point` | 処理 | 描画 | — | 呼出 `pygame.Vector2` | [1423行](../game/system/renderer.py#L1423) |
| `OneHandedSwordAction._make_sword` | 処理 | 描画 | 手元を画像の中心に置いた近接武器の試作用画像を作る。 | 呼出 `pygame.Surface`、`pygame.draw.polygon`、`pygame.draw.lines`、`pygame.draw.line` | [1428行](../game/system/renderer.py#L1428) |
| `OneHandedSwordAction._weapon_pose` | 処理 | 描画 | 腕を肩の周りに回し、描画位置と回転後の剣の手元を返す。 | 呼出 `self._swing_angle`、`config.get`、`pygame.Vector2`、`pygame.transform.rotate`、`arm.set_alpha`、`grip.rotate` | [1441行](../game/system/renderer.py#L1441) |
| `OneHandedSwordAction._swing_angle` | 処理 | 描画 | 斬撃の中間点を経由し、角度の境界をまたぐ場合も短い方向に回す。 | 戻り値 `start + delta * fraction` | [1487行](../game/system/renderer.py#L1487) |
| `OneHandedSwordAction._draw_sword` | 処理 | 描画 | — | 呼出 `pygame.transform.rotate`、`sword.set_alpha`、`target.blit`、`sword.get_rect` | [1494行](../game/system/renderer.py#L1494) |
| `BattleRenderer` | クラス | 描画 | 固定戦闘マップをクォータービューで描く。論理位置は変更しない。 | `__init__`、`_depth`、`map_to_screen`、`_tile_corners`、`_text`、`_actor_position`、`_visual_action`、`_draw_actor`、`_draw_battle_marker`、`_draw_player_sprite` | [1503行](../game/system/renderer.py#L1503) |
| `BattleRenderer.__init__` | 処理 | 描画 | — | 更新 `self.screen`、`self.config`、`self._attack_step`、`self._evade_effect`、`self._hit_flash`／呼出 `load_settings`、`AttackStepAction`、`EvadeEffect`、`HitFlashEffect`、`battle_sprite_assets`、`PlayerSprites`、`sword.values`、`pygame.Surface` | [1506行](../game/system/renderer.py#L1506) |
| `BattleRenderer._depth` | 処理 | 描画 | — | 戻り値 `x * self._screen_y[0] + y * self._screen_y[1]` | [1571行](../game/system/renderer.py#L1571) |
| `BattleRenderer.map_to_screen` | 処理 | 描画 | — | 呼出 `self._depth` | [1575行](../game/system/renderer.py#L1575) |
| `BattleRenderer._tile_corners` | 処理 | 描画 | — | 呼出 `self.map_to_screen` | [1580行](../game/system/renderer.py#L1580) |
| `BattleRenderer._text` | 処理 | 描画 | — | 呼出 `self.screen.blit`、`font.render` | [1586行](../game/system/renderer.py#L1586) |
| `BattleRenderer._actor_position` | 処理 | 描画 | — | 更新 `self._animations`、`self._serials`、`animation.duration_ms`／呼出 `MoveAnimation`、`animation.position`、`animation.start`、`battle.position`、`self._visual_action`、`self._attack_step.position`、`self._evade_effect.progress`、`self._evade_effect.position` | [1590行](../game/system/renderer.py#L1590) |
| `BattleRenderer._visual_action` | 処理 | 描画 | 通常の所作と、即時カウンターの描画専用所作を選ぶ。 | 呼出 `action.phase_at` | [1614行](../game/system/renderer.py#L1614) |
| `BattleRenderer._draw_actor` | 処理 | 描画 | — | 呼出 `self.map_to_screen`、`self._actor_position`、`battle.reaction_phase`、`pygame.draw.ellipse`、`self._evade_effect.progress`、`self._evade_effect.draw`、`self._hit_flash.is_flashing`、`self._draw_player_sprite` | [1624行](../game/system/renderer.py#L1624) |
| `BattleRenderer._draw_battle_marker` | 処理 | 描画 | — | 呼出 `pygame.Surface`、`self._depth`、`hypot`、`pygame.draw.circle`、`pygame.draw.line`、`WaistSinkEffect.apply`、`self.screen.blit` | [1660行](../game/system/renderer.py#L1660) |
| `BattleRenderer._draw_player_sprite` | 処理 | 描画 | 主人公の所作に合わせてコマを選び、溜めの間だけ点滅する。 | 呼出 `self._visual_action`、`self._hit_flash.is_active`、`action.phase_at`、`self._evade_effect.progress`、`walk.face_move`、`self._animations.is_active`、`walk.update`、`walk.rect` | [1681行](../game/system/renderer.py#L1681) |
| `BattleRenderer._state_label` | 処理 | 描画 | — | 呼出 `battle.phase`、`self._visual_action`、`action.phase_at` | [1733行](../game/system/renderer.py#L1733) |
| `BattleRenderer._draw_hud` | 処理 | 描画 | 試遊速度・HP・所作タイムライン・メッセージ・操作案内を描く。 | 呼出 `self._text`、`battle.reaction_phase`、`self._state_label`、`self._visual_action`、`action.phase_at`、`pygame.Rect`、`pygame.draw.rect`、`keyname` | [1757行](../game/system/renderer.py#L1757) |
| `BattleRenderer.draw` | 処理 | 描画 | 床と攻撃範囲、奥行き順のキャラ、反応対象、HUDを描く。 | 更新 `self._session`、`highlights`／呼出 `self._animations.clear`、`self._serials.clear`、`self._player_walk.update`、`self.screen.fill`、`battle.can_act`、`battle.reaction_target`、`battle.reaction_phase`、`battle.attack_cells` | [1810行](../game/system/renderer.py#L1810) |

### test/__init__.py

動作確認テスト。 パッケージ初期化のみ。

### test/conftest.py

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `dungeon` | 処理 | 検証・テスト環境 | — | 呼出 `Dungeon`、`world.place`、`Player` | [7行](../test/conftest.py#L7) |

### test/full/test_battle.py

複数敵・マス移動・フェーズ・回避権・カウンターの仕様検証。 pytestの収集ケース数 46件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `make` | 処理 | 検証・戦闘 | — | 更新 `enemy.think_at`／呼出 `BattleSession` | [11行](../test/full/test_battle.py#L11) |
| `place` | 処理 | 検証・戦闘 | — | 呼出 `session.world.remove_actor`、`session.world.place` | [18行](../test/full/test_battle.py#L18) |
| `aim` | 処理 | 検証・戦闘 | — | 更新 `enemy.direction`／呼出 `place`、`session.attack` | [23行](../test/full/test_battle.py#L23) |
| `active` | 処理 | 検証・戦闘 | — | 更新 `actor.action`、`actor.cycle`／呼出 `BattleAction` | [29行](../test/full/test_battle.py#L29) |
| `test_rear_enemy_waits_for_next_observation_when_an_ally_blocks_the_player` | テスト定義 | 検証・戦闘 | rear enemy waits for next observation when an ally blocks the player | 更新 `rear.think_at`／呼出 `make`、`place`、`session.step`、`session.position` | [34行](../test/full/test_battle.py#L34) |
| `test_enemy_attack_already_started_cannot_hit_through_an_ally` | テスト定義 | 検証・戦闘 | enemy attack already started cannot hit through an ally | 呼出 `make`、`aim`、`session.position`、`session.attack_cells`、`place`、`session.step` | [54行](../test/full/test_battle.py#L54) |
| `test_multiple_enemies_have_independent_timing_and_attack_sequences` | テスト定義 | 検証・戦闘 | multiple enemies have independent timing and attack sequences | 呼出 `make`、`session.attack`、`session.step`、`session.phase` | [66行](../test/full/test_battle.py#L66) |
| `test_arrow_move_is_cardinal_and_immediate_without_threat` | テスト定義 | 検証・戦闘 | arrow move is cardinal and immediate without threat | 呼出 `make`、`session.move`、`session.position`、`pytest.raises` | [80行](../test/full/test_battle.py#L80) |
| `test_charged_hit_interrupts_enemy_without_counting_as_a_counter` | テスト定義 | 検証・戦闘 | charged hit interrupts enemy without counting as a counter | 呼出 `make`、`aim`、`session.attack`、`session.step`、`session.phase` | [89行](../test/full/test_battle.py#L89) |
| `test_side_and_recovery_bonuses_stack_and_rear_stays_normal` | テスト定義 | 検証・戦闘 | side and recovery bonuses stack and rear stays normal | 更新 `enemy.action.started_ms`／呼出 `make`、`aim`、`session.attack`、`session.step` | [102行](../test/full/test_battle.py#L102) |
| `test_enemy_can_also_punish_player_recovery` | テスト定義 | 検証・戦闘 | enemy can also punish player recovery | 更新 `session.player.action.started_ms`／呼出 `make`、`aim`、`active`、`session.attack`、`session.step` | [114行](../test/full/test_battle.py#L114) |
| `test_enemy_moves_reserve_destination_in_id_order` | テスト定義 | 検証・戦闘 | enemy moves reserve destination in id order | 更新 `first.target`、`second.target`、`first.approach_left`、`second.approach_left`、`first.think_at`／呼出 `make`、`place`、`session.step`、`session.position` | [126行](../test/full/test_battle.py#L126) |
| `test_tracking_enemy_only_tracks_during_configured_phase` | テスト定義 | 検証・戦闘 | tracking enemy only tracks during configured phase | 呼出 `make`、`aim`、`place`、`session.step`、`session.phase` | [139行](../test/full/test_battle.py#L139) |
| `test_death_clears_occupancy_and_retains_last_position` | テスト定義 | 検証・戦闘 | death clears occupancy and retains last position | 更新 `enemy.hp`／呼出 `make`、`aim`、`active`、`session.step`、`session.position` | [153行](../test/full/test_battle.py#L153) |
| `test_frame_partition_does_not_change_hits_or_enemy_decisions` | テスト定義 | 検証・戦闘 | frame partition does not change hits or enemy decisions | 呼出 `BattleSession`、`a.step`、`b.step`、`a.position`、`b.position` | [165行](../test/full/test_battle.py#L165) |
| `test_bad_or_missing_battle_settings_are_rejected` | テスト定義 | 検証・戦闘 | bad or missing battle settings are rejected | 呼出 `copy.deepcopy`、`load_settings`、`pytest.raises`、`BattleSession` | [175行](../test/full/test_battle.py#L175) |
| `test_basic_movement_and_weak_attack_can_win_without_counters` | テスト定義 | 検証・戦闘 | basic movement and weak attack can win without counters | 更新 `player.direction`／呼出 `BattleSession`、`session.can_act`、`session.position`、`session.phase`、`session.attack_cells`、`session.world.can_step`、`session.move`、`session.attack` | [184行](../test/full/test_battle.py#L184) |
| `test_attack_phase_has_a_pre_impact_evade_window_and_exact_hit_time` | テスト定義 | 検証・戦闘 | attack phase has a pre impact evade window and exact hit time | 呼出 `make`、`aim`、`active`、`session.step`、`session.phase`、`session.press_space`、`other.step` | [224行](../test/full/test_battle.py#L224) |
| `test_impact_delay_must_be_defined_inside_attack_phase` | テスト定義 | 検証・戦闘 | impact delay must be defined inside attack phase | 更新 `attack`／呼出 `copy.deepcopy`、`load_settings`、`pytest.raises`、`BattleSession` | [248行](../test/full/test_battle.py#L248) |
| `test_space_hold_fires_once_at_configured_time_without_releasing` | テスト定義 | 検証・戦闘 | space hold fires once at configured time without releasing | 呼出 `make`、`place`、`session.press_attack`、`session.move`、`session.step`、`session.phase`、`session.release_attack` | [259行](../test/full/test_battle.py#L259) |
| `test_short_space_release_starts_weak_attack` | テスト定義 | 検証・戦闘 | short space release starts weak attack | 更新 `enemy.action.started_ms`／呼出 `make`、`aim`、`session.press_attack`、`session.step`、`session.release_attack` | [279行](../test/full/test_battle.py#L279) |
| `test_release_during_charge_after_tap_window_starts_weak_attack` | テスト定義 | 検証・戦闘 | release during charge after tap window starts weak attack | 呼出 `make`、`place`、`session.press_attack`、`session.step`、`session.release_attack` | [293行](../test/full/test_battle.py#L293) |
| `test_release_after_auto_fire_does_not_cancel_or_add_weak_attack` | テスト定義 | 検証・戦闘 | release after auto fire does not cancel or add weak attack | 呼出 `make`、`place`、`session.press_attack`、`session.step`、`session.release_attack` | [308行](../test/full/test_battle.py#L308) |
| `test_focus_loss_cancels_pending_charge_without_a_ghost_hit` | テスト定義 | 検証・戦闘 | focus loss cancels pending charge without a ghost hit | 呼出 `make`、`place`、`session.press_attack`、`session.step`、`session.cancel_attack_input` | [322行](../test/full/test_battle.py#L322) |
| `test_hold_duration_can_be_changed_in_yaml_without_changing_each_phase` | テスト定義 | 検証・戦闘 | hold duration can be changed in yaml without changing each phase | 更新 `settings`／呼出 `copy.deepcopy`、`load_settings`、`BattleSession`、`pytest.raises` | [336行](../test/full/test_battle.py#L336) |
| `test_advance_toward_enemy_uses_normal_movement` | テスト定義 | 検証・戦闘 | advance toward enemy uses normal movement | 呼出 `make`、`aim`、`session.move`、`session.position` | [346行](../test/full/test_battle.py#L346) |
| `test_space_reaction_is_consumed_once_and_resolved_at_impact` | テスト定義 | 検証・戦闘 | space reaction is consumed once and resolved at impact | 呼出 `make`、`aim`、`session.step`、`session.reaction_phase`、`session.press_space`、`session.react` | [355行](../test/full/test_battle.py#L355) |
| `test_space_is_closed_during_slash_after_impact` | テスト定義 | 検証・戦闘 | space is closed during slash after impact | 呼出 `make`、`aim`、`session.step`、`session.phase`、`session.reaction_phase`、`session.press_space` | [383行](../test/full/test_battle.py#L383) |
| `test_space_requires_release_across_enemy_cycles` | テスト定義 | 検証・操作・戦闘 | space requires release across enemy cycles | 呼出 `monkeypatch.setenv`、`pygame.display.init`、`make`、`BattleReactionOperate`、`pygame.event.Event`、`aim`、`controls.track`、`session.step` | [393行](../test/full/test_battle.py#L393) |
| `test_space_targets_only_enemies_in_front_whose_attacks_reach_player` | テスト定義 | 検証・戦闘 | space targets only enemies in front whose attacks reach player | 呼出 `make`、`session.world.set_tile`、`aim`、`session.reaction_target`、`session.react` | [424行](../test/full/test_battle.py#L424) |
| `test_enemy_with_longer_reach_can_be_evaded_without_moving` | テスト定義 | 検証・戦闘 | enemy with longer reach can be evaded without moving | 呼出 `make`、`aim`、`session.step`、`session.press_space`、`session.position` | [436行](../test/full/test_battle.py#L436) |
| `test_counter_steps_exactly_one_tile_only_through_an_open_cell` | テスト定義 | 検証・戦闘 | counter steps exactly one tile only through an open cell | 呼出 `make`、`place`、`session.world.set_tile`、`session.world.set_elevation`、`aim`、`session.step`、`session.press_space`、`session.release_attack` | [450行](../test/full/test_battle.py#L450) |
| `test_overlapping_attacks_prioritize_actual_hit_and_ties_trade` | テスト定義 | 検証・戦闘 | overlapping attacks prioritize actual hit and ties trade | 更新 `enemy.action.spec`／呼出 `make`、`aim`、`replace`、`session.attack`、`session.step` | [482行](../test/full/test_battle.py#L482) |
| `test_enemy_can_hit_first_when_player_attacks_at_end_of_recovery` | テスト定義 | 検証・戦闘 | enemy can hit first when player attacks at end of recovery | 更新 `enemy.action.started_ms`、`enemy.profile`、`enemy.attacks`／呼出 `make`、`aim`、`replace`、`session.phase`、`session.press_space`、`session.step` | [493行](../test/full/test_battle.py#L493) |
| `test_space_normal_attack_hits_an_idle_enemy` | テスト定義 | 検証・戦闘 | space normal attack hits an idle enemy | 更新 `enemy.think_at`／呼出 `BattleSession`、`place`、`session.press_space`、`session.release_attack`、`session.step` | [507行](../test/full/test_battle.py#L507) |
| `test_space_does_not_fall_back_to_attack_during_a_committed_enemy_cycle` | テスト定義 | 検証・戦闘 | space does not fall back to attack during a committed enemy cycle | 呼出 `BattleSession`、`aim`、`session.step`、`session.press_space`、`session.phase`、`session.release_attack` | [522行](../test/full/test_battle.py#L522) |

### test/full/test_configuration.py

pytestの収集ケース数 4件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_yaml_comments_and_nested_settings` | テスト定義 | 検証・設定 | yaml comments and nested settings | 呼出 `monkeypatch.setattr`、`write_text`、`configuration.load_settings` | [6行](../test/full/test_configuration.py#L6) |
| `test_non_mapping_yaml_is_rejected` | テスト定義 | 検証・設定 | non mapping yaml is rejected | 呼出 `monkeypatch.setattr`、`write_text`、`pytest.raises`、`configuration.load_settings` | [14行](../test/full/test_configuration.py#L14) |

### test/full/test_dungeon.py

pytestの収集ケース数 6件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_floor_generation_and_independent_rows` | テスト定義 | 検証・ダンジョン状態 | floor generation and independent rows | 呼出 `dungeon.set_tile` | [6行](../test/full/test_dungeon.py#L6) |
| `test_item_is_collected_only_once` | テスト定義 | 検証・ダンジョン状態 | item is collected only once | 呼出 `Item`、`dungeon.place`、`dungeon.move_player` | [12行](../test/full/test_dungeon.py#L12) |
| `test_invalid_moves_and_duplicate_placement` | テスト定義 | 検証・ダンジョン状態 | invalid moves and duplicate placement | 呼出 `pytest.raises`、`dungeon.move_player`、`Player`、`dungeon.place`、`Item`、`dungeon.set_tile` | [22行](../test/full/test_dungeon.py#L22) |
| `test_enemy_moves_without_collecting_item` | テスト定義 | 検証・ダンジョン状態 | enemy moves without collecting item | 呼出 `Enemy`、`Item`、`dungeon.place`、`dungeon.move_actor`、`dungeon.position_of` | [36行](../test/full/test_dungeon.py#L36) |
| `test_returned_arrays_cannot_change_internal_state` | テスト定義 | 検証・ダンジョン状態 | returned arrays cannot change internal state | 更新 `dungeon.terrain`、`dungeon.actors` | [45行](../test/full/test_dungeon.py#L45) |
| `test_level_stair_is_separate_from_elevation_stair_and_emits_event` | テスト定義 | 検証・ダンジョン状態 | level stair is separate from elevation stair and emits event | 呼出 `dungeon.set_level_stair`、`dungeon.move_player` | [52行](../test/full/test_dungeon.py#L52) |

### test/full/test_dungeon_patterns.py

pytestの収集ケース数 24件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_patterns_connect_populate_and_reproduce` | テスト定義 | 検証・初期配置 | patterns connect populate and reproduce | 更新 `world`／呼出 `deepcopy`、`load_settings`、`PatternDungeonGenerator`、`generator.generate`、`dungeon.reachable_from`、`generator.populate` | [13行](../test/full/test_dungeon_patterns.py#L13) |
| `test_generated_floor_supports_approach_counter_and_resuming_exploration` | テスト定義 | 検証・ダンジョン生成 | generated floor supports approach counter and resuming exploration | 更新 `settings`、`enemy.hp`／呼出 `load_settings`、`PatternDungeonGenerator`、`generator.generate`、`generator.populate`、`Exploration`、`battle.position`、`exploration.move`、`exploration.take_move` | [49行](../test/full/test_dungeon_patterns.py#L49) |
| `test_void_blocks_movement_and_clears_terrain_data` | テスト定義 | 検証・ダンジョン生成 | void blocks movement and clears terrain data | 呼出 `Dungeon`、`dungeon.place`、`Player`、`dungeon.set_level_stair`、`dungeon.set_tile`、`dungeon.move_player`、`pytest.raises`、`dungeon.set_stair_block` | [83行](../test/full/test_dungeon_patterns.py#L83) |
| `test_void_has_no_wall_faces` | テスト定義 | 検証・ダンジョン生成 | void has no wall faces | 更新 `terrain`／呼出 `object.__new__`、`renderer.wall_faces` | [100行](../test/full/test_dungeon_patterns.py#L100) |
| `test_pattern_configuration_errors_are_explicit` | テスト定義 | 検証・ダンジョン生成 | pattern configuration errors are explicit | 呼出 `load_settings`、`pytest.raises`、`PatternDungeonGenerator` | [109行](../test/full/test_dungeon_patterns.py#L109) |
| `test_south_terraces_connect_multiple_height_steps` | テスト定義 | 検証・ダンジョン生成 | south terraces connect multiple height steps | 更新 `definitions`、`world`／呼出 `load_settings`、`PatternDungeonGenerator`、`generator.generate`、`dungeon.reachable_from` | [120行](../test/full/test_dungeon_patterns.py#L120) |
| `test_single_room_keeps_player_off_level_stair` | テスト定義 | 検証・ダンジョン生成 | single room keeps player off level stair | 更新 `world`／呼出 `load_settings`、`PatternDungeonGenerator`、`generator.generate`、`generator.populate` | [132行](../test/full/test_dungeon_patterns.py#L132) |
| `test_island_supports_change_only_appearance` | テスト定義 | 検証・ダンジョン生成 | island supports change only appearance | 更新 `world`／呼出 `load_settings`、`PatternDungeonGenerator`、`generator.generate`、`generate`、`supported.reachable_from`、`plain.reachable_from` | [143行](../test/full/test_dungeon_patterns.py#L143) |
| `test_support_faces_hide_internal_seams_and_extend_below_bridges` | テスト定義 | 検証・ダンジョン生成 | support faces hide internal seams and extend below bridges | 更新 `depths`、`terrain`／呼出 `object.__new__`、`renderer._support_faces` | [162行](../test/full/test_dungeon_patterns.py#L162) |

### test/full/test_elevation.py

pytestの収集ケース数 53件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_stairs_allow_round_trip_but_cliffs_do_not` | テスト定義 | 検証・ダンジョン状態 | stairs allow round trip but cliffs do not | 呼出 `Dungeon`、`dungeon.set_stair_block`、`dungeon.set_elevation`、`dungeon.place`、`Player`、`dungeon.move_player`、`dungeon.floor_height` | [10行](../test/full/test_elevation.py#L10) |
| `test_half_height_without_stairs_is_not_climbable` | テスト定義 | 検証・ダンジョン状態 | half height without stairs is not climbable | 呼出 `Dungeon`、`dungeon.set_elevation`、`dungeon.place`、`Player`、`dungeon.move_player` | [30行](../test/full/test_elevation.py#L30) |
| `test_height_arrays_are_copies_and_invalid_changes_are_rejected` | テスト定義 | 検証・ダンジョン状態 | height arrays are copies and invalid changes are rejected | 更新 `dungeon.elevations`／呼出 `Dungeon`、`dungeon.set_elevation`、`dungeon.floor_height`、`dungeon.set_tile`、`pytest.raises` | [37行](../test/full/test_elevation.py#L37) |
| `test_generated_elevation_sections_keep_all_floors_reachable` | テスト定義 | 検証・ダンジョン状態 | generated elevation sections keep all floors reachable | 呼出 `load_settings`、`DungeonGenerator`、`generator.generate`、`deque`、`queue.popleft`、`dungeon.can_step`、`seen.add`、`queue.append` | [52行](../test/full/test_elevation.py#L52) |
| `test_seed_reproduces_heights_and_stair_directions` | テスト定義 | 検証・ダンジョン状態 | seed reproduces heights and stair directions | 呼出 `load_settings`、`DungeonGenerator`、`generator.generate` | [75行](../test/full/test_elevation.py#L75) |
| `test_vertical_animation_is_continuous` | テスト定義 | 検証・描画 | vertical animation is continuous | 呼出 `MoveAnimation`、`animation.start`、`animation.height` | [84行](../test/full/test_elevation.py#L84) |
| `test_each_height_and_stair_axis_can_be_walked_up_and_down` | テスト定義 | 検証・ダンジョン状態 | each height and stair axis can be walked up and down | 呼出 `Dungeon`、`dungeon.set_stair_block`、`dungeon.set_elevation`、`dungeon.place`、`Player`、`dungeon.move_player`、`dungeon.floor_height` | [96行](../test/full/test_elevation.py#L96) |
| `test_flat_sections_need_no_stairs_when_corridor_level_matches` | テスト定義 | 検証・ダンジョン状態 | flat sections need no stairs when corridor level matches | 呼出 `load_settings`、`generate`、`DungeonGenerator` | [112行](../test/full/test_elevation.py#L112) |
| `test_stair_block_connects_edges_and_has_continuous_surface` | テスト定義 | 検証・ダンジョン状態 | stair block connects edges and has continuous surface | 更新 `copied`／呼出 `Dungeon`、`dungeon.set_stair_block`、`dungeon.edge_height`、`dungeon.surface_height`、`pytest.approx` | [122行](../test/full/test_elevation.py#L122) |
| `test_sections_keep_assigned_elevation_except_stair_entrances` | テスト定義 | 検証・ダンジョン状態 | sections keep assigned elevation except stair entrances | 呼出 `load_settings`、`DungeonGenerator`、`generator.generate`、`dungeon.in_bounds` | [136行](../test/full/test_elevation.py#L136) |
| `test_stair_block_renders_treads_without_changing_map` | テスト定義 | 検証・描画 | stair block renders treads without changing map | 呼出 `monkeypatch.setenv`、`pygame.init`、`Dungeon`、`pygame.Surface`、`DungeonRenderer`、`dungeon.set_stair_block`、`screen.fill`、`renderer._draw_stair_block` | [160行](../test/full/test_elevation.py#L160) |
| `test_generated_three_block_stair_chain_connects_height_one_to_four` | テスト定義 | 検証・ダンジョン状態 | generated three block stair chain connects height one to four | 更新 `generator.rooms`／呼出 `load_settings`、`DungeonGenerator`、`Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`Room`、`generator._connect_elevations`、`dungeon.reachable_from` | [186行](../test/full/test_elevation.py#L186) |
| `test_corridor_stairs_cover_all_three_lanes` | テスト定義 | 検証・ダンジョン状態 | corridor stairs cover all three lanes | 更新 `generator.rooms`／呼出 `load_settings`、`DungeonGenerator`、`Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`Room`、`generator._connect_elevations`、`dungeon.reachable_from` | [214行](../test/full/test_elevation.py#L214) |
| `test_room_stairs_run_parallel_to_cliff_and_turn_at_one_tile_landing` | テスト定義 | 検証・ダンジョン状態 | room stairs run parallel to cliff and turn at one tile landing | 更新 `generator.rooms`／呼出 `load_settings`、`DungeonGenerator`、`Dungeon`、`dungeon.set_tile`、`Room`、`dungeon.set_elevation`、`generator._connect_elevations`、`dungeon.floor_height` | [243行](../test/full/test_elevation.py#L243) |

### test/full/test_generation.py

pytestの収集ケース数 70件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `make_generator` | 処理 | 検証・ダンジョン生成 | — | 呼出 `load_settings`、`settings.update`、`DungeonGenerator` | [9行](../test/full/test_generation.py#L9) |
| `test_descent_generator_scales_and_connects_elevation_bands` | テスト定義 | 検証・ダンジョン生成 | descent generator scales and connects elevation bands | 更新 `degrees`／呼出 `load_settings`、`DescentDungeonGenerator`、`generator.generate`、`degrees.values`、`dungeon.reachable_from`、`dungeon.floor_height`、`generator.populate` | [20行](../test/full/test_generation.py#L20) |
| `test_descent_rooms_include_small_and_nearly_full_sector_sizes` | テスト定義 | 検証・ダンジョン生成 | descent rooms include small and nearly full sector sizes | 呼出 `load_settings`、`DescentDungeonGenerator`、`generator.generate` | [49行](../test/full/test_generation.py#L49) |
| `test_rooms_walls_and_all_floors_are_connected` | テスト定義 | 検証・ダンジョン生成 | rooms walls and all floors are connected | 呼出 `make_generator`、`generator.generate`、`room.overlaps`、`room.adjoins`、`deque`、`queue.popleft`、`seen.add`、`queue.append` | [61行](../test/full/test_generation.py#L61) |
| `test_seed_reproduces_terrain_and_floor_spawns` | テスト定義 | 検証・初期配置 | seed reproduces terrain and floor spawns | 呼出 `make_generator`、`first.generate`、`second.generate`、`first.populate`、`second.populate` | [92行](../test/full/test_generation.py#L92) |
| `test_generated_level_stair_is_on_a_late_room_and_not_an_elevation_stair` | テスト定義 | 検証・ダンジョン生成 | generated level stair is on a late room and not an elevation stair | 呼出 `make_generator`、`generator.generate` | [105行](../test/full/test_generation.py#L105) |
| `test_impossible_room_count_fails_instead_of_silently_reducing` | テスト定義 | 検証・ダンジョン生成 | impossible room count fails instead of silently reducing | 呼出 `pytest.raises`、`generate`、`make_generator` | [118行](../test/full/test_generation.py#L118) |
| `test_invalid_room_sizes_fail` | テスト定義 | 検証・ダンジョン生成 | invalid room sizes fail | 呼出 `pytest.raises`、`make_generator` | [123行](../test/full/test_generation.py#L123) |
| `test_corridor_is_three_cells_wide_in_both_directions_and_at_corner` | テスト定義 | 検証・ダンジョン生成 | corridor is three cells wide in both directions and at corner | 呼出 `make_generator`、`Dungeon`、`dungeon.set_tile`、`generator._carve` | [128行](../test/full/test_generation.py#L128) |
| `test_invalid_corridor_width_is_rejected` | テスト定義 | 検証・ダンジョン生成 | invalid corridor width is rejected | 呼出 `pytest.raises`、`make_generator` | [146行](../test/full/test_generation.py#L146) |
| `test_adjacent_sections_are_generated_and_connected_by_real_movement` | テスト定義 | 検証・ダンジョン生成 | adjacent sections are generated and connected by real movement | 呼出 `make_generator`、`generator.generate`、`room.adjoins`、`dungeon.reachable_from` | [151行](../test/full/test_generation.py#L151) |
| `test_non_adjacent_sections_keep_wall_spacing` | テスト定義 | 検証・ダンジョン生成 | non adjacent sections keep wall spacing | 呼出 `make_generator`、`generator.generate`、`room.overlaps` | [162行](../test/full/test_generation.py#L162) |
| `test_impossible_height_connection_is_not_returned_as_playable_map` | テスト定義 | 検証・ダンジョン生成 | impossible height connection is not returned as playable map | 更新 `generator.rooms`／呼出 `make_generator`、`Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`Room`、`pytest.raises`、`generator._connect_elevations` | [169行](../test/full/test_generation.py#L169) |
| `test_stairs_only_connect_to_right_or_bottom_of_high_floor_and_cliffs_stay` | テスト定義 | 検証・ダンジョン生成 | stairs only connect to right or bottom of high floor and cliffs stay | 更新 `generator.rooms`／呼出 `make_generator`、`Dungeon`、`dungeon.set_tile`、`Room`、`dungeon.set_elevation`、`generator._connect_elevations`、`dungeon.reachable_from`、`pytest.raises` | [186行](../test/full/test_generation.py#L186) |
| `test_generated_stair_connections_follow_allowed_sides_and_all_floors_remain_reachable` | テスト定義 | 検証・ダンジョン生成 | generated stair connections follow allowed sides and all floors remain reachable | 呼出 `make_generator`、`calls.append`、`room_layout`、`corridor_layout`、`monkeypatch.setattr`、`generator.generate`、`dungeon.reachable_from` | [216行](../test/full/test_generation.py#L216) |
| `test_generated_stair_connections_follow_allowed_sides_and_all_floors_remain_reachable.room_check` | 処理 | 検証・ダンジョン生成 | — | 呼出 `calls.append`、`room_layout` | [221行](../test/full/test_generation.py#L221) |
| `test_generated_stair_connections_follow_allowed_sides_and_all_floors_remain_reachable.corridor_check` | 処理 | 検証・ダンジョン生成 | — | 呼出 `calls.append`、`corridor_layout` | [225行](../test/full/test_generation.py#L225) |
| `test_invalid_stair_sides_are_rejected` | テスト定義 | 検証・ダンジョン生成 | invalid stair sides are rejected | 呼出 `pytest.raises`、`make_generator` | [239行](../test/full/test_generation.py#L239) |
| `test_corridor_stairs_and_landing_stay_clear_of_other_corridor_branches` | テスト定義 | 検証・ダンジョン生成 | corridor stairs and landing stay clear of other corridor branches | 呼出 `make_generator`、`generator.generate`、`corridor_blocks.append`、`dungeon.floor_height`、`dungeon.in_bounds` | [245行](../test/full/test_generation.py#L245) |
| `test_room_height_determines_required_space_before_room_is_accepted` | テスト定義 | 検証・ダンジョン生成 | room height determines required space before room is accepted | 呼出 `make_generator`、`Room`、`generator._plan_entrance` | [279行](../test/full/test_generation.py#L279) |
| `test_all_rooms_have_height_based_entrance_plan_before_routing` | テスト定義 | 検証・ダンジョン生成 | all rooms have height based entrance plan before routing | 呼出 `make_generator`、`seen.append`、`route`、`monkeypatch.setattr`、`generator.generate`、`dungeon.reachable_from` | [294行](../test/full/test_generation.py#L294) |
| `test_all_rooms_have_height_based_entrance_plan_before_routing.check_plans` | 処理 | 検証・ダンジョン生成 | — | 呼出 `seen.append`、`route` | [298行](../test/full/test_generation.py#L298) |
| `test_stair_landing_requires_positive_integer` | テスト定義 | 検証・ダンジョン生成 | stair landing requires positive integer | 呼出 `pytest.raises`、`make_generator` | [318行](../test/full/test_generation.py#L318) |
| `test_generated_flat_cliffs_only_face_right_or_bottom` | テスト定義 | 検証・ダンジョン生成 | generated flat cliffs only face right or bottom | 呼出 `make_generator`、`generator.generate`、`dungeon.in_bounds`、`dungeon.reachable_from` | [324行](../test/full/test_generation.py#L324) |
| `test_room_adjacency_rejects_hidden_cliff_before_placement` | テスト定義 | 検証・ダンジョン生成 | room adjacency rejects hidden cliff before placement | 呼出 `make_generator`、`Room`、`generator._room_cliff_allowed` | [343行](../test/full/test_generation.py#L343) |
| `test_invalid_cliff_sides_are_rejected` | テスト定義 | 検証・ダンジョン生成 | invalid cliff sides are rejected | 呼出 `pytest.raises`、`make_generator` | [354行](../test/full/test_generation.py#L354) |
| `test_stair_clearance_reserves_space_without_extra_rooms_or_corridors` | テスト定義 | 検証・ダンジョン生成 | stair clearance reserves space without extra rooms or corridors | 呼出 `make_generator`、`generator.generate`、`dungeon.in_bounds` | [360行](../test/full/test_generation.py#L360) |

### test/full/test_move_animation.py

pytestの収集ケース数 17件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_continuous_interpolation_then_exact_destination` | テスト定義 | 検証・描画 | continuous interpolation then exact destination | 呼出 `MoveAnimation`、`animation.start`、`animation.position`、`pytest.approx`、`animation.is_active` | [6行](../test/full/test_move_animation.py#L6) |
| `test_animation_does_not_change_dungeon_coordinates` | テスト定義 | 検証・描画 | animation does not change dungeon coordinates | 呼出 `dungeon.move_player`、`MoveAnimation`、`animation.start`、`animation.position` | [19行](../test/full/test_move_animation.py#L19) |
| `test_next_move_starts_from_previous_destination` | テスト定義 | 検証・描画 | next move starts from previous destination | 呼出 `MoveAnimation`、`animation.position`、`animation.is_active`、`animation.start`、`pytest.approx` | [31行](../test/full/test_move_animation.py#L31) |
| `test_invalid_animation_settings` | テスト定義 | 検証・描画 | invalid animation settings | 呼出 `pytest.raises`、`MoveAnimation` | [43行](../test/full/test_move_animation.py#L43) |
| `test_same_height_floor_never_overwrites_player_during_move` | テスト定義 | 検証・描画 | same height floor never overwrites player during move | 呼出 `monkeypatch.setenv`、`pygame.init`、`Dungeon`、`dungeon.set_elevation`、`dungeon.place`、`Player`、`dungeon.move_player`、`DungeonRenderer` | [50行](../test/full/test_move_animation.py#L50) |

### test/full/test_operate_settings.py

pytestの収集ケース数 6件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `pygame_runtime` | 処理 | 検証・操作 | — | 呼出 `monkeypatch.setenv`、`pygame.init`、`pygame.quit` | [12行](../test/full/test_operate_settings.py#L12) |
| `test_rebinding_moves_and_quits_with_configured_keys` | テスト定義 | 検証・操作 | rebinding moves and quits with configured keys | 呼出 `load_settings`、`data.update`、`OperateSettings.from_dict`、`Operate`、`operate.track_event`、`pygame.event.Event`、`operate.is_quit_event` | [22行](../test/full/test_operate_settings.py#L22) |
| `test_invalid_configuration_is_rejected` | テスト定義 | 検証・操作 | invalid configuration is rejected | 更新 `data`／呼出 `copy.deepcopy`、`load_settings`、`pytest.raises`、`OperateSettings.from_dict` | [37行](../test/full/test_operate_settings.py#L37) |
| `test_loading_does_not_depend_on_working_directory` | テスト定義 | 検証・操作 | loading does not depend on working directory | 呼出 `load_settings`、`monkeypatch.chdir` | [49行](../test/full/test_operate_settings.py#L49) |
| `test_held_key_continues_without_repeat_events_and_stops_on_release` | テスト定義 | 検証・操作 | held key continues without repeat events and stops on release | 呼出 `Operate`、`operate.track_event`、`pygame.event.Event` | [55行](../test/full/test_operate_settings.py#L55) |

### test/full/test_player_sprites.py

Sprite integration: projected facing and exact occlusion shape. pytestの収集ケース数 8件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `renderer` | 処理 | 検証・描画 | — | 呼出 `monkeypatch.setenv`、`pygame.init`、`DungeonRenderer`、`pygame.Surface`、`pygame.quit` | [10行](../test/full/test_player_sprites.py#L10) |
| `test_map_movement_uses_projected_direction` | テスト定義 | 検証・描画 | map movement uses projected direction | 呼出 `sprites.face_move` | [20行](../test/full/test_player_sprites.py#L20) |
| `test_snapshot_matches_visible_sprite_pixels_and_excludes_shadow` | テスト定義 | 検証・描画 | snapshot matches visible sprite pixels and excludes shadow | 呼出 `renderer._draw_actor`、`Player`、`renderer._player_visibility_snapshot`、`pygame.Rect`、`shape.get_at`、`image.get_at`、`move`、`renderer.player_sprites.rect` | [31行](../test/full/test_player_sprites.py#L31) |
| `test_partial_offscreen_sprite_snapshot_is_clipped` | テスト定義 | 検証・描画 | partial offscreen sprite snapshot is clipped | 呼出 `renderer._draw_actor`、`Player`、`renderer._player_visibility_snapshot`、`contains`、`renderer.screen.get_rect`、`shape.get_size`、`original.get_size` | [42行](../test/full/test_player_sprites.py#L42) |
| `test_idle_walk_frames_and_silhouettes_advance_together` | テスト定義 | 検証・描画 | idle walk frames and silhouettes advance together | 呼出 `load_settings`、`sprites.update` | [49行](../test/full/test_player_sprites.py#L49) |
| `test_game_and_preview_share_the_current_parts` | テスト定義 | 検証・描画 | game and preview share the current parts | 呼出 `load_settings`、`DungeonRenderer`、`PlayerSprites._compose_layered_frame`、`pygame.transform.scale`、`actual.get_size`、`pygame.transform.flip`、`pygame.image.tobytes` | [76行](../test/full/test_player_sprites.py#L76) |

### test/full/test_savedata.py

pytestの収集ケース数 4件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_enter_dungeon_creates_and_persists_flag` | テスト定義 | 検証・保存 | enter dungeon creates and persists flag | 呼出 `enter_dungeon`、`SaveData`、`load`、`yaml.safe_load`、`path.read_text` | [9行](../test/full/test_savedata.py#L9) |
| `test_enter_dungeon_preserves_future_fields` | テスト定義 | 検証・保存 | enter dungeon preserves future fields | 呼出 `path.write_text`、`enter_dungeon`、`SaveData`、`load` | [16行](../test/full/test_savedata.py#L16) |
| `test_failed_save_keeps_existing_file_and_removes_temporary` | テスト定義 | 検証・保存 | failed save keeps existing file and removes temporary | 呼出 `path.write_text`、`patch`、`OSError`、`pytest.raises`、`enter_dungeon`、`SaveData`、`path.read_text`、`tmp_path.iterdir` | [23行](../test/full/test_savedata.py#L23) |
| `test_invalid_save_is_not_silently_overwritten` | テスト定義 | 検証・保存 | invalid save is not silently overwritten | 呼出 `path.write_text`、`pytest.raises`、`enter_dungeon`、`SaveData`、`path.read_text` | [34行](../test/full/test_savedata.py#L34) |

### test/full/test_stair_visibility.py

pytestの収集ケース数 3件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `pygame_context` | 処理 | 検証・制作・診断ツール | — | 呼出 `monkeypatch.setenv`、`pygame.init`、`pygame.quit` | [9行](../test/full/test_stair_visibility.py#L9) |
| `test_uncovered_and_fully_hidden_stairs_are_distinguished_without_changing_map` | テスト定義 | 検証・制作・診断ツール | uncovered and fully hidden stairs are distinguished without changing map | 呼出 `Dungeon`、`dungeon.set_stair_block`、`dungeon.place`、`Player`、`StairVisibilityInspector`、`inspector.inspect`、`dungeon.set_elevation`、`inspect` | [17行](../test/full/test_stair_visibility.py#L17) |
| `test_three_wide_two_block_stairs_are_one_flight` | テスト定義 | 検証・制作・診断ツール | three wide two block stairs are one flight | 呼出 `Dungeon`、`dungeon.set_stair_block`、`inspect`、`StairVisibilityInspector` | [35行](../test/full/test_stair_visibility.py#L35) |
| `test_no_stairs_returns_empty_report_and_invalid_threshold_is_rejected` | テスト定義 | 検証・制作・診断ツール | no stairs returns empty report and invalid threshold is rejected | 呼出 `Dungeon`、`StairVisibilityInspector`、`inspector.inspect`、`pytest.raises` | [49行](../test/full/test_stair_visibility.py#L49) |

### test/full/test_tracing.py

pytestの収集ケース数 8件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `trace_log` | 処理 | 検証・ログ | — | 呼出 `reset_trace_calls`、`logger.addHandler`、`monkeypatch.setattr`、`logger.removeHandler` | [8行](../test/full/test_tracing.py#L8) |
| `test_arguments_return_and_nested_calls` | テスト定義 | 検証・ログ | arguments return and nested calls | 呼出 `monkeypatch.setattr`、`dungeon.move_player` | [18行](../test/full/test_tracing.py#L18) |
| `test_exception_is_logged_and_reraised` | テスト定義 | 検証・ログ | exception is logged and reraised | 呼出 `monkeypatch.setattr`、`Dungeon`、`pytest.raises`、`dungeon.move_player` | [28行](../test/full/test_tracing.py#L28) |
| `test_queries_are_only_in_detail_three` | テスト定義 | 検証・ログ | queries are only in detail three | 呼出 `monkeypatch.setattr`、`dungeon.in_bounds`、`trace_log.clear` | [36行](../test/full/test_tracing.py#L36) |
| `test_default_shows_method_at_entry_without_arguments` | テスト定義 | 検証・ログ | default shows method at entry without arguments | 呼出 `Dungeon`、`r.getMessage`、`trace_log.clear`、`dungeon.in_bounds`、`logger.info3` | [46行](../test/full/test_tracing.py#L46) |
| `test_all_severities_obey_detail_setting` | テスト定義 | 検証・ログ | all severities obey detail setting | 呼出 `monkeypatch.setattr` | [56行](../test/full/test_tracing.py#L56) |
| `test_continuous_calls_are_logged_once_then_logged_after_pause` | テスト定義 | 検証・ログ | continuous calls are logged once then logged after pause | 呼出 `monkeypatch.setattr`、`begin_trace_frame`、`dungeon.move_player`、`r.getMessage`、`messages.count`、`m.startswith` | [67行](../test/full/test_tracing.py#L67) |

### test/full/test_wall_layers.py

pytestの収集ケース数 47件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `renderer` | 処理 | 検証・描画 | — | 呼出 `monkeypatch.setenv`、`pygame.init`、`DungeonRenderer`、`pygame.Surface`、`pygame.quit` | [9行](../test/full/test_wall_layers.py#L9) |
| `test_faces_exist_only_between_floor_and_wall` | テスト定義 | 検証・描画 | faces exist only between floor and wall | 呼出 `Dungeon`、`dungeon.set_tile`、`renderer.wall_faces` | [17行](../test/full/test_wall_layers.py#L17) |
| `test_wall_face_keeps_both_layers_and_has_no_wide_top` | テスト定義 | 検証・描画 | wall face keeps both layers and has no wide top | 呼出 `screen.fill`、`renderer._draw_wall_face`、`screen.get_at` | [24行](../test/full/test_wall_layers.py#L24) |
| `test_only_front_faces_receive_circle_transparency` | テスト定義 | 検証・描画 | only front faces receive circle transparency | 更新 `renderer.camera`、`renderer.config`／呼出 `renderer._fade_mask.fill`、`renderer.screen.fill`、`renderer._draw_wall_face`、`renderer.screen.get_at` | [35行](../test/full/test_wall_layers.py#L35) |
| `test_wall_interior_has_no_floor_and_collision_is_preserved` | テスト定義 | 検証・描画 | wall interior has no floor and collision is preserved | 更新 `renderer.config`、`renderer._fade_circle`／呼出 `Dungeon`、`dungeon.place`、`Player`、`dungeon.set_tile`、`renderer._make_fade_circle`、`renderer.draw`、`renderer.map_to_screen`、`renderer.screen.get_at` | [54行](../test/full/test_wall_layers.py#L54) |
| `test_circular_fade_has_smooth_edge_and_opaque_outside` | テスト定義 | 検証・描画 | circular fade has smooth edge and opaque outside | 更新 `renderer.camera`／呼出 `monkeypatch.setenv`、`pygame.init`、`DungeonRenderer`、`pygame.Surface`、`Dungeon`、`d.place`、`Player`、`renderer._prepare_fade_mask` | [70行](../test/full/test_wall_layers.py#L70) |
| `test_wall_endpoints_follow_stair_slope_without_extra_height` | テスト定義 | 検証・描画 | wall endpoints follow stair slope without extra height | 呼出 `Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.set_stair_block`、`renderer._wall_profiles` | [95行](../test/full/test_wall_layers.py#L95) |
| `test_sloping_wall_layers_stay_two_tiles_tall` | テスト定義 | 検証・描画 | sloping wall layers stay two tiles tall | 呼出 `polygons.append`、`original`、`monkeypatch.setattr`、`renderer._draw_wall_face` | [117行](../test/full/test_wall_layers.py#L117) |
| `test_sloping_wall_layers_stay_two_tiles_tall.capture` | 処理 | 検証・描画 | — | 呼出 `polygons.append`、`original` | [120行](../test/full/test_wall_layers.py#L120) |
| `test_player_silhouette_only_appears_on_hidden_body` | テスト定義 | 検証・描画 | player silhouette only appears on hidden body | 更新 `renderer.config`／呼出 `Player`、`renderer.screen.fill`、`renderer._draw_actor`、`renderer._player_visibility_snapshot`、`renderer.screen.copy`、`renderer._draw_occluded_player`、`pygame.image.tobytes`、`clip` | [135行](../test/full/test_wall_layers.py#L135) |
| `test_stair_wall_endpoints_match_lower_and_upper_floor` | テスト定義 | 検証・描画 | stair wall endpoints match lower and upper floor | 呼出 `Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.set_stair_block`、`renderer._wall_profiles` | [164行](../test/full/test_wall_layers.py#L164) |
| `test_floor_beside_stairs_does_not_draw_cliff_to_zero` | テスト定義 | 検証・描画 | floor beside stairs does not draw cliff to zero | 呼出 `Dungeon`、`dungeon.set_elevation`、`dungeon.set_stair_block`、`dungeon.place`、`Player`、`dungeon.edge_height`、`faces.append`、`original` | [186行](../test/full/test_wall_layers.py#L186) |
| `test_floor_beside_stairs_does_not_draw_cliff_to_zero.record` | 処理 | 検証・描画 | — | 呼出 `faces.append`、`original` | [196行](../test/full/test_wall_layers.py#L196) |
| `test_terrain_order_does_not_switch_when_camera_leaves_exact_floor_height` | テスト定義 | 検証・描画 | terrain order does not switch when camera leaves exact floor height | 呼出 `Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.place`、`Player`、`monkeypatch.setattr`、`renderer.draw`、`pygame.image.tobytes` | [208行](../test/full/test_wall_layers.py#L208) |
| `test_floor_brightness_increases_with_height_and_clamps` | テスト定義 | 検証・描画 | floor brightness increases with height and clamps | 呼出 `renderer._floor_color`、`renderer.screen.fill`、`renderer._draw_floor`、`renderer.screen.get_at` | [230行](../test/full/test_wall_layers.py#L230) |
| `test_cliff_edges_mark_all_directions_but_not_walls_or_stair_entrances` | テスト定義 | 検証・描画 | cliff edges mark all directions but not walls or stair entrances | 呼出 `Dungeon`、`dungeon.set_elevation`、`renderer._cliff_edges`、`dungeon.set_stair_block`、`dungeon.set_tile`、`renderer.screen.fill`、`renderer._draw_floor`、`renderer.screen.get_at` | [240行](../test/full/test_wall_layers.py#L240) |
| `test_wall_corners_fill_top_gap_without_changing_terrain` | テスト定義 | 検証・描画 | wall corners fill top gap without changing terrain | 更新 `renderer.config`／呼出 `Dungeon`、`dungeon.set_tile`、`renderer.wall_corners`、`renderer.screen.fill`、`renderer._draw_wall_corner`、`renderer._diamond`、`renderer.screen.get_at` | [264行](../test/full/test_wall_layers.py#L264) |
| `test_open_corridor_does_not_get_corner_wall` | テスト定義 | 検証・描画 | open corridor does not get corner wall | 呼出 `Dungeon`、`dungeon.set_tile`、`renderer.wall_corners`、`renderer.wall_faces` | [284行](../test/full/test_wall_layers.py#L284) |
| `test_corner_post_stays_on_shared_vertex_and_uses_vertical_wall_colors` | テスト定義 | 検証・描画 | corner post stays on shared vertex and uses vertical wall colors | 更新 `renderer.config`／呼出 `renderer.screen.fill`、`renderer._draw_wall_corner`、`renderer._diamond`、`renderer.screen.get_at` | [292行](../test/full/test_wall_layers.py#L292) |
| `test_wall_ends_only_close_exposed_tips_not_straight_joins_or_corners` | テスト定義 | 検証・描画 | wall ends only close exposed tips not straight joins or corners | 更新 `changed`／呼出 `renderer._wall_ends` | [312行](../test/full/test_wall_layers.py#L312) |
| `test_connected_straight_wall_caps_are_not_cut_at_tile_seams` | テスト定義 | 検証・描画 | connected straight wall caps are not cut at tile seams | 呼出 `renderer._wall_cap_ends` | [323行](../test/full/test_wall_layers.py#L323) |
| `test_exposed_wall_tip_has_same_thickness_and_two_layer_colors` | テスト定義 | 検証・描画 | exposed wall tip has same thickness and two layer colors | 呼出 `renderer.screen.fill`、`renderer._draw_wall_face`、`renderer.screen.get_at` | [331行](../test/full/test_wall_layers.py#L331) |
| `test_elevated_wall_and_cut_end_are_supported_to_ground` | テスト定義 | 検証・描画 | elevated wall and cut end are supported to ground | 呼出 `renderer.screen.fill`、`renderer._draw_wall_face`、`renderer.screen.get_at` | [341行](../test/full/test_wall_layers.py#L341) |
| `test_rendered_wall_support_depth_matches_its_raised_base` | テスト定義 | 検証・描画 | rendered wall support depth matches its raised base | 呼出 `Dungeon`、`dungeon.set_elevation`、`dungeon.set_tile`、`dungeon.place`、`Player`、`captured.append`、`original`、`monkeypatch.setattr` | [352行](../test/full/test_wall_layers.py#L352) |
| `test_rendered_wall_support_depth_matches_its_raised_base.record` | 処理 | 検証・描画 | — | 呼出 `captured.append`、`original` | [359行](../test/full/test_wall_layers.py#L359) |
| `test_left_and_right_corner_caps_do_not_form_outward_spikes` | テスト定義 | 検証・描画 | left and right corner caps do not form outward spikes | 更新 `renderer.config`／呼出 `renderer.screen.fill`、`renderer._draw_wall_corner`、`renderer._diamond`、`renderer.screen.get_at` | [369行](../test/full/test_wall_layers.py#L369) |
| `test_whole_room_wall_caps_stay_inside_vertical_wall_silhouette` | テスト定義 | 検証・描画 | whole room wall caps stay inside vertical wall silhouette | 更新 `renderer.config`／呼出 `Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.place`、`Player`、`renderer.draw`、`pygame.Rect`、`pygame.image.tobytes` | [382行](../test/full/test_wall_layers.py#L382) |
| `test_open_back_wall_end_has_no_unsupported_cap_overhang` | テスト定義 | 検証・描画 | open back wall end has no unsupported cap overhang | 呼出 `renderer.screen.fill`、`renderer._draw_wall_face`、`pygame.Rect`、`pygame.image.tobytes`、`renderer.screen.subsurface`、`bytes` | [407行](../test/full/test_wall_layers.py#L407) |
| `test_room_with_wall_island_has_no_cap_overhang_at_corridor_corners` | テスト定義 | 検証・描画 | room with wall island has no cap overhang at corridor corners | 更新 `renderer.config`／呼出 `Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.place`、`Player`、`renderer.draw`、`renderer.map_to_screen`、`renderer.screen.get_at` | [416行](../test/full/test_wall_layers.py#L416) |
| `test_joined_wall_tips_share_vertical_outline_even_on_slopes` | テスト定義 | 検証・描画 | joined wall tips share vertical outline even on slopes | 呼出 `Dungeon`、`dungeon.set_tile`、`dungeon.set_elevation`、`dungeon.set_stair_block`、`renderer._wall_profiles`、`renderer._wall_ends`、`renderer._wall_cap_ends`、`renderer.screen.fill` | [441行](../test/full/test_wall_layers.py#L441) |
| `test_wall_island_posts_cover_all_four_shared_corners` | テスト定義 | 検証・描画 | wall island posts cover all four shared corners | 更新 `renderer.config`／呼出 `Dungeon`、`dungeon.set_elevation`、`dungeon.set_tile`、`dungeon.place`、`Player`、`renderer.draw`、`renderer._wall_profiles`、`renderer._wall_join_posts` | [475行](../test/full/test_wall_layers.py#L475) |
| `test_corner_post_respects_transparency_and_enabled_setting` | テスト定義 | 検証・描画 | corner post respects transparency and enabled setting | 更新 `renderer.camera`、`renderer.config`／呼出 `renderer._fade_mask.fill`、`renderer.screen.fill`、`renderer._draw_wall_join_post`、`renderer.screen.get_at`、`pygame.image.tobytes`、`bytes` | [505行](../test/full/test_wall_layers.py#L505) |

### test/regression/test_move_allowed.py

pytestの収集ケース数 1件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_player_can_move_one_cell_in_each_direction` | テスト定義 | 検証・ダンジョン状態 | player can move one cell in each direction | 呼出 `Dungeon`、`Player`、`dungeon.place`、`dungeon.move_player` | [4行](../test/regression/test_move_allowed.py#L4) |

### test/regression/test_move_blocked.py

pytestの収集ケース数 1件。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `test_player_cannot_move_into_wall_enemy_or_outside` | テスト定義 | 検証・ダンジョン状態 | player cannot move into wall enemy or outside | 呼出 `dungeon.set_tile`、`dungeon.place`、`Enemy`、`dungeon.move_player` | [4行](../test/regression/test_move_blocked.py#L4) |

### tool/character_maker.py

前後の髪・胴装備と配色を選び、主人公やNPCの外見を保存する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `CharacterMaker` | クラス | 制作・診断ツール | — | `__init__`、`_sprites`、`_buttons`、`_fields`、`_change`、`_select`、`handle_event`、`_text`、`_button`、`draw` | [11行](../tool/character_maker.py#L11) |
| `CharacterMaker.__init__` | 処理 | 制作・診断ツール | — | 更新 `self.screen`、`self.save`、`self.settings`、`self.motion`、`self.appearance`／呼出 `load_settings`、`CharacterAppearance`、`self.appearance.resolve`、`save.load_character`、`pygame.font.Font`、`self._sprites` | [12行](../tool/character_maker.py#L12) |
| `CharacterMaker._sprites` | 処理 | 制作・診断ツール | — | 呼出 `PlayerSprites`、`self.appearance.sprite_parts` | [29行](../tool/character_maker.py#L29) |
| `CharacterMaker._buttons` | 処理 | 制作・診断ツール | — | 呼出 `pygame.Rect` | [33行](../tool/character_maker.py#L33) |
| `CharacterMaker._fields` | 処理 | 制作・診断ツール | — | 呼出 `self.appearance.colors` | [47行](../tool/character_maker.py#L47) |
| `CharacterMaker._change` | 処理 | 制作・診断ツール | — | 更新 `self.choice`、`self.sprites`、`self.status`／呼出 `options.index`、`self.appearance.resolve`、`self._sprites` | [55行](../tool/character_maker.py#L55) |
| `CharacterMaker._select` | 処理 | 制作・診断ツール | 編集対象・向き・歩行を切り替え、主人公やNPCの外見を読み書きする。 | 更新 `self.target`、`self.status`、`self.direction`、`self.walking`、`self.npc_id`／呼出 `self.save.load_npcs`、`ids.index`、`self._select`、`self.npc_id.strip`、`self.save.save_npc`、`get`、`self.appearance.resolve`、`self.save.save_character` | [62行](../tool/character_maker.py#L62) |
| `CharacterMaker.handle_event` | 処理 | 制作・診断ツール | — | 更新 `self.npc_id`、`self.editing_id`／呼出 `pygame.key.stop_text_input`、`collidepoint`、`pygame.Rect`、`pygame.key.start_text_input`、`self._buttons`、`rect.collidepoint`、`self._select`、`self._fields` | [104行](../tool/character_maker.py#L104) |
| `CharacterMaker._text` | 処理 | 制作・診断ツール | — | 呼出 `self.screen.blit`、`font.render` | [129行](../tool/character_maker.py#L129) |
| `CharacterMaker._button` | 処理 | 制作・診断ツール | — | 呼出 `pygame.draw.rect`、`self.font.render`、`self.screen.blit`、`text.get_rect` | [133行](../tool/character_maker.py#L133) |
| `CharacterMaker.draw` | 処理 | 制作・診断ツール | 素材の選択画面と待機・歩行プレビューを描く。 | 更新 `self.sprites.direction`／呼出 `self.screen.fill`、`pygame.draw.rect`、`self._text`、`self.sprites.update`、`pygame.transform.scale_by`、`pygame.draw.ellipse`、`self.screen.blit`、`self._buttons` | [138行](../tool/character_maker.py#L138) |
| `run_character_maker` | 処理 | 制作・診断ツール | Pygameのキャラメイク画面を起動し、入力とプレビューを進める。 | 呼出 `pygame.init`、`pygame.display.set_caption`、`CharacterMaker`、`pygame.display.set_mode`、`SaveData`、`pygame.time.Clock`、`pygame.event.get`、`maker.handle_event` | [164行](../tool/character_maker.py#L164) |

### tool/check_stairs.py

実行: python tool/check_stairs.py --seeds 0 1 42

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `main` | 処理 | 制作・診断ツール | 設定を読み、ダンジョン生成・配置・セーブ・入力・描画を接続し、メインループを進める。 | 呼出 `load_settings`、`argparse.ArgumentParser`、`parser.add_argument`、`parser.parse_args`、`args.output.mkdir`、`pygame.init`、`DungeonGenerator`、`generator.generate` | [22行](../tool/check_stairs.py#L22) |
| 直接実行時の処理 | 起動分岐 | 制作・診断ツール | `__name__ == '__main__'` | 呼出 `main` | [58行](../tool/check_stairs.py#L58) |

### tool/stair_visibility.py

実際の描画順で、階段の踏み面が地形に隠れる割合を計測する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `pixel_counts` | 処理 | 制作・診断ツール | 32bit描画面の色ごとの画素数。NumPyなどの追加依存は不要。 | 呼出 `Counter`、`cast`、`memoryview`、`surface.get_buffer` | [11行](../tool/stair_visibility.py#L11) |
| `StairVisibilityInspector` | クラス | 制作・診断ツール | 踏み面だけ固有色、それ以外は黒で同じ描画処理を実行する。 | `__init__`、`_draw_texture`、`_surface_color`、`_draw_actor`、`_draw_stair_block`、`inspect`、`_flights`、`save_overview` | [16行](../tool/stair_visibility.py#L16) |
| `StairVisibilityInspector.__init__` | 処理 | 制作・診断ツール | — | 更新 `self.config`、`self.colors`、`self._ids`、`self._expected`、`self._current_color`／呼出 `load_settings`、`__init__`、`pygame.Surface` | [19行](../tool/stair_visibility.py#L19) |
| `StairVisibilityInspector._draw_texture` | 処理 | 制作・診断ツール | 階段を識別色で数える診断画面ではテクスチャを省く。 | — | [40行](../tool/stair_visibility.py#L40) |
| `StairVisibilityInspector._surface_color` | 処理 | 制作・診断ツール | — | 戻り値 `self._current_color if kind == 'stair_top' else (0, 0, 0)` | [44行](../tool/stair_visibility.py#L44) |
| `StairVisibilityInspector._draw_actor` | 処理 | 制作・診断ツール | 地形の可視率を測る診断画面ではキャラを描かない。 | — | [47行](../tool/stair_visibility.py#L47) |
| `StairVisibilityInspector._draw_stair_block` | 処理 | 制作・診断ツール | — | 更新 `self._current_color`、`self._ids`、`self._expected`／呼出 `self.screen.map_rgb`、`_draw_stair_block`、`self.map_to_screen`、`pygame.Rect`、`rect.clip`、`self.screen.get_rect`、`copy`、`self.screen.subsurface` | [51行](../tool/stair_visibility.py#L51) |
| `StairVisibilityInspector.inspect` | 処理 | 制作・診断ツール | 地形のみのコピーを評価し、ブロック単位と連続階段単位の結果を返す。 | 更新 `results`／呼出 `Dungeon`、`geometry.set_tile`、`geometry.set_elevation`、`geometry.set_stair_block`、`self._ids.clear`、`self._expected.clear`、`self.draw`、`pixel_counts` | [65行](../tool/stair_visibility.py#L65) |
| `StairVisibilityInspector._flights` | 処理 | 制作・診断ツール | — | 呼出 `remaining.remove`、`deque`、`queue.popleft`、`group.append`、`queue.append`、`flights.append` | [98行](../tool/stair_visibility.py#L98) |
| `StairVisibilityInspector.save_overview` | 処理 | 制作・診断ツール | 通常の地形画像に階段番号と判定色を重ねて保存する。 | 更新 `renderer.config`、`rect.center`／呼出 `DungeonRenderer`、`pygame.Surface`、`self.screen.get_size`、`renderer.draw`、`pygame.font.Font`、`renderer.map_to_screen`、`pygame.draw.circle`、`font.render` | [128行](../tool/stair_visibility.py#L128) |

### tool/sword_tuner.py

戦闘用の剣と腕をプレビューし、調整した値を renderer.yml に保存する。

| 定義 | 種別 | 責務 | 処理の要点 | 実装に現れる更新・呼出・戻り値 | 位置 |
|---|---|---|---|---|---|
| `_value` | 処理 | 制作・診断ツール | — | 戻り値 `config` | [21行](../tool/sword_tuner.py#L21) |
| `_save_values` | 処理 | 制作・診断ツール | 編集した数値だけを書き換え、ほかの項目とコメントを保持する。 | 呼出 `path.read_text`、`yaml.safe_load`、`yaml.compose`、`changes.items`、`_value`、`edits.append`、`path.stat`、`NamedTemporaryFile` | [27行](../tool/sword_tuner.py#L27) |
| `SwordTuner` | クラス | 制作・診断ツール | 通常の戦闘と同じ描画クラスで、方向・所作ごとの武器を確認する。 | `__init__`、`_weapon`、`_controls`、`_buttons`、`_sliders`、`_set_slider`、`_slider_values`、`_change_value`、`_select`、`handle_event` | [63行](../tool/sword_tuner.py#L63) |
| `SwordTuner.__init__` | 処理 | 制作・診断ツール | — | 更新 `self.screen`、`self.player`、`self.sprite`、`self.parts`、`self.config`／呼出 `load_settings`、`battle_sprite_assets`、`pygame.time.get_ticks`、`pygame.font.Font`、`pygame.Surface` | [66行](../tool/sword_tuner.py#L66) |
| `SwordTuner._weapon` | 処理 | 制作・診断ツール | — | 呼出 `OneHandedSwordAction`、`deepcopy` | [89行](../tool/sword_tuner.py#L89) |
| `SwordTuner._controls` | 処理 | 制作・診断ツール | 方向・所作・技に応じ、編集できる剣と腕の設定を選ぶ。 | 呼出 `POSES.index`、`fields.append` | [100行](../tool/sword_tuner.py#L100) |
| `SwordTuner._buttons` | 処理 | 制作・診断ツール | — | 呼出 `pygame.Rect` | [117行](../tool/sword_tuner.py#L117) |
| `SwordTuner._sliders` | 処理 | 制作・診断ツール | — | 呼出 `self._controls`、`pygame.Rect` | [130行](../tool/sword_tuner.py#L130) |
| `SwordTuner._set_slider` | 処理 | 制作・診断ツール | スライダーを数値へ変換し、連動または個別モードで変更する。 | 更新 `self.status`／呼出 `self._sliders`、`self._slider_values`、`starts.items`、`self._change_value` | [134行](../tool/sword_tuner.py#L134) |
| `SwordTuner._slider_values` | 処理 | 制作・診断ツール | — | 呼出 `_value` | [150行](../tool/sword_tuner.py#L150) |
| `SwordTuner._change_value` | 処理 | 制作・診断ツール | — | 更新 `self.revision`、`self.changes`／呼出 `_value`、`self.changes.get` | [155行](../tool/sword_tuner.py#L155) |
| `SwordTuner._select` | 処理 | 制作・診断ツール | — | 更新 `self.direction`、`self.pose`、`self.started_ms`、`self.paused_ms`、`self.weak`／呼出 `pygame.time.get_ticks`、`_save_values`、`self.changes.clear` | [167行](../tool/sword_tuner.py#L167) |
| `SwordTuner.handle_event` | 処理 | 制作・診断ツール | — | 更新 `self.dragging`、`self.drag_start`／呼出 `self._select`、`self._buttons`、`rect.collidepoint`、`self._sliders`、`collidepoint`、`bar.inflate`、`self._slider_values`、`self._set_slider` | [193行](../tool/sword_tuner.py#L193) |
| `SwordTuner._text` | 処理 | 制作・診断ツール | — | 呼出 `self.screen.blit`、`font.render` | [213行](../tool/sword_tuner.py#L213) |
| `SwordTuner.draw` | 処理 | 制作・診断ツール | — | 更新 `walk.direction`／呼出 `self.screen.fill`、`pygame.draw.rect`、`self.preview.fill`、`pygame.draw.ellipse`、`walk.update`、`walk.rect`、`self.preview.blit`、`weapon.draw_walk` | [217行](../tool/sword_tuner.py#L217) |
| `run_sword_tuner` | 処理 | 制作・診断ツール | Pygameの武器調整画面を起動し、設定変更に合わせて描画を更新する。 | 呼出 `pygame.init`、`pygame.display.set_caption`、`SwordTuner`、`pygame.display.set_mode`、`PlayerSprites`、`pygame.time.Clock`、`tuner._weapon`、`pygame.event.get` | [256行](../tool/sword_tuner.py#L256) |

## 設定ファイルの項目

| ファイル | 最上位項目 | 直下の設定名 | 位置 |
|---|---|---|---|
| `game/save/savedata.yml` | `dungeon` | — | [1行](../game/save/savedata.yml#L1) |
| `game/save/savedata.yml` | `character` | `body`、`face`、`hair` | [2行](../game/save/savedata.yml#L2) |
| `game/value/character_appearance.yml` | `defaults` | `body`、`hair`、`face`、`armor_color` | [1行](../game/value/character_appearance.yml#L1) |
| `game/value/character_appearance.yml` | `aliases` | `body`、`hair` | [2行](../game/value/character_appearance.yml#L2) |
| `game/value/character_appearance.yml` | `armor_colors` | `pilgrim_armor` | [5行](../game/value/character_appearance.yml#L5) |
| `game/value/combat.yml` | `battle` | `initial_scene`、`minimum_damage`、`player`、`enemy_profiles`、`evasion`、`scene_order`、`scenes`、`reaction`、`charge_input` | [1行](../game/value/combat.yml#L1) |
| `game/value/dungeon_patterns.yml` | `flat_elevation` | — | [19行](../game/value/dungeon_patterns.yml#L19) |
| `game/value/dungeon_patterns.yml` | `patterns` | `flat_maze`、`elevated_maze`、`open_plaza`、`terraces`、`sky_walkways`、`islands_and_bridges`、`obstacle_hall`、`narrow_labyrinth` | [21行](../game/value/dungeon_patterns.yml#L21) |
| `game/value/operate.yml` | `bindings` | `move_up`、`move_down`、`move_left`、`move_right`、`quit` | [1行](../game/value/operate.yml#L1) |
| `game/value/operate.yml` | `battle` | `reaction`、`slower`、`faster`、`restart`、`scenes`、`attack_tap_ms` | [7行](../game/value/operate.yml#L7) |
| `game/value/player.yml` | `walk` | `duration_ms`、`preview_duration_ms`、`breathing` | [1行](../game/value/player.yml#L1) |
| `game/value/player.yml` | `idle` | `breathing` | [10行](../game/value/player.yml#L10) |
| `game/value/player.yml` | `attack` | `prepare`、`charge`、`strike`、`recovery` | [15行](../game/value/player.yml#L15) |
| `game/value/renderer.yml` | `tile_width` | — | [1行](../game/value/renderer.yml#L1) |
| `game/value/renderer.yml` | `tile_height` | — | [2行](../game/value/renderer.yml#L2) |
| `game/value/renderer.yml` | `origin_y` | — | [3行](../game/value/renderer.yml#L3) |
| `game/value/renderer.yml` | `font_size` | — | [4行](../game/value/renderer.yml#L4) |
| `game/value/renderer.yml` | `small_font_size` | — | [5行](../game/value/renderer.yml#L5) |
| `game/value/renderer.yml` | `grid_line_width` | — | [6行](../game/value/renderer.yml#L6) |
| `game/value/renderer.yml` | `item_points` | — | [7行](../game/value/renderer.yml#L7) |
| `game/value/renderer.yml` | `shadow_rect` | — | [16行](../game/value/renderer.yml#L16) |
| `game/value/renderer.yml` | `body_rect` | — | [21行](../game/value/renderer.yml#L21) |
| `game/value/renderer.yml` | `body_radius` | — | [26行](../game/value/renderer.yml#L26) |
| `game/value/renderer.yml` | `head_offset` | — | [27行](../game/value/renderer.yml#L27) |
| `game/value/renderer.yml` | `head_radius` | — | [30行](../game/value/renderer.yml#L30) |
| `game/value/renderer.yml` | `label_offset_y` | — | [31行](../game/value/renderer.yml#L31) |
| `game/value/renderer.yml` | `hud` | `x`、`y`、`line_spacing` | [32行](../game/value/renderer.yml#L32) |
| `game/value/renderer.yml` | `colors` | `wall_ground`、`background`、`floor_odd`、`floor_even`、`grid`、`item`、`player`、`enemy`、`shadow`、`label`、`hud`、`platform_even`、`platform_odd`、`platform_side_left`、`platform_side_right` | [36行](../game/value/renderer.yml#L36) |
| `game/value/renderer.yml` | `wall_occlusion` | `enabled`、`alpha`、`radius_pixels`、`softness` | [97行](../game/value/renderer.yml#L97) |
| `game/value/renderer.yml` | `wall_layers` | — | [102行](../game/value/renderer.yml#L102) |
| `game/value/renderer.yml` | `wall_cap_width_tiles` | — | [131行](../game/value/renderer.yml#L131) |
| `game/value/renderer.yml` | `stairs` | `treads_per_block` | [132行](../game/value/renderer.yml#L132) |
| `game/value/renderer.yml` | `level_stairs` | `opening_scale`、`max_visible_treads`、`opening_color`、`tread_color`、`tread_width`、`opening_border_color`、`opening_border_width` | [135行](../game/value/renderer.yml#L135) |
| `game/value/renderer.yml` | `player_occlusion` | `enabled`、`alpha` | [144行](../game/value/renderer.yml#L144) |
| `game/value/renderer.yml` | `surface_debug` | `enabled`、`legend`、`colors` | [148行](../game/value/renderer.yml#L148) |
| `game/value/renderer.yml` | `elevation_style` | `reference_height`、`brightness_per_height`、`maximum_brightness_gain`、`edge_width`、`edge_color` | [158行](../game/value/renderer.yml#L158) |
| `game/value/renderer.yml` | `wall_corner_post` | `enabled`、`width_pixels`、`cap_width_pixels`、`cap_depth_pixels`、`cap_height_pixels`、`height_offset_pixels`、`color_side` | [165行](../game/value/renderer.yml#L165) |
| `game/value/renderer.yml` | `textures` | `wall_upper`、`wall_lower`、`floor`、`corridor`、`stairs` | [176行](../game/value/renderer.yml#L176) |
| `game/value/renderer.yml` | `texture_cache_size` | — | [182行](../game/value/renderer.yml#L182) |
| `game/value/renderer.yml` | `battle` | `tile_width`、`tile_height`、`map_rotation_degrees`、`origin`、`wall_height`、`font_path`、`font_size`、`small_font_size`、`background`、`floor_colors`、`grid`、`wall_top`、`wall_side`、`text`、`muted`、`player`、`enemy`、`dead`、`target`、`phase_colors`、`dodge_color`、`actor_radius`、`phase_outline`、`feedback_ms`、`hud_origin`、`hud_row_height`、`timeline`、`controls_origin`、`feedback_origin`、`attack_step_tiles`、`hit_flash`、`evade_effect`、`player_sprite` | [184行](../game/value/renderer.yml#L184) |
| `game/value/renderer.yml` | `player_sprite` | `enabled`、`display_size`、`scale`、`initial_direction`、`animation`、`parts` | [389行](../game/value/renderer.yml#L389) |
| `game/value/setting.yml` | `window` | `width`、`height`、`title`、`fps` | [1行](../game/value/setting.yml#L1) |
| `game/value/setting.yml` | `logging` | `detail` | [6行](../game/value/setting.yml#L6) |
| `game/value/setting.yml` | `battle_playtest` | `speeds`、`initial_speed` | [8行](../game/value/setting.yml#L8) |
| `game/value/setting.yml` | `dungeon` | `pattern`、`width`、`height`、`generation_mode`、`player`、`items`、`enemies`、`encounter`、`generation`、`descent_generation` | [11行](../game/value/setting.yml#L11) |
| `game/value/stair_visibility.yml` | `seeds` | — | [1行](../game/value/stair_visibility.yml#L1) |
| `game/value/stair_visibility.yml` | `minimum_visible_ratio` | — | [2行](../game/value/stair_visibility.yml#L2) |
| `game/value/stair_visibility.yml` | `output_directory` | — | [3行](../game/value/stair_visibility.yml#L3) |
| `game/value/stair_visibility.yml` | `marker_radius` | — | [4行](../game/value/stair_visibility.yml#L4) |
| `game/value/stair_visibility.yml` | `label_font_size` | — | [5行](../game/value/stair_visibility.yml#L5) |
| `game/value/stair_visibility.yml` | `marker_colors` | `hidden`、`partial`、`visible` | [6行](../game/value/stair_visibility.yml#L6) |
| `game/value/stair_visibility.yml` | `crop_size` | — | [10行](../game/value/stair_visibility.yml#L10) |

## 実行環境と検証の設定

- [requirements.txt](../requirements.txt) は実行時の依存パッケージ。
- [test/requirements-dev.txt](../test/requirements-dev.txt) は検証用の依存パッケージ。
- [test/pytest.ini](../test/pytest.ini) はpytestの実行設定。
- [test/README.md](../test/README.md) は回帰用と全数用の実行手順。
