"""実ゲームの描画で武器・盾の位置と重なり順を調整する。"""
from copy import deepcopy

import pygame

from game.system.configuration import SETTINGS_DIR, load_settings
from game.save.save_logic import SaveData
from game.system.character_appearance import CharacterAppearance
from game.system.logs.tracing import logger
from game.system.renderer import OneHandedSwordAction, PlayerSprites, battle_sprite_assets
from tool.sword_tuner import DIRECTIONS, POSES, WEAPON_PATH, _save_values, _value


class EquipmentTuner:
    """装備別の編集値を保持し、同じプレビューと保存処理で扱う。"""

    def __init__(self, screen):
        logger.info1('EquipmentTuner.__init__')
        self.screen = screen
        self.ui = load_settings('equipment_tuner.yml')
        self.settings = load_settings('renderer.yml')
        self.parts, self.sword = battle_sprite_assets(self.settings)
        saved = SaveData()
        self.parts = CharacterAppearance(self.settings['player_sprite']['parts']).sprite_parts(saved.load_character())
        self.player = load_settings('player.yml')
        self.weapons = load_settings('weapons.yml')
        self.shields = load_settings('shields.yml')
        self.documents = {'renderer': self.sword, 'shields': self.shields}
        self.changes = {name: {} for name in self.documents}
        self.weapon_id, self.shield_id = self.ui['default_weapon'], self.ui['default_shield']
        equipment = saved.load_equipment()
        if equipment is not None:
            self.weapon_id = equipment['weapon'] or self.weapon_id
            self.shield_id = equipment['shield'] or self.shield_id
        self.direction, self.pose = self.ui['initial_direction'], self.ui['initial_pose']
        self.target = 'Shield'
        self.playing, self.weak = True, True
        self.elapsed = 0
        self.drag = None
        self.status = 'Weapon positions start unchanged. Save explicitly to apply.'
        self.font = pygame.font.Font(None, 23)
        self.title = pygame.font.Font(None, 34)
        self.preview = pygame.Surface(self.ui['preview_size'], pygame.SRCALPHA)
        self.walk = PlayerSprites(self.settings['player_sprite'], self.parts, (255, 255, 255), 255,
                                  player=self.player, mode='battle')
        attacks = load_settings('combat.yml')['battle']['player']['attacks']
        self.strike_durations = {name: value['phases_ms']['attack'] for name, value in attacks.items()}
        self._rebuild()

    def _rebuild(self):
        """編集中の装備設定から実ゲームと同じ描画クラスを作る。"""
        config = deepcopy(self.sword)
        config['equipment_weapon'] = self.weapons[self.weapon_id]
        config['equipment_shield'] = self.shields[self.shield_id]
        sprite = self.settings['player_sprite']
        canvas = tuple(self.parts['canvas'])
        size = tuple(v * sprite['scale'] for v in sprite['display_size'])
        anchor = self.walk.anchor
        waist = round(config['lean_waist_y'] * size[1] / canvas[1])
        self.action = OneHandedSwordAction(config, self.parts, canvas, size, anchor, waist, set(),
            attack_motion=self.player['attack'], walk_offsets=self.player['walk']['breathing']['offsets_y'])

    def change(self, document, path, value):
        """変更前の値を残し、選択中の項目だけを更新する。"""
        config = self.documents[document]
        current = deepcopy(_value(config, path))
        if current == value:
            return
        before = self.changes[document].get(path, (current, current))[0]
        _value(config, path[:-1])[path[-1]] = deepcopy(value)
        if before == value:
            self.changes[document].pop(path, None)
        else:
            self.changes[document][path] = before, deepcopy(value)
        self.status = 'Unsaved changes'
        self._rebuild()

    def fields(self):
        """装備種別ごとの編集項目。アクセサリも同じ項目形式で追加できる。"""
        limits = self.ui['limits']
        if self.target == 'Weapon':
            base = ('direction_tuning', self.direction)
            return [('Blade length', 'renderer', (*base, 'blade_length_pixels'), limits['length']),
                    ('Position X', 'renderer', (*base, 'position_offset', 0), limits['offset']),
                    ('Position Y', 'renderer', (*base, 'position_offset', 1), limits['offset'])]
        base = (self.shield_id, 'hand_anchors', self.direction)
        perspective = (self.shield_id, 'perspective', self.direction)
        return [('Left hand X', 'shields', (*base, 0), limits['anchor_x']),
                ('Left hand Y', 'shields', (*base, 1), limits['anchor_y']),
                ('Tilt', 'shields', (*perspective, 'shear'), limits['shield_tilt']),
                ('Width', 'shields', (*perspective, 'width_scale'), limits['shield_width']),
                ('Angle correction', 'shields', (*perspective, 'rotation_degrees'), limits['angle'])]

    def buttons(self):
        groups = [(DIRECTIONS, 95, self.direction), (POSES, 145, self.pose),
                  (('Weapon', 'Shield'), 205, self.target),
                  (('Play', 'Pause'), 255, 'Play' if self.playing else 'Pause'),
                  (('Weak', 'Charged'), 305, 'Weak' if self.weak else 'Charged')]
        for labels, y, selected in groups:
            width = min(110, 500 // len(labels) - 5)
            for i, label in enumerate(labels):
                yield label, pygame.Rect(635 + i * (width + 5), y, width, 32), label == selected
        if self.target == 'Weapon':
            layer = self.sword['direction_tuning'][self.direction]['sword_layer']
            labels = ('Auto', 'Top', 'Bottom', 'Under arm')
        else:
            layer = 'top' if self.direction in self.sword['shield_top_directions'] else 'bottom'
            labels = ('Top', 'Bottom')
        for i, label in enumerate(labels):
            yield label, pygame.Rect(635 + 115 * i, 555, 110, 32), layer == label.lower().replace(' ', '_')
        for i, label in enumerate(('Save', 'Reset', 'Item')):
            yield label, pygame.Rect(635 + 150 * i, 625, 140, 36), label == 'Save'

    def sliders(self):
        for index, (label, doc, path, limits) in enumerate(self.fields()):
            yield label, doc, path, limits, pygame.Rect(650, 365 + index * 37, 460, 8)

    def _slide(self, index, x):
        _, doc, path, (low, high), rect = list(self.sliders())[index]
        value = low + (high - low) * max(0, min(1, (x - rect.x) / rect.width))
        value = round(value, 2) if path[-1] in ('shear', 'width_scale') else round(value)
        self.change(doc, path, value)

    def save(self):
        """変更した項目だけを保存。他の値・コメントと外部変更を保護する。"""
        logger.info1('EquipmentTuner.save')
        try:
            for name, prefix in [('renderer', WEAPON_PATH), ('shields', ())]:
                _save_values(SETTINGS_DIR / (name + '.yml'), self.changes[name], prefix)
                self.changes[name].clear()
        except (OSError, ValueError, KeyError, IndexError, StopIteration) as error:
            self.status = 'Save failed: ' + str(error)
        else:
            self.status = 'Saved. Restart the game to apply.'

    def select(self, label):
        if label in DIRECTIONS:
            self.direction = label
        elif label in POSES:
            self.pose, self.elapsed = label, 0
        elif label in ('Weapon', 'Shield'):
            self.target = label
        elif label in ('Play', 'Pause'):
            self.playing = label == 'Play'
        elif label in ('Weak', 'Charged'):
            self.weak = label == 'Weak'
        elif label in ('Auto', 'Top', 'Bottom', 'Under arm'):
            if self.target == 'Weapon':
                self.change('renderer', ('direction_tuning', self.direction, 'sword_layer'),
                            label.lower().replace(' ', '_'))
            else:
                top = self.sword['shield_top_directions'][:]
                if self.direction in top:
                    top.remove(self.direction)
                if label == 'Top':
                    top.append(self.direction)
                self.change('renderer', ('shield_top_directions',), top)
        elif label == 'Save':
            self.save()
        elif label == 'Reset':
            for doc, changes in self.changes.items():
                for path, (before, _) in changes.items():
                    _value(self.documents[doc], path[:-1])[path[-1]] = deepcopy(before)
                changes.clear()
            self._rebuild()
            self.status = 'Unsaved edits reset'
        elif label == 'Item':
            values = self.weapons if self.target == 'Weapon' else self.shields
            key = 'weapon_id' if self.target == 'Weapon' else 'shield_id'
            ids = list(values)
            setattr(self, key, ids[(ids.index(getattr(self, key)) + 1) % len(ids)])
            self._rebuild()

    def handle_event(self, event):
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_s and event.mod & (pygame.KMOD_CTRL | pygame.KMOD_GUI):
                self.save()
            elif event.key == pygame.K_SPACE:
                self.playing = not self.playing
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for label, rect, _ in self.buttons():
                if rect.collidepoint(event.pos):
                    self.select(label)
                    return
            for index, (_, _, _, _, bar) in enumerate(self.sliders()):
                if bar.inflate(12, 26).collidepoint(event.pos):
                    self.drag = index
                    self._slide(index, event.pos[0])
                    return
        elif event.type == pygame.MOUSEMOTION and self.drag is not None:
            self._slide(self.drag, event.pos[0])
        elif event.type == pygame.MOUSEBUTTONUP:
            self.drag = None
        elif event.type == pygame.WINDOWFOCUSLOST:
            self.drag = None

    def text(self, value, position, *, title=False, color=(225, 232, 240)):
        self.screen.blit((self.title if title else self.font).render(value, True, color), position)

    def draw(self, dt):
        if self.playing:
            self.elapsed += dt
        self.screen.fill((22, 27, 36))
        self.text('Equipment tuner', (25, 25), title=True)
        self.text('Accessory slots: planned', (635, 710), color=(135, 145, 160))
        self.text('Space: pause   Ctrl/Cmd+S: save   Esc: close', (25, 710))
        self.preview.fill((0, 0, 0, 0))
        foot = self.ui['foot']
        pygame.draw.line(self.preview, (85, 95, 110), (foot[0] - 8, foot[1]), (foot[0] + 8, foot[1]))
        self.walk.direction = self.direction
        self.walk.update(self.elapsed, self.pose == 'Walk')
        if self.pose == 'Walk':
            self.action.draw_walk(self.preview, self.walk.rect(*foot).topleft, self.direction,
                                  self.walk.frame_index, self.walk.images[self.direction])
        else:
            phase = -1 if self.pose == 'Idle' else POSES.index(self.pose) - 2
            self.action.draw(self.preview, foot, self.direction, phase,
                             self.elapsed % self.ui['cycle_ms'] / self.ui['cycle_ms'], 255,
                             weak=self.weak, lowered_sink=None,
                             strike_duration_ms=self.strike_durations['weak' if self.weak else 'charged'])
        # Mark the shield grip in the same coordinate system as the game renderer.
        if self.target == 'Shield':
            point = self.action._shield_anchors[self.direction]
            x, y = round(foot[0] - self.walk.anchor[0] + point.x), round(foot[1] - self.walk.anchor[1] + point.y)
            pygame.draw.circle(self.preview, (80, 240, 220), (x, y), 2, 1)
        zoom = self.ui['preview_scale']
        self.screen.blit(pygame.transform.scale_by(self.preview, zoom), self.ui['preview_origin'])
        for label, rect, active in self.buttons():
            pygame.draw.rect(self.screen, (35, 123, 106) if active else (53, 63, 78), rect, border_radius=5)
            image = self.font.render(label, True, (240, 244, 250))
            self.screen.blit(image, image.get_rect(center=rect.center))
        for label, doc, path, (low, high), bar in self.sliders():
            value = _value(self.documents[doc], path)
            self.text(f'{label}: {value}', (bar.x, bar.y - 25))
            pygame.draw.rect(self.screen, (65, 77, 94), bar)
            pygame.draw.circle(self.screen, (100, 235, 194),
                               (bar.x + round((value - low) / (high - low) * bar.width), bar.centery), 7)
        self.text('Layer', (635, 530))
        self.text(f'Weapon: {self.weapon_id}   Shield: {self.shield_id}', (635, 55))
        self.text(self.status, (25, 680), color=(160, 210, 190))
        pygame.display.flip()


def run_equipment_tuner():
    logger.info1('EquipmentTuner.run_equipment_tuner')
    pygame.init()
    try:
        ui = load_settings('equipment_tuner.yml')
        pygame.display.set_caption('Equipment tuner')
        tuner = EquipmentTuner(pygame.display.set_mode(ui['window']))
        clock = pygame.time.Clock()
        running = True
        while running:
            dt = clock.tick(ui['fps'])
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    running = False
                else:
                    tuner.handle_event(event)
            tuner.draw(dt)
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_equipment_tuner()
