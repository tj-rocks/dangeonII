"""戦闘用の剣と腕をプレビューし、調整した値を renderer.yml に保存する。"""

import os
import json
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile

import pygame
import yaml

from game.system.configuration import SETTINGS_DIR, load_settings
from game.system.renderer import OneHandedSwordAction, PlayerSprites, battle_sprite_assets


WEAPON_PATH = ('battle', 'player_sprite', 'one_handed_sword')
DIRECTIONS = ('NW', 'NE', 'SW', 'SE')
POSES = ('Idle', 'Walk', 'Prepare', 'Charge', 'Strike', 'Recovery')
NumberPath = tuple[str | int, ...]
TuningValue = int | str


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
    for field, (before, after) in changes.items():
        keys = (*prefix, *field)
        value = _value(current, keys)
        if value == after:
            continue
        if value != before:
            raise ValueError('A changed setting was edited on disk. Reopen the tuner before saving.')
        node = document
        for key in keys:
            if isinstance(key, int):
                node = node.value[key]
            else:
                node = next(value for name, value in node.value if name.value == key)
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


class SwordTuner:
    """通常の戦闘と同じ描画クラスで、方向・所作ごとの武器を確認する。"""

    def __init__(self, screen: pygame.Surface) -> None:
        self.screen = screen
        renderer = load_settings('renderer.yml')
        self.player = load_settings('player.yml')
        self.strike_durations = {
            name: attack['phases_ms']['attack']
            for name, attack in load_settings('combat.yml')['battle']['player']['attacks'].items()
        }
        self.sprite = renderer['player_sprite']
        self.parts, self.config = battle_sprite_assets(renderer)
        self.path = SETTINGS_DIR / 'renderer.yml'
        self.changes: dict[NumberPath, tuple[TuningValue, TuningValue]] = {}
        self.revision = 0
        self.direction = self.sprite['initial_direction']
        self.pose = 'Prepare'
        self.weak = True
        self.linked = True
        self.playing = True
        self.started_ms = pygame.time.get_ticks()
        self.paused_ms = self.started_ms
        self.dragging: NumberPath | None = None
        self.drag_start: dict[NumberPath, int] = {}
        self.status = ''
        self.font = pygame.font.Font(None, 23)
        self.title = pygame.font.Font(None, 37)
        self.preview = pygame.Surface((150, 150), pygame.SRCALPHA)

    def _weapon(self) -> OneHandedSwordAction:
        canvas = tuple(self.parts['canvas'])
        size = tuple(value * self.sprite['scale'] for value in self.sprite['display_size'])
        anchor = tuple(round(point * displayed / source) * self.sprite['scale']
                       for point, displayed, source in zip(self.parts['feet_anchor'], self.sprite['display_size'], canvas))
        waist = round(self.config['lean_waist_y'] * size[1] / canvas[1])
        return OneHandedSwordAction(
            deepcopy(self.config), self.parts, canvas, size, anchor, waist, set(),
            attack_motion=self.player['attack'], walk_offsets=self.player['walk']['breathing']['offsets_y'],
        )

    def _controls(self) -> list[tuple[str, NumberPath, int, int]]:
        direction = ('direction_tuning', self.direction)
        fields = [('Blade length', (*direction, 'blade_length_pixels'), 8, 64)]
        if self.pose == 'Walk':
            return fields + [('Sword angle', (*direction, 'walk', 'angle_degrees'), -180, 180)]
        index = POSES.index(self.pose)
        suffix = ('weak_swing',) if (self.weak and index) or self.pose == 'Strike' else ()
        angle_index = 0 if index == 0 else (1 if self.pose == 'Recovery' else 0) + int(not suffix)
        if self.pose == 'Charge':
            sword_field = ('charge_angle_degrees',)
        elif self.pose == 'Strike':
            sword_field = ('strike_angle_degrees',)
        else:
            sword_field = ('angles_degrees', angle_index)
        fields.append(('Sword angle', (*direction, *suffix, *sword_field), -180, 180))
        if self.pose in ('Idle', 'Prepare'):
            fields.append(('Arm angle', (*direction, *suffix, 'arm_angles_degrees', angle_index), -180, 180))
        elif self.pose == 'Charge':
            fields.append(('Arm offset', (*direction, *suffix, 'charge_arm_offset_degrees'), -180, 180))
        elif index >= 4:
            fields.append(('Arm angle', (*direction, *suffix, 'drawn_arm_angles_degrees', index - 3), -180, 180))
        return fields

    def _buttons(self):
        groups = [
            (DIRECTIONS, 121, 65, self.direction),
            (POSES, 182, 73, self.pose),
            (('Weak', 'Charged'), 243, 126, 'Weak' if self.weak else 'Charged'),
            (('Linked', 'Individual'), 121, 98, 'Linked' if self.linked else 'Individual'),
            (('Pause' if self.playing else 'Play', 'Save'), 520, 126, ''),
        ]
        for labels, y, width, selected in groups:
            for index, label in enumerate(labels):
                left = 748 if labels == ('Linked', 'Individual') else 458
                yield label, pygame.Rect(left + index * (width + 7), y, width, 32), label == selected
        hand = self.config['direction_tuning'][self.direction]['weapon_hand']
        for index, label in enumerate(('Auto', 'Left', 'Right')):
            yield label, pygame.Rect(554 + index * 86, 283, 79, 28), label.lower() == hand
        layer = self.config['direction_tuning'][self.direction]['sword_layer']
        for index, label in enumerate(('Layer Auto', 'Top', 'Bottom')):
            button_layer = label.removeprefix('Layer ').lower()
            yield label, pygame.Rect(554 + index * 86, 317, 79, 28), button_layer == layer

    def _sliders(self):
        for index, (label, field, minimum, maximum) in enumerate(self._controls()):
            yield label, field, minimum, maximum, pygame.Rect(458, 382 + index * 44, 405, 8)

    def _set_slider(self, field: NumberPath, x: int) -> None:
        for _, key, minimum, maximum, bar in self._sliders():
            if key == field:
                fraction = max(0, min(1, (x - bar.left) / bar.width))
                value = round(minimum + (maximum - minimum) * fraction)
                starts = self.drag_start or self._slider_values(field)
                delta = value - starts[field]
                for target, initial in starts.items():
                    mirrored = 'drawn_arm_angles_degrees' in field and (
                        (field[1] in self.config['left_facing']) != (target[1] in self.config['left_facing'])
                    )
                    adjusted = initial + (-delta if mirrored else delta)
                    self._change_value(target, max(minimum, min(maximum, adjusted)))
                self.status = 'Unsaved changes' if self.changes else ''
                break

    def _slider_values(self, field: NumberPath) -> dict[NumberPath, int]:
        directions = DIRECTIONS if self.linked else (field[1],)
        fields = ((field[0], direction, *field[2:]) for direction in directions)
        return {key: _value(self.config, key) for key in fields}

    def _change_value(self, field: NumberPath, value: TuningValue) -> None:
        current = _value(self.config, field)
        if value == current:
            return
        before = self.changes.get(field, (current, current))[0]
        _value(self.config, field[:-1])[field[-1]] = value
        self.revision += 1
        if value == before:
            del self.changes[field]
        else:
            self.changes[field] = before, value

    def _select(self, label: str) -> None:
        if label in DIRECTIONS:
            self.direction = label
        elif label in POSES:
            self.pose = label
            self.started_ms = self.paused_ms = pygame.time.get_ticks()
        elif label in ('Weak', 'Charged'):
            self.weak = label == 'Weak'
        elif label in ('Linked', 'Individual'):
            self.linked = label == 'Linked'
        elif label in ('Auto', 'Left', 'Right'):
            self._change_value(('direction_tuning', self.direction, 'weapon_hand'), label.lower())
            self.status = 'Unsaved changes' if self.changes else ''
        elif label in ('Layer Auto', 'Top', 'Bottom'):
            layer = label.removeprefix('Layer ').lower()
            self._change_value(('direction_tuning', self.direction, 'sword_layer'), layer)
            self.status = 'Unsaved changes' if self.changes else ''
        elif label in ('Pause', 'Play'):
            now = pygame.time.get_ticks()
            if self.playing:
                self.paused_ms = now
            else:
                self.started_ms += now - self.paused_ms
            self.playing = not self.playing
        elif label == 'Save':
            try:
                _save_values(self.path, self.changes)
            except (OSError, ValueError, KeyError, IndexError, StopIteration, yaml.YAMLError) as error:
                self.status = str(error)
            else:
                self.changes.clear()
                self.status = 'Saved to game/value/renderer.yml'

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN and event.key == pygame.K_s and event.mod & (pygame.KMOD_CTRL | pygame.KMOD_GUI):
            self._select('Save')
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for label, rect, _ in self._buttons():
                if rect.collidepoint(event.pos):
                    self._select(label)
                    return
            for _, field, _, _, bar in self._sliders():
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

    def _text(self, text: str, xy: tuple[int, int], color=(225, 230, 240), *, title=False) -> None:
        font = self.title if title else self.font
        self.screen.blit(font.render(text, True, color), xy)

    def draw(self, weapon: OneHandedSwordAction, walk: PlayerSprites, now_ms: int) -> None:
        self.screen.fill((19, 22, 30))
        pygame.draw.rect(self.screen, (27, 33, 45), (16, 16, 420, 568), border_radius=14)
        pygame.draw.rect(self.screen, (27, 33, 45), (444, 16, 510, 568), border_radius=14)
        self.preview.fill((0, 0, 0, 0))
        foot = (75, 113)
        pygame.draw.ellipse(self.preview, (46, 57, 72), (52, 109, 46, 9), 1)
        elapsed = (now_ms if self.playing else self.paused_ms) - self.started_ms
        if self.pose == 'Walk':
            walk.direction = self.direction
            walk.update(elapsed, True)
            rect = walk.rect(*foot)
            weapon.draw_walk(self.preview, rect.topleft, self.direction, walk.frame_index, walk.images[self.direction])
        else:
            phase = POSES.index(self.pose) - 2 if self.pose != 'Idle' else -1
            walk.update(0, False)
            progress = (elapsed % 800) / 800
            strike_duration = self.strike_durations['weak' if self.weak else 'charged']
            weapon.draw(self.preview, foot, self.direction, phase, progress, 255, weak=self.weak, lowered_sink=None,
                        strike_duration_ms=strike_duration)
        self.screen.blit(pygame.transform.scale_by(self.preview, 2.6), (31, 105))
        self._text('Combat preview', (37, 40), title=True)
        self._text('Sword tuner', (458, 40), title=True)
        for label, y in (('Direction', 102), ('Pose', 163), ('Attack', 224)):
            self._text(label, (458, y), (163, 177, 198))
        self._text('Screen hand', (458, 290), (163, 177, 198))
        self._text('Sword layer', (458, 324), (163, 177, 198))
        for label, rect, selected in self._buttons():
            color = (38, 116, 99) if selected or label == 'Save' else (43, 52, 67)
            pygame.draw.rect(self.screen, color, rect, border_radius=6)
            text = self.font.render(label.removeprefix('Layer '), True, (232, 239, 243))
            self.screen.blit(text, text.get_rect(center=rect.center))
        for label, field, minimum, maximum, bar in self._sliders():
            value = _value(self.config, field)
            self._text(f'{label}   {value}', (bar.x, bar.y - 24))
            pygame.draw.rect(self.screen, (58, 70, 88), bar, border_radius=4)
            fraction = (value - minimum) / (maximum - minimum)
            pygame.draw.circle(self.screen, (111, 226, 186), (bar.x + round(bar.width * fraction), bar.centery), 7)
        self._text(self.status, (458, 565), (163, 177, 198))
        pygame.display.flip()


def run_sword_tuner() -> None:
    pygame.init()
    try:
        pygame.display.set_caption('Sword tuner')
        tuner = SwordTuner(pygame.display.set_mode((970, 600)))
        walk = PlayerSprites(tuner.sprite, tuner.parts, (255, 255, 255), 255, player=tuner.player, mode='battle')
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
