import pygame
import pytest

from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Dungeon
from game.system.gameplay.dungeon.dungeon import Building
from game.system.renderer import DungeonRenderer
from game.system.texture_sprite import load_building_grid


def test_roofless_wall_top_has_no_internal_grid_lines():
    pygame.init()
    config = load_settings('renderer.yml')
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, [])
    model.blocks.clear()
    model.block_heights.clear()
    model.roof_enabled = False
    model.wall_texture = None
    for x in (1, 2):
        for y in (1, 2):
            model.set_block(x, y, 0, model.wall_geometry_material)
    image, grid = BuildingPainter(settings, config['tile_width'], config['tile_height']).render(model)
    fx, fy = grid['front_corner']
    def project(x, y):
        return (round(fx + (x - y - model.size + model.depth) * config['tile_width'] / 2),
                round(fy + (x + y - model.size - model.depth) * config['tile_height'] / 2
                      - config['tile_height']))
    interior = image.get_at(project(2, 1.5))
    exterior = image.get_at(project(1.5, 1))
    assert interior.a and interior[:3] != tuple(settings['outline'])
    assert exterior[:3] == tuple(settings['outline'])


def test_wall_top_side_and_floor_rotations_are_independent_and_saved(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    texture = Image.new('RGBA', (8, 8), (40, 80, 120, 255))
    for x in range(3):
        for y in range(2):
            texture.putpixel((x, y), (240, 30, 40, 255))
    texture.save(texture_folder(root) / 'asymmetric.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.texture_refresh_at = float('inf')
        app.model.roof_enabled = False
        app.model.wall_texture = app.model.floor_texture = COMMON + 'asymmetric.png'
        baseline = pygame.image.tobytes(app.painter.render(app.model)[0], 'RGBA')
        for action, key in (('wall_texture_rotate', 'wall_texture_rotation'),
                            ('wall_top_texture_rotate', 'wall_top_texture_rotation'),
                            ('floor_texture_rotate', 'floor_texture_rotation')):
            app.action(action)
            assert getattr(app.model, key) == 90
            result = pygame.image.tobytes(app.painter.render(app.model)[0], 'RGBA')
            assert result != baseline
            baseline = result
        clone = BuildingModel.sample(app.settings, app.all_texture_names)
        data = app.model.to_data()
        clone.load_data(data)
        assert (clone.wall_texture_rotation, clone.wall_top_texture_rotation, clone.floor_texture_rotation) == (90, 90, 90)
        assert pygame.image.tobytes(app.painter.render(clone)[0], 'RGBA') == baseline
        for key in ('wall_texture_rotation', 'wall_top_texture_rotation', 'floor_texture_rotation'):
            del data[key]
        clone.load_data(data)
        assert (clone.wall_texture_rotation, clone.wall_top_texture_rotation, clone.floor_texture_rotation) == (0, 0, 0)
    finally:
        pygame.quit()
from tool.building_builder import BuildingBuilder, BuildingModel, BuildingPainter

COMMON = 'village/common/'  # 建築エディタが一覧にする共通素材の相対パス接頭辞


def texture_folder(root, *parts):
    """実際の素材配置と同じ village/common/ （または指定フォルダ）を一時ルートの下に作る。"""
    folder = root.joinpath('village', *(parts or ('common',)))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture(autouse=True)
def isolate_builder_projects(tmp_path, monkeypatch):
    """テストの起動・保存は利用者の建築セッションに触れない。"""
    monkeypatch.setattr('tool.building_builder.PROJECT', tmp_path / 'project.yml')
    monkeypatch.setattr('tool.building_builder.PROJECTS_DIR', tmp_path / 'projects')


def test_blocks_roof_and_project_roundtrip():
    settings = load_settings('building_builder.yml')
    building = BuildingModel.sample(settings)
    assert building.blocks
    assert building.roof_geometry() is not None
    building.set_block(1, 1, 0, 'stone')
    building.set_block(1, 1, 0, None)
    assert (1, 1, 0) not in building.blocks
    clone = BuildingModel.sample(settings)
    clone.load_data(building.to_data())
    assert clone.to_data() == building.to_data()
    building.roof_enabled = False
    assert building.roof_geometry() is None
    assert not building.resize(1)


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_chimney_selection_height_and_project_roundtrip(tmp_path, monkeypatch, axis):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (241, 13, 197, 255)).save(root / 'chimney.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['chimney.png'])
    assert model.resize(16)
    model.roof_axis = axis
    original = dict(model.blocks)
    model.place_chimney((1, 1), (2, 2), 'chimney.png')
    assert model.blocks == original and model.chimneys[0]['height'] == 1
    model.chimneys[0]['height'] = 2
    clone = BuildingModel.sample(settings, ['chimney.png'])
    clone.load_data(model.to_data())
    assert clone.chimneys == model.chimneys
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, _ = painter.render(clone)
    assert any(image.get_at((x,y))[:3] == (241,13,197)
               for y in range(image.get_height()) for x in range(image.get_width()))
    no_roof = clone.to_data()
    no_roof['roof_enabled'] = False
    clone.load_data(no_roof)
    assert clone.chimneys == model.chimneys


def test_chimney_editor_select_adjust_and_remove(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), 'red').save(texture_folder(root) / 'chimney.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        overlay = next(rect for rect, _, action in app.buttons if action == 'mode_overlay')
        chimney = next(rect for rect, _, action in app.buttons if action == 'mode_chimney')
        assert chimney.y == overlay.y and 0 <= chimney.left-overlay.right <= 10
        app.action('mode_chimney')
        pos = (app.grid.x + app.grid.width*3//8, app.grid.y + app.grid.height*3//8)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))
        assert len(app.model.chimneys) == 1
        app.action('chimney_height_up')
        assert app.model.chimneys[0]['height'] == 1.5
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=pos))
        assert not app.model.chimneys
        app.draw()
    finally:
        pygame.quit()


def test_chimney_area_selection_adjusts_all_intersecting_chimneys(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), 'red').save(texture_folder(root) / 'chimney.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.action('mode_chimney')
        app.model.place_chimney((0, 0), (0, 0), COMMON + 'chimney.png')
        app.model.place_chimney((1, 0), (2, 0), COMMON + 'chimney.png')
        app.model.place_chimney((3, 3), (3, 3), COMMON + 'chimney.png')
        app.model.chimneys[1]['height'] = 1.5
        def cell(x, y):
            return (app.grid.x+(2*x+1)*app.grid.width//(2*app.model.size),
                    app.grid.y+(2*y+1)*app.grid.height//(2*app.model.size))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=cell(0, 0)))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=cell(2, 0)))
        assert app.selected_chimneys == [0, 1] and len(app.model.chimneys) == 3
        app.action('chimney_height_up')
        assert [item['height'] for item in app.model.chimneys] == [1.5, 2.0, 1.0]
        app.action('chimney_height_down')
        assert [item['height'] for item in app.model.chimneys] == [1.0, 1.5, 1.0]
        clone = BuildingModel.sample(app.settings, [COMMON + 'chimney.png'])
        clone.load_data(app.model.to_data())
        assert clone.chimneys == app.model.chimneys
        app.draw()
    finally:
        pygame.quit()


@pytest.mark.parametrize('flip_x,flip_y', [(False, False), (True, False), (False, True), (True, True)])
def test_l_shaped_walls_create_intersecting_roof_sections(flip_x, flip_y):
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    assert model.resize(8)
    model.blocks.clear()
    occupied = set()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                px, py = (5-x if flip_x else x), (5-y if flip_y else y)
                occupied.add((px, py))
                model.set_block(px, py, 0, 'brick')
                model.set_block(px, py, 1, 'brick')
    sections = model.l_roof_sections()
    assert len(sections) == 2
    covered = {(x, y) for x0, y0, x1, y1 in sections for y in range(y0, y1) for x in range(x0, x1)}
    assert covered == occupied
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    before = dict(model.blocks)
    image, grid = painter.render(model)
    assert painter.roof_hit.count() > 0 and image.get_bounding_rect().width > 0
    assert model.blocks == before
    clone = BuildingModel.sample(settings)
    clone.load_data(model.to_data())
    assert clone.l_roof_sections() == sections


def test_l_roof_valley_is_continuous_and_roof_material_is_drawn(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (40, 160, 220, 255)).save(root / 'roof.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['roof.png'])
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                for z in range(3):
                    model.set_block(x, y, z, 'brick')
    model.roof_texture = 'roof.png'
    sections = model.l_roof_sections()
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    fx, fy = grid['front_corner']
    for t in (0.5, 1, 1.5, 2, 2.5):
        height, _ = model.l_roof_height(t, t, sections)
        point = (fx, round(fy+(2*t-2*model.size)*config['tile_height']/2
                           -(height+model.roof_thickness)*config['tile_height']))
        assert painter.roof_hit.get_at(point)
    colors = {image.get_at((x,y))[:3] for y in range(image.get_height()) for x in range(image.get_width())
              if image.get_at((x,y)).a}
    assert (44, 176, 242) in colors or (30, 120, 165) in colors


def test_l_roof_draws_both_gables_and_one_straight_valley(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 200, 255)).save(root / 'gable.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['gable.png'])
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                for z in range(3):
                    model.set_block(x, y, z, 'brick')
    model.gable_texture = 'gable.png'
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    fx, fy = grid['front_corner']
    def point(x, y, z):
        return (round(fx+(x-y)*config['tile_width']/2),
                round(fy+(x+y-2*model.size)*config['tile_height']/2-z*config['tile_height']))
    for x,y in ((1.5,6),(6,1.5)):
        assert image.get_at(point(x,y,4))[:3] == (250,0,200)
    for t in (1.75,2,2.25,2.5,2.75):
        z = model.l_roof_height(t,t,model.l_roof_sections(),model.roof_overhang)[0]+model.roof_thickness
        assert image.get_at(point(t,t,z))[:3] == tuple(settings['outline'])


def test_l_roof_removes_the_two_rear_triangles():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                for z in range(3):
                    model.set_block(x, y, z, 'brick')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    peak_y = round(grid['front_corner'][1] + (3-2*model.size)*config['tile_height']/2
                   -(3+model.roof_rise+model.roof_thickness)*config['tile_height'])
    assert not any(painter.roof_hit.get_at((x,y)) for y in range(peak_y) for x in range(image.get_width()))
    assert painter.roof_hit.count() > 0


@pytest.mark.parametrize('flip_x,flip_y', [(False,False), (True,False), (False,True), (True,True)])
def test_l_roof_exposes_textured_gable_from_each_corner(tmp_path, monkeypatch, flip_x, flip_y):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8,8), (250,0,200,255)).save(root/'gable.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['gable.png'])
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                px, py = (5-x if flip_x else x), (5-y if flip_y else y)
                for z in range(3):
                    model.set_block(px, py, z, 'brick')
    model.gable_texture = 'gable.png'
    config = load_settings('renderer.yml')
    image, _ = BuildingPainter(settings, config['tile_width'], config['tile_height']).render(model)
    assert any(image.get_at((x,y))[:3] == (250,0,200)
               for y in range(image.get_height()) for x in range(image.get_width()))




@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('rise', [1, 3, 6])
def test_chimney_meets_sloped_roof_without_drawing_below_it(tmp_path, monkeypatch, axis, rise):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 250, 255)).save(root / 'chimney.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['chimney.png'])
    model.roof_axis, model.roof_rise = axis, rise
    cell = (0, 1) if axis == 'y' else (1, 0)
    model.place_chimney(cell, cell, 'chimney.png')
    config = load_settings('renderer.yml')
    image, grid = BuildingPainter(settings, config['tile_width'], config['tile_height']).render(model)
    fx, fy = grid['front_corner']
    for t in (0.25, 0.5, 0.75):
        x, y = (t, 2) if axis == 'y' else (2, t)
        roof_z = settings['initial_wall_height'] + rise + model.roof_thickness - rise*abs(t-2)/2
        def pixel(z):
            return (round(fx + (x-y)*config['tile_width']/2),
                    round(fy + (x+y-2*model.size)*config['tile_height']/2 - z*config['tile_height']))
        assert image.get_at(pixel(roof_z+0.2))[:3] == (250, 0, 250)
        assert image.get_at(pixel(roof_z-0.3))[:3] != (250, 0, 250)


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('last', [(1, 1), (2, 2)])
def test_chimney_cap_has_opening_and_is_exported(tmp_path, monkeypatch, axis, last):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (180, 130, 80, 255)).save(root / 'stone.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['stone.png'])
    model.roof_axis = axis
    model.place_chimney((1, 1), last, 'stone.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    top = (settings['initial_wall_height'] + model.roof_rise + model.roof_thickness
           + model.chimneys[0]['height'] + settings['chimney_cap']['thickness_tiles'])
    x, y = (1 + last[0] + 1)/2, (1 + last[1] + 1)/2
    fx, fy = grid['front_corner']
    pos = (round(fx+(x-y)*config['tile_width']/2),
           round(fy+(x+y-2*model.size)*config['tile_height']/2-top*config['tile_height']))
    assert image.get_at(pos)[:3] == tuple(settings['chimney_cap']['hole_color'])
    output = tmp_path / 'house.png'
    painter.export(model, output)
    assert Image.open(output).getpixel(pos)[:3] == tuple(settings['chimney_cap']['hole_color'])


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_adjacent_chimney_blocks_form_one_cap_and_one_opening(tmp_path, monkeypatch, axis):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (180, 130, 80, 255)).save(root / 'stone.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    separate = BuildingModel.sample(settings, ['stone.png'])
    separate.roof_axis = axis
    for cell in ((1, 1), (2, 1), (1, 2), (2, 2)):
        separate.place_chimney(cell, cell, 'stone.png')
    combined = BuildingModel.sample(settings, ['stone.png'])
    combined.roof_axis = axis
    combined.place_chimney((1, 1), (2, 2), 'stone.png')
    assert len(separate.chimneys) == 4
    assert separate.chimney_rectangles() == combined.chimney_rectangles()
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    first, grid = painter.render(separate)
    second, _ = painter.render(combined)
    assert pygame.image.tobytes(first, 'RGBA') == pygame.image.tobytes(second, 'RGBA')
    top = (settings['initial_wall_height'] + separate.roof_rise + separate.roof_thickness
           + separate.chimneys[0]['height'] + settings['chimney_cap']['thickness_tiles'])
    fx, fy = grid['front_corner']
    pos = (fx, round(fy+(4-2*separate.size)*config['tile_height']/2-top*config['tile_height']))
    assert first.get_at(pos)[:3] == tuple(settings['chimney_cap']['hole_color'])
    restored = BuildingModel.sample(settings, ['stone.png'])
    restored.load_data(separate.to_data())
    assert len(restored.chimneys) == 4 and len(restored.chimney_rectangles()) == 1
    restored.chimneys[0]['height'] = 1.5
    assert len(restored.chimney_rectangles()) > 1


def test_clicks_stack_different_materials_and_remove_one_level():
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 690)))
        app.model.blocks.clear()
        x = app.grid.x + app.grid.width // (app.model.size * 2)
        y = app.grid.y + app.grid.height // (app.model.size * 2)
        def click_left():
            app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(x, y)))
            app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(x, y)))
        app.material = 'stone'
        click_left()
        assert app.model.top_block(0, 0) == (0, 'stone')
        app.material = 'wood'
        click_left()
        assert app.model.blocks[0, 0, 0] == 'stone'
        assert app.model.top_block(0, 0) == (1, 'stone')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(x, y)))
        assert app.model.top_block(0, 0) == (0, 'stone')
        restored = BuildingModel.sample(app.settings, app.all_texture_names)
        restored.load_data(app.model.to_data())
        assert restored.blocks == app.model.blocks
    finally:
        pygame.quit()


def test_global_wall_height_keeps_existing_openings_and_roundtrips():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    door = (model.size//2, model.size-1)
    assert (door[0],door[1],0) not in model.blocks
    model.set_wall_height(5)
    assert all(model.top_block(x,y)[0] == 4 for x,y in {(x,y) for x,y,_ in model.blocks})
    assert (door[0],door[1],0) not in model.blocks
    assert (door[0],door[1],1) not in model.blocks
    clone = BuildingModel.sample(settings)
    clone.load_data(model.to_data())
    assert clone.wall_height == 5 and clone.blocks == model.blocks
    clone.set_wall_height(2)
    assert all(z < 2 for _,_,z in clone.blocks)


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_roof_overhang_and_fascia_are_drawn(axis):
    settings = load_settings('building_builder.yml')
    assert settings['roof']['overhang_tiles'] == 0.25
    assert settings['roof']['thickness_tiles'] == 0.5
    assert settings['roof']['underside'] == [45, 45, 45]
    model = BuildingModel.sample(settings)
    model.roof_axis = axis
    pygame.init()
    try:
        render = load_settings('renderer.yml')
        painter = BuildingPainter(settings, render['tile_width'], render['tile_height'])
        image, grid = painter.render(model)
        assert grid['canvas'][0] > model.size * render['tile_width']
        fascia = tuple(settings['roof']['fascia'])
        assert any(image.get_at((x, y))[:3] == fascia and image.get_at((x, y)).a
                   for x in range(image.get_width()) for y in range(image.get_height()))
        underside = tuple(settings['roof']['underside'])
        assert any(image.get_at((x, y))[:3] == underside and image.get_at((x, y)).a
                   for x in range(image.get_width()) for y in range(image.get_height()))
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis,wall', [('y', 'wall_south'), ('x', 'wall_east')])
def test_long_eaves_do_not_cover_wall_pillar(tmp_path, monkeypatch, axis, wall):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 250, 255)).save(root / 'pillar.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['pillar.png'])
    model.roof_axis, model.roof_overhang = axis, 1
    model.paint_overlay_line(wall, (0, 0), (0, 5), 'pillar.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    x, y = (0.25, model.size) if wall == 'wall_south' else (model.size, 0.25)
    z = settings['initial_wall_height'] - 0.25
    fx, fy = grid['front_corner']
    pixel = (round(fx + (x-y)*config['tile_width']/2),
             round(fy + (x+y-2*model.size)*config['tile_height']/2 - z*config['tile_height']))
    expected = 250
    assert image.get_at(pixel)[:3] == (expected, 0, expected)


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('rise', [1, 3, 6])
def test_gable_fills_up_to_roof_peak(axis, rise):
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.sunlight = {key: 100 for key in model.sunlight}
    model.roof_axis, model.roof_rise = axis, rise
    render = load_settings('renderer.yml')
    painter = BuildingPainter(settings, render['tile_width'], render['tile_height'])
    image, grid = painter.render(model)
    x0, y0, x1, y1, base = model.roof_geometry()
    x, y = (x1, (y0 + y1) / 2) if axis == 'x' else ((x0 + x1) / 2, y1)
    px = round(grid['front_corner'][0] + (x-y) * render['tile_width']/2)
    py = round(grid['front_corner'][1] + (x+y-2*model.size)*render['tile_height']/2
               - (base + rise*0.6)*render['tile_height'])
    assert image.get_at((px, py))[:3] == tuple(settings['roof']['gable'])


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('rise', [4, 6])
def test_gable_does_not_draw_a_second_diagonal_beside_roof_edge(axis, rise):
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.sunlight = {key: 100 for key in model.sunlight}
    model.roof_axis, model.roof_rise = axis, rise
    render = load_settings('renderer.yml')
    painter = BuildingPainter(settings, render['tile_width'], render['tile_height'])
    image, grid = painter.render(model)
    x0, y0, x1, y1, base = model.roof_geometry()
    x, y = (x1, y0 + (y1-y0)/4) if axis == 'x' else (x0 + (x1-x0)/4, y1)
    px = round(grid['front_corner'][0] + (x-y)*render['tile_width']/2)
    py = round(grid['front_corner'][1] + (x+y-2*model.size)*render['tile_height']/2
               - (base + rise/2)*render['tile_height'])
    assert image.get_at((px, py))[:3] == tuple(settings['roof']['gable'])


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_exported_building_can_be_placed_in_village(tmp_path, monkeypatch, axis):
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.roof_axis = axis
    pygame.init()
    try:
        screen = pygame.display.set_mode((640, 480))
        render = load_settings('renderer.yml')
        painter = BuildingPainter(settings, render['tile_width'], render['tile_height'])
        output = tmp_path / 'built.png'
        painter.export(model, output)
        grid = load_building_grid(output)
        assert grid['footprint_tiles'] == model.size
        image = pygame.image.load(output)
        assert image.get_at((0, 0)).a == 0
        assert pygame.mask.from_surface(image).count() > 0
        monkeypatch.setattr('game.system.renderer.BUILDING_ROOT', tmp_path)
        renderer = DungeonRenderer(screen)
        world = Dungeon(12, 12)
        building = Building(output.name, (1, 1), (model.size, model.size), (1, 1), (0.5, 1), 1)
        _, _, aligned = renderer._building_pose(world, building)
        assert aligned
        assert renderer._building_grids[output.name] == grid
    finally:
        pygame.quit()


def test_texture_folder_materials_are_used_and_persist(tmp_path, monkeypatch):
    from PIL import Image

    texture_root = tmp_path / 'texture'
    wall_dir = texture_folder(texture_root, 'common', 'wall')
    texture_path = wall_dir / 'pattern.png'
    Image.new('RGBA', (8, 8), (255, 0, 254, 255)).save(texture_path)
    Image.new('RGBA', (8, 8), (10, 20, 30, 255)).save(wall_dir / 'second.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', texture_root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', texture_root)
    pygame.init()
    try:
        screen = pygame.display.set_mode((1100, 750))
        app = BuildingBuilder(screen)
        app.model.sunlight = {key: 100 for key in app.model.sunlight}
        assert app.texture_names == [COMMON + 'wall/pattern.png', COMMON + 'wall/second.png']
        assert app.material == 'texture:' + COMMON + 'wall/pattern.png'
        app.action('texture_next')
        assert app.material == 'texture:' + COMMON + 'wall/second.png'
        app.action('texture_fascia')
        assert app.model.fascia_texture == COMMON + 'wall/second.png'
        app.action('texture_prev')
        app.model.add_block_on_top(0, 0, app.material)
        app.draw()
        rect, mask = app.preview_rect, app.painter.roof_hit
        width, height = app.preview_original_size
        roof_point = next((x, y) for y in range(rect.top, rect.bottom)
                          for x in range(rect.left, rect.right)
                          if mask.get_at(((x-rect.x)*width//rect.width,
                                          (y-rect.y)*height//rect.height)))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=roof_point))
        data = app.model.to_data()
        restored = BuildingModel.sample(app.settings, app.texture_names)
        restored.load_data(data)
        assert restored.roof_texture == COMMON + 'wall/pattern.png'
        assert restored.fascia_texture == COMMON + 'wall/second.png'
        assert restored.top_block(0, 0)[1] == app.settings['wall_geometry_material']
        image, _ = app.painter.render(restored)
        assert any(image.get_at((x, y))[:3] == (255, 0, 254)
                   for y in range(image.get_height()) for x in range(image.get_width()))
        output = tmp_path / 'house.png'
        app.painter.export(restored, output)
        assert pygame.image.load(output).get_size() == image.get_size()
    finally:
        pygame.quit()


def test_drag_selects_range_and_deletes_every_height():
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 750)))
        app.model.blocks.clear()
        app.material = 'stone'
        before = dict(app.model.blocks)
        start = (app.grid.left + 10, app.grid.top + 10)
        end = (app.grid.left + 210, app.grid.top + 210)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEMOTION, pos=end, rel=(200, 200), buttons=(1, 0, 0)))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end))
        assert app.selection == ((0, 0), (2, 2))
        assert app.model.blocks == before
        app.event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1))
        assert all(app.model.top_block(x,y) == (0, 'stone') for x in range(3) for y in range(3))
        assert app.selection == ((0, 0), (2, 2))
        app.material = 'wood'
        app.event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1))
        assert all(app.model.top_block(x,y) == (1, 'stone') for x in range(3) for y in range(3))
        app.event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-1))
        assert all(app.model.top_block(x,y) == (0, 'stone') for x in range(3) for y in range(3))
        adjusted = dict(app.model.blocks)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=start))
        assert app.selection is None
        assert app.model.blocks == adjusted
        app.event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1))
        assert app.model.blocks == adjusted
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end))
        delete_button = next(rect for rect, _, action in app.buttons if action == 'clear_selection')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=delete_button.center))
        assert app.selection is None
        assert all(not (x <= 2 and y <= 2) for x, y, _ in app.model.blocks)
        assert all(app.model.blocks[pos] == material for pos, material in before.items()
                   if pos[0] > 2 or pos[1] > 2)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1,
                                     pos=(app.grid.right - 1, app.grid.bottom - 1)))
        app.action('clear_selection')
        assert not app.model.blocks
    finally:
        pygame.quit()


@pytest.mark.parametrize('button', [1, 2, 3])
def test_click_dismisses_selection_without_changing_blocks(button):
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 750)))
        app.selection = ((0, 0), (1, 1))
        before = dict(app.model.blocks)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button,
                                     pos=(app.grid.left + 10, app.grid.top + 10)))
        assert app.selection is None
        assert app.model.blocks == before
        assert app.drag_start is None
    finally:
        pygame.quit()


def test_range_stack_does_not_partially_apply_at_height_limit():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.set_block(0, 0, model.max_height - 1, 'stone')
    before = dict(model.blocks)
    with pytest.raises(ValueError):
        model.add_area_on_top((0, 0), (1, 1), 'stone')
    assert model.blocks == before


def test_overhang_choice_survives_save_and_old_projects_load():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    assert model.roof_overhang == 0.25
    model.roof_overhang = 1
    data = model.to_data()
    restored = BuildingModel.sample(settings)
    restored.load_data(data)
    assert restored.roof_overhang == 1
    del data['roof_overhang']
    old_project = BuildingModel.sample(settings)
    old_project.load_data(data)
    assert old_project.roof_overhang == 0.25


def test_overhang_button_cycles_available_values():
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 750)))
        assert app.model.roof_overhang == 0.25
        app.action('overhang')
        assert app.model.roof_overhang == 0.5
        app.action('overhang')
        assert app.model.roof_overhang == 1
        app.action('overhang')
        assert app.model.roof_overhang == 0
    finally:
        pygame.quit()


def test_roof_controls_group_overhang_and_adjust_it_with_buttons(monkeypatch):
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        controls = {action: rect for rect, _, action in app.buttons}
        for action in ('overhang_down', 'overhang_up', 'axis', 'roof'):
            assert controls[action].left >= app.panel_x
        right_side = [rect for rect, _, _ in app.buttons if rect.left >= app.panel_x]
        assert all(not first.colliderect(second) for i, first in enumerate(right_side)
                   for second in right_side[i+1:])
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=controls['overhang_up'].center))
        assert app.model.roof_overhang == 0.5
        controls = {action: rect for rect, _, action in app.buttons}
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=controls['overhang_down'].center))
        assert app.model.roof_overhang == 0.25
        app.action('mode_chimney')
        app.draw()
        right_side = [rect for rect, _, _ in app.buttons if rect.left >= app.panel_x]
        assert all(not first.colliderect(second) for i, first in enumerate(right_side)
                   for second in right_side[i+1:])
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_gable_texture_and_repeated_roof_tiles(tmp_path, monkeypatch, axis):
    from PIL import Image

    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (255, 0, 254, 255)).save(root / 'gable.png')
    Image.new('RGBA', (8, 8), (0, 231, 99, 255)).save(root / 'roof.png')
    Image.new('RGBA', (8, 8), (25, 55, 255, 255)).save(root / 'fascia.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['roof.png', 'gable.png', 'fascia.png'])
    model.sunlight = {key: 100 for key in model.sunlight}
    model.roof_axis = axis
    model.roof_texture = 'roof.png'
    model.gable_texture = 'gable.png'
    model.fascia_texture = 'fascia.png'
    clone = BuildingModel.sample(settings, ['roof.png', 'gable.png', 'fascia.png'])
    clone.load_data(model.to_data())
    assert clone.gable_texture == 'gable.png'
    assert clone.fascia_texture == 'fascia.png'
    pygame.init()
    try:
        render = load_settings('renderer.yml')
        painter = BuildingPainter(settings, render['tile_width'], render['tile_height'])
        calls = []
        original = painter.textures.draw

        def spy(target, kind, name, points, **kwargs):
            calls.append((kind, name, kwargs.get('outline')))
            return original(target, kind, name, points, **kwargs)

        monkeypatch.setattr(painter.textures, 'draw', spy)
        image, _ = painter.render(clone)
        roof_calls = [entry for entry in calls if entry[1] == 'roof.png']
        assert len(roof_calls) >= model.size ** 2
        assert all(clip is not None for _, _, clip in roof_calls)
        assert sum(name == 'fascia.png' and kind == 'fixed_wall' for kind, name, _ in calls) > 1
        assert sum(name == 'gable.png' and clip is not None for _, name, clip in calls) >= model.size * model.roof_rise
        colors = {image.get_at((x, y))[:3] for y in range(image.get_height())
                  for x in range(image.get_width()) if image.get_at((x, y)).a}
        assert (255, 0, 254) in colors
        assert (0, 231, 99) in colors
        assert (25, 55, 255) in colors
    finally:
        pygame.quit()


def test_overlay_mode_draws_half_tile_lines_and_roundtrips(tmp_path, monkeypatch):
    from PIL import Image

    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (248, 4, 240, 255)).save(texture_folder(root) / 'beam.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        blocks = dict(app.model.blocks)
        app.action('overlay_mode')
        assert app.overlay_mode
        assert app.grid_dimensions() == (8, 6)
        start = (app.grid.left + 10, app.grid.top + app.grid.height * 4 // 6 + 4)
        end = (app.grid.left + app.grid.width * 3 // 8 + 4, start[1])
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEMOTION, pos=end, rel=(0, 0), buttons=(1, 0, 0)))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end))
        assert app.model.blocks == blocks
        assert len(app.model.overlays) == 4
        assert all(surface == 'wall_south' and v == 1 and texture == COMMON + 'beam.png'
                   for (surface, _, v), texture in app.model.overlays.items())
        restored = BuildingModel.sample(app.settings, app.texture_names)
        restored.load_data(app.model.to_data())
        assert restored.overlays == app.model.overlays
        image, _ = app.painter.render(restored)
        assert any(image.get_at((x, y))[:3] == (248, 4, 240)
                   for y in range(image.get_height()) for x in range(image.get_width()))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=start))
        assert len(app.model.overlays) == 3
        app.action('overlay_surface')
        app.action('overlay_surface')
        assert app.OVERLAY_SURFACES[app.overlay_surface_index][0] == 'roof_left'
        assert app.grid_dimensions() == (4, 8)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=start))
        assert any(surface == 'roof_left' for surface, _, _ in app.model.overlays)
        output = tmp_path / 'house.png'
        app.painter.export(app.model, output)
        assert output.is_file()
        app.action('overlay_mode')
        assert not app.overlay_mode
        assert app.model.blocks == blocks
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('surface', ['wall_south', 'wall_east', 'roof_left', 'roof_right'])
def test_overlay_is_projected_to_selected_surface(tmp_path, monkeypatch, axis, surface):
    from PIL import Image

    root = tmp_path / 'textures'
    root.mkdir()
    Image.new('RGBA', (8, 8), (255, 0, 254, 255)).save(root / 'overlay.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['overlay.png'])
    model.roof_axis = axis
    u, v = (1, 4) if surface.startswith('wall_') else (0, 0)
    model.paint_overlay_line(surface, (u, v), (u, v), 'overlay.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    calls = []
    original = painter.textures.draw
    def spy(target, kind, name, points, **kwargs):
        if name == 'overlay.png':
            calls.append((kind, points))
        return original(target, kind, name, points, **kwargs)
    monkeypatch.setattr(painter.textures, 'draw', spy)
    painter.render(model)
    assert calls
    assert calls[0][0] == ('fixed_wall' if surface.startswith('wall_') else 'fixed_floor')


def test_wall_overlay_keeps_world_position_when_house_gets_taller_or_wider():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['beam.png'])
    model.paint_overlay_line('wall_south', (1, 4), (1, 4), 'beam.png')
    assert ('wall_south', 1, 1) in model.overlays
    model.add_block_on_top(0, 0, 'stone')
    assert model.overlay_cell_key('wall_south', (1, 6)) == ('wall_south', 1, 1)
    model.resize(5)
    model.add_block_on_top(4, 0, 'stone')
    assert model.overlay_cell_key('wall_south', (1, 6)) == ('wall_south', 1, 1)
    clone = BuildingModel.sample(settings, ['beam.png'])
    clone.load_data(model.to_data())
    assert clone.overlays == model.overlays


def test_wall_overlay_available_when_roof_is_disabled():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['beam.png'])
    model.roof_enabled = False
    assert model.overlay_bounds('wall_south') == (8, 6)
    assert model.overlay_bounds('roof_left') is None
    model.paint_overlay_line('wall_south', (1, 1), (1, 4), 'beam.png')
    assert len(model.overlays) == 4


def test_existing_project_without_overlay_data_still_loads():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    data = model.to_data()
    del data['overlays']
    model.load_data(data)
    assert model.overlays == {}


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_visible_roof_overlay_is_in_exported_png(tmp_path, monkeypatch, axis):
    from PIL import Image

    root = tmp_path / 'textures'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 250, 255)).save(root / 'beam.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['beam.png'])
    model.sunlight = {key: 100 for key in model.sunlight}
    model.roof_axis = axis
    columns, _ = model.overlay_bounds('roof_right')
    model.paint_overlay_line('roof_right', (0, 0), (columns - 1, 0), 'beam.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    path = tmp_path / 'result.png'
    painter.export(model, path)
    with Image.open(path) as output:
        colors = output.convert('RGBA').getcolors(output.width * output.height)
        assert any(color == (250, 0, 250, 255) for _, color in colors)


def test_separate_layers_composite_matches_preview(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (220, 30, 210, 170)).save(root / 'beam.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['beam.png'])
    model.paint_overlay_line('wall_south', (1, 2), (1, 5), 'beam.png')
    model.paint_overlay_line('roof_right', (0, 0), (2, 0), 'beam.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    base, overlay, grid = painter.render(model, separate_layers=True)
    assert pygame.mask.from_surface(overlay, 0).count() > 0
    base.blit(overlay, (0, 0))
    preview, actual_grid = painter.render(model)
    assert grid == actual_grid
    assert pygame.image.tobytes(base, 'RGBA') == pygame.image.tobytes(preview, 'RGBA')


def test_sunlight_layer_composites_and_flips_with_building(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (220, 30, 210, 170)).save(root / 'beam.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['beam.png'])
    model.paint_overlay_line('wall_east', (1, 2), (1, 5), 'beam.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    base, overlay, light, _ = painter.sunlight_layers(model)
    assert pygame.mask.from_surface(light, 0).count() > 0
    combined = base.copy()
    combined.blit(overlay, (0, 0))
    combined.blit(light, (0, 0))
    preview, _ = painter.render(model)
    assert all(abs(a-b) <= 1 for a, b in zip(pygame.image.tobytes(combined, 'RGBA'),
                                            pygame.image.tobytes(preview, 'RGBA')))
    flipped = pygame.transform.flip(base, True, False)
    flipped.blit(pygame.transform.flip(overlay, True, False), (0, 0))
    flipped.blit(pygame.transform.flip(light, True, False), (0, 0))
    expected = pygame.transform.flip(preview, True, False)
    assert all(abs(a-b) <= 1 for a, b in zip(pygame.image.tobytes(flipped, 'RGBA'),
                                            pygame.image.tobytes(expected, 'RGBA')))


def test_aseprite_export_contains_separate_sunlight_layer(tmp_path, monkeypatch):
    import re
    from pathlib import Path
    settings = load_settings('building_builder.yml')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    monkeypatch.setattr('tool.building_builder.which', lambda _: '/fake/aseprite')
    def fake_run(args, **kwargs):
        script = Path(args[-1]).read_text()
        assert "s.layers[1].name = '建物本体'" in script
        assert "layer.name = 'オーバーレイ'" in script
        assert "sunlight.name = '日光'" in script
        assert script.index("'建物本体'") < script.index("'オーバーレイ'") < script.index("'日光'")
        assert Path(re.search(r'Image\{fromFile="([^"]*light.png)"\}', script).group(1)).is_file()
        Path(re.search(r's:saveAs\("([^"]+)"\)', script).group(1)).write_bytes(b'sprite')
    monkeypatch.setattr('tool.building_builder.run', fake_run)
    painter.export_aseprite(BuildingModel.sample(settings), tmp_path / 'house.aseprite')
    assert (tmp_path / 'house.aseprite').read_bytes() == b'sprite'


def test_named_building_save_and_select_load(tmp_path, monkeypatch):
    from pathlib import Path
    import yaml
    legacy = tmp_path / 'project.yml'
    projects = tmp_path / 'projects'
    monkeypatch.setattr('tool.building_builder.PROJECT', legacy)
    monkeypatch.setattr('tool.building_builder.PROJECTS_DIR', projects)
    monkeypatch.setattr('tool.building_builder.BUILDING_ROOT', tmp_path / 'buildings')
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        def fake_export(model, path):
            path.write_bytes(b'sprite')
            path.with_suffix('.building.yml').write_text('grid')
            path.with_suffix('.sprite.png').write_bytes(b'png')
        monkeypatch.setattr(app.painter, 'export_aseprite', fake_export)
        legacy.write_text(yaml.safe_dump(app.model.to_data()), encoding='utf-8')
        app.action('save')
        assert app.dialog == 'save'
        app.draw()
        app.event(pygame.event.Event(pygame.TEXTINPUT, text='宿屋'))
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        saved = projects / '宿屋.yml'
        assert saved.is_file()
        assert (tmp_path / 'buildings/aseprite/宿屋.aseprite').read_bytes() == b'sprite'
        assert (tmp_path / 'buildings/宿屋.sprite.png').read_bytes() == b'png'
        app.model.roof_rise = 1
        app.action('load')
        app.draw()
        assert app.dialog_files == [legacy, saved]
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN))
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert app.model.roof_rise == app.settings['roof_rise']
        app.action('save')
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert app.dialog == 'save' and app.dialog_overwrite
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
        assert app.dialog is None
        app.model.roof_rise = 2
        app.action('save_current')
        assert yaml.safe_load(saved.read_text())['roof_rise'] == 2
    finally:
        pygame.quit()


def test_failed_save_keeps_existing_data(tmp_path, monkeypatch):
    monkeypatch.setattr('tool.building_builder.BUILDING_ROOT', tmp_path)
    monkeypatch.setattr('tool.building_builder.PROJECTS_DIR', tmp_path / 'projects')
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        original = tmp_path / 'aseprite/宿屋.aseprite'
        original.parent.mkdir()
        original.write_bytes(b'original')
        def fail(model, path):
            raise ValueError('export failed')
        monkeypatch.setattr(app.painter, 'export_aseprite', fail)
        with pytest.raises(ValueError):
            app.save('宿屋')
        assert original.read_bytes() == b'original'
        with pytest.raises(ValueError):
            app.save('../escape')
    finally:
        pygame.quit()


def test_filename_keyboard_fallback_ime_and_reopen_overwrite(tmp_path, monkeypatch):
    import yaml
    legacy = tmp_path / 'project.yml'
    projects = tmp_path / 'projects'
    buildings = tmp_path / 'buildings'
    monkeypatch.setattr('tool.building_builder.PROJECT', legacy)
    monkeypatch.setattr('tool.building_builder.PROJECTS_DIR', projects)
    monkeypatch.setattr('tool.building_builder.BUILDING_ROOT', buildings)
    pygame.init()
    try:
        screen = pygame.display.set_mode((1400, 900))
        app = BuildingBuilder(screen)
        def fake_export(model, path):
            path.write_bytes(b'sprite')
            path.with_suffix('.building.yml').write_text('grid')
            path.with_suffix('.sprite.png').write_bytes(b'png')
        monkeypatch.setattr(app.painter, 'export_aseprite', fake_export)
        app.action('save')
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a, unicode='a', mod=0))
        app.event(pygame.event.Event(pygame.TEXTINPUT, text='a'))
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, unicode='b', mod=0))
        app.event(pygame.event.Event(pygame.TEXTEDITING, text='宿', start=0, length=1))
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode='\r', mod=0))
        assert app.dialog == 'save'
        app.event(pygame.event.Event(pygame.TEXTINPUT, text='宿'))
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, unicode='1', mod=0))
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode='\r', mod=0))
        assert app.dialog is None and (projects / 'a宿1.yml').is_file()
        assert yaml.safe_load((tmp_path / 'last_opened.yml').read_text()) == {'project': 'a宿1'}
        reopened = BuildingBuilder(screen)
        monkeypatch.setattr(reopened.painter, 'export_aseprite', fake_export)
        assert reopened.project_name == 'a宿1'
        reopened.model.roof_rise = 2
        reopened.action('save_current')
        assert reopened.dialog is None
        assert yaml.safe_load((projects / 'a宿1.yml').read_text())['roof_rise'] == 2
    finally:
        pygame.quit()


def test_overwrite_without_a_name_saves_to_an_unused_name(tmp_path, monkeypatch):
    import yaml
    legacy, projects, buildings = tmp_path/'project.yml', tmp_path/'projects', tmp_path/'buildings'
    monkeypatch.setattr('tool.building_builder.PROJECT', legacy)
    monkeypatch.setattr('tool.building_builder.PROJECTS_DIR', projects)
    monkeypatch.setattr('tool.building_builder.BUILDING_ROOT', buildings)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        (buildings / 'aseprite').mkdir(parents=True)
        (buildings / 'aseprite' / 'building_001.aseprite').write_bytes(b'existing')
        def fake_export(model, path):
            path.write_bytes(b'new')
            path.with_suffix('.building.yml').write_text('grid')
            path.with_suffix('.sprite.png').write_bytes(b'png')
        monkeypatch.setattr(app.painter, 'export_aseprite', fake_export)
        app.action('save_current')
        assert app.dialog is None and app.project_name == 'building_002'
        assert (buildings / 'aseprite' / 'building_001.aseprite').read_bytes() == b'existing'
        assert yaml.safe_load((projects / 'building_002.yml').read_text())['size'] == app.model.size
    finally:
        pygame.quit()


def test_legacy_project_can_be_overwritten_after_loading(tmp_path, monkeypatch):
    import yaml
    legacy, projects, buildings = tmp_path/'project.yml', tmp_path/'projects', tmp_path/'buildings'
    monkeypatch.setattr('tool.building_builder.PROJECT', legacy)
    monkeypatch.setattr('tool.building_builder.PROJECTS_DIR', projects)
    monkeypatch.setattr('tool.building_builder.BUILDING_ROOT', buildings)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        legacy.write_text(yaml.safe_dump(app.model.to_data()), encoding='utf-8')
        app.load(legacy)
        def fake_export(model, path):
            path.write_bytes(b'sprite')
            path.with_suffix('.building.yml').write_text('grid')
            path.with_suffix('.sprite.png').write_bytes(b'png')
        monkeypatch.setattr(app.painter, 'export_aseprite', fake_export)
        app.action('save_current')
        assert app.dialog is None and (projects / 'project.yml').is_file()
        assert legacy.is_file()
    finally:
        pygame.quit()


def test_refresh_exports_building_aseprite_to_visible_building_folder(tmp_path, monkeypatch):
    from game.system import texture_export
    source_dir = tmp_path / 'aseprite'
    source_dir.mkdir()
    source = source_dir / '宿屋.aseprite'
    source.write_bytes(b'aseprite')
    monkeypatch.setattr(texture_export, 'BUILDING_ROOT', tmp_path)
    calls = []
    monkeypatch.setattr(texture_export, '_export_sprite', lambda src, dst, exe: calls.append((src, dst)))
    assert texture_export.export_texture_sprites(tmp_path, executable='aseprite') == 1
    assert calls == [(source, tmp_path / '宿屋.sprite.png')]


def test_texture_gallery_scroll_select_and_automatic_refresh(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    for index in range(40):
        Image.new('RGBA', (4, 4), (index, 0, 0, 255)).save(texture_folder(root) / f'{index:02}.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.draw()
        area = app.texture_area
        pos = (area.x+10, area.y+10)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
        assert app.texture_index == 0
        app.event(pygame.event.Event(pygame.MOUSEWHEEL, y=-1, x=0, pos=pos))
        assert app.texture_scroll == 1
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
        assert app.texture_index == app.texture_area.width//72
        app.event(pygame.event.Event(pygame.MOUSEWHEEL, y=-1, x=0, pos=(500, 300)))
        assert app.texture_index == app.texture_area.width//72+1
        Image.new('RGBA', (4, 4), 'red').save(texture_folder(root) / 'new.png')
        app.texture_refresh_at = 0
        app.refresh_texture_changes()
        assert COMMON + 'new.png' in app.texture_names
    finally:
        pygame.quit()


def test_reload_sprites_button_refreshes_textures_without_changing_building(tmp_path, monkeypatch):
    from PIL import Image

    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), 'red').save(texture_folder(root) / 'first.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr('tool.building_builder.export_texture_sprites', lambda *args, **kwargs: 0)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.texture_refresh_at = float('inf')
        original = app.model.to_data()
        app.painter.textures.fixed_images[COMMON + 'first.png'] = ('stale',)
        Image.new('RGBA', (8, 8), 'blue').save(texture_folder(root) / 'second.png')
        button = next(rect for rect, _, action in app.buttons if action == 'texture_reload')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=button.center))
        assert COMMON + 'second.png' in app.texture_names
        assert not app.painter.textures.fixed_images
        assert app.model.to_data() == original
        assert app.status == 'スプライトを再読込しました'
    finally:
        pygame.quit()


def test_texture_categories_and_exterior_share_materials(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    for group, folder in (('common', 'stone'), ('common', 'wood'), ('building', 'exterior')):
        Image.new('RGBA', (4, 4), 'red').save(texture_folder(root, group, folder) / 'sample.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        assert len(app.texture_names) == 3
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1,
                                     pos=app.texture_category_button.center))
        exterior, stone, wood = ('village/building/exterior/sample.png', COMMON + 'stone/sample.png',
                                 COMMON + 'wood/sample.png')
        assert app.texture_names == [exterior]
        app.cycle_texture_category()
        assert app.texture_names == [stone]
        app.reload_textures()
        assert app.texture_names == [stone]
        app.action('mode_exterior')
        assert set(app.texture_names) == {exterior, stone, wood}
    finally:
        pygame.quit()


def test_load_dialog_deletes_only_selected_yaml_after_confirmation(tmp_path, monkeypatch):
    from tool import building_builder
    projects = tmp_path / 'projects'
    projects.mkdir()
    selected = projects / 'house.yml'
    selected.write_text('size: 4\n')
    other = projects / 'other.yml'
    other.write_text('size: 4\n')
    (tmp_path / 'last_opened.yml').write_text('project: house\n')
    png = tmp_path / 'house.sprite.png'
    png.write_bytes(b'image')
    monkeypatch.setattr(building_builder, 'PROJECT', tmp_path / 'project.yml')
    monkeypatch.setattr(building_builder, 'PROJECTS_DIR', projects)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.project_name = 'house'
        app.open_dialog('load')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(460, 600)))
        assert app.dialog == 'delete_confirm' and selected.exists()
        app.event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
        assert app.dialog == 'load' and selected.exists()
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(460, 600)))
        app.draw()
        app.confirm_dialog()
        assert not selected.exists() and other.exists() and png.exists()
        assert not (tmp_path / 'last_opened.yml').exists()
        assert app.project_name == '' and app.dialog_files == [other]
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('overhang', [0, 0.25, 0.5, 1])
def test_gable_never_protrudes_beyond_roof_overhang(axis, overhang):
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.roof_axis, model.roof_overhang = axis, overhang
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    x0, y0, x1, y1, z = model.roof_geometry()
    rise = model.roof_rise
    n = model.size
    fx, fy = grid['front_corner']
    def point(x, y, height):
        return (round(fx + (x-y)*config['tile_width']/2),
                round(fy + (x+y-2*n)*config['tile_height']/2-height*config['tile_height']))
    if axis == 'y':
        midpoint = (x0+x1)/2
        eave = z - rise * overhang / ((x1-x0)/2)
        vertices = [(x0-overhang,y1+overhang,eave), (x1+overhang,y1+overhang,eave),
                    (midpoint,y1+overhang,z+rise)]
    else:
        midpoint = (y0+y1)/2
        eave = z - rise * overhang / ((y1-y0)/2)
        vertices = [(x1+overhang,y0-overhang,eave), (x1+overhang,y1+overhang,eave),
                    (x1+overhang,midpoint,z+rise)]
    mask = pygame.Surface(image.get_size(), pygame.SRCALPHA)
    pygame.draw.polygon(mask, 'white', [point(*v) for v in vertices])
    gable = tuple(settings['roof']['gable'])
    assert not any(image.get_at((x,y))[:3] == gable and image.get_at((x,y)).a and not mask.get_at((x,y)).a
                   for y in range(image.get_height()) for x in range(image.get_width()))


@pytest.mark.parametrize('wall,direction', [('wall_south', 1), ('wall_east', -1)])
@pytest.mark.parametrize('depth', [0.25, 0.5, 0.75])
def test_wall_recess_moves_surface_and_overlay_by_selected_depth(tmp_path, monkeypatch, wall, direction, depth):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 200, 255)).save(root / 'beam.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['beam.png'])
    cell = (1, 4)
    model.paint_overlay_line(wall, cell, cell, 'beam.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    def overlay_bounds():
        _, overlay, _ = painter.render(model, separate_layers=True)
        points = [(x,y) for y in range(overlay.get_height()) for x in range(overlay.get_width())
                  if overlay.get_at((x,y))[:3] == (250,0,200) and overlay.get_at((x,y)).a]
        assert points
        return (min(x for x,_ in points), min(y for _,y in points),
                max(x for x,_ in points), max(y for _,y in points))
    before = overlay_bounds()
    model.set_recess_area(wall, cell, cell, depth=depth)
    after = overlay_bounds()
    expected_shift = (direction * round(32 * depth), -round(16 * depth))
    assert (after[0]-before[0], after[1]-before[1]) == expected_shift
    assert (after[2]-before[2], after[3]-before[3]) == expected_shift
    assert model.recessed
    saved = model.to_data()
    restored = BuildingModel.sample(settings, ['beam.png'])
    restored.load_data(saved)
    assert restored.recessed == model.recessed
    restored.set_recess_area(wall, cell, cell, False)
    assert not restored.recessed


@pytest.mark.parametrize('wall', ['wall_south', 'wall_east'])
def test_recess_cut_uses_wall_texture_and_translucent_shadow(tmp_path, monkeypatch, wall):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (240, 40, 20, 255)).save(root / 'wall.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.sunlight = {key: 100 for key in model.sunlight}
    model.roof_enabled = False
    model.blocks = {key: 'texture:wall.png' for key in model.blocks}
    model.set_recess_area(wall, (1, 4), (1, 4), depth=0.25)
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    calls = []
    original = painter.textures.draw

    def spy(target, kind, name, points, **kwargs):
        if name == 'wall.png' and kwargs.get('outline') is not None:
            calls.append(kind)
        return original(target, kind, name, points, **kwargs)

    monkeypatch.setattr(painter.textures, 'draw', spy)
    settings['recess_shadow']['alpha'] = 0
    plain, _ = painter.render(model)
    settings['recess_shadow']['alpha'] = 100
    shaded, _ = painter.render(model)
    assert 'fixed_wall' in calls and 'fixed_floor' in calls
    source = (240, 40, 20)
    expected = tuple(round((component * 155 + 72 * 100) / 255) for component in source)
    assert any(plain.get_at((x, y))[:3] == source and
               all(abs(a-b) <= 2 for a, b in zip(shaded.get_at((x, y))[:3], expected))
               for x in range(plain.get_width()) for y in range(plain.get_height()))


def test_exposed_block_top_uses_selected_wall_texture(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 200, 255)).save(root / 'wall.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['wall.png'])
    model.blocks = {(1, 1, 0): 'stone'}
    model.roof_enabled = False
    model.wall_texture = 'wall.png'
    config = load_settings('renderer.yml')
    image, grid = BuildingPainter(settings, config['tile_width'], config['tile_height']).render(model)
    fx, fy = grid['front_corner']
    pos = (round(fx), round(fy + (3 - 2 * model.size) * config['tile_height'] / 2 - config['tile_height']))
    assert image.get_at(pos)[:3] == (250, 0, 200)


@pytest.mark.parametrize('surface', ['wall_south', 'wall_east', 'gable'])
def test_recess_side_uses_remaining_neighbor_overlay(tmp_path, monkeypatch, surface):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (220, 30, 40, 255)).save(root / 'wall.png')
    Image.new('RGBA', (8, 8), (40, 120, 220, 255)).save(root / 'pillar.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['wall.png', 'pillar.png'])
    model.blocks = {key: 'texture:wall.png' for key in model.blocks}
    model.gable_texture = 'wall.png'
    cell = (2, 3) if surface == 'gable' else (2, 4)
    neighbor = (cell[0]-1, cell[1])
    model.paint_overlay_line(surface, neighbor, neighbor, 'pillar.png')
    model.set_recess_area(surface, cell, cell, depth=0.25)
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    calls = []
    original = painter.textures.draw
    def spy(target, kind, name, points, **kwargs):
        if name == 'pillar.png' and kwargs.get('outline') is not None:
            calls.append(kind)
        return original(target, kind, name, points, **kwargs)
    monkeypatch.setattr(painter.textures, 'draw', spy)
    painter.render(model)
    assert 'fixed_wall' in calls


@pytest.mark.parametrize('surface', ['wall_south', 'wall_east'])
def test_recess_side_uses_adjacent_block_material(tmp_path, monkeypatch, surface):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    for name, color in [('wall.png', (220, 30, 40, 255)), ('pillar.png', (40, 120, 220, 255))]:
        Image.new('RGBA', (8, 8), color).save(root / name)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['wall.png', 'pillar.png'])
    model.roof_enabled = False
    model.blocks = {key: 'texture:wall.png' for key in model.blocks}
    cell = (2, 4)
    _, u, v = model.overlay_cell_key(surface, cell)
    position = (u//2-1, model.size-1, v//2) if surface == 'wall_south' else (model.size-1, u//2-1, v//2)
    model.set_block(*position, 'texture:pillar.png')
    model.set_recess_area(surface, cell, cell, depth=0.25)
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    calls = []
    original = painter.textures.draw
    def spy(target, kind, name, points, **kwargs):
        if name == 'pillar.png' and kwargs.get('outline') is not None:
            calls.append(kind)
        return original(target, kind, name, points, **kwargs)
    monkeypatch.setattr(painter.textures, 'draw', spy)
    painter.render(model)
    assert 'fixed_wall' in calls


@pytest.mark.parametrize('wall', ['wall_south', 'wall_east'])
@pytest.mark.parametrize('depth', [0.25, 0.5, 0.75])
def test_recess_at_ground_continues_floor_texture(tmp_path, monkeypatch, wall, depth):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (35, 210, 90, 255)).save(root / 'floor.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['floor.png'])
    model.roof_enabled = False
    model.floor_texture = 'floor.png'
    model.blocks = {(1, 3, 0) if wall == 'wall_south' else (3, 1, 0): 'stone'}
    # 方眼の最下段を削ると、その切り口は床と同じ高さになる。
    model.set_recess_area(wall, (0, 1), (0, 1), depth=depth)
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    x, y = ((1.25, 4-depth/2) if wall == 'wall_south' else (4-depth/2, 1.25))
    fx, fy = grid['front_corner']
    pos = (round(fx+(x-y)*config['tile_width']/2),
           round(fy+(x+y-2*model.size)*config['tile_height']/2))
    assert image.get_at(pos)[:3] == (35, 210, 90)
    path = tmp_path / 'building.png'
    painter.export(model, path)
    assert Image.open(path).getpixel(pos)[:3] == (35, 210, 90)


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_gable_recess_is_drawn_saved_and_restored(axis):
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.roof_axis = axis
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    original, _ = painter.render(model)
    columns, rows = model.overlay_bounds('gable')
    cell = (columns // 2, rows // 2)
    model.set_recess_area('gable', cell, cell, depth=0.25)
    changed, _ = painter.render(model)
    assert pygame.image.tobytes(original, 'RGBA') != pygame.image.tobytes(changed, 'RGBA')
    restored = BuildingModel.sample(settings)
    restored.load_data(model.to_data())
    assert restored.recessed == model.recessed
    restored.set_recess_area('gable', cell, cell, False)
    assert not restored.recessed


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_sunlight_shades_textures_and_is_saved_and_exported(tmp_path, monkeypatch, axis):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (100, 120, 160, 255)).save(root / 'stone.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['stone.png'])
    assert model.sunlight == {'south': 100, 'east': 100, 'roof_bright': 110, 'roof_dark': 75}
    model.roof_axis = axis
    model.wall_texture = 'stone.png'
    model.roof_texture = 'stone.png'
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, _ = painter.render(model)
    colors = {image.get_at((x, y))[:3] for y in range(image.get_height())
              for x in range(image.get_width()) if image.get_at((x, y)).a}
    assert {(100, 120, 160), (110, 132, 176), (75, 90, 120)} <= colors
    model.sunlight['east'] = 65
    clone = BuildingModel.sample(settings, ['stone.png'])
    clone.load_data(model.to_data())
    assert clone.sunlight == model.sunlight
    path = tmp_path / 'building.png'
    painter.export(clone, path)
    assert any(color == (65, 78, 104, 255) for _, color in Image.open(path).getcolors(1_000_000))


def test_building_modes_and_sunlight_controls():
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        assert {'mode_build', 'mode_overlay', 'mode_carve', 'mode_light'} <= {action for _, _, action in app.buttons}
        app.action('mode_carve')
        assert app.overlay_mode and app.carve_mode
        app.action('mode_light')
        assert app.light_mode and not app.overlay_mode and not app.carve_mode
        app.action('light_east_down')
        assert app.model.sunlight['east'] == 95
        app.draw()
        app.action('mode_build')
        assert not app.light_mode and not app.overlay_mode
    finally:
        pygame.quit()


def test_preview_is_reused_until_building_or_texture_changes(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8,8), (80,150,200,255)).save(root / 'wall.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr('tool.building_builder.export_texture_sprites', lambda *args, **kwargs: 0)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.texture_refresh_at = float('inf')
        calls = []
        original = app.painter.render
        def spy(*args, **kwargs):
            calls.append(1)
            return original(*args, **kwargs)
        monkeypatch.setattr(app.painter, 'render', spy)
        app.draw()
        hit = app.preview_roof_hit
        app.draw()
        assert len(calls) == 1 and app.preview_roof_hit is hit
        app.action('mode_overlay')
        app.draw()
        assert len(calls) == 1
        app.action('roof_up')
        app.draw()
        assert len(calls) == 2 and app.preview_roof_hit is not hit
        app.reload_textures()
        app.draw()
        assert len(calls) == 3
        app.model.blocks.clear()
        app.draw()
        assert app.preview_image is None and app.preview_roof_hit is None
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_southeast_sun_keeps_bright_roof_side_when_building_is_mirrored(tmp_path, monkeypatch, axis):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (100, 120, 160, 255)).save(root / 'roof.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['roof.png'])
    model.roof_axis, model.roof_rise, model.roof_texture = axis, 1, 'roof.png'
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    image, grid = painter.render(model)
    mirror = pygame.transform.flip(image, True, False)
    fx, fy = grid['front_corner']
    def roof_pixel(side):
        x, y = ((2+side, 1.25) if axis == 'y' else (1.25, 2+side))
        z = settings['initial_wall_height'] + model.roof_rise + model.roof_thickness - abs(side)/2
        return (round(fx+(x-y)*config['tile_width']/2),
                round(fy+(x+y-2*model.size)*config['tile_height']/2-z*config['tile_height']))
    bright, dark = roof_pixel(1), roof_pixel(-1)
    assert image.get_at(bright)[:3] == (110, 132, 176)
    assert image.get_at(dark)[:3] == (75, 90, 120)
    assert mirror.get_at((image.get_width()-1-bright[0], bright[1]))[:3] == (110, 132, 176)
    assert mirror.get_at((image.get_width()-1-dark[0], dark[1]))[:3] == (75, 90, 120)


def test_previous_default_sunlight_is_migrated_without_overwriting_custom_values():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    old = model.to_data()
    old.pop('sunlight_direction')
    old['sunlight'] = dict(settings['sunlight']['legacy_southwest_defaults'])
    model.load_data(old)
    assert model.sunlight['south'] == model.sunlight['east'] == 100
    old['sunlight']['east'] = 70
    model.load_data(old)
    assert model.sunlight['east'] == 70


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_roof_thickness_is_adjustable_saved_and_exported(tmp_path, axis):
    from PIL import Image
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.roof_axis = axis
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    before, _ = painter.render(model)
    model.roof_thickness = 1.0
    after, _ = painter.render(model)
    assert pygame.image.tobytes(before, 'RGBA') != pygame.image.tobytes(after, 'RGBA')
    clone = BuildingModel.sample(settings)
    clone.load_data(model.to_data())
    assert clone.roof_thickness == 1.0
    path = tmp_path / 'roof.png'
    painter.export(clone, path)
    assert Image.open(path).size == after.get_size()
    data = model.to_data()
    data.pop('roof_thickness')
    clone.load_data(data)
    assert clone.roof_thickness == settings['roof']['thickness_tiles']


def test_right_panel_controls_wall_and_roof_materials_and_thickness(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), 'red').save(texture_folder(root) / 'wall.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        app.action('texture_wall_edge')
        app.action('texture_roof')
        app.action('texture_fascia')
        app.action('texture_gable')
        assert (app.model.wall_edge_texture, app.model.roof_texture,
                app.model.fascia_texture, app.model.gable_texture) == (COMMON + 'wall.png',)*4
        app.action('roof_thickness_up')
        assert app.model.roof_thickness == 0.75
        app.action('roof_thickness_reset')
        assert app.model.roof_thickness == 0.5
        app.action('texture_wall_edge_clear')
        app.action('texture_roof_clear')
        app.action('texture_fascia_clear')
        app.action('texture_gable_clear')
        assert (app.model.wall_edge_texture, app.model.roof_texture,
                app.model.fascia_texture, app.model.gable_texture) == (None,)*4
        app.draw()
    finally:
        pygame.quit()


def test_wall_texture_selection_can_be_saved_loaded_and_reset(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (35, 200, 90, 255)).save(texture_folder(root) / 'wall.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        original = dict(app.model.blocks)
        app.action('texture_wall')
        assert app.model.wall_texture == COMMON + 'wall.png'
        image, _ = app.painter.render(app.model)
        assert any(image.get_at((x, y))[:3] == (35, 200, 90)
                   for y in range(image.get_height()) for x in range(image.get_width()))
        clone = BuildingModel.sample(app.settings, [COMMON + 'wall.png'])
        clone.load_data(app.model.to_data())
        assert clone.wall_texture == COMMON + 'wall.png' and clone.blocks == original
        app.action('texture_wall_clear')
        assert app.model.wall_texture is None and app.model.blocks == original
        actions = {action for _, _, action in app.buttons}
        assert {'roof_down', 'roof_up', 'roof_thickness_down', 'roof_thickness_up'} <= actions
        app.draw()
    finally:
        pygame.quit()


@pytest.mark.parametrize('surface', ['wall_south', 'wall_east', 'gable'])
def test_wall_edge_material_is_applied_to_recess_and_saved(tmp_path, monkeypatch, surface):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (20, 130, 220, 255)).save(root / 'edge.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['edge.png'])
    model.wall_edge_texture = 'edge.png'
    cell = (2, 3) if surface == 'gable' else (2, 4)
    model.set_recess_area(surface, cell, cell)
    clone = BuildingModel.sample(settings, ['edge.png'])
    clone.load_data(model.to_data())
    assert clone.wall_edge_texture == 'edge.png'
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    calls = []
    original = painter.textures.draw
    def spy(target, kind, name, points, **kwargs):
        if name == 'edge.png' and kwargs.get('outline') is not None:
            calls.append(kind)
        return original(target, kind, name, points, **kwargs)
    monkeypatch.setattr(painter.textures, 'draw', spy)
    painter.render(clone)
    assert 'fixed_wall' in calls


def test_floor_texture_is_shown_saved_and_exported(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (34, 204, 177, 255)).save(texture_folder(root) / 'floor.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        app.model.roof_enabled = False
        app.action('texture_floor')
        assert app.model.floor_texture == COMMON + 'floor.png'
        image, _ = app.painter.render(app.model)
        pos = next((x, y) for y in range(image.get_height()) for x in range(image.get_width())
                   if image.get_at((x, y))[:3] == (34, 204, 177) and image.get_at((x, y)).a)
        app.draw()
        saved = app.model.to_data()
        clone = BuildingModel.sample(app.settings, [COMMON + 'floor.png'])
        clone.load_data(saved)
        assert clone.floor_texture == COMMON + 'floor.png'
        path = tmp_path / 'building.png'
        app.painter.export(clone, path)
        assert Image.open(path).getpixel(pos)[:3] == (34, 204, 177)
        app.action('texture_floor_clear')
        assert app.model.floor_texture is None
        saved.pop('floor_texture')
        clone.load_data(saved)
        assert clone.floor_texture is None
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_ridge_overlay_shape_follows_roof_and_roundtrips(tmp_path, monkeypatch, axis):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (240, 35, 220, 255)).save(root / 'ridge.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['ridge.png'])
    model.roof_axis = axis
    model.ridge_texture = 'ridge.png'
    model.roof_overhang = 1
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    model.ridge_height = 0
    flat, _ = painter.render(model)
    model.ridge_height = 0.25
    curved, _ = painter.render(model)
    assert pygame.image.tobytes(flat, 'RGBA') != pygame.image.tobytes(curved, 'RGBA')
    _, overlay, _ = painter.render(model, separate_layers=True)
    assert pygame.mask.from_surface(overlay, 0).count() > 0
    clone = BuildingModel.sample(settings, ['ridge.png'])
    clone.load_data(model.to_data())
    assert clone.ridge_texture == 'ridge.png' and clone.ridge_height == 0.25
    path = tmp_path / 'ridge-house.png'
    painter.export(clone, path)
    assert Image.open(path).size == curved.get_size()
    old = model.to_data()
    old.pop('ridge_texture')
    old.pop('ridge_height')
    clone.load_data(old)
    assert clone.ridge_texture is None


def test_ridge_controls_select_height_texture_and_remove(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), 'red').save(texture_folder(root) / 'ridge.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        app.action('mode_overlay')
        assert {'ridge_height_down', 'ridge_height_up'} <= {action for _, _, action in app.buttons}
        app.action('texture_ridge')
        assert app.model.ridge_texture == COMMON + 'ridge.png'
        app.action('ridge_height')
        assert app.model.ridge_height == 0
        app.action('texture_ridge_clear')
        assert app.model.ridge_texture is None
    finally:
        pygame.quit()


def test_flip_modes_are_saved_per_wall_surface_and_overlay(monkeypatch):
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        name = app.texture_names[0]
        app.action('mode_side')
        app.action('texture_flip')
        app.side_slice = app.model.size - 1
        rows = app.grid_dimensions()[1]
        app.paint_side((0, rows - 1), (0, rows - 1))
        assert app.model.wall_surfaces['south', 0, app.side_slice, 0] == f'horizontal:{name}'
        app.action('texture_flip')
        app.model.paint_overlay_line('wall_south', (0, 0), (0, 0), app.selected_texture)
        assert next(iter(app.model.overlays.values())) == f'vertical:{name}'
        restored = BuildingModel.sample(app.settings, app.all_texture_names)
        restored.load_data(app.model.to_data())
        assert restored.wall_surfaces == app.model.wall_surfaces
        assert restored.overlays == app.model.overlays
    finally:
        pygame.quit()


def test_overlay_can_return_to_building_mode_with_visible_button():
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        app.action('overlay_mode')
        rect = next(rect for rect, label, action in app.buttons if action == 'mode_build')
        assert rect.top < app.grid.top
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=rect.center))
        assert not app.overlay_mode
    finally:
        pygame.quit()


def test_overlay_carve_rectangle_and_right_click_restore():
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        original = dict(app.model.blocks)
        app.action('overlay_mode')
        app.action('carve_mode')
        columns, rows = app.grid_dimensions()
        start = (app.grid.left + 2, app.grid.top + 2)
        end = (app.grid.left + app.grid.width // columns + 2,
               app.grid.top + app.grid.height // rows + 2)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end))
        assert len(app.model.recessed) == 4
        assert app.model.blocks == original
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=start))
        assert len(app.model.recessed) == 3
        assert app.model.blocks == original
    finally:
        pygame.quit()


def test_recess_depth_selection_and_legacy_project():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    assert model.recess_depth == 0.25
    model.set_recess_area('wall_south', (1, 1), (1, 1))
    assert list(model.recessed.values()) == [0.25]
    model.set_recess_area('wall_south', (2, 1), (2, 1), depth=0.5)
    saved = model.to_data()
    clone = BuildingModel.sample(settings)
    clone.load_data(saved)
    assert clone.recessed == model.recessed
    old = model.to_data()
    old.pop('recess_depth')
    for entry in old['recessed']:
        entry.pop('depth')
    clone.load_data(old)
    assert set(clone.recessed.values()) == {0.5}


def test_carve_depth_button_cycles():
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1100, 790)))
        app.action('overlay_mode')
        app.action('carve_mode')
        assert app.model.recess_depth == 0.25
        app.action('recess_depth')
        assert app.model.recess_depth == 0.5
        app.action('recess_depth')
        assert app.model.recess_depth == 0.75
        app.action('recess_depth')
        assert app.model.recess_depth == 0.25
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('rise', [1, 3, 6])
def test_gable_overlay_clipped_to_triangle_and_exported(tmp_path, monkeypatch, axis, rise):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 250, 255)).save(root / 'beam.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['beam.png'])
    model.sunlight = {key: 100 for key in model.sunlight}
    model.roof_axis, model.roof_rise = axis, rise
    columns, rows = model.overlay_bounds('gable')
    model.paint_overlay_line('gable', (columns//2-1, 0), (columns//2-1, rows-1), 'beam.png')
    assert model.overlays
    clone = BuildingModel.sample(settings, ['beam.png'])
    clone.load_data(model.to_data())
    assert clone.overlays == model.overlays
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    base, overlay, grid = painter.render(clone, separate_layers=True)
    assert any(overlay.get_at((x,y))[:3] == (250, 0, 250) and overlay.get_at((x,y)).a
               for y in range(overlay.get_height()) for x in range(overlay.get_width()))
    x0, y0, x1, y1, z = clone.roof_geometry()
    mid = (x0+x1)/2 if axis == 'y' else (y0+y1)/2
    tri = ((x0,y1,z), (x1,y1,z), (mid,y1,z+rise)) if axis == 'y' else (
        (x1,y0,z), (x1,y1,z), (x1,mid,z+rise))
    fx, fy = grid['front_corner']
    def point(vertex):
        x,y,h = vertex
        return (round(fx+(x-y)*config['tile_width']/2),
                round(fy+(x+y-2*clone.size)*config['tile_height']/2-h*config['tile_height']))
    mask = pygame.Surface(overlay.get_size(), pygame.SRCALPHA)
    pygame.draw.polygon(mask, 'white', [point(vertex) for vertex in tri])
    assert not any(overlay.get_at((x,y)).a and not mask.get_at((x,y)).a
                   for y in range(overlay.get_height()) for x in range(overlay.get_width()))
    path = tmp_path / 'result.png'
    painter.export(clone, path)
    with Image.open(path) as output:
        colors = output.convert('RGBA').getcolors(output.width * output.height)
        assert any(color == (250, 0, 250, 255) for _, color in colors)




def test_l_building_all_visible_faces_accept_independent_overlays(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (255, 0, 255, 255)).save(texture_folder(root) / 'detail.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.resize(8)
        app.model.blocks.clear()
        for y in range(6):
            for x in range(6):
                if x < 3 or y < 3:
                    for z in range(3):
                        app.model.set_block(x, y, z, 'brick')
        app.action('mode_overlay')
        app.draw()
        cells = {'wall_south_3': (0, 5), 'wall_south_6': (0, 5),
                 'wall_east_3': (0, 5), 'wall_east_6': (0, 5),
                 'roof_section_0_0': (0, 11), 'roof_section_0_1': (0, 3),
                 'roof_section_1_0': (11, 0), 'roof_section_1_1': (3, 0),
                 'gable_section_0': (2, 0), 'gable_section_1': (2, 0)}
        assert set(cells) == set(app.preview_face_ids)
        original, _ = app.painter.render(app.model)
        baseline = pygame.image.tobytes(original, 'RGBA')
        for face, cell in cells.items():
            app.model.overlays.clear()
            app.model.paint_overlay_line(face, cell, cell, COMMON + 'detail.png')
            image, _ = app.painter.render(app.model)
            assert pygame.image.tobytes(image, 'RGBA') != baseline, face
            assert next(iter(app.model.overlays))[0] == face
        for face, cell in cells.items():
            app.model.paint_overlay_line(face, cell, cell, COMMON + 'detail.png')
        clone = BuildingModel.sample(app.settings, [COMMON + 'detail.png'])
        clone.load_data(app.model.to_data())
        assert clone.overlays == app.model.overlays
        app.draw()
        rect = app.preview_rect
        width, height = app.preview_original_size
        for face in ('gable_section_0', 'gable_section_1'):
            code = app.preview_face_ids.index(face) + 1
            pos = next((x,y) for y in range(rect.top, rect.bottom) for x in range(rect.left, rect.right)
                       if app.preview_face_pick.get_at(((x-rect.x)*width//rect.width,
                                                        (y-rect.y)*height//rect.height)).r == code)
            app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
            assert app.OVERLAY_SURFACES[app.overlay_surface_index][0] == face
    finally:
        pygame.quit()






def test_l_wall_grid_matches_selected_face_and_shows_legacy_details(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    for name in ('wall.png', 'detail.png'):
        Image.new('RGBA', (8, 8), (180, 120, 80, 255)).save(texture_folder(root) / name)
    wall, detail = COMMON + 'wall.png', COMMON + 'detail.png'
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.resize(8)
        app.model.blocks.clear()
        for y in range(6):
            for x in range(6):
                if x < 3 or y < 3:
                    for z in range(3):
                        app.model.set_block(x, y, z, 'brick')
        model = app.model
        assert model.overlay_bounds('wall_south_3') == (6, 6)
        assert model.overlay_cell_key('wall_south_3', (0, 0)) == ('wall_south_3', 6, 5)
        model.wall_texture = wall
        assert app.overlay_background('wall_south_3', 0, 0)[0] == wall
        model.overlays[('wall_south', 0, 5)] = detail
        assert model.overlay_texture_at('wall_south_6', (0, 0)) == detail
        assert model.overlay_texture_at('wall_south_3', (0, 0)) is None
        model.paint_overlay_line('wall_south_6', (0, 0), (0, 0), wall)
        assert model.overlay_texture_at('wall_south_6', (0, 0)) == wall
        model.erase_overlay('wall_south_6', (0, 0))
        assert model.overlay_texture_at('wall_south_6', (0, 0)) is None
        model.overlays[('gable', 2, 0)] = detail
        assert model.overlay_texture_at('gable_section_0', (2, 0)) == detail
        assert model.overlay_texture_at('gable_section_1', (2, 0)) == detail
    finally:
        pygame.quit()




def test_l_roof_covers_wall_overlays_without_hiding_roof_decoration(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (250, 0, 240, 255)).save(root / 'wall_mark.png')
    Image.new('RGBA', (8, 8), (0, 250, 20, 255)).save(root / 'roof_mark.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        settings = load_settings('building_builder.yml')
        model = BuildingModel.sample(settings, ['wall_mark.png', 'roof_mark.png'])
        model.resize(8)
        model.blocks.clear()
        for y in range(6):
            for x in range(6):
                if x < 3 or y < 3:
                    for z in range(3):
                        model.set_block(x, y, z, 'brick')
        model.paint_overlay_line('roof_section_0_1', (0, 3), (0, 3), 'roof_mark.png')
        config = load_settings('renderer.yml')
        painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
        baseline, _ = painter.render(model)
        for surface in ('wall_south_3', 'wall_south_6', 'wall_east_3', 'wall_east_6'):
            columns, rows = model.overlay_bounds(surface)
            for y in range(rows):
                model.paint_overlay_line(surface, (0, y), (columns-1, y), 'wall_mark.png')
        result, _ = painter.render(model)
        roof_codes = {i+1 for i, face in enumerate(painter.face_ids) if face.startswith('roof_section_')}
        roof_pixels = [(x, y) for y in range(result.get_height()) for x in range(result.get_width())
                       if painter.face_pick.get_at((x, y)).r in roof_codes]
        assert roof_pixels
        assert all(result.get_at(pos) == baseline.get_at(pos) for pos in roof_pixels)
        assert pygame.image.tobytes(result, 'RGBA') != pygame.image.tobytes(baseline, 'RGBA')
    finally:
        pygame.quit()


def test_legacy_building_with_removed_bay_windows_still_loads():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    data = model.to_data()
    data['bay_windows'] = [{'x0': 0, 'y0': 0, 'x1': 1, 'y1': 1,
                            'texture': 'missing-old-texture.png'}]
    restored = BuildingModel.sample(settings)
    restored.load_data(data)
    assert restored.blocks == model.blocks
    assert 'bay_windows' not in restored.to_data()


def test_save_menu_and_load_new_project_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    monkeypatch.setattr('tool.building_builder.PROJECTS_DIR', tmp_path)
    monkeypatch.setattr('tool.building_builder.PROJECT', tmp_path / 'legacy.yml')
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        saved = []
        monkeypatch.setattr(app, 'save', lambda name: saved.append(name))
        app.project_name = 'house'
        app.action('save_menu')
        assert app.dialog == 'save_menu'
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(300, 280)))
        assert saved == ['house'] and app.dialog is None
        app.action('save_menu')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(300, 230)))
        assert app.dialog == 'save'
        app.close_dialog()
        original = dict(app.model.blocks)
        app.action('load')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(300, 600)))
        assert app.dialog == 'new_confirm'
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(850, 600)))
        assert app.model.blocks == original
        app.action('load')
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(300, 600)))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(700, 600)))
        assert app.dialog is None and not app.model.blocks and app.project_name == ''
        app.draw()
    finally:
        pygame.quit()


def test_editor_reuses_grid_until_building_or_face_changes(monkeypatch):
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.texture_refresh_at = float('inf')
        app.action('mode_overlay')
        app.draw()
        grid = app.grid_cache
        app.draw()
        assert app.grid_cache is grid
        app.action('overlay_surface')
        app.draw()
        assert app.grid_cache is not grid
        grid = app.grid_cache
        app.model.set_block(0, 0, 0, None)
        app.draw()
        assert app.grid_cache is not grid
    finally:
        pygame.quit()


@pytest.mark.parametrize('wall', ['wall_south', 'wall_east'])
def test_exterior_image_placement_editor_save_and_erase(tmp_path, monkeypatch, wall):
    from PIL import Image, ImageDraw
    root = tmp_path / 'texture'
    Image.new('RGBA', (8, 8), (140, 90, 60, 255)).save(texture_folder(root) / 'wall.png')
    door = Image.new('RGBA', (16, 32), (0, 0, 0, 0))
    draw = ImageDraw.Draw(door)
    draw.rectangle((1, 1, 14, 30), fill=(250, 0, 240, 255))
    door.save(texture_folder(root, 'building', 'exterior') / 'door.png')
    expected_names = ['village/building/exterior/door.png', COMMON + 'wall.png']
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.paint_wall_area((0, 0), (3, 3), 'stone')
        app.draw()
        baseline, _ = app.painter.render(app.model)
        app.action('mode_exterior')
        assert app.texture_names == expected_names
        app.overlay_surface_index = next(i for i, (name, _) in enumerate(app.OVERLAY_SURFACES) if name == wall)
        columns, rows = app.grid_dimensions()
        def cell(x, y):
            return (app.grid.x+(2*x+1)*app.grid.width//(2*columns),
                    app.grid.y+(2*y+1)*app.grid.height//(2*rows))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=cell(2, 2)))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=cell(3, 5)))
        assert len(app.model.exteriors) == 1
        exterior = app.model.exteriors[0]
        assert (exterior.surface, exterior.u0, exterior.u1, exterior.v0, exterior.v1) == (wall, 2, 3, 0, 3)
        result, _ = app.painter.render(app.model)
        assert pygame.image.tobytes(result, 'RGBA') != pygame.image.tobytes(baseline, 'RGBA')
        assert any(result.get_at((x, y)).r > 200 and result.get_at((x, y)).b > 180
                   for x in range(result.get_width()) for y in range(result.get_height()))
        clone = BuildingModel.sample(app.settings, app.all_texture_names)
        clone.load_data(app.model.to_data())
        assert clone.exteriors == app.model.exteriors
        base, overlay, _ = app.painter.render(clone, separate_layers=True)
        base.blit(overlay, (0, 0))
        assert pygame.image.tobytes(base, 'RGBA') == pygame.image.tobytes(result, 'RGBA')
        app.draw()
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=cell(2, 3)))
        assert not app.model.exteriors
        app.action('mode_build')
        assert app.texture_names == expected_names
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('l_shape', [False, True])
def test_exterior_can_be_placed_on_gable_and_clipped(tmp_path, monkeypatch, axis, l_shape):
    from PIL import Image
    root = tmp_path / 'texture'
    Image.new('RGBA', (12, 12), (255, 0, 255, 255)).save(texture_folder(root, 'building', 'exterior') / 'window.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.roof_axis = axis
        if l_shape:
            app.model.resize(8)
            app.model.blocks.clear()
            for y in range(6):
                for x in range(6):
                    if x < 3 or y < 3:
                        for z in range(3):
                            app.model.set_block(x, y, z, app.model.wall_geometry_material)
        app.action('mode_exterior')
        surface = 'gable_section_0' if l_shape else 'gable'
        app.overlay_surface_index = next(i for i, (name, _) in enumerate(app.OVERLAY_SURFACES) if name == surface)
        columns, rows = app.grid_dimensions()
        def cell(x, y):
            return (app.grid.left + (2*x+1)*app.grid.width//(2*columns),
                    app.grid.top + (2*y+1)*app.grid.height//(2*rows))
        original, _ = app.painter.render(app.model)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=cell(0, 0)))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=cell(columns-1, rows-1)))
        assert len(app.model.exteriors) == 1
        painted, _ = app.painter.render(app.model)
        code = app.painter.face_ids.index(surface) + 1
        changes = [(x,y) for y in range(painted.get_height()) for x in range(painted.get_width())
                   if painted.get_at((x,y)) != original.get_at((x,y))]
        assert changes and all(app.painter.face_pick.get_at(pos).r == code for pos in changes)
        clone = BuildingModel.sample(app.settings, app.all_texture_names)
        clone.load_data(app.model.to_data())
        assert clone.exteriors == app.model.exteriors
        base, overlay, _ = app.painter.render(clone, separate_layers=True)
        base.blit(overlay, (0, 0))
        assert pygame.image.tobytes(base, 'RGBA') == pygame.image.tobytes(painted, 'RGBA')
        # 以前の版で保存された、線と画像が重なるデータも描画できる。
        app.model.overlays[(surface, columns//2, rows-1)] = 'village/building/exterior/window.png'
        legacy = BuildingModel.sample(app.settings, app.all_texture_names)
        legacy.load_data(app.model.to_data())
        app.painter.render(legacy)
        app.draw()
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=cell(columns//2, rows-1)))
        assert not app.model.exteriors
    finally:
        pygame.quit()


@pytest.mark.parametrize('surface', ['wall_south', 'wall_east', 'gable'])
def test_line_and_image_can_overlap_and_are_independently_editable(surface):
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['line.png', 'exterior/window.png'])
    model.paint_wall_area((0, 0), (3, 3), 'stone')
    start, end = (2, 3), (3, 5)
    model.paint_overlay_line(surface, (2, 4), (2, 4), 'line.png')
    old = dict(model.overlays)
    model.place_exterior(surface, start, end, 'exterior/window.png')
    assert len(model.exteriors) == 1 and model.overlays == old
    model.paint_overlay_line(surface, (0, 4), (3, 4), 'line.png')
    assert len(model.overlays) == 4 and len(model.exteriors) == 1
    assert model.erase_exterior(surface, (2, 4))
    assert len(model.overlays) == 4


def test_legacy_wall_and_gable_lines_can_coexist_with_images_on_l_shape():
    model = BuildingModel.sample(load_settings('building_builder.yml'), ['line.png', 'exterior/window.png'])
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                for z in range(3):
                    model.set_block(x, y, z, 'stone')
    model.overlays[('wall_south', 0, 0)] = 'line.png'
    model.place_exterior('wall_south_6', (0, 5), (0, 5), 'exterior/window.png')
    model.overlays[('gable', 2, 4)] = 'line.png'
    model.place_exterior('gable_section_0', (2, 4), (2, 4), 'exterior/window.png')
    assert len(model.exteriors) == 2
    assert len(model.overlays) == 2


def test_door_over_line_draws_in_front_and_keeps_line_on_removal(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (16, 16), (0, 220, 0, 255)).save(root / 'line.png')
    door = Image.new('RGBA', (16, 16), (0, 0, 0, 0))
    for y in range(16):
        for x in range(8):
            door.putpixel((x, y), (220, 0, 0, 255))
    door.save(root / 'door.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['line.png', 'door.png'])
    model.blocks.clear()
    model.set_block(0, 0, 0, model.wall_geometry_material)
    model.roof_enabled = False
    model.sunlight = {key: 100 for key in model.sunlight}
    model.paint_overlay_line('wall_south', (0, 1), (1, 1), 'line.png')
    model.place_exterior('wall_south', (0, 0), (1, 1), 'door.png')
    render = load_settings('renderer.yml')
    image, _ = BuildingPainter(settings, render['tile_width'], render['tile_height']).render(model)
    colors = {image.get_at((x, y))[:3] for y in range(image.get_height()) for x in range(image.get_width())}
    assert (220, 0, 0) in colors and (0, 220, 0) in colors
    assert model.erase_exterior('wall_south', (0, 0))
    assert len(model.overlays) == 2


def test_stacked_texture_layers_survive_render_and_reload(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (220, 30, 30, 255)).save(texture_folder(root) / 'base.png')
    Image.new('RGBA', (8, 8), (30, 220, 30, 255)).save(texture_folder(root) / 'upper.png')
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.blocks.clear()
        pos = (app.grid.left + 10, app.grid.top + 10)
        for name in (COMMON + 'base.png', COMMON + 'upper.png'):
            app.select_texture(app.texture_names.index(name))
            app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
            app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))
        assert app.model.blocks[(0, 0, 0)] == app.model.wall_geometry_material
        assert app.model.blocks[(0, 0, 1)] == app.model.wall_geometry_material
        app.action('mode_side')
        app.side_slice = 0
        rows = app.grid_dimensions()[1]
        for index, name in enumerate((COMMON + 'base.png', COMMON + 'upper.png')):
            app.select_texture(app.texture_names.index(name))
            app.paint_side((0, rows - 1 - 2 * index), (0, rows - 1 - 2 * index))
        clone = BuildingModel.sample(app.settings, app.all_texture_names)
        clone.load_data(app.model.to_data())
        image, _ = app.painter.render(clone)
        pixels = [image.get_at((x, y)) for y in range(image.get_height()) for x in range(image.get_width())]
        assert any(c.r > 150 and c.g < 80 for c in pixels)
        assert any(c.g > 150 and c.r < 80 for c in pixels)
    finally:
        pygame.quit()


def test_textured_wall_block_seams_are_not_outlined(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (200, 120, 80, 255)).save(root / 'wall.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        settings = load_settings('building_builder.yml')
        model = BuildingModel.sample(settings, ['wall.png'])
        model.blocks.clear()
        model.roof_enabled = False
        model.sunlight = {key: 100 for key in model.sunlight}
        for x in (0, 1):
            for z in (0, 1):
                model.set_block(x, 1, z, 'texture:wall.png')
        render = load_settings('renderer.yml')
        painter = BuildingPainter(settings, render['tile_width'], render['tile_height'])
        image, grid = painter.render(model)
        fx, fy = grid['front_corner']
        def point(x, y, z):
            return (round(fx+(x-y)*render['tile_width']/2),
                    round(fy+(x+y-2*model.size)*render['tile_height']/2-z*render['tile_height']))
        for position in (point(1, 2, 0.5), point(0.5, 2, 1)):
            assert image.get_at(position)[:3] == (200, 120, 80)
        base, overlay, _ = painter.render(model, separate_layers=True)
        base.blit(overlay, (0, 0))
        assert pygame.image.tobytes(base, 'RGBA') == pygame.image.tobytes(image, 'RGBA')
    finally:
        pygame.quit()


@pytest.mark.parametrize('axis', ['x', 'y'])
def test_gable_and_wall_join_without_outline(tmp_path, monkeypatch, axis):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (190, 140, 90, 255)).save(root / 'wall.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        settings = load_settings('building_builder.yml')
        model = BuildingModel.sample(settings, ['wall.png'])
        model.roof_axis = axis
        model.wall_texture = model.gable_texture = 'wall.png'
        model.sunlight = {key: 100 for key in model.sunlight}
        config = load_settings('renderer.yml')
        painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
        image, grid = painter.render(model)
        fx, fy = grid['front_corner']
        x, y, z = ((1.5, 4, 3) if axis == 'y' else (4, 1.5, 3))
        pos = (round(fx+(x-y)*config['tile_width']/2),
               round(fy+(x+y-2*model.size)*config['tile_height']/2-z*config['tile_height']))
        assert image.get_at(pos)[:3] == (190, 140, 90)
        base, overlay, _ = painter.render(model, separate_layers=True)
        base.blit(overlay, (0, 0))
        assert pygame.image.tobytes(base, 'RGBA') == pygame.image.tobytes(image, 'RGBA')
    finally:
        pygame.quit()


@pytest.mark.parametrize('l_shape', [False, True])
def test_roof_texture_rotation_flip_and_fascia_controls_roundtrip(tmp_path, monkeypatch, l_shape):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    tile = Image.new('RGBA', (8, 8), (250, 0, 0, 255))
    for x in range(4, 8):
        for y in range(8):
            tile.putpixel((x, y), (0, 180, 220, 255))
    for x in range(2):
        for y in range(2):
            tile.putpixel((x, y), (20, 240, 20, 255))
    tile.save(texture_folder(root) / 'pattern.png')
    pattern = COMMON + 'pattern.png'
    monkeypatch.setattr('tool.building_builder.TEXTURE_ROOT', root)
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.texture_refresh_at = float('inf')
        if l_shape:
            app.model.resize(8)
            app.model.blocks.clear()
            for y in range(6):
                for x in range(6):
                    if x < 3 or y < 3:
                        for z in range(3):
                            app.model.set_block(x, y, z, app.model.wall_geometry_material)
        assert {'texture_fascia', 'texture_fascia_clear', 'roof_texture_rotate', 'roof_texture_flip'} <= {
            action for _, _, action in app.buttons}
        app.action('texture_roof')
        app.action('texture_fascia')
        assert app.model.fascia_texture == pattern
        baseline, _ = app.painter.render(app.model)
        app.action('roof_texture_rotate')
        assert app.model.roof_texture_rotation == 90
        rotated, _ = app.painter.render(app.model)
        assert pygame.image.tobytes(rotated, 'RGBA') != pygame.image.tobytes(baseline, 'RGBA')
        app.action('roof_texture_flip')
        assert app.model.roof_texture == 'horizontal:' + pattern
        transformed, _ = app.painter.render(app.model)
        assert pygame.image.tobytes(transformed, 'RGBA') != pygame.image.tobytes(rotated, 'RGBA')
        clone = BuildingModel.sample(app.settings, app.all_texture_names)
        clone.load_data(app.model.to_data())
        assert clone.roof_texture_rotation == 90 and clone.roof_texture == 'horizontal:' + pattern
        assert clone.fascia_texture == pattern
        assert pygame.image.tobytes(app.painter.render(clone)[0], 'RGBA') == pygame.image.tobytes(transformed, 'RGBA')
        old_data = clone.to_data()
        del old_data['roof_texture_rotation']
        clone.load_data(old_data)
        assert clone.roof_texture_rotation == 0
        app.action('texture_fascia_clear')
        app.action('texture_roof_clear')
        assert app.model.fascia_texture is None and app.model.roof_texture_rotation == 0
    finally:
        pygame.quit()


def test_roof_and_gable_ignore_lower_terrace(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (180, 120, 80, 255)).save(root / 'wall.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        settings = load_settings('building_builder.yml')
        model = BuildingModel.sample(settings, ['wall.png'])
        model.resize(8)
        model.blocks.clear()
        for y in range(2, 6):
            for x in range(2, 6):
                if x in (2, 5) or y in (2, 5):
                    for z in range(4):
                        model.set_block(x, y, z, model.wall_geometry_material)
        assert model.roof_geometry() == (2, 2, 6, 6, 4)
        config = load_settings('renderer.yml')
        painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
        painter.render(model)
        original_face_pick = pygame.image.tobytes(painter.face_pick, 'RGBA')
        for y in range(1, 7):
            for x in range(1, 7):
                if x in (1, 6) or y in (1, 6):
                    model.set_block(x, y, 0, 'stone')
        assert model.roof_geometry() == (2, 2, 6, 6, 4)
        assert model.overlay_bounds('gable') == (8, model.roof_rise*2)
        painter.render(model)
        # 低い床・壁の追加で三角壁や屋根の選択領域は移動しない。
        gable = painter.face_ids.index('gable')+1
        new = painter.face_pick
        old = pygame.image.frombytes(original_face_pick, new.get_size(), 'RGBA')
        assert all((new.get_at((x,y)).r == gable) == (old.get_at((x,y)).r == gable)
                   for y in range(new.get_height()) for x in range(new.get_width()))
        clone = BuildingModel.sample(settings, ['wall.png'])
        clone.load_data(model.to_data())
        assert clone.roof_geometry() == model.roof_geometry() and clone.blocks == model.blocks
    finally:
        pygame.quit()


def test_l_roof_uses_highest_blocks_and_recalculates_when_height_changes():
    model = BuildingModel.sample(load_settings('building_builder.yml'))
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            model.set_block(x, y, 0, 'stone')
            if x < 3 or y < 3:
                model.set_block(x, y, 1, 'stone')
                model.set_block(x, y, 2, 'stone')
    assert len(model.l_roof_sections()) == 2
    original = model.l_roof_sections()
    model.set_block(0, 5, 2, None)
    assert model.l_roof_sections() != original
    model.set_block(0, 5, 2, 'stone')
    assert model.l_roof_sections() == original


def test_mixed_half_and_full_blocks_stack_remove_and_roundtrip():
    model = BuildingModel.sample(load_settings('building_builder.yml'))
    model.blocks.clear()
    model.add_block_on_top(0, 0, 'stone', 0.5)
    model.add_block_on_top(0, 0, 'stone', 1)
    model.add_block_on_top(0, 0, 'stone', 0.5)
    assert model.column_height(0, 0) == 2
    assert model.blocks[(0, 0, 0)] == 'stone'
    assert model.blocks[(0, 0, 0.5)] == 'stone'
    assert model.blocks[(0, 0, 1.5)] == 'stone'
    assert model.material_at(0, 0, 1.25) == 'stone'
    assert model.material_at(0, 0, 1.75) == 'stone'
    clone = BuildingModel.sample(load_settings('building_builder.yml'))
    clone.load_data(model.to_data())
    assert clone.blocks == model.blocks and clone.block_heights == model.block_heights
    clone.remove_top_block(0, 0)
    assert clone.column_height(0, 0) == 1.5 and clone.top_block(0, 0) == (0.5, 'stone')
    clone.remove_top_block(0, 0)
    assert clone.column_height(0, 0) == 0.5 and clone.top_block(0, 0) == (0, 'stone')
    with pytest.raises(ValueError, match='重な'):
        clone.set_block(0, 0, 0.5, 'stone', 1)
        clone.set_block(0, 0, 1, 'wood', 0.5)


def test_garden_mode_stacks_halves_without_changing_walls_or_roof(monkeypatch):
    monkeypatch.setattr(BuildingBuilder, 'restore_last_project', lambda self: None)
    pygame.init()
    try:
        app = BuildingBuilder(pygame.display.set_mode((1400, 900)))
        app.model.blocks.clear()
        app.model.add_block_on_top(2, 2, 'wood', 1)
        roof = app.model.roof_geometry()
        app.action('block_height')
        assert app.block_height == 1
        app.action('mode_garden')
        app.material = 'stone'
        app.action('block_height')
        assert app.block_height == 0.5
        pos = (app.grid.left + 10, app.grid.top + 10)
        app.event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
        app.event(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))
        assert app.model.garden_model().column_height(0, 0) == 0.5
        assert app.model.roof_geometry() == roof
        clone = BuildingModel.sample(app.settings, app.all_texture_names)
        clone.load_data(app.model.to_data())
        assert clone.garden_blocks == app.model.garden_blocks
        assert clone.garden_heights == app.model.garden_heights
        app.draw()
        app.action('mode_build')
        assert app.block_height == 1
    finally:
        pygame.quit()


def test_garden_only_can_render_without_creating_a_roof():
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings)
    model.blocks.clear()
    model.garden_model().add_block_on_top(0, 0, 'stone', 0.5)
    config = load_settings('renderer.yml')
    image, _ = BuildingPainter(settings, config['tile_width'], config['tile_height']).render(model)
    assert image.get_bounding_rect().width > 0
    assert model.roof_geometry() is None


def test_garden_half_blocks_do_not_hide_wall_overlay(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    Image.new('RGBA', (8, 8), (255, 0, 255, 255)).save(root / 'overlay.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['overlay.png'])
    model.blocks.clear()
    model.roof_enabled = False
    model.sunlight = {key: 100 for key in model.sunlight}
    model.set_block(1, 1, 0, 'stone')
    model.paint_overlay_line('wall_south', (0, 1), (0, 1), 'overlay.png')
    config = load_settings('renderer.yml')
    painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
    without_garden, _ = painter.render(model)
    garden = model.garden_model()
    garden.add_block_on_top(1, 1, 'wood', 0.5)
    garden.add_block_on_top(1, 2, 'wood', 0.5)
    with_garden, _ = painter.render(model)
    magenta = lambda image: sum(image.get_at((x, y))[:3] == (255, 0, 255)
                                for y in range(image.get_height()) for x in range(image.get_width()))
    assert magenta(without_garden) > 0
    assert magenta(with_garden) > 0
    assert model.blocks[(1, 1, 0)] == 'stone'
    assert model.garden_blocks[(1, 1, 0)] == 'wood'


@pytest.mark.parametrize('side', ['wall_south', 'wall_east'])
def test_door_image_stays_visible_over_adjacent_garden_half_block(tmp_path, monkeypatch, side):
    from PIL import Image

    Image.new('RGBA', (8, 8), (255, 0, 255, 255)).save(tmp_path / 'door.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', tmp_path)
    settings = load_settings('building_builder.yml')
    model = BuildingModel.sample(settings, ['door.png'])
    model.blocks.clear()
    model.roof_enabled = False
    model.sunlight = {key: 100 for key in model.sunlight}
    model.set_block(1, 1, 0, 'stone')
    model.place_exterior(side, (0, 0), (1, 1), 'door.png')
    garden = model.garden_model()
    garden.add_block_on_top(*( (1, 2) if side == 'wall_south' else (2, 1) ), 'wood', 0.5)
    painter = BuildingPainter(settings, 64, 32)
    base, overlay, _ = painter.render(model, separate_layers=True)
    assert any(overlay.get_at((x, y))[:3] == (255, 0, 255) and overlay.get_at((x, y)).a
               for y in range(overlay.get_height()) for x in range(overlay.get_width()))
    merged = base.copy()
    merged.blit(overlay, (0, 0))
    final, _ = painter.render(model)
    assert pygame.image.tobytes(merged, 'RGBA') == pygame.image.tobytes(final, 'RGBA')


def test_half_block_surface_uses_upper_half_of_wall_texture(tmp_path, monkeypatch):
    from PIL import Image
    root = tmp_path / 'texture'
    root.mkdir()
    texture = Image.new('RGBA', (8, 8), (200, 0, 0, 255))
    for y in range(4, 8):
        for x in range(8):
            texture.putpixel((x, y), (0, 0, 200, 255))
    texture.save(root / 'wall.png')
    monkeypatch.setattr('game.system.renderer.TEXTURE_ROOT', root)
    pygame.init()
    try:
        settings = load_settings('building_builder.yml')
        model = BuildingModel.sample(settings, ['wall.png'])
        model.blocks.clear()
        model.roof_enabled = False
        model.sunlight = {key: 100 for key in model.sunlight}
        model.add_block_on_top(1, 1, 'texture:wall.png', 0.5)
        config = load_settings('renderer.yml')
        painter = BuildingPainter(settings, config['tile_width'], config['tile_height'])
        image, grid = painter.render(model)
        fx, fy = grid['front_corner']
        x, y, z = 1.5, 2, 0.25
        pos = (round(fx+(x-y)*config['tile_width']/2),
               round(fy+(x+y-2*model.size)*config['tile_height']/2-z*config['tile_height']))
        assert image.get_at(pos)[:3] == (200, 0, 0)
        base, overlay, _ = painter.render(model, separate_layers=True)
        base.blit(overlay, (0, 0))
        assert pygame.image.tobytes(base, 'RGBA') == pygame.image.tobytes(image, 'RGBA')
    finally:
        pygame.quit()


def test_half_height_wall_accepts_exterior_and_maintains_occupancy():
    model = BuildingModel.sample(load_settings('building_builder.yml'), ['exterior/window.png'])
    model.blocks.clear()
    for x in (0, 1):
        model.add_block_on_top(x, 1, 'stone', 0.5)
    assert model.overlay_bounds('wall_south') == (4, 1)
    model.place_exterior('wall_south', (0, 0), (1, 0), 'exterior/window.png')
    assert len(model.exteriors) == 1
    assert model.erase_exterior('wall_south', (0, 0))
    assert not model.exteriors
    model.clear_area((0, 1), (1, 1))
    assert not model.block_heights


def test_l_roof_follows_equal_upper_surfaces_of_mixed_height_blocks():
    model = BuildingModel.sample(load_settings('building_builder.yml'))
    model.resize(8)
    model.blocks.clear()
    for y in range(6):
        for x in range(6):
            if x < 3 or y < 3:
                model.set_block(x, y, 0, 'stone')
                if (x+y) % 2:
                    model.set_block(x, y, 1, 'wood', 0.5)
                    model.set_block(x, y, 1.5, 'wood', 0.5)
                else:
                    model.set_block(x, y, 1, 'wood')
    assert model.roof_geometry() == (0, 0, 6, 6, 2)
    assert len(model.l_roof_sections()) == 2
    sections = model.l_roof_sections()
    model.remove_top_block(0, 5)
    assert model.l_roof_sections() != sections
    model.add_block_on_top(0, 5, 'wood', 0.5)
    assert model.l_roof_sections() == sections
