import pygame
import pytest
from PIL import Image

from game.system.configuration import load_settings
from tool.building_builder import BuildingModel, BuildingPainter


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('width,offset', [(3, 0), (5, 1)])
def test_odd_width_roof_projects_center_tile_using_each_side_plane(tmp_path, monkeypatch, axis, width, offset):
    Image.new('RGBA', (8, 8), (100, 150, 200, 255)).save(tmp_path / 'roof.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', tmp_path)
    pygame.init()
    pygame.display.set_mode((640, 480))
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['roof.png'])
    model.resize(8)
    model.blocks.clear()
    for y in range(offset, offset + width):
        for x in range(offset, offset + width):
            model.set_block(x, y, 0, model.wall_geometry_material)
    model.roof_axis = axis
    model.roof_texture = 'roof.png'
    model.sunlight = {name: 100 for name in model.sunlight}
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    calls = []
    original = painter.textures.draw

    def capture(target, kind, name, points, **kwargs):
        if name == 'roof.png':
            calls.append((tuple(points), kwargs.get('outline')))
        return original(target, kind, name, points, **kwargs)

    monkeypatch.setattr(painter.textures, 'draw', capture)
    _, grid = painter.render(model)
    center = offset + width / 2
    tile = offset + width // 2
    fx, fy = grid['front_corner']
    peak = 1 + model.roof_rise + model.roof_thickness
    def point(x, y, z):
        return (round(fx + (x-y) * config['tile_width'] / 2),
                round(fy + (x+y-2*model.size) * config['tile_height'] / 2 - z * config['tile_height']))
    def projected(slope):
        result = []
        for x, y in ((tile, tile), (tile+1, tile), (tile+1, tile+1), (tile, tile+1)):
            cross = x if axis == 'y' else y
            z = peak + slope * model.roof_rise * (cross - center) / (width / 2)
            result.append(point(x, y, z))
        return tuple(result)
    # 棟をまたぐ1マスは、左右それぞれの平面を延長した参照画像を使う。
    references = {points for points, outline in calls if outline is not None}
    assert projected(1) in references
    assert projected(-1) in references
