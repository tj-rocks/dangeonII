"""Standalone eight-direction Pygame viewer; never imported by the game."""
import argparse
import pygame

from system.configuration import load_settings
from system.pixellab.tool import DIRECTIONS, ROOT, validate


def load_sprites(config_filename='pixellab.yml'):
    """Call after display.set_mode; return RGBA surfaces keyed by screen direction."""
    config = load_settings(config_filename)
    folder = ROOT / config['output_dir'] / 'idle'
    validate(folder, config)
    return {direction: pygame.image.load(str(folder / f'{direction}.png')).convert_alpha()
            for direction in DIRECTIONS}


def draw_at_feet(surface, sprite, feet, anchor):
    """Place the saved canvas anchor at the desired screen-space feet position."""
    surface.blit(sprite, (feet[0]-anchor[0], feet[1]-anchor[1]))


def main():
    """Show all eight sprites at native scale. Close the window to finish."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='pixellab.yml')
    args = parser.parse_args()
    config = load_settings(args.config)
    view = config['sample_viewer']
    width, height = config['canvas']
    pygame.init()
    try:
        screen = pygame.display.set_mode((width*4, (height+view['label_height'])*2))
        pygame.display.set_caption('PixelLab experimental hero — 8 directions')
        sprites = load_sprites(args.config)
        font = pygame.font.Font(None, view['font_size'])
        clock = pygame.time.Clock()
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
            screen.fill(view['background'])
            for index, (direction, sprite) in enumerate(sprites.items()):
                x = index % 4 * width
                y = index // 4 * (height+view['label_height'])
                screen.blit(font.render(direction, True, view['label_color']), (x, y))
                feet = (x+config['foot_anchor'][0],
                        y+view['label_height']+config['foot_anchor'][1])
                draw_at_feet(screen, sprite, feet, config['foot_anchor'])
            pygame.display.flip()
            clock.tick(view['fps'])
    finally:
        pygame.quit()


if __name__ == '__main__':
    main()
