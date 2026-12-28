# 基礎システムの流れ

実装を追いやすくするため、主要なクラスとメソッドだけを抜き出した概略図です。細かな条件・データ構造は [クラス・メソッド一覧](class_methods.md) を参照してください。矢印は代表的な呼び出しで、すべての処理やフレームを表したものではありません。

## 起動とマップの準備

```mermaid
sequenceDiagram
    actor User as プレイヤー
    participant Entry as main.py
    participant Main as game.main.main
    participant Config as configuration
    participant Save as SaveData
    participant Map as 固定マップ / PatternDungeonGenerator
    participant Explore as Exploration
    participant Render as DungeonRenderer
    User->>Entry: 起動
    Entry->>Main: main()
    Main->>Config: load_settings()（設定YAML）
    Main->>Save: load_character() / load_player_state() / load_equipment()
    alt 固定マップから開始
        Main->>Map: _load_fixed_area() → load_fixed_map() / build_fixed_map()
    else ダンジョン探索プレビュー
        Main->>Map: _generate_dungeon() → generate() / populate()
        Main->>Save: enter_dungeon()
    end
    Main->>Explore: Exploration(dungeon, ...)
    Note over Explore: 敵との遭遇設定がある場合、<br/>_start_battle()でBattleSessionを準備
    Main->>Render: DungeonRenderer(...) / set_equipment()
```

## 探索・移動・表示

```mermaid
sequenceDiagram
    actor User as プレイヤー
    participant Main as game.main.main
    participant Input as BattleReactionOperate
    participant Explore as Exploration
    participant Dungeon as Dungeon
    participant Battle as BattleSession
    participant Render as DungeonRenderer
    participant Anim as MoveAnimation
    loop フレームごと
        Main->>Explore: step(経過時間)
        opt 戦闘がある
            Explore->>Battle: step(経過時間)
        end
        User->>Input: キー操作
        Main->>Input: track(event)
        Input-->>Main: 操作指示 / 押下中の方向
        opt 移動可能な方向入力
            Main->>Explore: move(direction, now_ms)
            alt 戦闘中の移動
                Explore->>Battle: move(player, direction)
                Battle->>Dungeon: move_actor(...)（移動ルール）
            else 探索中の移動
                Explore->>Dungeon: move_player(direction)
            end
        end
        Main->>Explore: take_move(now_ms)
        opt 移動結果あり
            Explore-->>Main: 移動前の座標・結果
            Main->>Anim: start(移動前, 移動後, 時刻, 高さ)
            Note over Main: アイテム取得や入口到達も処理
        end
        Main->>Render: draw(dungeon, now_ms, battle, ...)
        Render->>Anim: position() / terrain_height()
        Note over Render: 奥行き順に床・壁・キャラを描画<br/>遮蔽時のシルエットも適用
    end
```

## 攻撃と命中

```mermaid
sequenceDiagram
    actor User as プレイヤー
    participant Main as game.main.main
    participant Input as BattleReactionOperate
    participant Battle as BattleSession
    participant AI as EnemyAI
    participant Damage as DamageCalculator
    participant Actor as BattleActor / PlayerState
    participant Render as DungeonRenderer
    User->>Input: Spaceを押す / 離す
    Main->>Input: track(event)
    Input-->>Main: react / attack / attack_release
    alt 正面の敵の攻撃に反応
        Main->>Battle: press_space()
        Battle->>Battle: reaction_target() / react()
    else 攻撃入力
        Main->>Battle: press_attack() / release_attack(tap_ms)
        Note over Battle: 短押し・長押しとYAMLの設定で技を決める
    end
    loop 戦闘の経過時間を進める
        Main->>Battle: Exploration.step() → BattleSession.step()
        Battle->>AI: 敵の行動を選択（条件に応じて）
        Battle->>Battle: _resolve_enemy_prepares() / _resolve_hits()
        Note over Battle: フェイントなら設定時間の残心へ
        Battle->>Battle: _collect_hit_candidates() / _build_hit_results()
        opt 命中した場合
            Battle->>Damage: calculate(...)
            Battle->>Battle: _resolve_hit_priority() / _apply_hits()
            Battle->>Actor: take_damage() / HP更新
        end
    end
    Main->>Render: draw(..., battle=戦闘状態)
    Note over Render: 攻撃姿勢・被弾・回避を描画
```

## 設定と保存の置き場

| 内容 | 場所 |
| --- | --- |
| 画面・マップ・入力・描画・敵などの初期値 | `game/value/` の各YAML |
| プレイ中の状態・主人公とNPCの外見 | `game/save/savedata.yml` |
| 詳細なクラス・メソッドの役割 | [class_methods.md](class_methods.md) |

ゲーム本体はダンジョンメーカーの定義を `DungeonJourney` で読み込み、階層階段から次・前の階へ移動します。生成した階はプレイ中に保持し、最終階には定義で指定した固定マップも使用できます。
