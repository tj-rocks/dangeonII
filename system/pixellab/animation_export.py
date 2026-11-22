"""Download completed PixelLab clips and export a transparent animation sheet."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw
import requests

from system.configuration import load_settings
from system.logs.tracing import logger
from system.pixellab.tool import ROOT, cache_lock


def read_frame(raw):
    """Require complete transparent RGBA PNG frames before exporting anything."""
    with Image.open(BytesIO(raw)) as image:
        image.load()
        if image.format != 'PNG' or image.mode != 'RGBA':
            raise ValueError('Animation frame must be an RGBA PNG')
        alpha = image.getchannel('A')
        if not alpha.getbbox() or alpha.getextrema()[0] != 0:
            raise ValueError('Animation frame must contain a sprite and transparency')
        return image.copy()


def load_clips(config, cache, metadata, downloader=requests.get):
    """Resolve exact animation groups and cache public images without credentials."""
    logger.info1('AnimationExport.load_clips')
    clips, jobs = {}, {}
    for action in config['actions']:
        for direction in config['directions']:
            name = action + '_' + direction
            submission = json.loads((cache / (name + '.json')).read_text())
            group_id = submission['animation_group_id']
            matches = [group for group in metadata['animations']
                       if group.get('animation_group_id') == group_id]
            if len(matches) != 1:
                raise ValueError('Missing or ambiguous animation group: ' + name)
            directions = [item for item in matches[0]['directions']
                          if item['direction'] == direction]
            if len(directions) != 1:
                raise ValueError('Missing or ambiguous animation direction: ' + name)
            clip = directions[0]
            if clip['frame_count'] != config['frame_count'] or len(clip['frames']) != config['frame_count']:
                raise ValueError('Unexpected source frame count: ' + name)
            frames = []
            raw_dir = cache / 'raw_frames' / action / direction
            raw_dir.mkdir(parents=True, exist_ok=True)
            for index, url in enumerate(clip['frames']):
                if urlparse(url).scheme != 'https':
                    raise ValueError('Public frame URL must use HTTPS')
                path = raw_dir / f'{index:02}.png'
                if not path.exists():
                    response = downloader(url, timeout=config['request_timeout_seconds'])
                    if response.status_code != 200:
                        raise ValueError(f'Frame download HTTP {response.status_code}')
                    read_frame(response.content)
                    temporary = path.with_suffix('.tmp')
                    temporary.write_bytes(response.content)
                    temporary.replace(path)
                frames.append(read_frame(path.read_bytes()))
            if len({frame.size for frame in frames}) != 1:
                raise ValueError('Frames within a clip must share their coordinate canvas: ' + name)
            clips[(action, direction)] = frames
            jobs[name] = {'animation_group_id': group_id,
                          'background_job_ids': submission['background_job_ids']}
    return clips, jobs


def pad_clips(clips):
    """Pad whole clip canvases identically; retain all breathing and step motion."""
    width = max(frame.width for frames in clips.values() for frame in frames)
    height = max(frame.height for frames in clips.values() for frame in frames)
    padded = {}
    for key, frames in clips.items():
        offset = ((width - frames[0].width) // 2, height - frames[0].height)
        padded[key] = []
        for frame in frames:
            canvas = Image.new('RGBA', (width, height))
            canvas.paste(frame, offset)
            padded[key].append(canvas)
    return padded, (width, height)


def export(config, root=ROOT, downloader=requests.get):
    """Export all configured frames, sheet, previews and manifest."""
    logger.info1('AnimationExport.export')
    cache = root / config['cache_dir']
    output = root / config['output_dir']
    metadata = json.loads((cache / 'animated_character.json').read_text())
    selection = config['selected_frames']
    selections = config.get('selected_frames_by_action',
                            {action: selection for action in config['actions']})
    if len(config['directions']) != 4 or list(config['actions']) != ['idle', 'walk']:
        raise ValueError('Expected four directions and idle/walk actions')
    display_directions = config['display_directions']
    if len(display_directions) != 4 or len(set(display_directions)) != 4:
        raise ValueError('Expected four unique display directions')
    frames_per_action = len(selection)
    if frames_per_action < 1:
        raise ValueError('At least one frame is required')
    for action in config['actions']:
        indices = selections[action]
        if len(indices) != frames_per_action or len(set(indices)) != frames_per_action or any(
                index < 0 or index >= config['frame_count'] for index in indices):
            raise ValueError('Expected matching counts of distinct valid selected frames')
    clips, jobs = load_clips(config, cache, metadata, downloader)
    padded, size = pad_clips(clips)
    width, height = size
    sheet = Image.new('RGBA', (width * (frames_per_action * 2), height * 4))
    manifest_frames = []
    for row, direction in enumerate(config['directions']):
        display_direction = display_directions[row]
        for action_index, action in enumerate(config['actions']):
            key = (action, direction)
            raw_dir = output / 'raw4' / action / display_direction
            final_dir = output / f'final{frames_per_action}' / action / display_direction
            raw_dir.mkdir(parents=True, exist_ok=True)
            final_dir.mkdir(parents=True, exist_ok=True)
            for index, frame in enumerate(clips[key]):
                frame.save(raw_dir / f'{index:02}.png')
            for index, source_index in enumerate(selections[action]):
                frame = padded[key][source_index]
                path = final_dir / f'{index:02}.png'
                frame.save(path)
                read_frame(path.read_bytes())
                column = action_index * frames_per_action + index
                sheet.paste(frame, (column * width, row * height))
                manifest_frames.append({'action': action, 'direction': display_direction,
                                        'api_direction': direction,
                                        'frame': index, 'source_frame': source_index,
                                        'row': row, 'column': column,
                                        'path': str(path.relative_to(output))})
    if len(manifest_frames) != frames_per_action * 8:
        raise ValueError('Unexpected final frame count')
    sheet.save(output / 'spritesheet.png')
    read_frame((output / 'spritesheet.png').read_bytes())
    scale = config['preview_scale']
    if not isinstance(scale, int) or scale < 1:
        raise ValueError('preview_scale must be a positive integer')
    label_height = ImageDraw.Draw(sheet).textbbox((0, 0), 'idle south-east 0')[3]
    preview = Image.new('RGBA', (width * (frames_per_action * 2), (height + label_height) * 4))
    draw = ImageDraw.Draw(preview)
    for frame in manifest_frames:
        x, y = frame['column'] * width, frame['row'] * (height + label_height)
        short = frame['direction']
        draw.text((x, y), f"{short} {frame['action']} {frame['frame']}", fill='white')
        preview.paste(padded[(frame['action'], frame['api_direction'])][frame['source_frame']],
                      (x, y + label_height))
    preview.resize((preview.width * scale, preview.height * scale), Image.Resampling.NEAREST).save(
        output / 'preview.png')
    gif_frames = []
    for selected_index in range(frames_per_action):
        canvas = Image.new('RGBA', (width * 2, (height + label_height) * 4))
        draw = ImageDraw.Draw(canvas)
        for row, direction in enumerate(config['directions']):
            for column, action in enumerate(config['actions']):
                x, y = column * width, row * (height + label_height)
                short = display_directions[row]
                draw.text((x, y), short + ' ' + action, fill='white')
                canvas.paste(padded[(action, direction)][selections[action][selected_index]], (x, y + label_height))
        canvas = canvas.resize((canvas.width * scale, canvas.height * scale), Image.Resampling.NEAREST)
        # Reserve palette index 255 for genuine transparency in the GIF preview.
        palette = canvas.convert('RGB').quantize(colors=255)
        palette.putpalette(palette.getpalette()[:765] + [0, 0, 0])
        palette.paste(255, mask=canvas.getchannel('A').point(lambda alpha: 255 if alpha == 0 else 0))
        palette.info['transparency'] = 255
        gif_frames.append(palette)
    gif_frames[0].save(output / 'animation_preview.gif', save_all=True,
                       append_images=gif_frames[1:], duration=config['frame_duration_ms'],
                       loop=0, transparency=255, disposal=2, optimize=False)
    manifest = {'character_id': metadata['id'], 'source': config['source'],
                'source_sha256': sha256((root / config['source']).read_bytes()).hexdigest(),
                'config': config, 'jobs': jobs, 'selected_frames': selection,
                'selected_frames_by_action': selections,
                'direction_mapping': dict(zip(config['directions'], display_directions)),
                'frame_size': list(size), 'sheet_columns': frames_per_action * 2, 'sheet_rows': 4,
                'frame_count': len(manifest_frames), 'frames': manifest_frames,
                'alignment': 'Whole clip canvas centered horizontally and bottom-padded; no per-frame bbox alignment'}
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    summary = {'output_dir': str(output), 'frame_count': len(manifest_frames),
               'frame_size': list(size), 'sheet_size': list(sheet.size),
               'selected_frames': selection}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='pixellab_v2_animation.yml')
    args = parser.parse_args()
    config = load_settings(args.config)
    with cache_lock(ROOT / config['cache_dir']):
        export(config)


if __name__ == '__main__':
    main()
