"""Aseprite原本をゲーム用のPNGに書き出す。python -m tool.export_texture_sprites"""

from argparse import ArgumentParser
from game.system.gameplay.dungeon.fixed_map import BUILDING_ROOT, TEXTURE_ROOT
from game.system.texture_export import export_texture_sprites


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--aseprite', help='Path to the Aseprite executable')
    args = parser.parse_args()
    count = sum(export_texture_sprites(root, args.aseprite) for root in (TEXTURE_ROOT, BUILDING_ROOT))
    print(f'Exported {count} map sprites.')
