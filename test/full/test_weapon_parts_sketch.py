"""武器パーツの下書き生成: パターン数・画像サイズ・Aseprite書き出し。"""
import json
from pathlib import Path
from shutil import which
from subprocess import run

import pytest

from game.system.configuration import load_settings
from tool import weapon_parts_sketch as sketch


WEAPONS = list(load_settings('weapon_parts.yml')['weapon_types'])


@pytest.mark.parametrize('weapon', WEAPONS)
@pytest.mark.parametrize('kind', sketch.PARTS)
def test_each_part_has_configured_patterns_at_scaled_size_and_is_not_empty(kind, weapon):
    config = load_settings('weapon_parts.yml')
    frames = sketch.render_part(config, kind, weapon)
    width, height = (value * config['scale'] for value in config['base_size'])
    assert len(frames) == config['count']
    assert len({name for name, _ in frames}) == config['count']  # パターン名の重複なし
    images = {image.tobytes() for _, image in frames}
    assert len(images) == config['count']  # すべて違う形
    for _, image in frames:
        assert image.size == (width, height) and image.getbbox() is not None


def test_blades_stay_in_configured_length_range():
    config = load_settings('weapon_parts.yml')
    low, high = config['blade_length_range']
    grip_x = config['grip'][0] * config['scale']
    for name, image in sketch.render_part(config, 'blade'):
        length = image.getbbox()[2] - grip_x
        assert low * config['scale'] <= length <= (high + 1) * config['scale'], name


def test_export_writes_one_sprite_with_a_layer_per_part_and_ten_frames(tmp_path):
    executable = which('aseprite') or (str(sketch.MAC_ASEPRITE) if sketch.MAC_ASEPRITE.is_file() else None)
    if executable is None:
        pytest.skip('Aseprite CLIがありません')
    config = load_settings('weapon_parts.yml')
    path = sketch.export_parts(tmp_path)
    assert path == tmp_path / config['weapon_types']['sword']['sprite_name'] == tmp_path / 'sword.aseprite'
    data = tmp_path / 'sheet.json'
    run([executable, '-b', str(path), '--ignore-layer', config['guide']['layer_name'],
         '--sheet', str(tmp_path / 'sheet.png'), '--data', str(data), '--format', 'json-array'], check=True)
    assert len(json.loads(data.read_text(encoding='utf-8'))['frames']) == config['count']
    listing = run([executable, '-b', '--list-layers', str(path)], check=True, capture_output=True, text=True).stdout
    for name in ('刀身', '鍔', '柄', config['glow_layer_name'], config['guide']['layer_name']):
        assert name in listing
