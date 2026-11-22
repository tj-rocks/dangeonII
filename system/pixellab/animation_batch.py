"""Resumable PixelLab v2 reference preparation and four-direction animations."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
import time

from dotenv import load_dotenv
from PIL import Image

from system.configuration import load_settings
from system.logs.tracing import logger
from system.pixellab.tool import PixelLab, ROOT, cache_lock


def encode(path):
    return {'base64': base64.b64encode(path.read_bytes()).decode('ascii')}


def decode(data, path):
    raw = base64.b64decode(data['base64'].split(',')[-1])
    with Image.open(BytesIO(raw)) as image:
        image.load()
    path.write_bytes(raw)


def submit(api, cache, name, endpoint, payload):
    """Persist the result of each paid POST; never repeat an ambiguous submission."""
    logger.info1('AnimationBatch.submit')
    path = cache / (name + '.json')
    if path.exists():
        result = json.loads(path.read_text())
        if result.get('submission_unknown'):
            raise ValueError('Ambiguous submission; inspect PixelLab history')
        return result
    with path.open('x') as stream:
        json.dump({'submission_unknown': True}, stream)
    result = api.request('POST', endpoint, payload)
    path.write_text(json.dumps(result))
    return result


def jobs(api, cache, ids):
    """Check each job once per invocation; safe to resume without another POST."""
    logger.info1('AnimationBatch.jobs')
    complete = True
    for job_id in ids:
        path = cache / ('job_' + job_id + '.json')
        previous = json.loads(path.read_text()) if path.exists() else {}
        result = previous if previous.get('status') == 'completed' else api.request(
            'GET', '/background-jobs/' + job_id)
        path.write_text(json.dumps(result))
        print('job', job_id, result['status'], flush=True)
        if result['status'] == 'failed':
            raise ValueError('Generation failed; see cached response')
        complete &= result['status'] == 'completed'
    return complete


def main(stage=None):
    logger.info1('AnimationBatch.main')
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['prepare', 'character', 'animate', 'download', 'run'])
    args = parser.parse_args([stage] if stage else None)
    config = load_settings('pixellab_v2_animation.yml')
    load_dotenv(ROOT / '.env', override=False)
    api = PixelLab(config)
    cache = ROOT / config['cache_dir']
    cache.mkdir(parents=True, exist_ok=True)
    if args.stage == 'run':
        for _ in range(120):
            main('character')
            if (cache / 'character_detail.json').exists():
                break
            time.sleep(5)
        else:
            raise TimeoutError('Character still pending; resume later')
        for _ in range(600):
            main('animate')
            if (cache / 'animations_complete.json').exists():
                main('download')
                return
            time.sleep(5)
        raise TimeoutError('Animation still pending; resume later')
    with cache_lock(cache):
        if args.stage == 'prepare':
            print('balance', json.dumps(api.balance()), flush=True)
            result = submit(api, cache, 'unzoom', '/unzoom',
                            {'image': encode(ROOT / config['source']), 'quantize': 0})
            decode(result['image'], cache / 'unzoom.png')
            with Image.open(cache / 'unzoom.png') as im:
                im.thumbnail(tuple(config['reference_max_size']), Image.Resampling.NEAREST)
                im.save(cache / 'reference_opaque.png')
                width, height = im.size
            print('unzoom_size', width, height, flush=True)
            if max(width, height) > 256:
                raise ValueError('Unzoom result exceeds character API limit')
            result = submit(api, cache, 'remove_background', '/remove-background',
                            {'image': encode(cache / 'reference_opaque.png'),
                             'image_size': {'width': width, 'height': height},
                             'background_removal_task': 'remove_simple_background'})
            decode(result['image'], cache / 'reference.png')
        elif args.stage == 'character':
            result = submit(api, cache, 'character', '/create-character-v3', {
                'description': config['description'],
                'reference_image': encode(cache / 'reference.png'),
                'n_directions': 8, 'view': config['view'],
                'template_id': config['template_id'], 'seed': config['seed'],
                'no_background': True})
            if jobs(api, cache, [result['background_job_id']]):
                character = api.request('GET', '/characters/' + result['character_id'])
                (cache / 'character_detail.json').write_text(json.dumps(character))
                print('character_ready', character['id'], character['size'], flush=True)
        elif args.stage == 'animate':
            character = json.loads((cache / 'character_detail.json').read_text())
            # Submit just one direction at a time to respect account concurrency.
            for action, prompt in config['actions'].items():
                for direction in config['directions']:
                    result = submit(api, cache, action + '_' + direction,
                                    '/characters/animations', {
                        'character_id': character['id'], 'mode': 'v3',
                        'animation_name': action + '_' + direction,
                        'action_description': prompt, 'directions': [direction],
                        'frame_count': config['frame_count'], 'keep_first_frame': False,
                        'seed': config['seed']})
                    if not jobs(api, cache, result['background_job_ids']):
                        print('pending', action, direction, flush=True)
                        return
            print('all_animations_ready', flush=True)
            (cache / 'animations_complete.json').write_text('true')
        else:
            character_id = json.loads((cache / 'character.json').read_text())['character_id']
            result = api.request('GET', '/characters/' + character_id)
            (cache / 'animated_character.json').write_text(json.dumps(result))
            print('animation_groups', len(result.get('animations', [])), flush=True)


if __name__ == '__main__':
    main()
