"""保存されたテクスチャスプライトを表示用のコマへ展開する。"""

from pathlib import Path

from PIL import Image
import pygame


FRAME_COUNT_KEY = 'texture_frame_count'


def load_texture_sprite(path: Path, *, first_frame_only=False) -> tuple[pygame.Surface, ...]:
    """通常のPNG、書き出した横並びスプライト、アニメーションPNGを読む。"""
    with Image.open(path) as image:
        count = int(image.info.get(FRAME_COUNT_KEY, 1))
        if count < 1 or image.width % count:
            raise ValueError(f'Invalid texture sprite frame count: {path}')
        if count > 1:
            width = image.width // count
            strip = image.convert('RGBA')
            frames = []
            for x in range(0, width if first_frame_only else image.width, width):
                frame = strip.crop((x, 0, x + width, image.height))
                frames.append(pygame.image.frombytes(frame.tobytes(), frame.size, 'RGBA'))
            return tuple(frames)
        frames = []
        count = 1 if first_frame_only else getattr(image, 'n_frames', 1)
        for index in range(count):
            image.seek(index)
            frame = image.convert('RGBA')
            frames.append(pygame.image.frombytes(frame.tobytes(), frame.size, 'RGBA'))
        return tuple(frames)
