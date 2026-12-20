import pygame
import pytest
from PIL import Image

from game.system.configuration import load_settings
from tool.building_builder import BuildingBuilder, BuildingModel, BuildingPainter


def test_unified_overlay_pastes_rectangles_in_both_modes(tmp_path, monkeypatch):
    root = tmp_path / 'textures'
    root.mkdir()
    Image.new('RGBA', (8, 8), (240, 20, 20, 255)).save(root / 'sample.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.blocks.clear()
        app.model.set_block(0, 0, 0, app.model.wall_geometry_material)
        app.model.roof_enabled = False
        app.action('mode_overlay')
        assert 'mode_exterior' not in {action for _, _, action in app.buttons}
        assert not app.exterior_mode
        start = (app.grid.left + 20, app.grid.top + 20)
        end = (app.grid.right - 20, app.grid.bottom - 20)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end))
        assert len(app.model.overlays) == 4
        app.action('overlay_paste_mode')
        assert app.exterior_mode
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=end))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=start))
        assert len(app.model.exteriors) == 1 and len(app.model.overlays) == 4
        restored = BuildingModel.sample(app.settings, app.all_texture_names)
        restored.load_data(app.model.to_data())
        assert restored.exteriors == app.model.exteriors and restored.overlays == app.model.overlays
        app.draw()
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=start))
        assert not app.model.exteriors and len(app.model.overlays) == 4
        app.action('overlay_paste_mode')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=start))
        assert len(app.model.overlays) == 3
        app.action('overlay_grid_size')
        app.action('overlay_paste_mode')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=app.grid.center))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=app.grid.center))
        assert len(app.model.exteriors) == 1
        assert (app.model.exteriors[0].u0, app.model.exteriors[0].v0,
                app.model.exteriors[0].u1, app.model.exteriors[0].v1) == (0, 0, 1, 1)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=app.grid.center))
        assert not app.model.exteriors
    finally:
        pygame.quit()


@pytest.mark.parametrize('surface', ['roof_left', 'roof_right'])
def test_single_image_can_be_saved_and_rendered_on_roof(tmp_path, monkeypatch, surface):
    root = tmp_path / 'textures'
    root.mkdir()
    Image.new('RGBA', (16, 16), (250, 0, 250, 255)).save(root / 'sample.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['sample.png'])
    model.sunlight = {name: 100 for name in model.sunlight}
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    before, _ = painter.render(model)
    start = (0, 6) if surface == 'roof_left' else (0, 0)
    model.place_exterior(surface, start, (start[0] + 1, start[1] + 1), 'sample.png')
    restored = BuildingModel.sample(settings, ['sample.png'])
    restored.load_data(model.to_data())
    after, _ = painter.render(restored)
    assert restored.exteriors == model.exteriors
    assert pygame.image.tobytes(before, 'RGBA') != pygame.image.tobytes(after, 'RGBA')
    assert any(after.get_at((x, y))[:3] == (250, 0, 250)
               for y in range(after.get_height()) for x in range(after.get_width()))


def test_single_image_is_clipped_to_each_visible_l_roof_section(tmp_path, monkeypatch):
    root = tmp_path / 'textures'
    root.mkdir()
    Image.new('RGBA', (16, 16), (250, 0, 250, 255)).save(root / 'sample.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['sample.png'])
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                model.set_block(x, y, 0, model.wall_geometry_material)
    model.sunlight = {name: 100 for name in model.sunlight}
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    painter.render(model)
    visible = []
    for surface, _ in model.overlay_faces():
        if not surface.startswith('roof_section_'):
            continue
        code = painter.face_ids.index(surface) + 1
        if any(painter.face_pick.get_at((x, y)).r == code
               for y in range(painter.face_pick.get_height()) for x in range(painter.face_pick.get_width())):
            visible.append(surface)
    assert visible
    for surface in visible:
        model.exteriors.clear()
        width, height = model.overlay_bounds(surface)
        model.place_exterior(surface, (0, 0), (width-1, height-1), 'sample.png')
        restored = BuildingModel.sample(settings, ['sample.png'])
        restored.load_data(model.to_data())
        image, _ = painter.render(restored)
        assert any(image.get_at((x, y))[:3] == (250, 0, 250)
                   for y in range(image.get_height()) for x in range(image.get_width()))
