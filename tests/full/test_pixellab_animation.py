"""Offline export coverage; no PixelLab API calls or credits."""
from io import BytesIO
import json
from types import SimpleNamespace

from PIL import Image
import pytest

from system.configuration import load_settings
from system.pixellab.animation_export import export, pad_clips
from system.pixellab.animation_batch import submit


def test_padding_preserves_motion_on_original_clip_canvas():
    first = Image.new('RGBA', (5, 8))
    second = first.copy()
    first.putpixel((1, 3), (255, 0, 0, 255))
    second.putpixel((2, 2), (255, 0, 0, 255))
    other = Image.new('RGBA', (9, 12))
    padded, size = pad_clips({'small': [first, second], 'large': [other]})
    assert size == (9, 12)
    assert padded['small'][0].getbbox() == (3, 7, 4, 8)
    assert padded['small'][1].getbbox() == (4, 6, 5, 7)


def fixture_clips(tmp_path):
    config = load_settings('pixellab_v2_animation.yml')
    config.update(cache_dir='cache', output_dir='out', source='source.png', preview_scale=1)
    (tmp_path / config['source']).write_bytes(b'source fixture')
    cache = tmp_path / config['cache_dir']
    cache.mkdir()
    animations = []
    for action in config['actions']:
        for direction in config['directions']:
            name = action + '_' + direction
            (cache / (name + '.json')).write_text(json.dumps({
                'animation_group_id': name, 'background_job_ids': ['job-' + name]}))
            animations.append({'animation_group_id': name, 'directions': [{
                'direction': direction, 'frame_count': 4,
                'frames': [f'https://example.org/{name}/{index}.png' for index in range(4)]}]})
    (cache / 'animated_character.json').write_text(json.dumps({'id': 'character', 'animations': animations}))
    return config, animations


def test_exports_24_selected_frames_and_reuses_download_cache(tmp_path):
    config, _ = fixture_clips(tmp_path)
    calls = []

    def download(url, **kwargs):
        calls.append((url, kwargs))
        index = int(url.split('/')[-1].split('.')[0])
        image = Image.new('RGBA', (16, 24))
        image.putpixel((index + 2, index + 3), (255, 100, 0, 255))
        buffer = BytesIO()
        image.save(buffer, format='PNG')
        return SimpleNamespace(status_code=200, content=buffer.getvalue())

    summary = export(config, tmp_path, download)
    assert summary['frame_count'] == 24
    assert len(calls) == 32
    assert all(set(kwargs) == {'timeout'} for _, kwargs in calls)
    output = tmp_path / 'out'
    assert len(list((output / 'raw4').rglob('*.png'))) == 32
    assert len(list((output / 'final3').rglob('*.png'))) == 24
    with Image.open(output / 'spritesheet.png') as sheet:
        assert sheet.mode == 'RGBA'
        assert sheet.size == (96, 96)
        assert sheet.getpixel((2, 3))[3] == 255
        assert sheet.getpixel((16 + 3, 4))[3] == 255
        assert sheet.getpixel((32 + 4, 5))[3] == 255
        assert sheet.getpixel((80 + 5, 6))[3] == 255
    with Image.open(output / 'animation_preview.gif') as preview:
        assert preview.n_frames == 3
        assert preview.info['loop'] == 0
    manifest = json.loads((output / 'manifest.json').read_text())
    assert len(manifest['frames']) == 24
    assert manifest['direction_mapping'] == {'south': 'SE', 'west': 'SW', 'east': 'NE', 'north': 'NW'}
    assert [frame['direction'] for frame in manifest['frames'][::6]] == ['SE', 'SW', 'NE', 'NW']
    assert [frame['api_direction'] for frame in manifest['frames'][::6]] == ['south', 'west', 'east', 'north']
    assert (output / 'final3' / 'idle' / 'SE' / '00.png').exists()
    assert (output / 'raw4' / 'walk' / 'NW' / '03.png').exists()
    assert not (output / 'final3' / 'idle' / 'south').exists()
    assert 'https://' not in json.dumps(manifest['jobs'])
    export(config, tmp_path, lambda *args, **kwargs: pytest.fail('must reuse cached frames'))


def test_rejects_incomplete_api_clip_before_output(tmp_path):
    config, animations = fixture_clips(tmp_path)
    animations[0]['directions'][0]['frames'].pop()
    (tmp_path / 'cache' / 'animated_character.json').write_text(json.dumps({
        'id': 'character', 'animations': animations}))
    with pytest.raises(ValueError, match='frame count'):
        export(config, tmp_path, lambda *args, **kwargs: pytest.fail('must not download'))
    assert not (tmp_path / 'out').exists()


def test_paid_submission_reuses_recorded_result(tmp_path):
    calls = []
    api = SimpleNamespace(request=lambda *args: calls.append(args) or {'background_job_id': 'job'})
    assert submit(api, tmp_path, 'walk', '/animations', {'frame_count': 4}) == {'background_job_id': 'job'}
    assert submit(api, tmp_path, 'walk', '/animations', {'frame_count': 4}) == {'background_job_id': 'job'}
    assert len(calls) == 1


def test_ambiguous_paid_failure_never_resubmits(tmp_path):
    calls = []

    def fail(*args):
        calls.append(args)
        raise OSError('connection lost after submission')

    api = SimpleNamespace(request=fail)
    with pytest.raises(OSError):
        submit(api, tmp_path, 'idle', '/animations', {})
    with pytest.raises(ValueError, match='Ambiguous submission'):
        submit(api, tmp_path, 'idle', '/animations', {})
    assert len(calls) == 1
