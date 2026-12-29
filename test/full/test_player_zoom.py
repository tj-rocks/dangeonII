"""主人公は拡大して引き伸ばさず、画面に出す大きさで直接組み立てる。"""
import pygame
import pytest

from game.system.renderer import DungeonRenderer, scale_pixels


@pytest.fixture(scope='module', autouse=True)
def _pygame():
    pygame.init()
    pygame.display.set_mode((100, 100))
    yield
    pygame.quit()


def sprite(zoom):
    renderer = DungeonRenderer(pygame.Surface((640, 480)), zoom=zoom, armed=True)
    renderer.set_equipment('training_sword', 'training_shield', None)
    renderer._battle_player_pose(None, 250, 250, 0)
    return renderer._battle_player_sprite


def test_scale_pixels_changes_only_pixel_settings():
    data = {'blade_length_pixels': 22, 'position_offset': [0, -3], 'angles_degrees': [10, -20],
            'duration_ms': 155, 'hand_anchors': {'SE': [15, 82]},
            'slash_effect': {'radius_pixels': 35, 'enabled': True}, 'tiny_pixels': 1, 'crouch_pixels': 1}
    scaled = scale_pixels(data, 2)
    assert scaled['blade_length_pixels'] == 44 and scaled['position_offset'] == [0, -6]
    assert scaled['slash_effect'] == {'radius_pixels': 70, 'enabled': True}
    assert scaled['angles_degrees'] == [10, -20] and scaled['duration_ms'] == 155
    assert scaled['hand_anchors'] == {'SE': [15, 82]}  # キャンバス座標は体の拡大に合わせて自動で換算される
    assert scale_pixels({'crouch_pixels': 1}, 0.4) == {'crouch_pixels': 1}  # 1以上の値は0にならない
    assert data['blade_length_pixels'] == 22  # 元の設定は変えない


def test_armed_player_is_built_at_display_size_for_any_zoom():
    base, zoomed = sprite(1), sprite(1.67)
    assert base.pixel_scale == 1 and zoomed.pixel_scale == pytest.approx(57 / 34)
    assert zoomed._player_walk.images['SE'].get_size() == (57, 114)  # NPCと同じ表示サイズ
    assert zoomed.weapon_action._shield_image.get_width() > base.weapon_action._shield_image.get_width()


def test_poses_at_zoom_match_the_base_poses_scaled_up():
    base, zoomed = sprite(1), sprite(1.67)
    factor = zoomed.pixel_scale
    for direction, move in (('SE', (1, 1)), ('NW', (-1, -1))):
        for phase, progress in ((-1, 0), (0, 0), (1, 0), (2, 0.5), (3, 0)):
            bounds = []
            for item in (base, zoomed):
                item._player_walk.face_move(move)
                item.surface.fill((0, 0, 0, 0))
                item.weapon_action.draw(item.surface, item.surface.get_rect().center, direction, phase, progress, 255,
                                        weak=False, lowered_sink=None, strike_duration_ms=100,
                                        swing_variant=item.weapon_action.swing_variants[0])
                center, rect = item.surface.get_rect().center, item.surface.get_bounding_rect()
                bounds.append((rect.x - center[0], rect.y - center[1], rect.w, rect.h))
            assert all(abs(a * factor - b) <= 6 for a, b in zip(*bounds)), (direction, phase, bounds)


def test_walking_sword_is_drawn_under_the_hand_for_under_arm_directions():
    action = sprite(1.67).weapon_action
    layers = {d: t['sword_layer'] for d, t in action._direction_tuning.items()}
    assert layers['SE'] == layers['NE'] == 'under_arm'
    assert {'SE', 'NE'} <= set(action._walk_arms)  # 腕が体の後ろにある向き（SW）は剣を体の後ろへ置く
    order = []
    original = action._draw_sword
    action._draw_sword = lambda *args, **kwargs: order.append('sword')
    target = pygame.Surface((300, 300), pygame.SRCALPHA)
    body = pygame.Surface(action._size, pygame.SRCALPHA)
    body.fill((30, 60, 240, 255))
    arm = action._walk_arms['SE'][0]
    action._walk_arms['SE'][0] = pygame.Surface(arm.get_size(), pygame.SRCALPHA)
    action._walk_arms['SE'][0].fill((250, 20, 20, 255))
    try:
        action.draw_walk(target, (40, 40), 'SE', 0, body)
    finally:
        action._draw_sword = original
        action._walk_arms['SE'][0] = arm
    assert order == ['sword']
    assert target.get_at((45, 45))[:3] == (250, 20, 20)  # 腕（手）が剣と体の上に重なる
