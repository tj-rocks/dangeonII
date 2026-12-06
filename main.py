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
    args = parser.parse_args()
    if args.combat_demo:
        from game.system.gameplay.combat.demo import run_combat_demo
        run_combat_demo(log_detail=3 if args.debug else args.log_detail)
    elif args.character_maker:
        from tool.character_maker import run_character_maker
        run_character_maker()
    else:
        main(log_detail=3 if args.debug else args.log_detail, debug_surfaces=args.debug_surfaces,
             preview_walk=args.preview_walk)
