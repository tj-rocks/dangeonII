"""戦闘用の剣と腕・振りバリエーション・剣跡・回避をプレビューし、調整した値を renderer.yml に保存する。"""

import os
import json
from copy import deepcopy
from math import atan2, degrees, gcd, isfinite
from pathlib import Path
from random import Random
from tempfile import NamedTemporaryFile

import pygame
import yaml

from game.system.configuration import SETTINGS_DIR, load_settings
from game.system.gameplay.combat.battle import BattleAction, BattleAttack
from game.system.character_appearance import CharacterAppearance
from game.save import SaveData
from game.system.renderer import AttackStepAction, EvadeEffect, OneHandedSwordAction, PlayerSprites, SwingPatternSelector, battle_sprite_assets


WEAPON_PATH = ('battle', 'player_sprite', 'one_handed_sword')
EVADE_PATH = ('battle', 'evade_effect')
EVADE_ROOT = '@evade'  # self.changes 内で回避設定を示す先頭キー
PLAYER_ROOT = '@player'
ACTION_ROOT = '@weapon_actions'
DIRECTIONS = ('NW', 'NE', 'SW', 'SE')
POSES = ('Idle', 'Walk', 'Prepare', 'Charge', 'Strike', 'Recovery')
TABS = ('Action', 'Sword', 'Swing', 'Slash', 'Evade', 'Magic')
EVADE_MODES = ('Dodge', 'Guard')
# 画面上の向きから、回避エフェクトが使うマス方向への対応（等角投影）
TILE_VECTORS = {'NE': (0, -1), 'SE': (1, 0), 'SW': (0, 1), 'NW': (-1, 0)}
VARIANT_KEYS = ('sword_offsets_degrees', 'arm_offsets_degrees')
VARIANT_STAGES = ('start', 'mid', 'end')
ROTATION_MODES = ('auto', 'clockwise', 'counterclockwise')
NumberPath = tuple[str | int, ...]
TuningValue = bool | int | float | str | None
Control = tuple[str, NumberPath, int | float, int | float, int | float]


def _value(config: dict, path: NumberPath):
    for key in path:
        config = config[key]
    return config


def _save_values(path: Path, changes: dict[NumberPath, tuple[TuningValue, TuningValue]],
                 prefix: NumberPath = WEAPON_PATH) -> None:
    """編集した値だけを書き換え、ほかの項目とコメントを保持する。"""
    source = path.read_text(encoding='utf-8')
    current = yaml.safe_load(source)
    document = yaml.compose(source)
    edits = []

    def find(keys: NumberPath):
        node = document
        for key in keys:
            if isinstance(key, int):
                node = node.value[key]
            else:
                node = next(child for name, child in node.value if name.value == key)
        return node

    for field, (before, after) in changes.items():
        keys = (*prefix, *field)
        value = _value(current, keys)
        if value == after:
            continue
        if value != before:
            raise ValueError('A changed setting was edited on disk. Reopen the tuner before saving.')
        node = find(keys)
        edits.append((node.start_mark.index, node.end_mark.index, json.dumps(after, ensure_ascii=False)))
    if not edits:
        return
    for start, end, value in sorted(edits, reverse=True):
        source = source[:start] + value + source[end:]
    mode = path.stat().st_mode & 0o777
    with NamedTemporaryFile(dir=path.parent, prefix='.renderer-', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(source.encode('utf-8'))
            stream.close()
            temporary.chmod(mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _is_int(value) -> bool:
    return type(value) is int


class PanelLayout:
    """右パネルを上から順に積むレイアウト。ボタン・スライダー・見出しの座標をここで一元管理する。"""

    LEFT, WIDTH, TOP = 458, 482, 100
    LABEL_WIDTH, GAP = 88, 6
    ROW_HEIGHT, SLIDER_HEIGHT, BUTTON_HEIGHT = 36, 24, 28
    SLIDER_BAR_X, SLIDER_BAR_WIDTH = 130, 288

    def __init__(self) -> None:
        self.y = self.TOP
        self.buttons: list[tuple[str, pygame.Rect, bool]] = []
        self.texts: list[tuple[str, tuple[int, int], str]] = []
        self.bars: list[pygame.Rect] = []

    def row(self, label: str, items: list[tuple[str, bool]], *, max_width: int = 120) -> None:
        """左に項目名、右に等幅のボタンを並べる。items は (識別子, 選択中か)。"""
        if label:
            self.texts.append((label, (self.LEFT, self.y + 7), 'muted'))
        left = self.LEFT + (self.LABEL_WIDTH if label else 0)
        available = self.LEFT + self.WIDTH - left
        width = min(max_width, (available - self.GAP * (len(items) - 1)) // len(items))
        for index, (identifier, active) in enumerate(items):
            rect = pygame.Rect(left + index * (width + self.GAP), self.y, width, self.BUTTON_HEIGHT)
            self.buttons.append((identifier, rect, active))
        self.y += self.ROW_HEIGHT

    def text(self, text: str, kind: str = 'muted') -> None:
        self.texts.append((text, (self.LEFT, self.y), kind))
        self.y += 24

    def gap(self, pixels: int = 6) -> None:
        self.y += pixels

    def sliders(self, count: int) -> None:
        for _ in range(count):
            self.bars.append(pygame.Rect(self.LEFT + self.SLIDER_BAR_X, self.y + 9, self.SLIDER_BAR_WIDTH, 8))
            self.y += self.SLIDER_HEIGHT
        self.y += 4


class SwordTuner:
    """通常の戦闘と同じ描画クラスで、方向・所作ごとの武器と回避を確認する。"""

    def __init__(self, screen: pygame.Surface) -> None:
        self.screen = screen
        renderer = load_settings('renderer.yml')
        self.player = load_settings('player.yml')
        combat = load_settings('combat.yml')['battle']
        self.attack_phases = deepcopy(combat['player']['attacks'])
        self.charge_hold_ms = combat['charge_input']['hold_ms']
        self.tap_ms = load_settings('operate.yml')['battle']['attack_tap_ms']
        self.evade_peak_ms = combat['guard']['dodge_peak_delay_ms']
        self.strike_durations = {name: attack['phases_ms']['attack']
                                 for name, attack in self.attack_phases.items()}
        zoom = load_settings('setting.yml')['dungeon']['zoom']
        if type(zoom) not in (int, float) or not isfinite(zoom) or zoom <= 0:
            raise ValueError('dungeon.zoomは有限の正の数値にしてください')
        # 本編の戦闘画面と同じ丸め方で、回避の後退をピクセルへ換算する
        self.tile = tuple(2 * max(1, round(renderer[name] * zoom / 2)) for name in ('tile_width', 'tile_height'))
        self.attack_step = AttackStepAction(renderer['battle']['attack_step_tiles'])
        self.sprite = renderer['player_sprite']
        self.charge_blink = renderer['battle']['player_sprite']['charge_blink']
        _, self.config = battle_sprite_assets(renderer)
        save = SaveData()
        appearance = save.load_character()
        self.parts = (CharacterAppearance(self.sprite['parts']).sprite_parts(appearance)
                      if appearance is not None else self.sprite['parts'])
        self.equipment = save.load_equipment()
        if self.equipment is None:
            self.equipment = self.player['initial_equipment']
        self.weapons = load_settings('weapons.yml')
        self.weapon_types = load_settings('weapon_types.yml')
        self.shields = load_settings('shields.yml')
        self.walk = PlayerSprites(self.sprite, self.parts, (255, 255, 255), 255, player=self.player, mode='battle')
        # 共通設定なので、最も小さい体格でも腰と足の間に収まる深さに制限する。
        appearances = load_settings('character_appearance.yml')['gender_defaults']
        size = self.sprite['display_size']
        units = gcd(*size)
        canvas = self.parts['canvas']
        scale = self.sprite['scale']
        limits = []
        for entry in appearances.values():
            height = size[1] // units * max(1, round(units * entry['display_scale']))
            feet = round(self.parts['feet_anchor'][1] * height / canvas[1]) * scale
            waist = round(self.config['lean_waist_y'] * height * scale / canvas[1])
            limits.append(feet - waist - 1)
        self.sink_limit = max(0, min(limits))
        self.evade: dict = renderer['battle']['evade_effect']
        self.evade_effect = EvadeEffect(deepcopy(self.evade))
        self.path = SETTINGS_DIR / 'renderer.yml'
        self.player_path = SETTINGS_DIR / 'player.yml'
        self.weapon_action_path = SETTINGS_DIR / 'weapon_actions.yml'
        self.weapon_actions = load_settings('weapon_actions.yml')
        weapon = self.weapons.get(self.equipment['weapon'])
        self.action_type = weapon['weapon_type'] if weapon else 'sword'
        self._set_attack_type()
        self.magic_stage = 'prepare'
        self.magic_playing = False
        self.changes: dict[NumberPath, tuple[TuningValue, TuningValue]] = {}
        self.revision = 0
        self.tab = 'Swing'
        self.direction = self.sprite['initial_direction']
        self.pose = 'Prepare'
        self.weak = True
        self.linked = True
        self.variant = 0
        self.swing_stage = 0
        self.swing_playing = False
        self.preview_random = True
        self._preview_random = Random()
        self._preview_selector = None
        self._preview_cycle = None
        self.variant_error = self._check_variants()
        self.evade_mode = 'Dodge'
        self.playing = True
        self.started_ms = pygame.time.get_ticks()
        self.paused_ms = self.started_ms
        self.dragging: NumberPath | None = None
        self.drag_start: dict[NumberPath, int | float] = {}
        self.status = ''
        font_path = renderer['battle']['font_path']
        self.font = pygame.font.Font(font_path, 19)
        self.title = pygame.font.Font(font_path, 27)
        self.preview = pygame.Surface((150, 150), pygame.SRCALPHA)

    # ---- 設定値の読み書き ----

    def _set_attack_type(self):
        attack = self.weapon_actions[self.action_type]['attack']
        self.config['swing_variants'] = attack['swing_variants']
        self.config['swing_selection'] = attack['swing_selection']

    def _check_variants(self) -> str:
        """swing_variants の形式を確認し、使えない理由を返す（正常なら空文字）。"""
        variants = self.config.get('swing_variants')
        if not isinstance(variants, list) or not variants:
            return 'swing_variants is not defined in weapon_actions.yml'
        for index, variant in enumerate(variants):
            if not isinstance(variant, dict) or not isinstance(variant.get('name'), str):
                return f'swing_variants[{index}] needs a name'
            for key in VARIANT_KEYS:
                offsets = variant.get(key)
                if not isinstance(offsets, list) or len(offsets) != 3 or not all(_is_int(v) for v in offsets):
                    return f'swing_variants[{index}].{key} must be 3 integers'
            for key in ('sword_rotation', 'arm_rotation'):
                modes = variant.get(key)
                if (not isinstance(modes, dict) or set(modes) != set(self.parts['direction_map'])
                        or any(mode not in ROTATION_MODES for mode in modes.values())):
                    return f'swing_variants[{index}].{key} is invalid'
            if variant.get('motion') not in ('rotate', 'fixed'):
                return f'swing_variants[{index}].motion is invalid'
            if variant.get('effect') not in ('slash', 'thrust', 'glow'):
                return f'swing_variants[{index}].effect is invalid'
        return ''

    def _root(self, field: NumberPath) -> tuple[dict, NumberPath]:
        if field[0] == ACTION_ROOT:
            return self.weapon_actions, field[1:]
        if field[0] == EVADE_ROOT:
            return self.evade, field[1:]
        if field[0] == PLAYER_ROOT:
            return self.player, field[1:]
        return self.config, field

    def _get(self, field: NumberPath):
        """編集対象の現在値を返す。"""
        root, path = self._root(field)
        return _value(root, path)

    def _absolute(self, field: NumberPath) -> NumberPath:
        if field[0] == EVADE_ROOT:
            return (*EVADE_PATH, *field[1:])
        return (*WEAPON_PATH, *field)

    def _weapon(self) -> OneHandedSwordAction:
        canvas = tuple(self.parts['canvas'])
        size = self.walk.images[self.walk.direction].get_size()
        anchor = self.walk.anchor
        waist = round(self.config['lean_waist_y'] * size[1] / canvas[1])
        sinks = {self.evade['waist_sink_pixels'], self.evade['guard_waist_sink_pixels']}
        self.evade_effect = EvadeEffect(deepcopy(self.evade))
        config = deepcopy(self.config)
        weapon_id, shield_id = self.equipment['weapon'], self.equipment['shield']
        if self.tab in ('Magic', 'Swing', 'Slash', 'Action'):
            if weapon_id is None or self.weapons[weapon_id]['weapon_type'] != self.action_type:
                weapon_id = next((key for key, value in self.weapons.items()
                                  if value['weapon_type'] == self.action_type), weapon_id)
        config['equipment_weapon'] = self.weapons[weapon_id] if weapon_id is not None else None
        config['equipment_shield'] = self.shields[shield_id] if shield_id is not None else None
        weapon = OneHandedSwordAction(
            config, self.parts, canvas, size, anchor, waist, sinks,
            attack_motion=self.player['attack'], walk_offsets=self.player['walk']['breathing']['offsets_y'],
        )
        self._geometry_weapon = weapon
        return weapon

    # ---- 操作対象 ----

    def _controls(self) -> list[Control]:
        if self.tab == 'Magic':
            base = (ACTION_ROOT, self.action_type, 'magic')
            pose = (*base, 'poses', self.magic_stage)
            base_sink = self.player['attack'].get(self.magic_stage, {}).get('crouch_pixels', 0)
            return [('武器の角度', (*pose, 'sword_offset_degrees'), -180, 180, 1),
                    ('腕の角度', (*pose, 'arm_offset_degrees'), -180, 180, 1),
                    ('沈み', (*pose, 'crouch_offset_pixels'), 0, max(0, min(12, self.sink_limit - base_sink)), 1),
                    ('傾き', (*pose, 'tilt_offset_degrees'), -90, 90, 1),
                    ('時間 (ms)', (*base, 'phases_ms', self.magic_stage), 10, 2000, 10)]
        if self.tab == 'Action':
            return [('Prepare sink', (PLAYER_ROOT, 'attack', 'prepare', 'crouch_pixels'), 0, self.sink_limit, 1),
                    ('Charge sink', (PLAYER_ROOT, 'attack', 'charge', 'crouch_pixels'), 0, self.sink_limit, 1),
                    ('Recovery sink', (PLAYER_ROOT, 'attack', 'recovery', 'crouch_pixels'), 0, self.sink_limit, 1),
                    ('Body tilt', (PLAYER_ROOT, 'attack', 'strike', 'tilt_degrees', self.direction), -90, 90, 1)]
        if self.tab == 'Swing':
            return self._swing_controls()
        if self.tab == 'Slash':
            if self.config['swing_variants'][self.variant]['effect'] == 'glow':
                root = ('tip_glow',)
                return [('半径 (px)', (*root, 'radius_pixels'), 1, 64, 1),
                        ('表示時間 (ms)', (*root, 'duration_ms'), 20, 1000, 10)] + [
                        (f'{part} {channel}', (*root, key, index), 0, 255, 1)
                        for part, key in (('色', 'color'), ('中心色', 'core_color'))
                        for index, channel in enumerate('RGB')]
            thrust = self.config['swing_variants'][self.variant]['effect'] == 'thrust'
            effect = ('thrust_effect' if thrust else 'slash_effect',)
            length = 'length_pixels' if thrust else 'radius_pixels'
            return [('長さ (px)' if thrust else '半径 (px)', (*effect, length), 8, 96, 1),
                    ('幅 (px)' if thrust else '太さ (px)', (*effect, 'width_pixels'), 1, 40, 1),
                    ('表示時間 (ms)', (*effect, 'duration_ms'), 20, 400, 5)] + [
                    (f'{part} {channel}', (*effect, key, index), 0, 255, 1)
                    for part, key in (('色', 'color'), ('縁の色', 'edge_color'))
                    for index, channel in enumerate('RGB')]
        if self.tab == 'Evade':
            return [('Waist sink', (EVADE_ROOT, 'waist_sink_pixels'), 0, self.sink_limit, 1),
                    ('Guard sink', (EVADE_ROOT, 'guard_waist_sink_pixels'), 0, self.sink_limit, 1),
                    ('Retreat tiles', (EVADE_ROOT, 'retreat_tiles'), 0.0, 1.5, 0.05),
                    ('Duration ms', (EVADE_ROOT, 'duration_ms'), 60, 1000, 10),
                    ('Retreat peak', (EVADE_ROOT, 'retreat_peak'), 0.05, 0.95, 0.05),
                    ('Spread px', (EVADE_ROOT, 'spread_pixels'), 0, 40, 1),
                    ('Stroke width', (EVADE_ROOT, 'stroke_width_pixels'), 1, 8, 1)] + [
                    (f'Color {channel}', (EVADE_ROOT, 'color', index), 0, 255, 1)
                    for index, channel in enumerate('RGB')]
        return self._sword_controls()

    def _swing_controls(self) -> list[Control]:
        if self.variant_error:
            return []
        base = ('swing_variants', self.variant)
        fixed = self.config['swing_variants'][self.variant]['motion'] == 'fixed'
        stage = 0 if fixed else self.swing_stage
        controls = [('剣の角度', (*base, 'sword_offsets_degrees', stage), -180, 180, 1),
                    ('腕の角度', (*base, 'arm_offsets_degrees', stage), -180, 180, 1)]
        return controls

    @staticmethod
    def _normalize_angle(angle: float) -> int:
        """角度表示とドラッグを-180〜180度の同じ範囲に揃える。"""
        return round((angle + 180) % 360 - 180)

    def _swing_angle(self, field: NumberPath, *, zero_offset: bool = False) -> int:
        """選択した段階の、実際に画面へ描かれる角度を返す。"""
        variant = deepcopy(self.config['swing_variants'][self.variant])
        if zero_offset:
            variant[field[-2]][field[-1]] = 0
        angles = OneHandedSwordAction._weapon_angles(self.config, self.direction, 2, field[-1] / 2,
                                                     weak=self.weak, swing_variant=variant)
        angle = angles[0 if field[-2] == 'sword_offsets_degrees' else 1]
        if field[-2] == 'arm_offsets_degrees':
            weapon = getattr(self, '_geometry_weapon', None) or self._weapon()
            frame, lean, sink = weapon._poses[3]
            grip = weapon._arms[self.direction, frame, lean, sink, False][2]
            angle += degrees(atan2(grip.y, grip.x))
        angle += self.player['attack']['strike']['tilt_degrees'][self.direction]
        return self._normalize_angle(angle)

    def _display_value(self, field: NumberPath):
        if self.tab == 'Swing' and field[0] == 'swing_variants' and field[-2] in VARIANT_KEYS:
            return self._swing_angle(field)
        return self._get(field)

    def _sword_controls(self) -> list[Control]:
        direction = ('direction_tuning', self.direction)
        fields: list[Control] = [('Blade length', (*direction, 'blade_length_pixels'), 8, 64, 1)]
        if self.pose == 'Walk':
            return fields + [('Sword angle', (*direction, 'walk', 'angle_degrees'), -180, 180, 1)]
        index = POSES.index(self.pose)
        suffix = ('weak_swing',) if (self.weak and index) or self.pose == 'Strike' else ()
        angle_index = 0 if index == 0 else (1 if self.pose == 'Recovery' else 0) + int(not suffix)
        if self.pose == 'Charge':
            sword_field = ('charge_angle_degrees',)
        elif self.pose == 'Strike':
            sword_field = ('strike_angle_degrees',)
        else:
            sword_field = ('angles_degrees', angle_index)
        fields.append(('Sword angle', (*direction, *suffix, *sword_field), -180, 180, 1))
        if self.pose in ('Idle', 'Prepare'):
            fields.append(('Arm angle', (*direction, *suffix, 'arm_angles_degrees', angle_index), -180, 180, 1))
        elif self.pose == 'Charge':
            fields.append(('Arm offset', (*direction, *suffix, 'charge_arm_offset_degrees'), -180, 180, 1))
        elif index >= 4:
            fields.append(('Arm angle', (*direction, *suffix, 'drawn_arm_angles_degrees', index - 3), -180, 180, 1))
        return fields

    WEAPON_NAMES = {'sword': '剣', 'spear': '槍', 'dagger': '短剣', 'mace': 'メイス', 'axe': '斧', 'staff': '杖'}
    VARIANT_NAMES = {'diagonal': '斜め斬り', 'upward': '斬り上げ', 'sweeping': 'なぎ払い'}
    SLIDER_LABELS = {
        'Blade length': '刃の長さ', 'Sword angle': '剣の角度', 'Arm angle': '腕の角度', 'Arm offset': '腕の補正',
        'Prepare sink': '構えの沈み', 'Charge sink': '溜めの沈み', 'Recovery sink': '残心の沈み',
        'Body tilt': '体の傾き', 'Waist sink': '腰の沈み', 'Guard sink': '防御の沈み',
        'Retreat tiles': '後退距離', 'Duration ms': '時間 (ms)', 'Retreat peak': '後退の頂点',
        'Spread px': '広がり (px)', 'Stroke width': '線の太さ',
        'Color R': '色 R', 'Color G': '色 G', 'Color B': '色 B',
    }

    def _layout(self) -> PanelLayout:
        """現在のタブの画面構成。ボタン・スライダー・見出しの位置はここだけで決める。"""
        layout = PanelLayout()
        tab = self.tab
        directions = [(name, name == self.direction) for name in DIRECTIONS]
        if tab == 'Sword':
            directions += [('Linked', self.linked), ('Individual', not self.linked)]
        layout.row('向き', directions, max_width=66)
        weak = [('Weak', self.weak), ('Charged', not self.weak)]
        weapon_row = ('武器: ' + self.WEAPON_NAMES[self.action_type],
                      [('Type Prev', False), ('Type Next', False)])
        variants = self.config['swing_variants']
        variant = variants[self.variant] if not self.variant_error else None
        if tab == 'Action':
            layout.row('攻撃', weak)
            layout.text(f"振りパターン: {self.VARIANT_NAMES.get(variant['name'], variant['name'])} "
                        f"({self.variant + 1}/{len(variants)})", 'info')
            layout.row('パターン', [('Prev', False), ('Selection', False),
                                    ('Random On' if self.preview_random else 'Random Off', self.preview_random),
                                    ('Next', False)])
            layout.row(*weapon_row)
            elapsed = (pygame.time.get_ticks() if self.playing else self.paused_ms) - self.started_ms
            phase = {'Prepare': '構え', 'Charge': '溜め', 'Strike': '斬り', 'Recovery': '残心', 'Idle': '待機'}
            layout.text('フェーズ: ' + phase[self._action_frame(elapsed)[2]])
        elif tab == 'Sword':
            layout.row('ポーズ', [(pose, pose == self.pose) for pose in POSES], max_width=64)
            layout.row('攻撃', weak)
            hand = self.config['direction_tuning'][self.direction]['weapon_hand']
            layout.row('持つ手', [(name, name.lower() == hand) for name in ('Auto', 'Left', 'Right')])
            layer = self.config['direction_tuning'][self.direction]['sword_layer']
            layout.row('描画順', [(name, name.removeprefix('Layer ').lower().replace(' ', '_') == layer)
                                  for name in ('Layer Auto', 'Top', 'Bottom', 'Under arm')])
        elif tab == 'Swing':
            if self.variant_error:
                layout.text(self.variant_error, 'error')
            else:
                layout.text(f"振りパターン: {self.VARIANT_NAMES.get(variant['name'], variant['name'])} "
                            f"({self.variant + 1}/{len(variants)})", 'info')
            layout.row('パターン', [('Prev', False), ('Selection', False), ('Next', False)])
            stages = ('Start', 'Middle', 'End')
            layout.row('段階', [(name, index == self.swing_stage and not self.swing_playing)
                                 for index, name in enumerate(stages)] + [('Preview swing', self.swing_playing)],
                       max_width=96)
            if variant is not None and variant['motion'] == 'rotate':
                for key, label in (('sword_rotation', '剣の回転'), ('arm_rotation', '腕の回転')):
                    layout.row(label, [(f'{key}:{mode}', variant[key][self.direction] == mode)
                                       for mode in ROTATION_MODES])
            layout.row(*weapon_row)
        elif tab == 'Slash':
            layout.text(f"振りパターン: {self.VARIANT_NAMES.get(variant['name'], variant['name'])} "
                        f"({self.variant + 1}/{len(variants)})", 'info')
            layout.row('パターン', [('Prev', False), ('Effect', False), ('Next', False)])
            layout.row('攻撃', weak)
            effect_key = 'tip_glow' if variant['effect'] == 'glow' else variant['effect'] + '_effect'
            enabled = self.config[effect_key]['enabled']
            layout.row('表示', [('Slash On', enabled), ('Slash Off', not enabled)])
            layout.row(*weapon_row)
        elif tab == 'Evade':
            layout.row('モード', [(name, name == self.evade_mode) for name in EVADE_MODES])
            layout.row('見た目', [(name, name == self._style_label())
                                  for name in ('Lines', 'Afterimage', 'Clones', 'None')], max_width=96)
        else:  # Magic
            layout.row(*weapon_row)
            stages = {'prepare': 'MPrepare', 'charge': 'MCharge', 'attack': 'MAttack', 'recovery': 'MRecovery'}
            layout.row('段階', [(name, key == self.magic_stage) for key, name in stages.items()])
        layout.gap(2)
        layout.sliders(len(self._controls()))
        if tab == 'Action':
            layout.row('コマ送り', [('Step -', False), ('Step +', False)])
        elif tab == 'Swing':
            layout.row('', [('Next: Slash', False), ('Motion', False)], max_width=150)
        elif tab == 'Magic':
            layout.row('', [('Magic Play', self.magic_playing),
                            ('Glow Toggle', self.weapon_actions[self.action_type]['magic']['tip_glow_enabled'])],
                       max_width=150)
        return layout

    def _buttons(self):
        width = (PanelLayout.WIDTH - PanelLayout.GAP * (len(TABS) - 1)) // len(TABS)
        for index, label in enumerate(TABS):
            yield label, pygame.Rect(PanelLayout.LEFT + index * (width + PanelLayout.GAP), 56, width, 30), label == self.tab
        yield from self._layout().buttons
        yield from self._row(('Pause' if self.playing else 'Play', 'Save'), 528, 126, '')

    def _row(self, labels, y: int, width: int, selected: str, left: int = 458):
        for index, label in enumerate(labels):
            yield label, pygame.Rect(left + index * (width + 7), y, width, 32), label == selected

    def _style_label(self) -> str:
        style = self._get((EVADE_ROOT, 'style'))
        return style.capitalize()

    def _sliders(self):
        bars = self._layout().bars
        for (label, field, minimum, maximum, step), bar in zip(self._controls(), bars):
            yield label, field, minimum, maximum, step, bar

    def _quantize(self, minimum, maximum, step, fraction: float) -> int | float:
        raw = minimum + (maximum - minimum) * fraction
        snapped = round(raw / step) * step
        snapped = max(minimum, min(maximum, snapped))
        return round(snapped, 3) if type(step) is float else int(snapped)

    def _set_slider(self, field: NumberPath, x: int) -> None:
        for _, key, minimum, maximum, step, bar in self._sliders():
            if key == field:
                fraction = max(0, min(1, (x - bar.left) / bar.width))
                value = self._quantize(minimum, maximum, step, fraction)
                if self.tab == 'Swing' and field[0] == 'swing_variants' and field[-2] in VARIANT_KEYS:
                    self.swing_playing = False
                    baseline = self._swing_angle(field, zero_offset=True)
                    sign = -1 if self.direction in self.config['left_facing'] else 1
                    self._change_value(field, self._normalize_angle((value - baseline) * sign))
                    self._mark()
                    break
                starts = self.drag_start or self._slider_values(field)
                delta = value - starts[field]
                for target, initial in starts.items():
                    mirrored = 'drawn_arm_angles_degrees' in field and (
                        (field[1] in self.config['left_facing']) != (target[1] in self.config['left_facing'])
                    )
                    adjusted = initial + (-delta if mirrored else delta)
                    adjusted = max(minimum, min(maximum, adjusted))
                    self._change_value(target, round(adjusted, 3) if type(step) is float else int(adjusted))
                self.status = 'Unsaved changes' if self.changes else ''
                break

    def _slider_values(self, field: NumberPath) -> dict[NumberPath, int | float]:
        if field[0] != 'direction_tuning':
            return {field: self._get(field)}
        directions = DIRECTIONS if self.linked else (field[1],)
        fields = ((field[0], direction, *field[2:]) for direction in directions)
        return {key: self._get(key) for key in fields}

    def _change_value(self, field: NumberPath, value: TuningValue) -> None:
        if field[0] in ('swing_variants', 'swing_selection'):
            field = (ACTION_ROOT, self.action_type, 'attack', *field)
        current = self._get(field)
        if value == current:
            return
        before = self.changes.get(field, (current, current))[0]
        root, path = self._root(field)
        _value(root, path[:-1])[path[-1]] = value
        self.revision += 1
        if field[:3] == (ACTION_ROOT, self.action_type, 'attack'):
            self._set_attack_type()
        if value == before:
            del self.changes[field]
        else:
            self.changes[field] = before, value

    def _restart(self) -> None:
        self.started_ms = self.paused_ms = pygame.time.get_ticks()
        self._preview_cycle = None

    def _mark(self) -> None:
        self.status = 'Unsaved changes' if self.changes else ''

    def _select(self, label: str) -> None:
        if label in TABS:
            if label != self.tab:
                self.revision += 1
            self.tab = label
            self.dragging = None
            self.drag_start.clear()
            self._restart()
        elif label in DIRECTIONS:
            self.direction = label
        elif label in ('Type Prev', 'Type Next'):
            types = list(self.weapon_actions)
            self.action_type = types[(types.index(self.action_type) + (1 if label == 'Type Next' else -1)) % len(types)]
            self._set_attack_type()
            self.variant = 0
            self.variant_error = self._check_variants()
            self._preview_selector = None
            self._preview_cycle = None
            self.revision += 1
        elif label in ('MPrepare', 'MCharge', 'MAttack', 'MRecovery'):
            self.magic_stage = label[1:].lower()
            self.magic_playing = False
        elif label == 'Magic Play':
            self.magic_playing = not self.magic_playing
            self._restart()
        elif label in POSES:
            self.pose = label
            self._restart()
        elif label in ('Weak', 'Charged'):
            self.weak = label == 'Weak'
            self._restart()
        elif label.startswith(('sword_rotation:', 'arm_rotation:')):
            key, mode = label.split(':', 1)
            if mode not in ROTATION_MODES:
                raise ValueError('未知の回転方向です')
            self._change_value(('swing_variants', self.variant, key, self.direction), mode)
            self._mark()
        elif label in ('Start', 'Middle', 'End'):
            self.swing_stage = ('Start', 'Middle', 'End').index(label)
            self.swing_playing = False
        elif label == 'Preview swing':
            self.swing_playing = True
            self.playing = True
            self._restart()
        elif label == 'Next: Slash':
            self.tab = 'Slash'
            self._restart()
        elif label == 'Motion':
            variant = self.config['swing_variants'][self.variant]
            self._change_value(('swing_variants', self.variant, 'motion'),
                               'fixed' if variant['motion'] == 'rotate' else 'rotate')
            self.swing_playing = False
            self._mark()
        elif label in ('Linked', 'Individual'):
            self.linked = label == 'Linked'
        elif label in ('Prev', 'Next'):
            if not self.variant_error:
                count = len(self.config['swing_variants'])
                self.variant = (self.variant + (1 if label == 'Next' else -1)) % count
                if self.tab == 'Action':
                    self.preview_random = False
        elif label in ('Random On', 'Random Off'):
            self.preview_random = not self.preview_random
            self._preview_cycle = None
        elif label == 'Selection':
            mode = 'sequence' if self.config['swing_selection'] == 'shuffle' else 'shuffle'
            self._change_value(('swing_selection',), mode)
            self._preview_selector = None
            self._preview_cycle = None
            self._mark()
        elif label in EVADE_MODES:
            self.evade_mode = label
            self._restart()
        elif label in ('Slash On', 'Slash Off'):
            effect_kind = self.config['swing_variants'][self.variant]['effect']
            effect_key = 'tip_glow' if effect_kind == 'glow' else effect_kind + '_effect'
            self._change_value((effect_key, 'enabled'), label == 'Slash On')
            self._mark()
        elif label == 'Glow Toggle':
            field = (ACTION_ROOT, self.action_type, 'magic', 'tip_glow_enabled')
            self._change_value(field, not self._get(field))
            self._mark()
        elif label == 'Effect':
            variant = self.config['swing_variants'][self.variant]
            kinds = ('slash', 'thrust', 'glow')
            self._change_value(('swing_variants', self.variant, 'effect'),
                               kinds[(kinds.index(variant['effect']) + 1) % len(kinds)])
            self._mark()
        elif label in ('Lines', 'Afterimage', 'Clones', 'None'):
            self._change_value((EVADE_ROOT, 'style'), label.lower())
            self._mark()
        elif label in ('Auto', 'Left', 'Right'):
            self._change_value(('direction_tuning', self.direction, 'weapon_hand'), label.lower())
            self._mark()
        elif label in ('Layer Auto', 'Top', 'Bottom', 'Under arm'):
            layer = label.removeprefix('Layer ').lower().replace(' ', '_')
            self._change_value(('direction_tuning', self.direction, 'sword_layer'), layer)
            self._mark()
        elif label in ('Step -', 'Step +'):
            if self.playing:
                self.paused_ms = pygame.time.get_ticks()
                self.playing = False
            self.paused_ms = max(self.started_ms, self.paused_ms + (25 if label == 'Step +' else -25))
        elif label in ('Pause', 'Play'):
            now = pygame.time.get_ticks()
            if self.playing:
                self.paused_ms = now
            else:
                self.started_ms += now - self.paused_ms
            self.playing = not self.playing
        elif label == 'Save':
            try:
                renderer_changes = {self._absolute(field): change for field, change in self.changes.items()
                                    if field[0] not in (PLAYER_ROOT, ACTION_ROOT)}
                player_changes = {field[1:]: change for field, change in self.changes.items()
                                  if field[0] == PLAYER_ROOT}
                action_changes = {field[1:]: change for field, change in self.changes.items() if field[0] == ACTION_ROOT}
                # どちらかに外部変更があれば、先に検出して両方の保存を中止する。
                for path, changes in ((self.path, renderer_changes), (self.player_path, player_changes), (self.weapon_action_path, action_changes)):
                    current = yaml.safe_load(path.read_text(encoding='utf-8'))
                    for field, (before, after) in changes.items():
                        actual = _value(current, field)
                        if actual != before and actual != after:
                            raise ValueError(f'{path.name} was changed on disk. Reopen the tuner.')
                _save_values(self.path, renderer_changes, ())
                _save_values(self.player_path, player_changes, ())
                _save_values(self.weapon_action_path, action_changes, ())
            except (OSError, ValueError, KeyError, IndexError, StopIteration, TypeError, yaml.YAMLError) as error:
                self.status = str(error)
            else:
                self.changes.clear()
                self.status = 'Saved action settings'

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN and event.key == pygame.K_s and event.mod & (pygame.KMOD_CTRL | pygame.KMOD_GUI):
            self._select('Save')
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
            self._select('Pause' if self.playing else 'Play')
        elif event.type == pygame.KEYDOWN and self.tab == 'Action' and event.key in (pygame.K_LEFT, pygame.K_RIGHT):
            self._select('Step -' if event.key == pygame.K_LEFT else 'Step +')
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for label, rect, _ in self._buttons():
                if rect.collidepoint(event.pos):
                    self._select(label)
                    return
            for _, field, _, _, _, bar in self._sliders():
                if bar.inflate(14, 18).collidepoint(event.pos):
                    self.dragging = field
                    self.drag_start = self._slider_values(field)
                    self._set_slider(field, event.pos[0])
                    return
        if event.type == pygame.MOUSEMOTION and self.dragging is not None:
            self._set_slider(self.dragging, event.pos[0])
        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.dragging = None
            self.drag_start.clear()

    # ---- 描画 ----

    def _text(self, text: str, xy: tuple[int, int], color=(225, 230, 240), *, title=False) -> None:
        font = self.title if title else self.font
        self.screen.blit(font.render(text, True, color), xy)

    def _draw_weapon(self, weapon: OneHandedSwordAction, position: tuple[int, int], phase: int,
                     progress: float, opacity: int = 255, *, weak: bool, lowered_sink: int | None,
                     strike_duration_ms: float = 0, target: pygame.Surface | None = None) -> None:
        """本編と同じ描画へ、選択した振りパターンを渡す。"""
        weapon.draw(self.preview if target is None else target, position, self.direction, phase, progress, opacity,
                    weak=weak, lowered_sink=lowered_sink, strike_duration_ms=strike_duration_ms,
                    swing_variant=self.config['swing_variants'][self.variant], show_slash=self.tab != 'Swing')

    def _evade_point(self, foot: tuple[int, int], progress: float | None) -> tuple[int, int]:
        """回避の後退（マス単位）を、本編と同じ等角投影でプレビュー座標にする。"""
        dx, dy = self.evade_effect.position((0.0, 0.0), TILE_VECTORS[self.direction], progress)
        width, height = self.tile
        return round(foot[0] + (dx - dy) * width / 2), round(foot[1] + (dx + dy) * height / 2)

    def _draw_evade(self, weapon: OneHandedSwordAction, elapsed: float, foot: tuple[int, int]) -> None:
        effect = self.evade_effect
        guard = self.evade_mode == 'Guard'
        duration = self.evade['duration_ms'] + self.evade_peak_ms - self.evade['duration_ms'] * self.evade['retreat_peak']
        t = elapsed % (duration + 700)
        progress = None if guard else effect.progress(t, 0, peak_delay_ms=self.evade_peak_ms)
        sink = self.evade['guard_waist_sink_pixels'] if guard else (
            None if progress is None else self.evade['waist_sink_pixels'])
        position = self._evade_point(foot, progress)
        if not guard and effect.uses_sprite and progress is not None:
            ghost = pygame.Surface(self.preview.get_size(), pygame.SRCALPHA)
            self._draw_weapon(weapon, position, -1, 0, weak=True, lowered_sink=sink, target=ghost)
            dx, dy = TILE_VECTORS[self.direction]
            width, height = self.tile
            effect.draw(self.preview, position, progress, sprite=ghost, sprite_rect=ghost.get_rect(),
                        direction=((dx - dy) * width, (dx + dy) * height))
        self._draw_weapon(weapon, position, -1, 0, weak=True, lowered_sink=sink)
        dx, dy = TILE_VECTORS[self.direction]
        width, height = self.tile
        facing = ((dx - dy) * width, (dx + dy) * height)
        if guard:
            effect.draw_guard(self.preview, position, facing, elapsed)
        elif effect.style == 'lines':
            effect.draw(self.preview, position, progress, direction=facing)

    def _action_frame(self, elapsed: float) -> tuple[int, float, str]:
        """本編の時間設定で通常／溜め攻撃を1回再生し、その後待機する。"""
        attack = self.attack_phases['weak' if self.weak else 'charged']['phases_ms']
        charge = attack['charge'] if self.weak else self.charge_hold_ms - attack['prepare']
        durations = [attack['prepare'], charge, attack['attack'], attack['recovery']]
        now = elapsed % (sum(durations) + 600)
        start = 0
        for phase, duration in enumerate(durations):
            if now < start + duration:
                visible = -1 if ((self.weak and phase in (0, 1, 3))
                                 or (phase in (0, 1) and now < self.tap_ms)) else phase
                progress = (now - start) / duration if visible == 2 else 0
                return visible, progress, ('Prepare', 'Charge', 'Strike', 'Recovery')[phase]
            start += duration
        return -1, 0, 'Idle'

    def _draw_slider(self, label: str, field: NumberPath, minimum, maximum, step, bar: pygame.Rect) -> None:
        value = self._display_value(field)
        shown = f'{value:.2f}' if type(step) is float else str(value)
        self._text(self.SLIDER_LABELS.get(label, label), (PanelLayout.LEFT, bar.y - 6))
        self._text(shown, (bar.right + 14, bar.y - 6))
        pygame.draw.rect(self.screen, (58, 70, 88), bar, border_radius=4)
        fraction = max(0, min(1, (value - minimum) / (maximum - minimum))) if maximum != minimum else 0
        pygame.draw.circle(self.screen, (111, 226, 186), (bar.x + round(bar.width * fraction), bar.centery), 7)

    def draw(self, weapon: OneHandedSwordAction, walk: PlayerSprites, now_ms: int) -> None:
        self.screen.fill((19, 22, 30))
        pygame.draw.rect(self.screen, (27, 33, 45), (16, 16, 420, 568), border_radius=14)
        pygame.draw.rect(self.screen, (27, 33, 45), (444, 16, 510, 568), border_radius=14)
        self.preview.fill((0, 0, 0, 0))
        foot = (75, 113)
        pygame.draw.ellipse(self.preview, (46, 57, 72), (52, 109, 46, 9), 1)
        elapsed = (now_ms if self.playing else self.paused_ms) - self.started_ms
        pose = 'Strike' if self.tab in ('Swing', 'Slash') else self.pose
        if self.tab == 'Magic':
            walk.update(0, False)
            stages = ('prepare', 'charge', 'attack', 'recovery')
            if self.magic_playing:
                durations = self.weapon_actions[self.action_type]['magic']['phases_ms']
                current = elapsed % (sum(durations.values()) + 400)
                stage = None
                for name in stages:
                    if current < durations[name]:
                        stage = name
                        break
                    current -= durations[name]
            else:
                stage = self.magic_stage
            phase = stages.index(stage) if stage else -1
            variant = {**self.config['swing_variants'][0], 'motion': 'fixed',
                       'sword_offsets_degrees': [0, 0, 0], 'arm_offsets_degrees': [0, 0, 0]}
            weapon.draw(self.preview, foot, self.direction, phase,
                        weapon.plant_fraction if phase == 2 else 0, 255,
                        weak=False, lowered_sink=None, swing_variant=variant, show_slash=False,
                        magic_pose=self.weapon_actions[self.action_type]['magic']['poses'][stage] if stage else None,
                        magic_glow_elapsed=((current if self.magic_playing else 0)
                                            if stage == 'attack' and self.weapon_actions[self.action_type]['magic']['tip_glow_enabled']
                                            else None))
        elif self.tab == 'Evade':
            walk.update(0, False)
            self._draw_evade(weapon, elapsed, foot)
        elif self.tab == 'Action':
            walk.update(0, False)
            attack = self.attack_phases['weak' if self.weak else 'charged']['phases_ms']
            charge = attack['charge'] if self.weak else self.charge_hold_ms - attack['prepare']
            cycle_ms = attack['prepare'] + charge + attack['attack'] + attack['recovery'] + 600
            cycle = int(elapsed // cycle_ms)
            if self.preview_random and cycle != self._preview_cycle:
                if self._preview_selector is None:
                    names = [variant['name'] for variant in self.config['swing_variants']]
                    self._preview_selector = SwingPatternSelector(names, self.config['swing_selection'], self._preview_random)
                self.variant = self._preview_selector.next_index()
                self._preview_cycle = cycle
            phase, progress, _ = self._action_frame(elapsed)
            opacity = 255
            if phase == 1:
                charge_elapsed = elapsed % cycle_ms - attack['prepare']
                if int(charge_elapsed // self.charge_blink['interval_ms']) % 2:
                    opacity = self.charge_blink['dim_alpha']
            strike_duration = self.strike_durations['weak' if self.weak else 'charged']
            preview_attack = deepcopy(self.attack_phases['weak' if self.weak else 'charged'])
            preview_attack['phases_ms']['charge'] = charge
            action = BattleAction(BattleAttack.from_dict(preview_attack), 0, 0)
            dx, dy = self.attack_step.position((0, 0), TILE_VECTORS[self.direction], action,
                                               elapsed % cycle_ms, plant_fraction=weapon.plant_fraction)
            position = (foot[0] + round((dx - dy) * self.tile[0] / 2),
                        foot[1] + round((dx + dy) * self.tile[1] / 2))
            self._draw_weapon(weapon, position, phase, progress, opacity, weak=self.weak, lowered_sink=None,
                              strike_duration_ms=strike_duration)
        elif pose == 'Walk':
            walk.direction = self.direction
            walk.update(elapsed, True)
            rect = walk.rect(*foot)
            weapon.draw_walk(self.preview, rect.topleft, self.direction, walk.frame_index, walk.images[self.direction])
        else:
            phase = POSES.index(pose) - 2 if pose != 'Idle' else -1
            walk.update(0, False)
            if self.tab == 'Swing' and not self.swing_playing:
                progress = weapon.plant_fraction + (weapon._swing_end - weapon.plant_fraction) * (self.swing_stage / 2)
            else:
                progress = (elapsed % 800) / 800
            strike_duration = self.strike_durations['weak' if self.weak else 'charged']
            self._draw_weapon(weapon, foot, phase, progress, weak=self.weak, lowered_sink=None,
                              strike_duration_ms=strike_duration)
        self.screen.blit(pygame.transform.scale_by(self.preview, 2.6), (31, 105))
        self._text('プレビュー', (37, 40), title=True)
        self._text('動作調整', (PanelLayout.LEFT, 24), title=True)
        colors = {'muted': (163, 177, 198), 'info': (225, 230, 240), 'error': (230, 150, 130)}
        for text, position, kind in self._layout().texts:
            self._text(text, position, colors[kind])
        for label, rect, selected in self._buttons():
            color = (38, 116, 99) if selected or label == 'Save' else (43, 52, 67)
            pygame.draw.rect(self.screen, color, rect, border_radius=6)
            names = {'Action': '動作', 'Sword': '詳細', 'Swing': '振り', 'Slash': '軌跡', 'Evade': '回避',
                     'Prev': '前', 'Next': '次', 'Start': '開始', 'Middle': '中間', 'End': '終点',
                     'Preview swing': '振りを再生', 'Next: Slash': '次へ：軌跡',
                     'Pause': '停止', 'Play': '再生', 'Save': '保存',
                     'Selection': 'ランダム順' if self.config['swing_selection'] == 'shuffle' else '順番',
                     'Motion': '回転：なし' if self.config['swing_variants'][self.variant]['motion'] == 'fixed' else '回転：あり',
                     'Effect': {'thrust': '効果：突き', 'slash': '効果：剣跡', 'glow': '効果：先端光'}[self.config['swing_variants'][self.variant]['effect']],
                     'Glow Toggle': '先端光：あり' if self.weapon_actions[self.action_type]['magic']['tip_glow_enabled'] else '先端光：なし',
                     'Random On': '自動再生', 'Random Off': '固定再生',
                     'Magic': '魔法', 'Type Prev': '武器前', 'Type Next': '武器次',
                     'Magic Play': '動きを再生',
                     'MPrepare': '構え', 'MCharge': 'ため', 'MAttack': '発動', 'MRecovery': '残心',
                     'Weak': '通常', 'Charged': '溜め', 'Slash On': '軌跡あり', 'Slash Off': '軌跡なし',
                     'Idle': '待機', 'Walk': '歩行', 'Prepare': '構え', 'Charge': '溜め', 'Strike': '斬り',
                     'Recovery': '残心', 'Linked': '連動', 'Individual': '個別',
                     'Auto': '自動', 'Left': '左', 'Right': '右', 'Layer Auto': '自動', 'Top': '前面', 'Bottom': '背面', 'Under arm': '手の下',
                     'Dodge': 'ドッジ', 'Guard': '防御', 'Lines': '輪', 'Afterimage': '残像', 'Clones': '分身',
                     'None': 'なし', 'Step -': '-25ms', 'Step +': '+25ms'}
            if label.startswith(('sword_rotation:', 'arm_rotation:')):
                mode = label.split(':', 1)[1]
                caption = {'auto': '自動', 'clockwise': '時計回り', 'counterclockwise': '反時計'}[mode]
            else:
                caption = names.get(label, label.removeprefix('Layer '))
            text = self.font.render(caption, True, (232, 239, 243))
            self.screen.blit(text, text.get_rect(center=rect.center))
        for slider in self._sliders():
            self._draw_slider(*slider)
        for index, note in enumerate(self._notes()):
            self._text(note, (37, 520 + index * 22), (163, 177, 198))
        self._text(self.status, (458, 565), (163, 177, 198))
        pygame.display.flip()

    def _notes(self) -> list[str]:
        notes = []
        if self.tab == 'Swing':
            if not self.variant_error and self.config['swing_variants'][self.variant]['motion'] == 'fixed':
                notes.append('剣と腕は開始位置の角度で固定')
            else:
                notes.append('開始・中間・終点を選んで角度を調整')
                notes.append('自動＝近い回り方（向き別に保存）')
                notes.append('角度の補正はすべての向きに反映')
            if not self.config['animate_swing']:
                notes.append('振りの動きは renderer.yml で無効です')
        elif self.tab == 'Slash':
            notes.append('ゆっくり再生中（実速は「動作」）')
        if self.tab == 'Slash':
            kind = self.config['swing_variants'][self.variant]['effect']
            key = 'tip_glow' if kind == 'glow' else kind + '_effect'
            if not self.config[key]['enabled']:
                notes.append('エフェクトは表示オフです')
        if self.tab == 'Evade':
            notes.append('見た目のみ。回避の時間は combat.yml')
        if self.tab == 'Action' and self.weak:
            notes.append('通常: 斬りを表示。残心の硬直は残ります')
        return notes


def run_sword_tuner() -> None:
    pygame.init()
    try:
        pygame.display.set_caption('Sword tuner')
        tuner = SwordTuner(pygame.display.set_mode((970, 600)))
        walk = tuner.walk
        clock = pygame.time.Clock()
        weapon = tuner._weapon()
        running = True
        while running:
            previous = tuner.revision
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    running = False
                else:
                    tuner.handle_event(event)
            if previous != tuner.revision:
                weapon = tuner._weapon()
            tuner.draw(weapon, walk, pygame.time.get_ticks())
            clock.tick(60)
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_sword_tuner()
