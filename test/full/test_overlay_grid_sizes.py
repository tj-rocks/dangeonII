import pygame
import pytest
from PIL import Image

from game.system.configuration import load_settings
from tool.building_builder import BuildingBuilder, BuildingModel


def test_full_tile_overlay_uses_one_image_and_preserves_half_mode(tmp_path, monkeypatch):
    root = tmp_path / 'texture'
    root.mkdir()
    picture = Image.new('RGBA', (16, 16))
    colors = ((240, 20, 20), (20, 240, 20), (20, 20, 240), (240, 240, 20))
    for y in range(16):
        for x in range(16):
            picture.putpixel((x, y), (*colors[(y // 8) * 2 + x // 8], 255))
    picture.save(root / 'pattern.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.blocks.clear()
        app.model.set_block(0, 0, 0, app.model.wall_geometry_material)
        app.model.roof_enabled = False
        app.model.sunlight = {key: 100 for key in app.model.sunlight}
        app.action('mode_overlay')
        app.overlay_surface_index = next(i for i, (name, _) in enumerate(app.OVERLAY_SURFACES)
                                         if name == 'wall_south')
        assert app.grid_dimensions() == (2, 2)
        app.action('overlay_grid_size')
        assert app.grid_dimensions() == (1, 1)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=app.grid.center))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=app.grid.center))
        assert len(app.model.overlays) == 4
        assert set(app.model.overlay_crops.values()) == {(0, 0), (1, 0), (0, 1), (1, 1)}
        saved = app.model.to_data()
        restored = BuildingModel.sample(load_settings('building_builder.yml'), ['pattern.png'])
        restored.load_data(saved)
        assert restored.overlay_crops == app.model.overlay_crops
        image, grid = app.painter.render(restored)
        fx, fy = grid['front_corner']
        tw, th = grid['tile_pixels']
        for index, (x, z) in enumerate(((0.25, 0.75), (0.75, 0.75), (0.25, 0.25), (0.75, 0.25))):
            position = (round(fx + (x-1)*tw/2), round(fy + (x+1-2*restored.size)*th/2-z*th))
            assert image.get_at(position)[:3] == colors[index]
        app.draw()
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=app.grid.center))
        assert not app.model.overlays and not app.model.overlay_crops
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=app.grid.center))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=app.grid.center))
        app.action('overlay_grid_size')
        assert app.grid_dimensions() == (2, 2)
        app.model.erase_overlay('wall_south', (0, 0))
        assert len(app.model.overlays) == 3 and len(app.model.overlay_crops) == 3
    finally:
        pygame.quit()


@pytest.mark.parametrize('surface', ['wall_east', 'roof_left', 'roof_right', 'gable'])
def test_full_tile_overlay_renders_on_each_surface(tmp_path, monkeypatch, surface):
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (16, 16), (200, 50, 100, 255)).save(root / 'pattern.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['pattern.png'])
    bounds = model.overlay_bounds(surface)
    x = (bounds[0] // 2) // 2 if surface == 'gable' else 0
    model.paint_overlay_line(surface, (x, 0), (x, 0), 'pattern.png', cell_size=2)
    assert model.overlays and model.overlay_crops
    restored = BuildingModel.sample(settings, ['pattern.png'])
    restored.load_data(model.to_data())
    config = load_settings('renderer.yml')
    from tool.building_builder import BuildingPainter
    image, _ = BuildingPainter(settings, config['tile_width'], config['tile_height']).render(restored)
    assert image.get_bounding_rect().width > 0
