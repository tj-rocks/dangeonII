from unittest.mock import patch

import pygame
from PIL import Image

from game.system.configuration import load_settings
from game.system.texture_sprite import editor_texture_paths
from tool.building_builder import BuildingModel, BuildingPainter


def test_exterior_folder_images_use_wall_projection_and_roundtrip(tmp_path, monkeypatch):
    name = 'village/building/exterior/awning.png'
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    Image.new('RGBA', (8, 8), (240, 20, 30, 255)).save(path)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', tmp_path)
    assert path in editor_texture_paths(tmp_path, 'building')
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, [name])
    model.blocks.clear()
    model.roof_enabled = False
    model.set_block(1, 1, 0, model.wall_geometry_material)
    model.place_exterior('wall_south', (0, 0), (1, 1), name)
    restored = BuildingModel.sample(settings, [name])
    restored.load_data(model.to_data())
    pygame.init()
    painter = BuildingPainter(settings, 64, 32)
    with patch.object(painter.textures, 'draw', wraps=painter.textures.draw) as draw:
        painter.render(restored)
    assert any(call.args[2] == name and call.args[1] == 'fixed_wall' for call in draw.call_args_list)
    assert restored.exteriors == model.exteriors
