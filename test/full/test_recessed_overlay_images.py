import pytest
from PIL import Image

from game.system.configuration import load_settings
from tool.building_builder import BuildingModel, BuildingPainter


@pytest.mark.parametrize('surface,direction', [('wall_south', 1), ('wall_east', -1)])
@pytest.mark.parametrize('depth', [0.25, 0.5, 0.75])
def test_single_image_tracks_wall_recess_and_restores(tmp_path, monkeypatch, surface, direction, depth):
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (16, 16), (250, 0, 200, 255)).save(root / 'image.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['image.png'])
    cell = (1, 4)
    model.place_exterior(surface, cell, cell, 'image.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])

    def bounds(world):
        _, overlay, _ = painter.render(world, separate_layers=True)
        points = [(x, y) for y in range(overlay.get_height()) for x in range(overlay.get_width())
                  if overlay.get_at((x, y))[:3] == (250, 0, 200) and overlay.get_at((x, y)).a]
        assert points
        return (min(x for x, _ in points), min(y for _, y in points),
                max(x for x, _ in points), max(y for _, y in points))

    before = bounds(model)
    model.set_recess_area(surface, cell, cell, depth=depth)
    after = bounds(model)
    shift = (direction * round(32 * depth), -round(16 * depth))
    assert (after[0]-before[0], after[1]-before[1]) == shift
    assert (after[2]-before[2], after[3]-before[3]) == shift
    restored = BuildingModel.sample(settings, ['image.png'])
    restored.load_data(model.to_data())
    assert bounds(restored) == after
    restored.set_recess_area(surface, cell, cell, False)
    assert bounds(restored) == before


def test_recess_depth_for_segmented_outer_wall_uses_original_wall_key():
    model = BuildingModel.sample(load_settings('building_builder.yml'))
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                model.set_block(x, y, 0, model.wall_geometry_material)
    model.set_recess_area('wall_south', (0, 1), (0, 1), depth=0.5)
    _, u, v = model.overlay_cell_key('wall_south', (0, 1))
    assert model.recess_at('wall_south_6', u, v) == 0.5
    assert model.recess_at('wall_south_3', u, v) == 0


@pytest.mark.parametrize('surface,direction', [('wall_south', 1), ('wall_east', -1)])
def test_partially_recessed_image_keeps_the_remaining_image_in_place(tmp_path, monkeypatch, surface, direction):
    root = tmp_path / 'texture'
    root.mkdir()
    image = Image.new('RGBA', (16, 8), (0, 240, 220, 255))
    for x in range(8):
        for y in range(8):
            image.putpixel((x, y), (240, 0, 220, 255))
    image.save(root / 'image.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['image.png'])
    model.place_exterior(surface, (1, 4), (2, 4), 'image.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])

    def bounds(color):
        _, overlay, _ = painter.render(model, separate_layers=True)
        points = [(x, y) for y in range(overlay.get_height()) for x in range(overlay.get_width())
                  if overlay.get_at((x, y))[:3] == color and overlay.get_at((x, y)).a]
        return min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points)

    stationary = bounds((240, 0, 220))
    moving = bounds((0, 240, 220))
    model.set_recess_area(surface, (2, 4), (2, 4), depth=0.5)
    assert bounds((240, 0, 220)) == stationary
    after = bounds((0, 240, 220))
    assert after[1] - moving[1] == -8
    assert (after[2] - moving[2] if direction == 1 else after[0] - moving[0]) == direction * 16


@pytest.mark.parametrize('axis,direction', [('y', 1), ('x', -1)])
def test_single_image_tracks_gable_recess(tmp_path, monkeypatch, axis, direction):
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (16, 16), (250, 0, 200, 255)).save(root / 'image.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['image.png'])
    model.roof_axis = axis
    width, height = model.overlay_bounds('gable')
    cell = (width // 2 - 1, height - 2)
    model.place_exterior('gable', cell, cell, 'image.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])

    def bounds():
        _, overlay, _ = painter.render(model, separate_layers=True)
        points = [(x, y) for y in range(overlay.get_height()) for x in range(overlay.get_width())
                  if overlay.get_at((x, y))[:3] == (250, 0, 200) and overlay.get_at((x, y)).a]
        assert points
        return min(x for x, _ in points), min(y for _, y in points)

    before = bounds()
    model.set_recess_area('gable', cell, cell, depth=0.5)
    after = bounds()
    assert (after[0]-before[0], after[1]-before[1]) == (direction * 16, -8)
