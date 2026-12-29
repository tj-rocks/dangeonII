import pytest

from game.system.renderer import MoveAnimation


def test_continuous_interpolation_then_exact_destination():
    animation = MoveAnimation(duration_ms=90)
    animation.start((1, 1), (2, 1), now_ms=100)
    assert animation.position(100) == (1, 1)
    assert animation.position(115) == pytest.approx((1 + 1 / 6, 1))
    assert animation.position(130) == pytest.approx((1 + 1 / 3, 1))
    assert animation.position(160) == pytest.approx((1 + 2 / 3, 1))
    assert animation.is_active(189)
    assert animation.position(190) == (2, 1)
    assert not animation.is_active(190)
    assert animation.position(1000) == (2, 1)


def test_animation_does_not_change_dungeon_coordinates(dungeon):
    before = dungeon.player_position
    dungeon.move_player(1, 0)
    animation = MoveAnimation(90)
    animation.start(before, dungeon.player_position, 0)
    for now in (0, 30, 60, 90):
        animation.position(now)
        assert dungeon.player_position == (1, 0)
        assert dungeon.actors[0][0] is None
        assert dungeon.actors[0][1] is not None


def test_next_move_starts_from_previous_destination():
    animation = MoveAnimation(90)
    assert animation.position(0) is None
    assert not animation.is_active(0)
    animation.start((2, 2), (1, 2), 0)
    assert animation.position(60) == pytest.approx((2 - 2 / 3, 2))
    animation.start((1, 2), (1, 1), 90)
    assert animation.position(90) == (1, 2)
    assert animation.position(180) == (1, 1)


@pytest.mark.parametrize('start_height,end_height', [(0, 1), (1, 0)])
def test_camera_moves_smoothly_over_village_half_step(start_height, end_height):
    import pygame
    from game.system.gameplay.dungeon import Dungeon, Player
    from game.system.renderer import DungeonRenderer

    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    world = Dungeon(5, 5)
    world.allow_half_tile_steps = True
    world.set_elevation(1, 2, start_height)
    world.set_elevation(2, 2, end_height)
    world.place(Player(), 1, 2)
    assert world.move_player(1, 0).moved
    renderer = DungeonRenderer(screen)
    renderer.move_animation.duration_ms = 100
    renderer.move_animation.start((1, 2), (2, 2), 0, start_height / 2, end_height / 2)
    heights = []
    for now in (0, 25, 49, 50, 51, 75, 100):
        renderer.draw(world, now, show_hud=False)
        heights.append(renderer.camera_height)
        assert world.player_position == (2, 2)
    assert heights == pytest.approx([start_height / 2 + (end_height - start_height) * t / 200
                                     for t in (0, 25, 49, 50, 51, 75, 100)])


def test_camera_follows_stair_surface_without_changing_slope():
    import pygame
    from game.system.gameplay.dungeon import Dungeon, Player
    from game.system.renderer import DungeonRenderer

    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    world = Dungeon(5, 5)
    world.set_stair_block(2, 2, 0, (1, 0))
    world.place(Player(), 1, 2)
    assert world.move_player(1, 0).moved
    renderer = DungeonRenderer(screen)
    renderer.move_animation.duration_ms = 100
    renderer.move_animation.start((1, 2), (2, 2), 0, 0, 0.5)
    heights = []
    for now in (0, 25, 50, 75, 100):
        renderer.draw(world, now, show_hud=False)
        heights.append(renderer.camera_height)
    assert heights == pytest.approx([0, 0, 0, 0.25, 0.5])


@pytest.mark.parametrize('duration', [0, -1])
def test_invalid_animation_settings(duration):
    with pytest.raises(ValueError):
        MoveAnimation(duration)


@pytest.mark.parametrize('direction', [(1,0),(0,1),(-1,0),(0,-1)])
@pytest.mark.parametrize('height', [0,1,4])
def test_same_height_floor_never_overwrites_player_during_move(monkeypatch, direction, height):
    import pygame
    from game.system.gameplay.dungeon import Dungeon,Player
    from game.system.renderer import DungeonRenderer
    monkeypatch.setenv('SDL_VIDEODRIVER','dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER','dummy')
    pygame.init()
    try:
        dungeon = Dungeon(12,12)
        for y in range(12):
            for x in range(12):
                dungeon.set_elevation(x,y,height*2)
        dungeon.place(Player(),5,5)
        dx,dy = direction
        assert dungeon.move_player(dx,dy).moved
        renderer = DungeonRenderer(pygame.Surface((640,600)))
        renderer.move_animation.start((5,5),(5+dx,5+dy),0,height,height)
        for now in range(0,renderer.move_animation.duration_ms+1):
            renderer.draw(dungeon,now,show_hud=False)
            rect,_,shape = renderer._player_visibility_snapshot(320,300)
            image = renderer.player_sprites.images[renderer.player_sprites.direction]
            full = renderer.player_sprites.rect(320,300)
            solid = [(x,y) for y in range(rect.height) for x in range(rect.width)
                     if image.get_at((rect.x+x-full.x,rect.y+y-full.y)).a == 255]
            assert solid
            assert all(renderer.screen.get_at((rect.x+x,rect.y+y)) ==
                       image.get_at((rect.x+x-full.x,rect.y+y-full.y))
                       for x,y in solid), (direction,height,now)
            assert dungeon.player_position == (5+dx,5+dy)
    finally:
        pygame.quit()

@pytest.mark.parametrize('direction', [(1, 0), (0, 1), (-1, 0), (0, -1)])
@pytest.mark.parametrize('ascending', [True, False])
def test_half_step_keeps_player_and_shadow_visible(monkeypatch, direction, ascending):
    import pygame
    from game.system.gameplay.dungeon import Dungeon, Player
    from game.system.renderer import DungeonRenderer

    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        dungeon = Dungeon(12, 12)
        dungeon.allow_half_tile_steps = True
        dx, dy = direction
        for y in range(12):
            for x in range(12):
                ahead = (x - 5) * dx + (y - 5) * dy > 0
                dungeon.set_elevation(x, y, int(ahead == ascending))
        dungeon.place(Player(), 5, 5)
        assert dungeon.move_player(dx, dy).moved
        renderer = DungeonRenderer(pygame.Surface((640, 600)))
        renderer.move_animation.duration_ms = 100
        renderer.move_animation.start((5, 5), (5 + dx, 5 + dy), 0,
                                      0 if ascending else 0.5, 0.5 if ascending else 0)
        original = renderer._marker_visibility_snapshot
        captured = []

        def snapshot(*args, **kwargs):
            result = original(*args, **kwargs)
            if kwargs.get('include_shadow'):
                captured.append(result)
            return result

        monkeypatch.setattr(renderer, '_marker_visibility_snapshot', snapshot)
        for now in (0, 25, 49, 50, 51, 75, 99, 100):
            captured.clear()
            renderer.draw(dungeon, now, show_hud=False)
            rect, image, mask = captured[0]
            changed = [(x, y) for y in range(rect.height) for x in range(rect.width)
                       if mask.get_at((x, y)).a == 255
                       and renderer.screen.get_at((rect.x + x, rect.y + y)) != image.get_at((x, y))]
            assert not changed, (direction, ascending, now, len(changed))
    finally:
        pygame.quit()
