"""ダンジョンメーカー: 定義の検証・保存・プレビュー生成をゲーム実体の生成器で確認する。"""
import math
import shutil
from uuid import uuid4

import pygame
import pytest
import yaml

from game.system.configuration import SETTINGS_DIR, load_settings
from tool.dungeon_maker import (GAME_ROOT, DungeonDocument, DungeonMaker, dungeon_directory, initial_window_size,
                                list_dungeons, texture_catalog, used_terrain, zoomed_window_size)


@pytest.fixture
def dungeon_textures():
    """ダンジョン用素材の置き場に、テスト専用の一時フォルダだけを作り、終了時に消す。"""
    root = GAME_ROOT / load_settings('dungeon_maker.yml')['texture_root']
    sandbox = root / f'pytest_{uuid4().hex}'
    names = {'floor': 'stone/stone1', 'corridor': 'stone/stone4', 'wall': 'brick/renga2'}
    paths = {}
    try:
        for key, name in names.items():
            path = sandbox / f'{name}.sprite.png'
            path.parent.mkdir(parents=True, exist_ok=True)
            image = pygame.Surface((4, 4))
            image.fill((60 + 50 * len(paths), 90, 140))
            pygame.image.save(image, path)
            paths[key] = path.relative_to(GAME_ROOT).as_posix()
        source = sandbox / 'stone' / 'asperite' / 'source.sprite.png'
        source.parent.mkdir()
        pygame.image.save(pygame.Surface((4, 4)), source)
        yield paths
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


@pytest.fixture
def ui(dungeon_textures):
    return load_settings('dungeon_maker.yml')


@pytest.fixture
def document(ui):
    doc = DungeonDocument.new('test_dungeon', ui=ui)
    doc.set_max_floor(20)
    return doc


def floors(doc):
    return [r['floors'] for r in doc.ranges]


def test_range_edits_always_cover_all_floors_without_gaps(document):
    document.split(0)
    document.split(1)
    assert floors(document) == [[1, 10], [11, 15], [16, 20]]
    document.set_end(0, 99)
    assert floors(document) == [[1, 14], [15, 15], [16, 20]]  # 次の範囲を最低1階残す
    document.set_end(1, 1)
    assert floors(document) == [[1, 14], [15, 15], [16, 20]]  # 開始階より前へは動かせない
    document.set_end(2, 1)
    assert floors(document)[2] == [16, 20]  # 最後の範囲の終了はmax_floor固定
    assert document.merge(1) == 0
    assert floors(document) == [[1, 15], [16, 20]]
    document.set_max_floor(5)
    assert floors(document) == [[1, 5]]
    document.check_structure()
    assert document.split(0) == 1 and floors(document) == [[1, 3], [4, 5]]
    single = DungeonDocument.new('one_floor', ui=document.ui)
    single.set_max_floor(1)
    assert single.split(0) == -1 and single.merge(0) == -1


def test_structure_errors_are_rejected_without_defaults(document):
    data = document.to_data()
    data['ranges'][0]['floors'] = [2, 20]
    with pytest.raises(ValueError, match='floors'):
        DungeonDocument('test_dungeon', data, ui=document.ui)
    data = document.to_data()
    data['ranges'][0]['pattern'] = 'missing_pattern'
    with pytest.raises(ValueError, match='不明な生成パターン'):
        DungeonDocument('test_dungeon', data, ui=document.ui)
    data = document.to_data()
    data['ranges'][0]['textures']['floor'] = ['assets/texture/missing.sprite.png']
    with pytest.raises(ValueError, match='画像がありません'):
        DungeonDocument('test_dungeon', data, ui=document.ui)
    data = document.to_data()
    data['ranges'][0]['textures']['floor'] = ['../value/setting.yml']
    with pytest.raises(ValueError, match='画像がありません'):
        DungeonDocument('test_dungeon', data, ui=document.ui)
    data = document.to_data()
    del data['ranges'][0]['terrain']['width']
    with pytest.raises(ValueError, match='terrain'):
        DungeonDocument('test_dungeon', data, ui=document.ui)
    data = document.to_data()
    data['extra'] = 1
    with pytest.raises(ValueError, match='name・max_floor・ranges'):
        DungeonDocument('test_dungeon', data, ui=document.ui)
    with pytest.raises(ValueError, match='ダンジョンID'):
        DungeonDocument('Bad-ID', document.to_data(), ui=document.ui)


def test_tutorial_fixed_floor_and_shared_settings_survive_editor_roundtrip():
    document = DungeonDocument.load('test_tutorial_dungeon')
    assert not document.modified  # コメント・書式が違うだけでは未保存扱いにしない
    data = document.to_data()
    assert data['fixed_floors'] == {5: 'tutorial_gateway'}
    assert data['defaults']['enemies'] == ['fuguu']
    assert document.ranges[0]['textures'] == {kind: [] for kind in document.ui['texture_kinds']}
    data['ranges'][0]['bgm'] = 'Guild Work Song.mp3'
    data['ranges'][0]['texture_playback'] = {'wall_upper': 'animate'}
    entry = DungeonDocument('test_tutorial_dungeon', data).to_data()['ranges'][0]
    assert entry['bgm'] == 'Guild Work Song.mp3'
    assert entry['texture_playback'] == {'wall_upper': 'animate'}


def test_floor_overrides_keep_other_dungeon_defaults(dungeon_textures):
    document = DungeonDocument.load('test_dungeon_1')
    data = document.to_data()
    assert data['ranges'][0] == {'floors': [1, 3]}
    last = data['max_floor']
    data['ranges'] = [{'floors': [1, 2]}, {'floors': [3, last],
                    'terrain': {'section_count': 3},
                    'textures': {'corridor': [dungeon_textures['corridor']]}}]
    edited = DungeonDocument('test_dungeon_1', data)
    assert edited.ranges[1]['terrain']['section_count'] == 3
    assert edited.ranges[1]['terrain']['width'] == data['defaults']['terrain']['width']
    assert edited.ranges[1]['textures']['floor'] == data['defaults']['textures']['floor']
    saved = edited.to_data()['ranges'][1]
    assert saved['terrain'] == {'section_count': 3}
    assert set(saved['textures']) == {'corridor'}


def test_terrain_edits_clamp_to_limits_and_keep_corridor_odd(document):
    document.adjust(0, 'corridor_width', 1, 10)
    assert document.ranges[0]['terrain']['corridor_width'] == 9
    document.adjust(0, 'corridor_width', -1)
    assert document.ranges[0]['terrain']['corridor_width'] % 2 == 1
    document.adjust(0, 'adjacent_probability', 1, 100)
    assert document.ranges[0]['terrain']['adjacent_probability'] == 1.0
    document.adjust(0, 'width', -1, 1000)
    assert document.ranges[0]['terrain']['width'] == document.ui['limits']['width'][0]
    levels = document.ranges[0]['terrain']['elevation_candidates']
    for level in list(levels)[1:]:
        document.toggle_elevation(0, level)
    document.toggle_elevation(0, levels[0])  # 最後の1つは外せない
    assert len(document.ranges[0]['terrain']['elevation_candidates']) == 1
    index = document.add_section_size(0)
    assert document.remove_section_size(0, index) == index - 1


def test_invalid_terrain_fails_through_existing_generator_validation(document):
    document.ranges[0]['terrain']['corridor_width'] = 9  # 部屋の最小辺6を超える
    with pytest.raises(ValueError, match='通路幅'):
        document.validate()


@pytest.mark.parametrize('pattern', ['flat_maze', 'elevated_maze', 'open_plaza', 'terraces', 'islands_and_bridges'])
def test_preview_generation_uses_existing_generator_with_range_settings(ui, pattern):
    doc = DungeonDocument.new('preview_test', ui=ui)
    terrain = doc.ranges[0]['terrain']
    terrain.update(width=40, height=40, section_count=4, section_sizes=[[6, 6], [8, 8]])
    doc.set_pattern(0, pattern)
    generator = dungeon = None
    for seed in range(30):  # 配置に失敗するseedは既存生成器がエラーにする仕様
        try:
            generator = doc.generator_for(0, seed)
            dungeon = generator.generate()
            break
        except ValueError:
            continue
    assert dungeon is not None
    assert (dungeon.width, dungeon.height) == (40, 40)
    assert generator.generate().terrain == dungeon.terrain  # 同じseedなら再現する
    if pattern == 'elevated_maze':
        heights = {h for row in dungeon.elevations for h in row if h}
        assert len(heights) > 1  # 高低差の候補が実際に反映される
    if pattern == 'flat_maze':
        assert doc.world_for(0, 7)['generation']['section_count'] == 4


def test_used_terrain_marks_pattern_fixed_values_as_unused():
    patterns = load_settings('dungeon_patterns.yml')['patterns']
    assert 'corridor_width' not in used_terrain(patterns['islands_and_bridges'])
    assert 'elevation_candidates' in used_terrain(patterns['elevated_maze'])
    assert 'section_count' not in used_terrain(patterns['open_plaza'])


def test_save_is_explicit_atomic_and_never_overwrites_other_files(document, tmp_path):
    assert list_dungeons(document.ui, tmp_path) == []
    path = document.save(tmp_path)
    assert path == tmp_path / 'test_dungeon.yml' and yaml.safe_load(path.read_text())['max_floor'] == 20
    assert not [p for p in tmp_path.iterdir() if p.name.startswith('.dungeon-')]
    assert not document.modified
    reloaded = DungeonDocument.load('test_dungeon', tmp_path, ui=document.ui)
    assert reloaded.to_data() == document.to_data()
    other = DungeonDocument.new('test_dungeon', ui=document.ui)
    with pytest.raises(ValueError, match='既に存在'):
        other.save(tmp_path)
    reloaded.set_max_floor(30)
    path.write_text(path.read_text() + '\n# edited elsewhere\n')
    with pytest.raises(ValueError, match='変更されています'):
        reloaded.save(tmp_path)
    reloaded.dungeon_id = 'copy_dungeon'
    reloaded.save(tmp_path)
    assert list_dungeons(document.ui, tmp_path) == ['copy_dungeon', 'test_dungeon']


def test_invalid_document_is_not_written(document, tmp_path):
    document.ranges[0]['terrain']['corridor_width'] = 9
    with pytest.raises(ValueError):
        document.save(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_village_textures_are_rejected_in_dungeon_definitions(ui):
    document = DungeonDocument.new('village_texture', ui=ui)
    data = document.to_data()
    data['ranges'][0]['textures']['floor'] = ['assets/texture/village/common/stone/stone1.sprite.png']
    with pytest.raises(ValueError, match='画像がありません'):
        DungeonDocument('village_texture', data, ui=ui)


def test_shipped_dungeon_definitions_do_not_reference_village_textures():
    for path in sorted((SETTINGS_DIR / 'dungeons').glob('*.yml')):
        assert 'assets/texture/village' not in path.read_text(encoding='utf-8'), path.name


def test_texture_catalog_lists_only_dungeon_assets_without_aseprite_sources(ui, dungeon_textures):
    assert ui['texture_root'] == 'assets/texture/dungeon'
    catalog = texture_catalog(ui)
    assert set(dungeon_textures.values()) <= set(catalog)
    assert all(p.startswith('assets/texture/dungeon/') and p.endswith('.sprite.png') and '/asperite/' not in p
               for p in catalog)
    doc = DungeonDocument.new('texture_test', ui=ui)
    doc.toggle_texture(0, 'floor', catalog[0])
    doc.toggle_texture(0, 'wall_upper', catalog[0])
    doc.check_structure()
    doc.toggle_texture(0, 'floor', catalog[0])
    assert doc.ranges[0]['textures']['floor'] == [] and doc.ranges[0]['textures']['wall_upper'] == [catalog[0]]


def test_sample_dungeon_definition_is_valid():
    assert 'sample_dungeon' in list_dungeons(load_settings('dungeon_maker.yml'))
    DungeonDocument.load('sample_dungeon').validate()


@pytest.fixture
def maker(monkeypatch, tmp_path, ui):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    try:
        screen = pygame.display.set_mode(ui['window'])
        instance = DungeonMaker(screen, directory=tmp_path)
        # 速く確実に生成できる小さな平坦迷宮で、操作の確認を決定的にする。
        instance.document.set_pattern(0, 'flat_maze')
        instance.document.ranges[0]['terrain'].update(
            width=40, height=40, section_count=3, section_sizes=[[6, 6], [8, 8]])
        regenerate_ok(instance)
        yield instance
    finally:
        pygame.quit()


def regenerate_ok(maker):
    """配置に失敗するseedは既存生成器がエラーにするため、成功するseedまで進める。"""
    for seed in range(40):
        maker.seed = seed
        maker.regenerate()
        if maker.preview_error is None:
            return
    raise AssertionError(maker.status)


def click(maker, label, *, nth=0):
    controls = [c for c in maker.controls() if c['label'] == label and c.get('action')]
    controls[nth]['action'](1)


def test_maker_generates_preview_edits_mark_stale_and_save_only_on_click(maker, tmp_path):
    assert maker.dungeon is not None and maker.overview is not None and not maker.stale
    assert pygame.mask.from_threshold(maker.preview, maker.colors['panel'], (1, 1, 1, 255)).count() < \
        maker.preview.get_width() * maker.preview.get_height()
    before = maker.document.ranges[0]['terrain']['width']
    click(maker, '+', nth=2)  # 0: Max floor, 1: Pattern, 2: Width
    assert maker.document.ranges[0]['terrain']['width'] == before + 1
    assert maker.stale and list(tmp_path.iterdir()) == []
    regenerate_ok(maker)
    assert not maker.stale and maker.dungeon.width == before + 1
    maker.draw()
    click(maker, '分割')
    assert len(maker.document.ranges) == 2
    click(maker, '保存')
    assert [p.name for p in tmp_path.iterdir()] == ['dungeon_1.yml']
    assert '保存しました' in maker.status


def test_maker_texture_selection_changes_preview_and_clear_restores_colors(maker, ui):
    plain = pygame.image.tobytes(maker.preview, 'RGB')
    click(maker, '素材')
    for slot in ('床', '通路'):
        click(maker, slot)
        click(maker, '全解除')
    maker.catalog = [p for p in maker.catalog if 'stone' in p][:1]
    maker.catalog_scroll = 0
    for slot in ('床', '通路', '壁上段', '壁下段', '壁の下', '階段', '柱'):
        click(maker, slot)
        maker.controls()  # 描画で使う一覧を生成できる
        row = [c for c in maker.controls() if c.get('hover')][0]  # 範囲行ではなく画像一覧の行
        row['action'](1)
    assert all(maker.document.ranges[0]['textures'][k] == maker.catalog for k in ui['texture_kinds'])
    maker.regenerate()
    assert pygame.image.tobytes(maker.preview, 'RGB') != plain
    maker.draw()
    for slot in ('床', '通路', '壁上段', '壁下段', '壁の下', '階段', '柱'):
        click(maker, slot)
        click(maker, '全解除')
    maker.regenerate()
    assert pygame.image.tobytes(maker.preview, 'RGB') == plain


def test_maker_reports_invalid_terrain_and_blocks_save(maker, tmp_path):
    maker.document.ranges[0]['terrain']['corridor_width'] = 9
    maker.regenerate()
    assert maker.preview_error and '生成に失敗' in maker.status
    click(maker, '保存')
    assert maker.status.startswith('保存に失敗') and list(tmp_path.iterdir()) == []


def test_shared_and_range_content_settings_remain_independent(maker):
    doc = maker.document
    assert doc.split(0) == 1
    click(maker, 'BGM・敵')
    click(maker, '選択中の範囲')
    maker.index = 1
    maker._set_bgm('silent')
    click(maker, '共通設定（全範囲）')
    maker._set_bgm('Guild Work Song.mp3')
    assert doc.effective(0, 'bgm') == ('Guild Work Song.mp3', True)
    assert doc.effective(1, 'bgm') == (None, False)
    click(maker, '選択中の範囲')
    maker._set_bgm('inherit')
    assert doc.effective(1, 'bgm') == ('Guild Work Song.mp3', True)
    doc.set_playback(1, 'wall_upper', 'animate')
    doc.set_default_playback('floor', 'animate')
    assert doc.effective_playback(0)['floor'] == 'animate'
    assert doc.effective_playback(1)['wall_upper'] == 'animate'
    data = doc.to_data()
    assert data['defaults']['bgm'] == 'Guild Work Song.mp3'
    assert data['ranges'][1]['texture_playback'] == {'wall_upper': 'animate'}
    assert DungeonDocument(doc.dungeon_id, data).effective_playback(1)['floor'] == 'animate'


def test_explicit_range_settings_survive_later_default_changes(document):
    assert document.split(0) == 1
    document.set_default_playback('wall_upper', 'first')
    document.set_playback(1, 'wall_upper', 'first')
    document.set_bgm(1, None)  # 共通BGMも無音だが、この階層は明示的に無音
    document.set_default_playback('wall_upper', 'animate')
    document.set_default_content('bgm', 'Guild Work Song.mp3')
    assert document.effective_playback(0)['wall_upper'] == 'animate'
    assert document.effective_playback(1)['wall_upper'] == 'first'
    assert document.effective(1, 'bgm') == (None, False)
    restored = DungeonDocument(document.dungeon_id, document.to_data())
    assert restored.effective_playback(1)['wall_upper'] == 'first'
    assert restored.effective(1, 'bgm') == (None, False)


def test_enemy_selection_and_inheritance(document, monkeypatch):
    monkeypatch.setattr('tool.dungeon_maker.resolve_enemies', lambda _: {'fuguu': {}, 'slime': {}})
    assert document.split(0) == 1
    assert document.toggle_enemy(1, 'slime')
    assert document.effective(1, 'enemies') == (['fuguu', 'slime'], False)
    assert document.toggle_enemy(1, 'fuguu')
    assert not document.toggle_enemy(1, 'slime')  # 最後の1体は消さない
    document.set_default_content('enemies', ['fuguu', 'slime'])
    assert document.effective(0, 'enemies') == (['fuguu', 'slime'], True)
    assert document.effective(1, 'enemies') == (['slime'], False)
    document.inherit(1, 'enemies')
    assert document.effective(1, 'enemies') == (['fuguu', 'slime'], True)


def test_spawn_settings_inherit_and_validate_each_floor(document, monkeypatch):
    monkeypatch.setattr('tool.dungeon_maker.resolve_enemies', lambda _: {'fuguu': {}, 'slime': {}})
    assert document.split(0) == 1
    document.ranges[1]['enemies'] = ['fuguu', 'slime']
    document.set_spawn(1, 'initial_count', 3)
    document.set_spawn_weight(1, 'fuguu', 0)
    document.set_spawn_weight(1, 'slime', 4)
    document.set_spawn(None, 'interval_ms', 4000)
    assert document.spawn_state(1, 'interval_ms') == ('inherit', 4000)
    assert document.weight_state(1, 'fuguu') == ('own', 0)
    assert document.merged_spawn(document.ranges[1])['weights'] == {'fuguu': 0, 'slime': 4}
    with pytest.raises(ValueError, match='initial_count'):
        document.set_spawn(1, 'max_alive', 2)
    assert document.spawn_state(1, 'max_alive') == ('inherit', 5)
    data = document.to_data()
    restored = DungeonDocument(document.dungeon_id, data)
    assert restored.spawn_state(1, 'initial_count') == ('own', 3)
    assert restored.spawn_state(1, 'interval_ms') == ('inherit', 4000)
    assert restored.merged_spawn(restored.ranges[1])['weights'] == {'fuguu': 0, 'slime': 4}


def test_spawn_tab_edits_shared_and_selected_range(maker):
    doc = maker.document
    assert doc.split(0) == 1
    click(maker, '出現')
    click(maker, '共通設定（全範囲）')
    maker._spawn_step('interval_ms', 1)
    assert doc.spawn_state(None, 'interval_ms') == ('own', 2600)
    click(maker, '選択中の範囲')
    maker.index = 1
    maker._spawn_step('initial_count', 1)
    assert doc.spawn_state(1, 'initial_count') == ('own', 2)
    assert doc.spawn_state(0, 'initial_count') == ('inherit', 1)
    maker._spawn_clear('initial_count')
    assert doc.spawn_state(1, 'initial_count') == ('inherit', 1)
    maker.draw()


def test_fixed_floor_preview_uses_actual_map_and_portals(maker):
    maker.document.set_fixed_map('tutorial_gateway')
    maker.preview_fixed = True
    maker.regenerate()
    assert maker.preview_error is None and maker.fixed_view
    assert maker.dungeon.level_stairs[12][8].kind == 'up'
    assert len(maker.preview_portals) == 4
    assert maker.dungeon.bgm == "The Dungeon's Quiet Call.mp3"
    maker.draw()


def test_fixed_floor_rejects_map_without_return_stair(maker):
    maker.document.set_fixed_map('tutorial_gateway')
    with pytest.raises(ValueError, match='上り階段'):
        maker.document.set_fixed_map('guild')
    assert maker.document.fixed_map == 'tutorial_gateway'


def test_playback_preview_advances_animation_without_recreating_renderer(maker, monkeypatch, dungeon_textures):
    clock = {'now': 0}
    monkeypatch.setattr(pygame.time, 'get_ticks', lambda: clock['now'])
    maker.document.ranges[0]['textures']['wall_upper'] = [dungeon_textures['wall']]
    maker.document.set_playback(0, 'wall_upper', 'animate')
    maker.regenerate()
    renderer = maker.preview_renderer
    assert renderer.textures.now_ms == 0
    clock['now'] = renderer.textures.frame_duration_ms
    maker.draw()
    assert maker.preview_renderer is renderer and renderer.textures.now_ms == clock['now']


def test_maker_discard_guard_id_edit_and_file_switch(maker, tmp_path):
    click(maker, '保存')
    click(maker, '新規')
    assert maker.document.dungeon_id == 'dungeon_2'
    click(maker, '+', nth=0)  # Max floor: 未保存の変更
    click(maker, '新規')
    assert 'もう一度' in maker.status and maker.document.dungeon_id == 'dungeon_2'
    maker._click((200, 70), 1)
    assert maker.id_edit == 'dungeon_2'
    for _ in range(10):
        maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_BACKSPACE, unicode='', mod=0))
    for char in 'cave_1':
        maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=ord(char), unicode=char, mod=0))
    maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, unicode='\r', mod=0))
    assert maker.document.dungeon_id == 'cave_1' and maker.id_edit is None
    click(maker, '保存')
    assert sorted(p.name for p in tmp_path.iterdir()) == ['cave_1.yml', 'dungeon_1.yml']
    click(maker, '>')
    assert maker.document.dungeon_id == 'dungeon_1'


def test_maker_pan_and_overview_click_rerender(maker):
    first = pygame.image.tobytes(maker.preview, 'RGB')
    start = maker.view_center
    maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, unicode='', mod=0))
    assert maker.view_center != start
    maker._click((maker.overview_pos[0] + 5, maker.overview_pos[1] + 5), 1)
    assert pygame.image.tobytes(maker.preview, 'RGB') != first


def test_maker_does_not_touch_game_settings(maker):
    before = (SETTINGS_DIR / 'setting.yml').read_bytes()
    click(maker, '保存')
    assert (SETTINGS_DIR / 'setting.yml').read_bytes() == before
    assert dungeon_directory(maker.ui) != maker.directory


def test_load_picker_lists_files_and_preserves_unsaved_changes_until_confirmed(maker, tmp_path, monkeypatch):
    original = maker.document
    first = DungeonDocument.new('alpha', ui=maker.ui)
    first.save(tmp_path)
    second = DungeonDocument.new('beta', ui=maker.ui)
    second.save(tmp_path)
    monkeypatch.setattr(maker, 'regenerate', lambda *args: None)

    click(maker, '開く')
    assert maker.file_picker_open
    assert [item['label'] for item in maker.file_picker_controls() if item.get('kind') == 'row'] == ['alpha', 'beta']
    row = next(item for item in maker.file_picker_controls() if item['label'] == 'beta')
    event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=row['rect'].center)
    maker.handle_event(event)
    assert maker.document is original and maker.file_picker_open
    assert '未保存の変更があります' in maker.status
    maker.handle_event(event)
    assert maker.document.dungeon_id == 'beta' and not maker.document.modified
    assert not maker.file_picker_open
    maker.show_file_picker()
    maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=''))
    assert not maker.file_picker_open


def test_layout_has_no_clipped_overlapping_or_offscreen_parts_in_every_tab_and_scope(maker):
    maker.document.set_fixed_map('tutorial_gateway')
    assert maker.document.split(0) == 1
    for tab in DungeonMaker.TABS:
        for edit_defaults in (False, True):
            for index in (0, 1):
                maker.tab, maker.edit_defaults, maker.index = tab, edit_defaults, index
                maker.draw()
                assert maker.layout_issues() == [], (tab, edit_defaults, index)
    maker.show_file_picker()
    maker.draw()
    assert maker.layout_issues() == []


def test_change_tracking_and_next_action_guide(maker, tmp_path):
    report = maker.state_report()
    assert '新規' in report['save'][0] and report['changes'] == ['新規（未保存）']
    click(maker, '保存')
    assert maker.state_report()['save'][0].startswith('保存済み') and maker.state_report()['changes'] == []
    click(maker, '+', nth=2)  # 幅
    report = maker.state_report()
    assert report['save'][0].startswith('未保存の変更あり') and report['preview'][0].startswith('古い')
    assert '再生成' in report['next'] and report['changes'] == ['階層1〜10: 幅']
    assert 'terrain.width' in maker.document.changed_keys(0)
    regenerate_ok(maker)
    assert '保存' in maker.state_report()['next']
    maker.draw()
    assert maker.layout_issues() == []
    click(maker, '保存')
    assert maker.state_report()['changes'] == [] and 'terrain.width' not in maker.document.changed_keys(0)


def test_quit_asks_twice_only_when_unsaved(maker):
    click(maker, '保存')
    assert maker.request_quit()
    click(maker, '+', nth=0)
    assert not maker.request_quit() and '未保存' in maker.status
    assert maker.request_quit()


def test_window_scaling_keeps_layout_and_maps_mouse_positions(maker, ui):
    desktop = (1280, 720)
    size = initial_window_size(ui, desktop)
    assert size[0] <= desktop[0] and size[1] <= desktop[1] and abs(size[0] / size[1] - ui['window'][0] / ui['window'][1]) < 0.01
    assert initial_window_size(ui, (4000, 3000)) == tuple(ui['window'])
    assert zoomed_window_size(ui, size, 1, desktop)[0] >= size[0]
    assert zoomed_window_size(ui, size, -1, (4000, 3000))[0] >= int(ui['window'][0] * ui['window_zoom']['min_scale'])
    maker.window = pygame.Surface((size[0] + 200, size[1]))  # 横に余白ができる大きさ
    scale, (dx, dy) = maker.view_transform()
    assert maker.to_logical((dx + 100.5 * scale, dy + 50.5 * scale)) == (100, 50)
    assert maker.to_logical((dx - 1, dy - 1)) == (math.floor(-1 / scale), math.floor(-1 / scale))  # 余白は画面の外
    maker.draw()
    assert maker.layout_issues() == []


@pytest.mark.parametrize('mode', ['first', 'animate', 'random', 'alternate'])
def test_playback_modes_for_terrain_and_pillar_only_first_or_animate(document, mode):
    document.set_playback(0, 'floor', mode)
    assert document.playback_state(0, 'floor') == (mode, mode)
    assert document.to_data()['ranges'][0]['texture_playback'] == {'floor': mode}
    if mode in ('first', 'animate'):
        document.set_playback(0, 'pillar', mode)
    else:
        with pytest.raises(ValueError, match='texture_playback'):
            document.set_playback(0, 'pillar', mode)
        data = document.to_data()
        data['ranges'][0]['texture_playback'] = {'pillar': mode}
        with pytest.raises(ValueError, match='柱'):
            DungeonDocument('test_dungeon', data)
    with pytest.raises(ValueError):
        document.set_playback(0, 'floor', 'shuffle')


def test_playback_tab_offers_every_frame_mode_and_applies_it_to_the_preview(maker):
    maker.tab = 'Playback'
    labels = [c['label'] for c in maker.controls() if c.get('action')]
    for name in ('固定', 'アニメ', 'ランダム', '交互'):
        assert name in labels
    click(maker, 'ランダム', nth=0)  # 先頭の行（床）
    assert maker.document.playback_state(maker.index, 'floor') == ('random', 'random')
    pillar_row = [c for c in maker.controls() if c.get('action') and c['rect'].y == 405 + 6 * 34 + maker.TAB_SHIFT]
    assert [c['label'] for c in pillar_row if c['label'] in ('ランダム', '交互')] == []  # 柱は固定・アニメのみ
    assert maker.layout_issues() == []
    maker.draw()


def test_aseprite_sources_are_exported_listed_and_refreshed(maker, dungeon_textures, tmp_path):
    from shutil import which
    from game.system.texture_export import MAC_ASEPRITE
    from game.system.texture_sprite import load_texture_sprite
    if not (which('aseprite') or MAC_ASEPRITE.is_file()):
        pytest.skip('Aseprite CLIがありません')
    original = GAME_ROOT / 'assets/texture/dungeon/common/asperite/stone_floor1.aseprite'
    if not original.is_file():
        pytest.skip('サンプルのAseprite素材がありません')
    sandbox = (GAME_ROOT / dungeon_textures['floor']).parent
    source = sandbox / 'asperite' / 'tile.aseprite'
    source.parent.mkdir(exist_ok=True)
    shutil.copy(original, source)
    maker.refresh_textures()
    exported = (sandbox / 'tile.sprite.png').relative_to(GAME_ROOT).as_posix()
    assert exported in maker.catalog and maker.source_errors == []
    assert len(load_texture_sprite(GAME_ROOT / exported)) == 2  # 複数コマのまま取り込まれる


def test_generated_dungeons_hide_the_floor_grid_and_the_maker_lists_wall_base(tmp_path):
    from game.system.configuration import load_settings
    from game.system.gameplay.dungeon.generation import PatternDungeonGenerator
    from tool.dungeon_maker import SLOT_LABELS
    assert 'wall_base' in SLOT_LABELS and 'wall_base' in load_settings('dungeon_maker.yml')['texture_kinds']
    definitions = load_settings('dungeon_patterns.yml')
    assert definitions['show_floor_grid'] is False
    world = load_settings('setting.yml')['dungeon']
    world = {**world, 'pattern': 'flat_maze', 'generation': {**world['generation'], 'seed': 1}}
    assert PatternDungeonGenerator(world, definitions).generate().show_floor_grid is False
