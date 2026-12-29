"""実行: python main.py。ウィンドウを選択して矢印キーで操作。"""

import argparse

from game.main import main


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--log-detail", type=int, choices=(1, 2, 3), default=None,
                        help="ログの詳細度。通常1、メソッド2、座標・描画3")
    parser.add_argument("--debug", action="store_true", help="--log-detail 3と同じ")
    parser.add_argument("--debug-surfaces", action="store_true", help="壁・床側面・階段を色分けして診断表示")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--preview-walk", action="store_true", help="新しいパーツ素材でダンジョン内の歩行を試す")
    modes.add_argument("--combat-demo", action="store_true", help="十字キーとSpaceで操作する4段階戦闘試遊")
    modes.add_argument("--character-maker", action="store_true", help="主人公とNPCの見た目を作る")
    modes.add_argument("--equipment-tuner", action="store_true", help="武器・盾の位置とレイヤーを調整する")
    modes.add_argument("--tools", action="store_true", help="制作ツール一覧を開く")
    modes.add_argument("--dungeon-maker", nargs="?", const="", metavar="ID",
                       help="ダンジョン定義を作る。IDを指定するとそのダンジョンを開く")
    args = parser.parse_args()
    if args.tools:
        from tool.tool_launcher import run_tool_launcher
        run_tool_launcher()
    elif args.dungeon_maker is not None:
        from tool.dungeon_maker import run_dungeon_maker
        run_dungeon_maker(args.dungeon_maker or None)
    elif args.equipment_tuner:
        from tool.equipment_tuner import run_equipment_tuner
        run_equipment_tuner()
    elif args.combat_demo:
        from game.system.gameplay.combat.demo import run_combat_demo
        run_combat_demo(log_detail=3 if args.debug else args.log_detail)
    elif args.character_maker:
        from tool.character_maker import run_character_maker
        run_character_maker()
    else:
        main(log_detail=3 if args.debug else args.log_detail, debug_surfaces=args.debug_surfaces,
             preview_walk=args.preview_walk)
