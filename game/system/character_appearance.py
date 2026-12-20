"""前後の素材と色設定から主人公・NPCの見た目を組み立てる。"""

from pathlib import Path

import pygame

from game.system.configuration import SETTINGS_DIR, load_settings


class CharacterAppearance:
    def __init__(self, parts: dict) -> None:
        self.parts = parts
        self.config = load_settings('character_appearance.yml')
        self.equipment = load_settings('equipment.yml')
        root = SETTINGS_DIR.parent / Path(parts['directory'])
        for equipment_id, equipment in self.equipment.items():
            for images in equipment['image'].values():
                if images is not None:
                    for side in ('front', 'back'):
                        path = SETTINGS_DIR.parent / images[side]
                        if not path.is_file():
                            raise ValueError(f'{equipment_id}: 素材が見つかりません: {path}')
        default_body = self.config['defaults']['equipment']
        if default_body not in self.equipment:
            raise ValueError('body: 既定の装備が見つかりません')
        self.options = {'equipment': [default_body, *sorted(self.equipment.keys() - {default_body})]}
        for part in ('hair',):
            sides = [
                {path.stem.removesuffix('_01') for path in (root / part / side).glob('*_01.png')}
                for side in ('front', 'back')
            ]
            default = self.config['defaults'][part]
            shared = sides[0] & sides[1]
            if default not in shared:
                raise ValueError(f'{part}: 前後の既定素材が見つかりません')
            self.options[part] = [default, *sorted(shared - {default})]

        eyes = {path.stem.removesuffix('_01') for path in (root / 'eyes' / 'front').glob('*_01.png')}
        default = self.config['defaults']['face']
        if default not in eyes:
            raise ValueError('face: 前向きの既定素材が見つかりません')
        self.faces = [default, *sorted(eyes - {default})]
        self.shoulders = [None, *self.config['shoulders']]

    def colors(self, body: str) -> list[str]:
        palette = self.config['armor_colors'].get(body)
        return ['original', *palette['choices']] if palette else ['original']

    def resolve(self, saved: dict | None) -> dict[str, str]:
        result = dict(self.config['defaults'])
        if saved:
            for part, options in self.options.items():
                value = saved.get(part, saved.get('body') if part == 'equipment' else None)
                value = self.config['aliases'][part].get(value, value)
                if value in options:
                    result[part] = value
            if saved.get('shoulder') in self.shoulders:
                result['shoulder'] = saved.get('shoulder')
            if saved.get('face') in self.faces:
                result['face'] = saved['face']
            color = saved.get('armor_color')
            if color in self.colors(result['equipment']):
                result['armor_color'] = color
        return result

    def sprite_parts(self, choice: dict[str, str]) -> dict:
        options = self.resolve(choice)
        outfit = self.equipment[options['equipment']]['image']
        outfit_parts = {part: self.parts['part_prefixes'][part]
                        for part in ('head', 'left_arm', 'right_arm', 'left_leg', 'right_leg')}
        outfit_parts['body'] = Path(outfit['body']['front']).stem.removesuffix('_01')
        outfit_parts['hair'] = options['hair']
        sources = {part: images for part, images in outfit.items() if images is not None}
        if 'head' in sources:
            sources['hair'] = sources.pop('head')
        parts = {**self.parts, 'outfit_parts': outfit_parts, 'outfit_sources': sources}
        shoulder = options['shoulder']
        if shoulder is not None:
            parts['shoulder_sources'] = self.config['shoulders'][shoulder]
        if options['face'] != self.config['defaults']['face']:
            parts['eye_variant'] = options['face']
        if options['armor_color'] != 'original':
            palette = self.config['armor_colors'][options['equipment']]
            parts['body_tint'] = {**palette, 'target_hue': palette['choices'][options['armor_color']]}
        return parts

    @staticmethod
    def tint_body(image: pygame.Surface, palette: dict) -> None:
        """布の赤系の画素だけを色相置換し、明暗と透過を引き継ぐ。"""
        for y in range(image.get_height()):
            for x in range(image.get_width()):
                color = image.get_at((x, y))
                if not color.a:
                    continue
                hue, saturation, value, _ = color.hsva
                distance = abs((hue - palette['source_hue'] + 180) % 360 - 180)
                if (distance <= palette['hue_radius'] and saturation >= palette['min_saturation']
                        and value >= palette['min_value']):
                    alpha = color.a
                    color.hsva = (palette['target_hue'], saturation, value, 100)
                    color.a = alpha
                    image.set_at((x, y), color)
