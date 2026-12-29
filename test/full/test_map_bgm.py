from copy import deepcopy

import pygame
import pytest

from game.system.gameplay.dungeon.fixed_map import VILLAGE_PATH, build_fixed_map, load_fixed_map
from game.system.music import Music


def test_map_bgm_loads_from_each_map_and_can_be_omitted():
    village = load_fixed_map(VILLAGE_PATH)
    guild = load_fixed_map(VILLAGE_PATH.with_name('guild.yml'))
    assert build_fixed_map(village).bgm == 'The Village at Dusk.mp3'
    assert build_fixed_map(guild).bgm == 'Guild Work Song.mp3'
    other = deepcopy(guild)
    del other['bgm']
    assert build_fixed_map(other).bgm is None


@pytest.mark.parametrize('value', ['', '../other.mp3', 1, ['song.mp3']])
def test_invalid_map_bgm_is_rejected(value):
    data = load_fixed_map(VILLAGE_PATH.with_name('guild.yml'))
    data['bgm'] = value
    with pytest.raises(ValueError, match='bgm'):
        build_fixed_map(data)


def test_music_plays_map_track_and_stops_for_unset(monkeypatch):
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.mixer.init()
    try:
        music = Music()
        music.bgm(build_fixed_map(load_fixed_map(VILLAGE_PATH.with_name('guild.yml'))).bgm)
        assert pygame.mixer.music.get_busy()
        music.bgm(None)
        assert not pygame.mixer.music.get_busy()
    finally:
        pygame.mixer.quit()
