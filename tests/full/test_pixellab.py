"""Offline asset-tool checks: never call PixelLab or spend credits."""
from io import BytesIO
import json

from PIL import Image
import pytest

from system.configuration import load_settings
from system.pixellab.tool import DIRECTIONS, PixelLab, main, make_plan, place, validate, preview


def source(path, size=(32, 48)):
    image = Image.new('RGBA', size)
    image.paste((30, 80, 140, 255), (8, 4, 24, 45))
    image.save(path)


def test_default_dry_run_is_offline(tmp_path, monkeypatch, capsys):
    path = tmp_path / 'input.png'
    source(path)
    monkeypatch.setattr('requests.request', lambda *a, **k: pytest.fail('network'))
    main(['--input', str(path)])
    result = json.loads(capsys.readouterr().out)
    assert result['mode'] == 'dry-run'
    assert result['estimated_generations'] == 1
    assert len(result['directions']) == 8
    assert 'base64' not in result


def test_plan_tracks_content_and_settings(tmp_path):
    path = tmp_path / 'input.png'
    source(path)
    config = load_settings('pixellab.yml')
    payload, first = make_plan(path, config)
    assert payload['n_directions'] == 8
    assert first == make_plan(path, config)[1]
    config['seed'] += 1
    assert first['cache_key'] != make_plan(path, config)[1]['cache_key']


def test_canvas_preserves_pixels_and_validates_all_directions(tmp_path):
    config = load_settings('pixellab.yml')
    image = Image.new('RGBA', (32, 48))
    image.paste((30, 80, 140, 255), (8, 4, 24, 45))
    canvas = place(image, config)
    assert canvas.getchannel('A').getbbox() == (24, 80, 40, 121)
    assert sum(canvas.getchannel('A').getdata()) == sum(image.getchannel('A').getdata())
    for direction in DIRECTIONS:
        canvas.save(tmp_path / f'{direction}.png')
    validate(tmp_path, config)
    preview(tmp_path, config)
    assert (tmp_path.parent / 'idle_preview.png').is_file()
    (tmp_path / 'N.png').unlink()
    with pytest.raises(FileNotFoundError):
        validate(tmp_path, config)


def test_overflow_is_rejected_without_scaling():
    config = load_settings('pixellab.yml')
    image = Image.new('RGBA', (100, 50))
    image.paste('red', (1, 1, 99, 49))
    with pytest.raises(ValueError):
        place(image, config)


def test_ambiguous_post_is_never_repeated(tmp_path, monkeypatch):
    monkeypatch.setenv('PIXELLAB_API_KEY', 'test-only-not-a-real-key')
    api = PixelLab(load_settings('pixellab.yml'))
    calls = []
    def fail(*args):
        calls.append(args)
        raise ValueError('lost response')
    monkeypatch.setattr(api, 'request', fail)
    with pytest.raises(ValueError):
        api.generate({}, tmp_path)
    with pytest.raises(ValueError):
        api.generate({}, tmp_path)
    assert len(calls) == 1
    assert json.loads((tmp_path / 'job.json').read_text())['status'] == 'submission_unknown'


def test_resume_does_not_post(tmp_path, monkeypatch):
    monkeypatch.setenv('PIXELLAB_API_KEY', 'test-only-not-a-real-key')
    api = PixelLab(load_settings('pixellab.yml'))
    (tmp_path / 'job.json').write_text(json.dumps({'background_job_id': 'job', 'character_id': 'char'}))
    calls = []
    def respond(method, path, payload=None):
        calls.append(method)
        return {'status': 'completed'} if 'background-jobs' in path else {'id': 'char'}
    monkeypatch.setattr(api, 'request', respond)
    assert api.generate({}, tmp_path) == {'id': 'char'}
    assert calls == ['GET', 'GET']
