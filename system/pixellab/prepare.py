"""User-approved screenshot cleanup; offline, no generative API calls."""
from collections import deque
from pathlib import Path
import math

from PIL import Image

from system.configuration import load_settings
from system.pixellab.tool import place


def prepare(source, destination, config_filename='pixellab.yml'):
    """Remove border-connected near-black pixels, retain largest subject, reduce uniformly."""
    config = load_settings(config_filename)
    settings = config['preprocess']
    image = Image.open(source).convert('RGBA')
    width, height = image.size
    pixels = image.load()
    background = set()
    pending = deque((x, y) for x in range(width) for y in (0, height-1))
    pending.extend((x, y) for y in range(height) for x in (0, width-1))
    while pending:
        x, y = pending.popleft()
        if not (0 <= x < width and 0 <= y < height) or (x, y) in background:
            continue
        if max(pixels[x, y][:3]) > settings['background_max_channel']:
            continue
        background.add((x, y))
        pending.extend(((x-1, y), (x+1, y), (x, y-1), (x, y+1)))
    foreground = {(x, y) for y in range(height) for x in range(width)
                  if (x, y) not in background and pixels[x, y][3]}
    components = []
    while foreground:
        component = set()
        pending = deque([foreground.pop()])
        while pending:
            x, y = pending.popleft()
            component.add((x, y))
            for point in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
                if point in foreground:
                    foreground.remove(point)
                    pending.append(point)
        components.append(component)
    subject = max(components, key=len)
    cleaned = Image.new('RGBA', image.size)
    for point in subject:
        cleaned.putpixel(point, pixels[point[0], point[1]])
    destination = Path(destination)
    cleaned.save(destination.with_name(destination.stem + '_cleaned_full.png'))
    factor = settings['integer_reduction']
    reduced_size = (math.ceil(width/factor), math.ceil(height/factor))
    padded = Image.new('RGBA', tuple(n*factor for n in reduced_size))
    padded.paste(cleaned, (0, 0))
    reduced = padded.resize(reduced_size, Image.Resampling.NEAREST)
    result = place(reduced, config)
    result.save(destination)
    # Checkerboard view makes accidental background remnants visible.
    preview = Image.new('RGBA', result.size)
    for y in range(result.height):
        for x in range(result.width):
            shade = 180 if (x//8+y//8) % 2 else 220
            preview.putpixel((x, y), (shade, shade, shade, 255))
    preview.alpha_composite(result)
    preview.resize((result.width*4, result.height*4), Image.Resampling.NEAREST).save(
        destination.with_name(destination.stem + '_preview.png'))
    return {'source_size': image.size, 'output_size': result.size,
            'uniform_scale': f'1/{factor}', 'removed_background_pixels': len(background),
            'discarded_component_pixels': sum(map(len, components))-len(subject),
            'visible_bounds': result.getchannel('A').getbbox()}
