"""マップのBGMと効果音の再生。"""

from pathlib import Path

import pygame

from game.system.configuration import load_settings
from game.system.logs.tracing import logger


MUSIC_ROOT = Path(__file__).resolve().parents[1] / 'assets' / 'music'


class Music:
    def __init__(self) -> None:
        settings = load_settings('music.yml')
        self._tracks = settings['bgm']
        self._sound_files = settings['sound']
        self._current_track: str | None = None
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        self._trim_start_ms = settings['audio']['trim_start_ms']
        if pygame.mixer.get_init():
            for filename in set(self._sound_files.values()):
                self._load_sound(filename)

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

    def _load_sound(self, filename: str) -> pygame.mixer.Sound | None:
        if filename in self._sounds:
            return self._sounds[filename]
        try:
            effect = pygame.mixer.Sound(str(MUSIC_ROOT / 'sound' / filename))
            trim_ms = self._trim_start_ms.get(filename, 0)
            if type(trim_ms) is not int or trim_ms < 0:
                raise ValueError(f'効果音の先頭カットは0以上の整数にしてください: {filename}')
            if trim_ms:
                frequency, sample_format, channels = pygame.mixer.get_init()
                frame_bytes = abs(sample_format) // 8 * channels
                offset = frequency * trim_ms // 1000 * frame_bytes
                raw = effect.get_raw()
                if offset >= len(raw):
                    raise ValueError(f'効果音の先頭カットが音の長さ以上です: {filename}')
                effect = pygame.mixer.Sound(buffer=raw[offset:])
            self._sounds[filename] = effect
            return effect
        except (OSError, pygame.error) as error:
            logger.warn1('効果音を読み込めません: %s (%s)', filename, error)
            return None

    def sound(self, name: str):
        """読み込み済みの効果音を非同期で一度再生する。"""
        filename = self._sound_files.get(name, name)
        if not pygame.mixer.get_init():
            logger.warn1('効果音を再生できません。音声出力が初期化されていません: %s', filename)
            return
        effect = self._load_sound(filename)
        if effect is not None:
            return effect.play()

    def battle_sounds(self, battle) -> None:
        """戦闘中に発生した音声イベントを一度ずつ再生する。"""
        for name in battle.take_sound_events():
            self.sound(name)
