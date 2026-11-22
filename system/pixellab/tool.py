"""Explicitly opt-in paid generation using the official v2 API schema."""
import argparse
import base64
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import time
from urllib.parse import urlparse

from PIL import Image, ImageDraw
import pixellab
import requests
from dotenv import load_dotenv

from system.configuration import load_settings
from system.logs.tracing import logger

ROOT = Path(__file__).resolve().parents[2]
DIRECTIONS = dict(zip(('N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'),
                      ('north', 'north-east', 'east', 'south-east', 'south',
                       'south-west', 'west', 'north-west')))


def read_png(path):
    """Decode a nonempty transparent PNG without changing its pixels."""
    with Image.open(path) as source:
        if source.format != 'PNG':
            raise ValueError('入力はPNGにしてください')
        source.load()
        image = source.convert('RGBA')
    alpha = image.getchannel('A')
    if not alpha.getbbox() or alpha.getextrema()[0] != 0:
        raise ValueError('空画像、または完全透明画素がない画像です')
    return image


def make_plan(path, config):
    """Hash source bytes and generation settings; dry-run never contacts the API."""
    logger.info1('PixelLab.make_plan')
    raw = Path(path).read_bytes()
    image = read_png(BytesIO(raw))
    if max(image.size) > 256:
        raise ValueError('参照画像は最大256×256。拡大ドット絵は事前に原寸へ戻してください')
    payload = dict(description=config['description'],
                   reference_image={'base64': base64.b64encode(raw).decode('ascii')},
                   n_directions=8, view=config['view'], template_id=config['template_id'],
                   seed=config['seed'], no_background=True)
    identity = {'api_base': config['api_base'], 'payload': payload}
    key = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return payload, dict(cache_key=key, input_size=list(image.size),
                         source_sha256=sha256(raw).hexdigest(),
                         estimated_generations=math.ceil(image.width * image.height * 8 / 65536),
                         estimated_usd=config['pricing']['published_usd_examples'].get(
                             f'{image.width}x{image.height}'),
                         pricing=config['pricing'], endpoint='/create-character-v3',
                         directions=list(DIRECTIONS), canvas=config['canvas'],
                         foot_anchor=config['foot_anchor'])


class PixelLab:
    """SDK-backed authentication with explicit v2 HTTP compatibility."""
    def __init__(self, config):
        key = os.environ.get('PIXELLAB_API_KEY')
        if not key:
            raise ValueError('PIXELLAB_API_KEYを環境変数またはプロジェクトの.envへ設定してください')
        self.config = config
        self.client = pixellab.Client(secret=key, base_url=config['api_base'])

    def request(self, method, path, payload=None):
        """One attempt only; never expose server response bodies or credentials."""
        logger.info1('PixelLab.request')
        response = requests.request(method, self.config['api_base'] + path,
                                    headers=self.client.headers(), json=payload,
                                    timeout=self.config['request_timeout_seconds'],
                                    allow_redirects=False)
        if response.status_code >= 300:
            raise ValueError(f'PixelLab HTTP {response.status_code}; 自動再試行しません')
        return response.json()

    def balance(self):
        """SDK 1.0.5 only models v1 balance; decode the official v2 shape instead."""
        logger.info1('PixelLab.balance')
        data = self.request('GET', '/balance')
        # SDK's get_balance() cannot parse credits/subscription in v2.
        return {'credits': data['credits'], 'subscription': data['subscription']}

    def generate(self, payload, cache):
        """Reserve before POST; resume saved jobs without duplicate paid submissions."""
        logger.info1('PixelLab.generate')
        cache.mkdir(parents=True, exist_ok=True)
        state_path = cache / 'job.json'
        if state_path.exists():
            state = json.loads(state_path.read_text())
        else:
            # O_EXCL makes ambiguous POST failure and concurrent invocation fail closed.
            with state_path.open('x') as stream:
                json.dump({'status': 'submission_unknown'}, stream)
            state = self.request('POST', '/create-character-v3', payload)
            temporary = cache / 'job.tmp'
            temporary.write_text(json.dumps(state))
            temporary.replace(state_path)
        if 'background_job_id' not in state:
            raise ValueError('送信結果不明。再課金防止のため停止。PixelLab側の履歴を確認してください')
        for _ in range(self.config['poll_attempts']):
            result = self.request('GET', '/background-jobs/' + state['background_job_id'])
            if result['status'] == 'completed':
                return self.request('GET', '/characters/' + state['character_id'])
            if result['status'] == 'failed':
                raise ValueError('生成失敗。キャッシュを維持し、再送信しません')
            time.sleep(self.config['poll_interval_seconds'])
        raise ValueError('ポーリング上限。同じコマンドで既存ジョブを再確認できます')


def place(image, config):
    """Translate only; anchor is bottom-center of nontransparent bounding box."""
    image = image.convert('RGBA')
    box = image.getchannel('A').getbbox()
    if not box or image.getchannel('A').getextrema()[0] != 0:
        raise ValueError('生成画像が空、または背景が不透明です')
    sprite = image.crop(box)
    x, y = config['foot_anchor']
    position = (x - sprite.width // 2, y - sprite.height + 1)
    width, height = config['canvas']
    if position[0] < 0 or position[1] < 0 or position[0] + sprite.width > width or y >= height:
        raise ValueError(f'{width}×{height}に原寸で収まりません。切り捨て・引き伸ばしは行いません')
    canvas = Image.new('RGBA', (width, height))
    canvas.paste(sprite, position)
    return canvas


def export(character, cache, output, config):
    """Download public URLs without bearer headers; preserve raw images locally."""
    logger.info1('PixelLab.export')
    images = {}
    for short, direction in DIRECTIONS.items():
        raw = cache / f'{short}.png'
        if not raw.exists():
            url = character['rotation_urls'][direction]
            if urlparse(url).scheme != 'https':
                raise ValueError('画像URLはHTTPSが必要です')
            response = requests.get(url, timeout=config['request_timeout_seconds'])
            if response.status_code != 200:
                raise ValueError(f'画像取得 HTTP {response.status_code}')
            read_png(BytesIO(response.content))
            temporary = raw.with_suffix('.tmp')
            temporary.write_bytes(response.content)
            temporary.replace(raw)
        images[short] = place(read_png(raw), config)
    output.mkdir(parents=True, exist_ok=True)
    for short, image in images.items():
        image.save(output / f'{short}.png')
    validate(output, config)


def validate(output, config):
    """Verify all directions, decoding, RGBA, transparency, canvas and anchor."""
    logger.info1('PixelLab.validate')
    for direction in DIRECTIONS:
        path = output / f'{direction}.png'
        with Image.open(path) as image:
            image.load()
            if image.format != 'PNG' or image.mode != 'RGBA' or list(image.size) != config['canvas']:
                raise ValueError(f'{direction}: PNG/RGBA/サイズが不正です')
            box = image.getchannel('A').getbbox()
            if not box or image.getchannel('A').getextrema()[0] != 0:
                raise ValueError(f'{direction}: 透明領域またはキャラクターがありません')
            if [box[0] + (box[2]-box[0])//2, box[3]-1] != config['foot_anchor']:
                raise ValueError(f'{direction}: 足元基準が不一致です')


def preview(output, config):
    """Create a labelled eight-direction contact sheet."""
    logger.info1('PixelLab.preview')
    width, height = config['canvas']
    sheet = Image.new('RGB', (width * 4, (height + 20) * 2), '#444444')
    draw = ImageDraw.Draw(sheet)
    for index, direction in enumerate(DIRECTIONS):
        x, y = index % 4 * width, index // 4 * (height + 20)
        with Image.open(output / f'{direction}.png') as image:
            sheet.paste(image, (x, y+20), image)
        draw.text((x+4, y+3), direction, fill='white')
    sheet.save(output.parent / 'idle_preview.png')


@contextmanager
def cache_lock(cache):
    """Serialize generation and raw file writes across concurrent executions."""
    import fcntl
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / 'lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main(argv=None):
    """CLI defaults to local planning; only --execute permits a paid POST."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='pixellab.yml',
                        help='values/内の設定YAML名')
    parser.add_argument('--input', type=Path)
    parser.add_argument('--check-balance', action='store_true')
    parser.add_argument('--execute', action='store_true', help='承認後のみ指定。有料生成を許可')
    args = parser.parse_args(argv)
    config = load_settings(args.config)
    load_dotenv(ROOT / '.env', override=False)
    if args.check_balance:
        print(json.dumps(PixelLab(config).balance(), ensure_ascii=False, indent=2))
    if not args.input:
        if args.execute or not args.check_balance:
            parser.error('--input PNG を指定してください')
        return
    payload, plan = make_plan(args.input, config)
    print(json.dumps({'mode': 'execute' if args.execute else 'dry-run', **plan},
                     ensure_ascii=False, indent=2), flush=True)
    if not args.execute:
        return
    api = PixelLab(config)
    api.balance()  # Require successful authentication before any paid request.
    cache = ROOT / config['cache_dir'] / plan['cache_key']
    with cache_lock(cache):
        character = api.generate(payload, cache)
        output = ROOT / config['output_dir']
        export(character, cache, output / 'idle', config)
        preview(output / 'idle', config)
        for action in ('walk', 'attack', 'dodge'):
            (output / action).mkdir(exist_ok=True)
        (output / 'manifest.json').write_text(json.dumps(
            {**plan, 'character_id': character['id']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, requests.RequestException):
        # Do not echo arbitrary exception text: SDK/network errors can contain secrets.
        print('処理を停止しました。入力・設定・認証・通信、またはキャッシュ内のjob.jsonを確認してください。')
        raise SystemExit(1)
