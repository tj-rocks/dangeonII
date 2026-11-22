"""Independent controllable quarter-view sprite demo. No game or API changes."""
import argparse
import math
from pathlib import Path

import pygame

from system.configuration import load_settings
from system.pixellab.pygame_sample import load_sprites, draw_at_feet

DIRECTION_BY_VECTOR = {(0,-1): 'N', (1,-1): 'NE', (1,0): 'E', (1,1): 'SE',
                       (0,1): 'S', (-1,1): 'SW', (-1,0): 'W', (-1,-1): 'NW'}


def project(position, config):
    """Map-plane coordinates to the 2:1 quarter-view screen."""
    x, y = position
    width, height = config['tile_size']
    ox, oy = config['origin']
    return ox+(x-y)*width/2, oy+(x+y)*height/2


def move(position, vector, dt, config):
    """Normalize screen input, invert projection, and keep feet inside the floor."""
    dx, dy = vector
    length = math.hypot(dx, dy)
    if not length:
        return position
    distance = config['speed_pixels_per_second'] * dt / length
    width, height = config['tile_size']
    vx, vy = dx*distance, dy*distance
    x, y = position
    columns, rows = config['map_size']
    return (min(columns-1, max(0, x+vx/width+vy/height)),
            min(rows-1, max(0, y-vx/width+vy/height)))


def main():
    """Poll held keys each frame, draw ground then sprite; close or configured quit key exits."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke-test', type=Path, help='Save a headless preview and exit')
    args = parser.parse_args()
    config = load_settings('pixellab_demo.yml')
    asset = load_settings(config['sprite_config'])
    bindings = load_settings('operate.yml')['bindings']
    pygame.display.init()
    pygame.font.init()
    keys = {name: pygame.key.key_code(value) for name,value in bindings.items()}
    try:
        screen = pygame.display.set_mode(config['window'])
        pygame.display.set_caption('Experimental hero 32x64 - movement demo')
        scale = config['sprite_scale']
        sprites = {d: pygame.transform.scale(s, (s.get_width()*scale, s.get_height()*scale))
                   for d,s in load_sprites(config['sprite_config']).items()}
        anchor = [v*scale for v in asset['foot_anchor']]
        font = pygame.font.Font(None, config['font_size'])
        clock = pygame.time.Clock()
        position = tuple(config['initial_position'])
        direction = 'S'
        running = True
        while running:
            dt = clock.tick(config['fps']) / 1000
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == keys['quit']):
                    running = False
            pressed = pygame.key.get_pressed()
            vector = (int(pressed[keys['move_right']])-int(pressed[keys['move_left']]),
                      int(pressed[keys['move_down']])-int(pressed[keys['move_up']]))
            if not pygame.key.get_focused():
                vector = (0,0)
            if vector != (0,0):
                direction = DIRECTION_BY_VECTOR[vector]
                position = move(position, vector, dt, config)
            screen.fill(config['background'])
            width,height = config['tile_size']
            columns,rows = config['map_size']
            for x,y in sorted(((x,y) for x in range(columns) for y in range(rows)), key=lambda p:sum(p)):
                cx,cy = project((x,y),config)
                points = [(cx,cy-height/2),(cx+width/2,cy),(cx,cy+height/2),(cx-width/2,cy)]
                pygame.draw.polygon(screen,config['floor_colors'][(x+y)%2],points)
                pygame.draw.polygon(screen,config['grid_color'],points,1)
            feet = project(position,config)
            sw,sh = config['shadow_size']
            pygame.draw.ellipse(screen,config['shadow_color'],(feet[0]-sw/2,feet[1]-sh/2,sw,sh))
            draw_at_feet(screen,sprites[direction],feet,anchor)
            instructions = ' / '.join(f'{name.removeprefix("move_")}: {bindings[name]}'
                                      for name in ('move_up','move_down','move_left','move_right','quit'))
            for i,text in enumerate((instructions, 'Hold two arrows for diagonal movement',
                                    f'Facing: {direction} | Static sprites (no walk animation yet)')):
                screen.blit(font.render(text,True,config['text_color']),(20,20+i*28))
            pygame.display.flip()
            if args.smoke_test:
                args.smoke_test.parent.mkdir(parents=True,exist_ok=True)
                pygame.image.save(screen,str(args.smoke_test))
                break
    finally:
        pygame.quit()


if __name__ == '__main__':
    main()
