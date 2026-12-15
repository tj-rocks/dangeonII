"""マップのAseprite原本をゲーム用PNGに書き出す。"""

import json
from pathlib import Path
from shutil import which
from subprocess import CalledProcessError, run
from tempfile import TemporaryDirectory

from PIL import Image, PngImagePlugin

from game.system.gameplay.dungeon.fixed_map import BUILDING_ROOT, TEXTURE_ROOT
from game.system.texture_sprite import FRAME_COUNT_KEY


MAC_ASEPRITE = Path('/Applications/Aseprite.app/Contents/MacOS/aseprite')


def export_texture_sprites(root: Path = TEXTURE_ROOT, executable: str | None = None, *, on_error=None) -> int:
    """新規または更新された .aseprite / .ase を隣のPNGへ書き出す。"""
    changed = 0
    for source in sorted(root.rglob('*')):
        if source.suffix.lower() not in ('.aseprite', '.ase') or not source.is_file():
            continue
        destination = source.with_suffix('.sprite.png')
        if destination.is_file() and destination.stat().st_mtime_ns >= source.stat().st_mtime_ns:
            continue
        try:
            if executable is None:
                executable = which('aseprite') or (str(MAC_ASEPRITE) if MAC_ASEPRITE.is_file() else None)
            if executable is None:
                raise ValueError('Aseprite CLI was not found. Pass its path with --aseprite.')
            _export_sprite(source, destination, executable)
        except (OSError, ValueError, KeyError) as error:
            if on_error is None:
                raise
            on_error(f'{source.name}: {error}')
            continue
        changed += 1
    return changed


def _export_sprite(source: Path, destination: Path, executable: str) -> None:
    with TemporaryDirectory(dir=source.parent) as temp:
        sheet = Path(temp) / 'sheet.png'
        descriptor = Path(temp) / 'sheet.json'
        try:
            run([executable, '-b', '--ignore-layer', 'Guide - 4x4 tiles (hide before export)',
                 str(source.resolve()), '--sheet-type', 'horizontal',
                 '--sheet', str(sheet.resolve()), '--data', str(descriptor.resolve()),
                 '--format', 'json-array'], check=True)
        except (OSError, CalledProcessError) as error:
            raise ValueError(f'Could not export texture sprite: {source.name}') from error
        frames = json.loads(descriptor.read_text(encoding='utf-8'))['frames']
        with Image.open(sheet) as image:
            if not frames or image.width != frames[0]['sourceSize']['w'] * len(frames):
                raise ValueError(f'Invalid horizontal texture sprite: {source.name}')
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text(FRAME_COUNT_KEY, str(len(frames)))
            output = Path(temp) / 'texture.png'
            image.convert('RGBA').save(output, pnginfo=metadata)
        output.replace(destination)


def refresh_map_sprites() -> list[str]:
    """起動時に更新された原本を書き出し、失敗した素材を報告する。"""
    errors = []
    for root in (TEXTURE_ROOT, BUILDING_ROOT, Path(__file__).resolve().parent.parent / 'assets' / 'items'):
        export_texture_sprites(root, on_error=errors.append)
    return errors
