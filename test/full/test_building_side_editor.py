import pygame

from game.system.configuration import load_settings
from tool.building_builder import BuildingBuilder, BuildingModel


def test_side_mode_repaints_existing_bottom_block_without_moving_wall(tmp_path, monkeypatch):
    texture_root = tmp_path / 'texture'
    texture_root.mkdir()
    for name, color in (('wood.png', 'brown'), ('stone.png', 'gray')):
        image = pygame.Surface((4, 4))
        image.fill(color)
        pygame.image.save(image, texture_root / name)
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', texture_root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', texture_root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        editor = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        editor.model.blocks.clear()
        editor.model.block_heights.clear()
        editor.model.set_block(1, 2, 0, editor.model.wall_geometry_material)
        editor.model.set_block(1, 2, 1, editor.model.wall_geometry_material)
        editor.model.wall_texture = 'wood.png'
        before_roof = editor.model.roof_geometry()
        before_image, _ = editor.painter.render(editor.model)
        editor.action('mode_side')
        editor.action('side_slice_down')
        editor.material = 'texture:stone.png'
        columns, rows = editor.grid_dimensions()
        pos = (editor.grid.x + (2 * 1 + 1) * editor.grid.width // (2 * columns),
               editor.grid.y + (2 * (rows - 1) + 1) * editor.grid.height // (2 * rows))
        editor.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
        editor.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))
        assert editor.model.wall_material_at(1, 2, 0.5, 'south') == 'texture:stone.png'
        assert editor.model.wall_material_at(1, 2, 0.5, 'east') == 'texture:wood.png'
        assert editor.model.wall_material_at(1, 2, 1.5, 'south') == 'texture:wood.png'
        assert editor.model.blocks[1, 2, 0] == editor.model.wall_geometry_material
        assert editor.model.roof_geometry() == before_roof
        after_image, _ = editor.painter.render(editor.model)
        assert pygame.image.tobytes(before_image, 'RGBA') != pygame.image.tobytes(after_image, 'RGBA')
        before = dict(editor.model.blocks)
        editor.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=pos))
        assert editor.model.blocks == before
        clone = BuildingModel.sample(load_settings('building_builder.yml'), editor.all_texture_names)
        clone.load_data(editor.model.to_data())
        assert clone.wall_material_at(1, 2, 0.5, 'south') == 'texture:stone.png'
        assert clone.wall_material_at(1, 2, 0.5, 'east') == 'texture:wood.png'
        assert clone.wall_material_at(1, 2, 1.5, 'south') == 'texture:wood.png'
        assert all('material' not in block for block in editor.model.to_data()['blocks'])
        editor.draw()
    finally:
        pygame.quit()
