from pathlib import Path

from PIL import Image
import pytest

from game.system.texture_sprite import FRAME_COUNT_KEY
from tool.building_align import FORMATS, aligned_image, read_frames, save_frames


def test_base_points_are_mapped_to_iso_grid():
    image = Image.new('RGBA', (256, 256))
    for point, color in (((20, 150), 'red'), ((120, 210), 'lime'), ((220, 130), 'blue')):
        for y in range(point[1] - 2, point[1] + 3):
            for x in range(point[0] - 2, point[0] + 3):
                image.putpixel((x, y), Image.new('RGBA', (1, 1), color).getpixel((0, 0)))
    result = aligned_image(image, [(20, 150), (120, 210), (220, 130)], FORMATS[0])
    assert result.getpixel((0, 191))[:3] == (255, 0, 0)
    assert result.getpixel((128, 255))[:3] == (0, 255, 0)
    assert result.getpixel((255, 191))[:3] == (0, 0, 255)


def test_animation_frames_survive_alignment_and_export(tmp_path: Path):
    source = [Image.new('RGBA', (256, 256), color) for color in ('red', 'blue')]
    path = tmp_path / 'building.png'
    save_frames(source, path)
    frames = read_frames(path)
    result = [aligned_image(frame, [(0, 191), (128, 255), (256, 191)], FORMATS[0]) for frame in frames]
    output = tmp_path / 'aligned.png'
    save_frames(result, output)
    with Image.open(output) as image:
        assert int(image.info[FRAME_COUNT_KEY]) == 2
    frames = read_frames(output)
    assert len(frames) == 2
    assert frames[0].getpixel((128, 191))[:3] == (255, 0, 0)
    assert frames[1].getpixel((128, 191))[:3] == (0, 0, 255)


def test_rejects_collinear_base_points():
    with pytest.raises(ValueError):
        aligned_image(Image.new('RGBA', (10, 10)), [(1, 1), (2, 2), (3, 3)], FORMATS[0])


def test_alignment_keeps_vertical_lines_vertical_when_front_is_off_center():
    from tool.building_align import inverse_transform

    horizontal, shear, _, _, vertical, _ = inverse_transform(
        [(20, 150), (150, 210), (220, 130)], FORMATS[0])
    assert horizontal > 0
    assert vertical > 0
    assert shear == 0


def test_batch_preserves_source_and_records_footprint_for_padded_image(tmp_path, monkeypatch):
    import pygame
    from PIL import ImageDraw
    from game.system.gameplay.dungeon import Dungeon
    from game.system.gameplay.dungeon.dungeon import Building
    from game.system.renderer import DungeonRenderer
    from game.system.texture_sprite import load_building_grid
    from tool.building_align import process_directory

    source_dir = tmp_path / 'input'
    output_dir = tmp_path / 'output'
    source_dir.mkdir()
    image = Image.new('RGBA', (256, 256))
    draw = ImageDraw.Draw(image)
    draw.polygon([(0, 80), (128, 20), (255, 80), (235, 175), (128, 225), (20, 175)], fill='red')
    source = source_dir / 'house.png'
    image.save(source)
    before = source.read_bytes()
    assert process_directory(source_dir, output_dir) == 0
    result = output_dir / 'house_aligned.png'
    assert source.read_bytes() == before
    grid = load_building_grid(result)
    assert grid['footprint_tiles'] == 4
    assert grid['canvas'] == [512, 512]
    monkeypatch.setattr('game.system.renderer.BUILDING_ROOT', output_dir)
    pygame.init()
    try:
        renderer = DungeonRenderer(pygame.display.set_mode((640, 480)))
        world = Dungeon(10, 10)
        building = Building(result.name, (1, 1), (4, 4), (1, 1), (0.5, 1), 1)
        _, _, aligned = renderer._building_pose(world, building)
        assert aligned
        assert renderer._building_grids[result.name]['footprint_tiles'] == 4
    finally:
        pygame.quit()
    old_output = result.read_bytes()
    assert process_directory(source_dir, output_dir) == 0
    assert result.read_bytes() == old_output
