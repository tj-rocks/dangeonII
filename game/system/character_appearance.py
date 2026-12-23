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
            gender = equipment.get('gender')
            if gender not in self.config['gender_defaults']:
                raise ValueError(f'{equipment_id}: 装備のgenderが不正です')
            gender_root = (SETTINGS_DIR.parent / self.config['gender_defaults'][gender]['directory']).resolve()
            for images in equipment['image'].values():
                if images is not None:
                    for side in ('front', 'back'):
                        path = (SETTINGS_DIR.parent / images[side]).resolve()
                        if gender_root not in path.parents:
                            raise ValueError(f'{equipment_id}: 素材は{gender}のフォルダに配置してください: {path}')
                        if not path.is_file():
                            raise ValueError(f'{equipment_id}: 素材が見つかりません: {path}')
        default_body = self.config['defaults']['equipment']
        if default_body not in self.equipment:
            raise ValueError('body: 既定の装備が見つかりません')
        self.options = {'equipment': [default_body, *sorted(self.equipment.keys() - {default_body})]}
        self.gender_options = {}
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
        for gender, definition in self.config['gender_defaults'].items():
            directory = SETTINGS_DIR.parent / definition['directory']
            front = {p.stem.removesuffix('_01') for p in (directory / 'hair' / 'front').glob('*_01.png')}
            back = {p.stem.removesuffix('_01') for p in (directory / 'hair' / 'back').glob('*_01.png')}
            hair = sorted(front & back)
            eyes = sorted(p.stem.removesuffix('_01') for p in (directory / 'eyes' / 'front').glob('*_01.png'))
            if not hair or self.config['defaults']['hair'] not in hair or self.config['defaults']['face'] not in eyes:
                raise ValueError(f'{gender}: 前後の髪または目の既定素材がありません')
            equipment = [item for item, entry in self.equipment.items() if entry['gender'] == gender]
            default_equipment = definition['equipment']
            if default_equipment not in equipment:
                raise ValueError(f'{gender}: 既定の装備が性別に対応していません')
            equipment = [default_equipment, *sorted(set(equipment) - {default_equipment})]
            self.gender_options[gender] = {'hair': hair, 'face': eyes, 'equipment': equipment}

    def colors(self, body: str) -> list[str]:
        palette = self.config['armor_colors'].get(body)
        return ['original', *palette['choices']] if palette else ['original']

    def resolve(self, saved: dict | None) -> dict[str, str]:
        result = dict(self.config['defaults'])
        gender = (saved or {}).get('gender', self.config['default_gender'])
        if gender not in self.gender_options:
            raise ValueError(f'未知の性別: {gender}')
        result['gender'] = gender
        result['equipment'] = self.config['gender_defaults'][gender]['equipment']
        if saved:
            for part, options in self.options.items():
                if part in ('hair', 'equipment'):
                    options = self.gender_options[gender][part]
                value = saved.get(part, saved.get('body') if part == 'equipment' else None)
                value = self.config['aliases'][part].get(value, value)
                if value in options:
                    result[part] = value
            if saved.get('shoulder') in [None, *self.config['gender_defaults'][gender]['shoulders']]:
                result['shoulder'] = saved.get('shoulder')
            if saved.get('face') in self.gender_options[gender]['face']:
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
        parts = {**self.parts, 'directory': self.config['gender_defaults'][options['gender']]['directory'],
                 'display_scale': self.config['gender_defaults'][options['gender']]['display_scale'],
                 'outfit_parts': outfit_parts, 'outfit_sources': sources}
        shoulder = options['shoulder']
        if shoulder is not None:
            sources.pop('shoulder', None)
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
