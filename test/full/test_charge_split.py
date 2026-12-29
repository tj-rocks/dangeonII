import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.combat.battle import BattleSession, ChargePhaseRules
from game.system.renderer import ChargeWarningEffect


@pytest.fixture
def mixed_charge_settings():
    # 本番は全溜めを回避可能に設定中。補間の検証は独立した入力値を使う。
    settings = load_settings('combat.yml')['battle']
    settings['charge_split'].update(short_late_percent=90, long_late_percent=50)
    return settings


@pytest.mark.parametrize(('charge_ms', 'start_ms'), [
    (100, 10), (200, 20), (500, 125), (1000, 500), (1200, 600),
])
def test_charge_split_scales_and_clamps(charge_ms, start_ms, mixed_charge_settings):
    config = mixed_charge_settings['charge_split']
    assert ChargePhaseRules(config).late_start_ms(charge_ms) == pytest.approx(start_ms)


def test_enemy_random_charge_is_used_to_fix_boundary(monkeypatch, mixed_charge_settings):
    battle = BattleSession('practice', settings=mixed_charge_settings, training=True)
    enemy = battle.enemies[0]
    enemy.profile['charge_range_ms'] = [200, 1000]
    monkeypatch.setattr(battle._enemy_ai, 'choose_charge_ms', lambda *_: 500)
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    assert action.spec.phases_ms[1] == 500
    assert action.late_charge_start_ms == pytest.approx(125)
    start = action.started_ms + action.spec.phases_ms[0]
    assert not action.is_late_charge(start + 124)
    assert action.is_late_charge(start + 125)


def test_charge_blinks_slowly_then_faster_without_color_change(mixed_charge_settings):
    battle = BattleSession('practice', settings=mixed_charge_settings, training=True)
    enemy = battle.enemies[0]
    assert battle.attack(enemy, 'weak')
    action = enemy.action
    config = load_settings('renderer.yml')['enemy_sprite']['charge_warning']
    warning = ChargeWarningEffect(config)
    image = pygame.Surface((2, 2), pygame.SRCALPHA)
    image.fill((20, 90, 150, 255))
    start = action.started_ms + action.spec.phases_ms[0]
    late = start + action.late_charge_start_ms
    assert warning.apply(image, action, start) is image
    assert warning.apply(image, action, start + config['early_interval_ms']).get_alpha() == config['dim_alpha']
    late_image = warning.apply(image, action, late)
    assert late_image.get_alpha() == config['dim_alpha']
    assert late_image.get_at((0, 0)) == image.get_at((0, 0))
    assert warning.apply(image, action, late + config['late_interval_ms']) is image
    assert warning.apply(image, action, late + 2 * config['late_interval_ms']).get_alpha() == config['dim_alpha']


@pytest.mark.parametrize('field,value', [
    ('short_charge_ms', 1000), ('short_late_percent', -1),
    ('long_late_percent', 101), ('short_late_percent', 40),
])
def test_invalid_charge_split_rejected(field, value):
    config = load_settings('combat.yml')['battle']['charge_split']
    config[field] = value
    with pytest.raises(ValueError):
        ChargePhaseRules(config)
