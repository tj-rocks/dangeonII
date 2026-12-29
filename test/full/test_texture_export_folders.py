from game.system import texture_export


def test_texture_originals_export_to_parent_folder(tmp_path, monkeypatch):
    texture_root = tmp_path / 'texture'
    source_dir = texture_root / 'village' / 'common' / 'wood' / 'asperite'
    source_dir.mkdir(parents=True)
    source = source_dir / 'wood.aseprite'
    source.write_bytes(b'original')
    calls = []
    monkeypatch.setattr(texture_export, 'TEXTURE_ROOT', texture_root)
    monkeypatch.setattr(texture_export, '_export_sprite', lambda src, dst, exe: calls.append((src, dst)))

    assert texture_export.export_texture_sprites(texture_root, executable='aseprite') == 1
    assert calls == [(source, texture_root / 'village' / 'common' / 'wood' / 'wood.sprite.png')]


def test_shared_textures_work_on_void_and_overlay():
    from game.system.gameplay.dungeon.fixed_map import build_fixed_map

    data = {'terrain': [[0, 2]], 'elevations': [[0, 0]], 'player_start': [0, 0],
            'stairs': [], 'npcs': {}, 'portals': {},
            'textures': [[None, 'stone/rock.sprite.png']],
            'surface_overlays': [{'position': [0, 0], 'texture': 'wood/wood1.sprite.png',
                                  'height': 0, 'opacity': 100}]}
    world = build_fixed_map(data)
    assert world.void_styles[1, 0] == 'stone/rock.sprite.png'
    assert world.surface_overlays[0, 0][0] == 'wood/wood1.sprite.png'


def test_every_village_texture_brush_lists_shared_materials(tmp_path, monkeypatch):
    import pygame
    from tool import village_editor

    for category in ('stone', 'wood'):
        folder = tmp_path / 'village' / 'common' / category
        folder.mkdir(parents=True)
        pygame.image.save(pygame.Surface((2, 2)), folder / 'sample.png')
    monkeypatch.setattr(village_editor, 'TEXTURE_ROOT', tmp_path)
    editor = village_editor.VillageEditor.__new__(village_editor.VillageEditor)
    editor.texture_ids = ()
    editor.data = {}
    editor.texture_flips = {'Pillar': None}
    for brush in editor.TEXTURE_BRUSHES:
        editor.brush = brush
        editor._reload_textures()
        assert set(editor.texture_ids) == {None, 'village/common/stone/sample.png',
                                          'village/common/wood/sample.png'}


def test_editor_catalogs_include_only_their_own_and_common_assets(tmp_path):
    import pygame
    from game.system.texture_sprite import editor_texture_paths

    for name in ('village/common/wood/wood.png', 'village/water/water.png', 'village/building/window/window.png',
                 'village/exterior/prop.png', 'village/stair/stairs.png', 'dungeon/stone/dungeon.png',
                 'village/common/wood/asperite/reference.png'):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        pygame.image.save(pygame.Surface((2, 2)), path)
    names = lambda editor: {path.relative_to(tmp_path).as_posix()
                            for path in editor_texture_paths(tmp_path, editor)}
    assert names('village') == {'village/common/wood/wood.png', 'village/water/water.png'}
    assert names('building') == {'village/common/wood/wood.png', 'village/building/window/window.png'}
