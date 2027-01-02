"""戦闘試遊で生成武器と装備を選ぶ。ゲームのセーブは変更しない。"""

from copy import deepcopy
from random import Random

import pygame

from game.system.configuration import load_settings
from game.system.gameplay.weapon_generation import generate_weapon


class BattleEquipmentDebug:
    """一時的な装備を生成・変更し、戦闘中の能力を確認する。"""

    def __init__(self, state, renderer, battle, magic):
        self.state, self.renderer, self.battle, self.magic = state, renderer, battle, magic
        self.config = load_settings('equipment_debug.yml')
        self.catalog = load_settings('weapon_generation.yml')
        self.shields = load_settings('shields.yml')
        self.armors = load_settings('armors.yml')
        self.weapons = load_settings('weapons.yml')
        # 武器画像を試すための仮装備は、この試遊の状態だけで扱う。
        self.state.temporary_equipment_definitions['weapon'] = {
            key: deepcopy(value) for key, value in self.weapons.items() if value['weapon_type'] != 'staff'}
        for slot, catalog in (('shield', self.shields), ('armor', self.armors)):
            template = next(iter(catalog.values()))
            temporary = {}
            for skill_id, skill in self.catalog['skills'].items():
                item_id = f'debug_{slot}_{skill_id}'
                definition = deepcopy(template)
                definition['name'] = f'試験用{ "盾" if slot == "shield" else "鎧" }：{skill["name"]}'
                definition['skill'] = {'id': skill_id, 'count': 1, **deepcopy(skill)}
                temporary[item_id] = definition
            self.state.temporary_equipment_definitions[slot] = temporary
            catalog.update(temporary)
        self.ranks = list(self.catalog['ranks'])
        self.archetypes = list(self.catalog['archetypes'])
        self.weapon_types = list(self.catalog['weapon_types'])
        self.rank_index = self.archetype_index = self.type_index = 0
        self.row = 0
        self.random = Random()
        self.message = ''
        self.opened = False
        bindings = load_settings('operate.yml')['bindings']
        self.keys = {name: pygame.key.key_code(bindings[name])
                     for name in ('move_up', 'move_down', 'move_left', 'move_right')}
        self.toggle_key = pygame.key.key_code(load_settings('operate.yml')['battle']['equipment_debug'])
        font_path = load_settings('renderer.yml')['battle']['font_path']
        self.font = pygame.font.Font(font_path, self.config['font_size'])
        self.title_font = pygame.font.Font(font_path, self.config['title_size'])

    def _options(self, row):
        if row == 'weapon':
            return [None, *(key for key, value in self.weapons.items() if value['weapon_type'] != 'staff'),
                    *self.state.weapon_instances]
        if row == 'shield':
            return [None, *self.shields]
        if row == 'armor':
            return [None, *self.armors]
        raise ValueError(f'未知の装備部位: {row}')

    def _weapon_definition(self):
        item_id = self.state.weapon_id
        if item_id is None:
            return None
        return self.state.weapon_definition(item_id)

    def refresh(self):
        """動作・魔法・スプライトを選択中の装備にそろえる。"""
        self.battle.sync_weapon()
        self.magic.sync_equipment()
        shield_id, staff_id = self.state.shield_id, self.state.staff_id
        self.renderer.set_equipment(self._weapon_definition(),
                                    self.shields[shield_id] if shield_id is not None else None,
                                    self.weapons[staff_id] if staff_id is not None else None)

    def _change(self, row, step):
        if row == 'rank':
            self.rank_index = (self.rank_index + step) % len(self.ranks)
        elif row == 'archetype':
            self.archetype_index = (self.archetype_index + step) % len(self.archetypes)
        elif row == 'weapon_type':
            self.type_index = (self.type_index + step) % len(self.weapon_types)
        elif row in ('weapon', 'shield', 'armor'):
            options = self._options(row)
            current = getattr(self.state, f'{row}_id')
            index = options.index(current) if current in options else 0
            self.state.equip(row, options[(index + step) % len(options)])
            self.refresh()
        elif row == 'training':
            self.battle.training = not self.battle.training

    def generate(self):
        record = generate_weapon(self.ranks[self.rank_index], self.archetypes[self.archetype_index],
                                 self.weapon_types[self.type_index], self.random)
        item_id = self.state.add_generated_weapon(record)
        self.state.equip('weapon', item_id)
        self.refresh()
        self.message = f'{record["name"]}を生成して装備しました'

    def handle_event(self, event):
        """表示中のキーを受け取り、移動や攻撃には渡さない。"""
        if event.type != pygame.KEYDOWN or getattr(event, 'repeat', False):
            return
        if event.key == self.keys['move_up']:
            self.row = (self.row - 1) % len(self.config['rows'])
        elif event.key == self.keys['move_down']:
            self.row = (self.row + 1) % len(self.config['rows'])
        elif event.key in (self.keys['move_left'], self.keys['move_right']):
            self._change(self.config['rows'][self.row], -1 if event.key == self.keys['move_left'] else 1)
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.config['rows'][self.row] == 'generate':
            self.generate()

    def _equipment_name(self, slot):
        item_id = getattr(self.state, f'{slot}_id')
        if item_id is None:
            return 'なし'
        if slot == 'weapon':
            return self._weapon_definition()['name']
        return (self.shields if slot == 'shield' else self.armors)[item_id]['name']

    def draw(self, surface):
        c = self.config
        width, height = c['panel']['width'], c['panel']['height']
        rect = pygame.Rect(0, 0, width, height)
        rect.center = surface.get_rect().center
        pygame.draw.rect(surface, c['panel']['background'], rect, border_radius=8)
        pygame.draw.rect(surface, c['panel']['border'], rect, width=2, border_radius=8)
        def text(value, x, y, *, color=None, title=False):
            font = self.title_font if title else self.font
            surface.blit(font.render(value, True, color or c['text']), (rect.x + x, rect.y + y))
        text('装備デバッグ（試遊のみ）', 24, 18, title=True)
        key = pygame.key.name
        text(f'{key(self.keys["move_up"])}/{key(self.keys["move_down"])}：項目  '
             f'{key(self.keys["move_left"])}/{key(self.keys["move_right"])}：変更  '
             f'Enter：生成  {key(self.toggle_key)}：閉じる', 24, 58, color=c['muted'])
        labels = {
            'rank': f'ランク  {self.ranks[self.rank_index]}',
            'archetype': f'系統  {self.catalog["archetypes"][self.archetypes[self.archetype_index]]["name"]}',
            'weapon_type': f'武器種  {self.catalog["weapon_types"][self.weapon_types[self.type_index]]["name"]}',
            'generate': '▶ 武器を生成して装備',
            'weapon': f'武器  {self._equipment_name("weapon")}',
            'shield': f'盾  {self._equipment_name("shield")}',
            'armor': f'鎧  {self._equipment_name("armor")}',
            'training': f'実戦  {"OFF（ダメージなし）" if self.battle.training else "ON（ダメージあり）"}',
        }
        for index, row in enumerate(c['rows']):
            text(('▶ ' if index == self.row else '  ') + labels[row], 24, 105 + index * 42,
                 color=c['selected'] if index == self.row else c['text'])
        state = self.state
        text('現在の能力', 540, 105, title=True)
        bonuses = state.equipment_bonuses
        for index, value in enumerate((f'攻撃 {state.attack_power}   防御 {state.damage_reduction_percent}%',
                                       f'HP {state.hp}/{state.max_hp}   素早さ {state.speed}',
                                       f'感知 {bonuses["detection"]:+}　リジェネ {bonuses["regen"]:+}　MP {bonuses["mp"]:+}')):
            text(value, 540, 150 + index * 36)
        text('装備スキル', 540, 275, title=True)
        skills = self.state.equipment_skills
        if not skills:
            text('なし', 540, 320)
        else:
            for index, (name, value) in enumerate(skills.items()):
                count = value.get('count', 0) if isinstance(value, dict) else value
                label = self.catalog['skills'][name]['name']
                text(f'{label} +{count}', 540, 320 + index * 34)
        weapon = self._weapon_definition()
        if weapon is not None and 'bonuses' in weapon:
            text(f'武器の生成結果  ランク {weapon["rank"]}', 24, 465, title=True)
            names = {'attack': '攻撃', 'defense': '防御', 'speed': '素早さ', 'detection': '感知',
                     'regen': 'リジェネ', 'hp': 'HP', 'mp': 'MP'}
            values = [f'{names[key]} {value:+}' for key, value in weapon['bonuses'].items()]
            text('   '.join(values[:4]), 24, 505)
            text('   '.join(values[4:]), 24, 540)
            skill = weapon['skill']
            text('武器スキル：なし' if skill is None else
                 f'武器スキル：{self.catalog["skills"][skill["id"]]["name"]} +{skill["count"]}', 24, 575)
        text(self.message, 24, height - 70, color=c['selected'])
