"""マップのBGMと効果音の再生。"""

from pathlib import Path

import pygame

from game.system.configuration import load_settings
from game.system.logs.tracing import logger


MUSIC_ROOT = Path(__file__).resolve().parents[1] / 'assets' / 'music'


class Music:
    def __init__(self) -> None:
        self._tracks = load_settings('music.yml')['bgm']
        self._current_track: str | None = None
        self._sounds: dict[str, pygame.mixer.Sound] = {}

    def bgm(self, map_id: str | None) -> None:
        """マップの曲をループし、曲の指定がない場所では停止する。"""
        track = self._tracks.get(map_id)
        if track == self._current_track:
            return
        if not pygame.mixer.get_init():
            logger.warn1('BGMを再生できません。音声出力が初期化されていません: %s', track)
            return
        pygame.mixer.music.stop()
        self._current_track = None
        if track is None:
            return
        try:
            pygame.mixer.music.load(MUSIC_ROOT / 'bgm' / track)
            pygame.mixer.music.play(loops=-1)
        except (OSError, pygame.error) as error:
            logger.warn1('BGMを再生できません: %s (%s)', track, error)
        else:
            self._current_track = track

    def sound(self, filename: str) -> None:
        """効果音を読み込んで一度再生する。同じ素材は再利用する。"""
        if not pygame.mixer.get_init():
            logger.warn1('効果音を再生できません。音声出力が初期化されていません: %s', filename)
            return
        try:
            effect = self._sounds.get(filename)
            if effect is None:
                effect = pygame.mixer.Sound(MUSIC_ROOT / 'sound' / filename)
                self._sounds[filename] = effect
            effect.play()
        except (OSError, pygame.error) as error:
            logger.warn1('効果音を再生できません: %s (%s)', filename, error)
