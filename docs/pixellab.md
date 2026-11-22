# PixelLab独立素材ツール

ゲームの起動・移動・描画には接続しない。今回の生成対象は8方向の静止idleのみ。
実際の生成はユーザー承認後。現時点では実キャラクターの品質確認は未実施。

## 導入と使用

```bash
.venv/bin/python -m pip install -r requirements-pixellab.txt
# キーはシェル環境変数PIXELLAB_API_KEY、またはルート.envに設定する。
# .envは既存.gitignoreで除外済み。キーをチャットやコマンド引数に書かない。
.venv/bin/python -m system.pixellab.tool --check-balance
.venv/bin/python -m system.pixellab.tool --input /absolute/path/hero.png
# 報告・承認後のみ:
.venv/bin/python -m system.pixellab.tool --input /absolute/path/hero.png --execute
```

設定は`values/pixellab.yml`。設定・キャッシュ・出力パスは実行ディレクトリに依存しない。
入力パスだけはCLIで明示する。キーは環境変数優先、.envは既存環境変数を上書きしない。
標準ドライランはネットワーク・有料生成・ファイル出力を行わない。
`--check-balance`はGETのみ。`--execute`でもまず認証・残高取得を行う。

## 公式仕様調査（2026-11-14）

出典:
- https://api.pixellab.ai/v2/llms.txt
- https://api.pixellab.ai/v2/openapi.json
- https://github.com/pixellab-code/pixellab-python
- https://www.pixellab.ai/pixellab-api

| 用途 | エンドポイント・パラメータ | 料金・制限 |
|---|---|---|
| 認証・残高 | GET /balance、Bearer認証 | creditsとsubscriptionを取得。生成しない |
| 既存PNGから8方向 | POST /create-character-v3、description、reference_image.base64、n_directions=8、view、template_id、seed、no_background | 南向き参照推奨。最大256×256。参照モードのimage_sizeは参考値のため送信しない |
| 歩行 | POST /characters/animations（/animate-characterも同一リクエスト型）、character_id、mode=v3、action_description、directions、frame_count | v3は4〜16の偶数。4フレーム指定可 |
| 攻撃 | 同上、action_descriptionで攻撃内容を指定 | テキスト動作生成は可能だが動作品質・厳密な攻撃判定位置は保証されない |
| 回避 | 同上、action_descriptionで回避内容を指定 | 専用dodgeエンドポイントではない。全方向での同一軌跡は保証されない |
| ダウンロード | GET /background-jobs/{job_id}完了後、GET /characters/{character_id}のrotation_urls | 公開画像URLをGET。画像取得にはBearerキーを転送しない |
| 一括出力 | GET /characters/{character_id}/zip、/spritesheet | 将来利用可能。今回は方向別PNGを保存 |

参照モードの公式消費式は`ceil(width*height*8/65536)` generations。
64×128なら1 generation。USDへの固定換算はしない。
公式USD見積例はv3キャラクター64×64=$0.041、128×128=$0.042、168×168=$0.045。
64×128の個別USD価格は未掲載。ツールは一致する掲載サイズ以外は`estimated_usd: null`とし、
掲載例も併記する。見積は確定額・課金上限ではない。実費はAPIのusageと残高で確認する。

将来のv3アニメーションは公式価格表の4フレーム例で1方向64×64=$0.0129、
128×128=$0.0145。8方向なら掲載例の単純合計$0.1032/$0.116で、64×128の見積ではない。
`keep_first_frame`の既定値はtrue。将来「保存4フレーム」を狙う場合はfalseを明示する。
`template_action=walking`は8フレーム固定なので4フレーム目標には採用しない。
テンプレートのフレーム数はテンプレートに従う。pixminimaxは4〜40の4の倍数。
アニメーション生成は今回実装しない。

SDK 1.0.5を導入・ソース確認した。Clientは既定でv1、v3キャラクター生成メソッドは未搭載。
get_balanceの型もv1の{type, usd}のみでv2の{credits, subscription}を解釈できない。
そのため公式SDKのClientを認証ヘッダー・明示v2ベースURLに使用し、v2通信はrequestsで補完する。
非対応のSDKメソッドや推測したパラメータは使わない。

公式仕様は拡大されたドット絵を/unzoomへ通すことを推奨している。
本ツールは追加の有料処理を勝手に実行しない。入力は原寸ドット絵を用意し、
拡大画像であれば事前処理を別途相談する。viewはlow top-downを採用。
入力方向は画像だけから自動判定できないため、南向きであることをユーザーが確認する。

## 出力と品質

`assets/characters/hero/idle/{N,NE,E,SE,S,SW,W,NW}.png`。
RGBA、64×128、完全透明領域あり。拡縮せず非透明領域を切り出して配置する。
足元基準は非透明バウンディングボックスの下端中央（32,120）。これは画像上の基準で、
足・影・武器を意味的に識別するものではない。参照に影を含めないことを推奨する。
全方向の底位置と中央を自動検証するが、髪型・顔・服・実際の足の一致はプレビューで目視確認する。
収まらない生成画像は切り捨てたり縮小したりせず停止する。
`idle_preview.png`に8方向を表示し、manifest.jsonに入力ハッシュ・設定・character_idを保存する。
walk/attack/dodgeディレクトリは将来用。方向別PNGから将来シート化できる。

## 課金・失敗時の扱い

入力バイト列と送信設定・APIベースURLのSHA256でキャッシュを識別する。
有料POSTの前にjob.jsonを排他的作成。返答後にjob IDを保存し、再実行時は同じジョブを確認する。
通信失敗などで送信結果不明となった場合は再送しない。PixelLabの履歴で確認してから対処する。
キャッシュを削除すると再生成・再課金され得る。自動削除はしない。
POSTの自動再試行なし。GETポーリングも設定回数で終了。ジョブ失敗でも自動再生成しない。
並列実行はファイルロックで拒否する。元PNGもキャッシュし、再ダウンロードを抑制する。
API応答の本文・キー・base64はログに出さない。キャッシュはGit管理外。

## 検証

```bash
.venv/bin/python -m pytest -c tests/pytest.ini tests/full/test_pixellab.py -v
```

オフラインの偽画像とモックで検証する。実API・実素材の成功は別途確認が必要。
STEP 6で停止し、承認後に実生成・PNG保存・検証・プレビュー確認を行い、
STEP 9のPygame読み込みサンプルを作成する。

## 今回の参照画像の前処理

ユーザー承認のもと、`system/pixellab/prepare.py`の`prepare`を実行。
元の256×337スクリーンショットは変更していない。外周接続の各RGBチャンネル20以下を背景として透過し、
最大連結成分以外の392画素のノイズを除去。256×340へ透明余白を追加してから
nearest-neighborで縦横とも1/4へ縮小（引き伸ばしなし、補間色を作らない）。
スクリーンショットからの縮小なので、原作者の元ドット配置の完全復元ではない。
`assets/reference/hero.png`はRGBA 64×128、可視範囲(6,42)-(58,121)、足元基準(32,120)。
`hero_cleaned_full.png`は透過処理後の原寸、`hero_preview.png`は市松背景の4倍確認用。
髪・顔・服・靴を目視確認し、元背景の大きな残留がないことを確認した。

## 2026-11-14 実生成結果

ユーザーがクォータービュー用の実験キャラクターとして生成を承認。
`--input assets/reference/hero.png --execute`で既存設定のPOSTを1回実行し成功した。
無料枠は38→37 generations、USD残高は$0→$0。追加生成は行っていない。
全8方向のPNG復号・RGBA・64×128・透明領域・底中央基準(32,120)を検証済み。
プレビューを目視確認し、Pygameのダミー画面で全方向のconvert_alpha・blitも確認した。
元のS方向と新規生成方向には体格や細部の差があるため、実験素材として扱う。
low top-downで生成し、既存ゲームの64×32ひし形タイル向けに利用可能な方向数を揃えたが、
実ゲーム画面への組み込みとカメラ角度の最終目視調整は今回行っていない。

独立Pygameサンプルの起動:

```bash
.venv/bin/python -m system.pixellab.pygame_sample
```

N/NE/E/SE/S/SW/W/NWは画面上の向き。ゲームのマップ座標とは別で、
現行投影`screen_x=(x-y)*32, screen_y=(x+y)*16`では、+xは画面SE、
+yは画面SW、-xは画面NW、-yは画面NEへ対応する。
将来の組み込み時は入力ベクトルをこの画面向きへ変換して素材を選ぶ。

## 32×64版（2026-11-14）

ユーザー描き直し画像`assets/reference/image.png`（1086×1448、不透明RGB）を使用。
承認済みPython前処理で外周接続の暗い背景を透過し、周囲のノイズを除去。
透明余白で18の倍数へ揃えたうえで縦横とも1/18、nearest-neighborで縮小。
`hero32.png`は32×64 RGBA、可視範囲(4,4)-(29,61)、足元(16,60)。
元画像と以前の生成素材を上書きしていない。

```bash
.venv/bin/python -m system.pixellab.tool --config pixellab_32x64.yml --input assets/reference/hero32.png
# ユーザー依頼により実行済み。再実行は同じキャッシュ・ジョブを使用する。
.venv/bin/python -m system.pixellab.tool --config pixellab_32x64.yml --input assets/reference/hero32.png --execute
.venv/bin/python -m system.pixellab.pygame_sample --config pixellab_32x64.yml
```

`assets/characters/hero_32x64/idle/`に全8方向を保存。
全8枚のPNG復号、RGBA、32×64、透明領域、足元位置とPygame読み込みを確認。
`idle_preview.png`は原寸一覧、`idle_preview_4x.png`はnearest-neighborの4倍表示。
目視で8方向を確認。方向間で髪や体格などの細部は完全一致ではない。
無料枠は37→36 generations、USD残高$0→$0。生成POSTは1回のみ。
ゲームのロジック・描画には組み込んでいない。

## 操作できる独立デモ

```bash
.venv/bin/python -m system.pixellab.movement_demo
```

既存operate.ymlの方向キーで移動、2キー同時押しで斜め、終了キーはescape。
キーを放すと停止し、フォーカスを失った間も停止する。向きは最後の移動方向を維持する。
32×64素材をnearest-neighborの2倍表示し、2:1ひし形の床でサイズ感を確認できる。
アニメ生成は未実施のため、移動は方向ごとの静止画像のスライド。API呼び出しはない。

## 実ダンジョンへの接続（ユーザー追加依頼）

`python main.py`で生成ダンジョンの主人公を32×64スプライトで表示する。
renderer.ymlのplayer_spriteで有効/無効、素材フォルダ、原寸、足元、整数倍率、初期方向を指定する。
初期倍率1。素材を拡大する場合はscaleを整数で変更し、nearest-neighborの整数倍で描く。
通常の矢印キー操作と移動・階段・壁ルールは維持。現行の通常移動はマップ上の4方向なので、
画面ではNE/SE/SW/NWへ向く。8方向素材は読み込むが、新しい斜め移動ルールは追加していない。
停止中は最後の向きを維持し、歩行アニメはまだない。
壁・高台による遮蔽と同標高床の復元は、画像の輪郭を使って既存処理を適用する。
API・Pillow・PixelLab SDKはゲーム本体では読み込まない。


## v2参照画像の4方向アニメーション（2026-11-16）

設定は`values/pixellab_v2_animation.yml`。元のv2キャラPNGと既存素材は上書きしない。
参照はPixelLab `/unzoom`で原寸化した後、白背景を`/remove-background`で透過する。
`create-character-v3`の4方向は南東西北のため、8方向生成からSE/SW/NE/NWを使用する。
v3アニメーションの最小は4コマ・偶数なので、待機と歩行を各方向4コマ生成し、
設定`selected_frames: [0, 1, 3]`で各3コマを納品する。4コマ原本も保存する。
3コマへの間引きはループの滑らかさを落とす可能性があるため、GIFを目視確認する。

```bash
.venv/bin/python -m system.pixellab.animation_batch prepare
.venv/bin/python -m system.pixellab.animation_batch character
.venv/bin/python -m system.pixellab.animation_batch animate
.venv/bin/python -m system.pixellab.animation_batch download
.venv/bin/python -m system.pixellab.animation_export
```

`character`と`animate`は処理中のジョブを次回起動で再確認し、同じ有料POSTを再送しない。
通信の返答が不明な場合も自動再送しない。`download`完了後、exportを実行する。
exportは認証情報なしで公開HTTPS画像だけを取得し、ローカルにキャッシュする。
画像URLやbase64をmanifestへ保存しない。API応答を含むキャッシュはGit管理外。

出力先は`assets/characters/hero_v2_animation/`。
`raw4/{idle,walk}/{direction}/`が各4コマのAPI原本、
`final3/{idle,walk}/{direction}/`が選択した各3コマ。
`spritesheet.png`は透過PNGの6列×4行で、上からSE/SW/NE/NW、左3列が待機、右3列が歩行。
`sheet_preview.png`は拡大ラベル付き一覧、`animation_preview.gif`は4行×2列の同時再生。
`manifest.json`に元画像ハッシュ・設定・キャラクターID・ジョブID・選択番号を記録する。
画像サイズは全クリップの最大キャンバスへ余白を足して統一する。
各クリップ内では全コマに同一移動量を適用し、呼吸や歩行の上下動を保持する。
画素の切り抜き境界からコマごとに足元を再計算しない。ゲーム本体への組み込みは別途行う。

```bash
.venv/bin/python -m pytest -c tests/pytest.ini tests/full/test_pixellab_animation.py -v
```

オフラインで24コマの選択・透明領域・キャンバス座標の保持・GIF・再取得抑制、
有料送信の冪等性と返答不明時の再送防止を確認する。実生成品質は別途目視で確認する。


### 今回の参照の向き補正

v2参照が右手前向きのため、生成キャラクターを目視確認するとAPI方向名と画面上の
向きが45度ずれていた。今回の設定ではAPIの`[south, west, east, north]`を使い、
`display_directions: [SE, SW, NE, NW]`で画面上の向きを指定する。
APIジョブ・metadata・キャッシュはAPI方向名を維持し、出力フォルダとラベルは
`raw4/idle/SE/`、`final3/walk/NW/`のように画面上の向きで保存する。
manifestの`direction_mapping`と各コマの`direction`・`api_direction`で対応を明示する。
これは今回の参照に合わせた設定であり、全てのPixelLabキャラクターに適用する変換ではない。
以前に生成した斜め方向のジョブはキャッシュに残るが今回の24コマには使用しない。

2026-11-16: v2参照から実API生成完了。参照unzoom結果221×451を縦横比維持で
63×128以内へnearest-neighbor縮小し、API背景除去後に64×128の8方向を生成。
参照が斜めのため実画像を確認し、API south/west/east/northを画面SE/SW/NE/NWとして採用。
初回の方向確認前に生成されたidle south-east/south-westはキャッシュのみ保持し、最終素材には不使用。
最終版は待機[0,1,2]、歩行[0,1,3]を選択。待機後半で頭の向きが変わるため最後のコマを除外した。
透過24コマを176×176の共通キャンバスに配置、シート1056×704。
顔・体格・向きには生成由来の揺れが残るため、ゲーム組み込み前の試作素材。
今回の実行後はtrial残高36→13.9 generations、USD残高$0→$0。

ユーザー指定により4コマを間引かず使う32コマ版を追加。既存APIキャッシュを再利用し追加生成なし。` .venv/bin/python -m system.pixellab.animation_export --config pixellab_v2_animation_4frames.yml `で再出力できる。


### 4コマ版の実ダンジョン接続（2026-11-16）

`python main.py`の主人公を`hero_v2_animation_4frames/final4`へ変更。
待機・歩行それぞれ4コマを保持し、移動補間中はwalk、停止中はidleへ切り替える。
歩行は100ms/コマ、待機は180ms/コマ。renderer.ymlで変更できる。
原寸176×176の透明キャンバスを88×88にnearest-neighbor表示するため、可視身長は約60px。
画像と遮蔽シルエットは同じアニメコマを参照する。移動ロジック・整数座標は変更しない。
API呼び出しや追加課金はゲーム起動時に行わない。
