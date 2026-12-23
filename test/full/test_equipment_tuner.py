"""Equipment edits use runtime rendering and preserve unrelated YAML settings."""
import pygame
import pytest
import yaml

from tool.equipment_tuner import EquipmentTuner
from tool.sword_tuner import _save_values


@pytest.fixture
def tuner(monkeypatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        yield EquipmentTuner(pygame.display.set_mode((1160, 760)))
    finally:
        pygame.quit()


def test_shield_edits_and_reset_update_actual_renderer(tuner):
    direction = tuner.direction
    before = tuner.shields[tuner.shield_id]['hand_anchors'][direction][:]
    tuner.change('shields', (tuner.shield_id, 'hand_anchors', direction, 0), before[0] + 3)
    point = tuner.action._attachment_point((before[0] + 3, before[1]))
    assert tuner.action._shield_anchors[direction] == point
    tuner.select('Bottom')
    assert direction not in tuner.action.config['shield_top_directions']
    tuner.select('Reset')
    assert tuner.shields[tuner.shield_id]['hand_anchors'][direction] == before
    assert not any(tuner.changes.values())


def test_shield_angle_updates_preview_without_moving_hand(tuner):
    before = tuner.action._shield_anchors[tuner.direction].copy()
    old_pixels = pygame.image.tobytes(tuner.action._shield_views[tuner.direction][0], 'RGBA')
    path = (tuner.shield_id, 'perspective', tuner.direction, 'rotation_degrees')
    original = tuner.shields[tuner.shield_id]['perspective'][tuner.direction]['rotation_degrees']
    angle = 35 if original != 35 else 36
    tuner.change('shields', path, angle)
    assert tuner.action._shield_anchors[tuner.direction] == before
    assert pygame.image.tobytes(tuner.action._shield_views[tuner.direction][0], 'RGBA') != old_pixels
    assert tuner.changes['shields'][path] == (original, angle)


def test_shield_tilt_and_width_sliders_edit_fractional_values(tuner):
    fields = list(tuner.sliders())
    anchor = tuner.action._shield_anchors[tuner.direction].copy()
    for label in ('Tilt', 'Width'):
        index = next(i for i, entry in enumerate(fields) if entry[0] == label)
        _, _, path, (low, high), bar = fields[index]
        tuner._slide(index, bar.x + bar.width // 3)
        value = tuner.shields[tuner.shield_id]['perspective'][tuner.direction][path[-1]]
        assert value == round(low + (high - low) / 3, 2)
        assert tuner.action._shield_anchors[tuner.direction] == anchor
        assert path in tuner.changes['shields']


def test_weapon_position_and_all_preview_modes(tuner):
    tuner.select('Weapon')
    assert all(tuner.sword['direction_tuning'][d]['position_offset'] == [0, 0]
               for d in ('SE', 'SW', 'NE', 'NW'))
    tuner.change('renderer', ('direction_tuning', 'SW', 'position_offset', 0), 5)
    assert tuner.action._direction_tuning['SW']['position_offset'] == [5, 0]
    for direction in ('SE', 'SW', 'NE', 'NW'):
        tuner.select(direction)
        for pose in ('Idle', 'Walk', 'Prepare', 'Charge', 'Strike', 'Recovery'):
            tuner.select(pose)
            tuner.draw(100)
            assert pygame.mask.from_surface(tuner.preview).count() > 0


def test_save_selected_shield_field_preserves_comments_and_detects_conflict(tmp_path):
    path = tmp_path / 'shields.yml'
    path.write_text('# keep comment\nshield:\n  hand: [14, 78]\n  defense: 10\n')
    _save_values(path, {('shield', 'hand', 0): (14, 19)}, ())
    assert path.read_text().startswith('# keep comment\n')
    assert yaml.safe_load(path.read_text())['shield'] == {'hand': [19, 78], 'defense': 10}
    with pytest.raises(ValueError, match='edited on disk'):
        _save_values(path, {('shield', 'hand', 0): (14, 22)}, ())
