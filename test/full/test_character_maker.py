"""キャラメイカーのNPC ID入力と保存。"""

from pathlib import Path

import pygame

from game.save import SaveData
from tool.character_maker import CharacterMaker


def test_enter_and_save_npc_id(tmp_path):
    pygame.init()
    screen = pygame.display.set_mode((840, 580))
    save = SaveData(Path(tmp_path) / 'savedata.yml')
    maker = CharacterMaker(screen, save)

    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(550, 110)))
    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(450, 170)))
    assert maker.editing_id

    for character in 'mura':
        maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=ord(character), unicode=character))
        maker.handle_event(pygame.event.Event(pygame.TEXTINPUT, text=character))
        maker.finish_id_input()
    maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_1, unicode='1'))
    maker.finish_id_input()
    maker.handle_event(pygame.event.Event(pygame.TEXTINPUT, text='村'))
    assert maker.npc_id == 'mura1村'

    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(480, 505)))
    assert 'mura1村' in save.load_npcs()


def test_eye_choice_saves_and_changes_front_views(tmp_path):
    from game.system.configuration import load_settings
    from game.system.renderer import PlayerSprites

    pygame.init()
    screen = pygame.display.set_mode((840, 580))
    save = SaveData(tmp_path / 'savedata.yml')
    maker = CharacterMaker(screen, save)
    assert maker.appearance.faces == ['standard', 'eyes1', 'eyes2', 'eyes3', 'eyes4', 'eyes5']
    maker._change('face', maker.appearance.faces, 1)
    maker.target = 'NPC'
    maker.npc_id = 'villager'
    maker._select('Save')
    assert save.load_npcs()['villager']['face'] == 'eyes1'

    parts = load_settings('renderer.yml')['player_sprite']['parts']
    standard = maker.appearance.sprite_parts({**save.load_npcs()['villager'], 'face': 'standard'})
    chosen = maker.appearance.sprite_parts(save.load_npcs()['villager'])
    for frame in ('front/01', 'front/02', 'front/05'):
        old = PlayerSprites._compose_layered_frame(standard, frame, (64, 128))
        new = PlayerSprites._compose_layered_frame(chosen, frame, (64, 128))
        assert pygame.image.tobytes(old, 'RGBA') != pygame.image.tobytes(new, 'RGBA')
    for frame in ('back/01', 'back/02', 'back/05'):
        old = PlayerSprites._compose_layered_frame(standard, frame, (64, 128))
        new = PlayerSprites._compose_layered_frame(chosen, frame, (64, 128))
        assert pygame.image.tobytes(old, 'RGBA') == pygame.image.tobytes(new, 'RGBA')


def test_outfit_optional_shoulder_is_saved_and_rendered(tmp_path):
    from game.system.configuration import load_settings
    from game.system.renderer import PlayerSprites

    pygame.init()
    screen = pygame.display.set_mode((840, 580))
    save = SaveData(tmp_path / 'savedata.yml')
    maker = CharacterMaker(screen, save)
    maker._change('shoulder', maker.appearance.shoulders, 1)
    maker.target = 'NPC'
    maker.npc_id = 'smith'
    maker._select('Save')
    saved = save.load_npcs()['smith']
    assert saved['shoulder'] == 'standard'

    parts = maker.appearance.sprite_parts(saved)
    plain = maker.appearance.sprite_parts({**saved, 'shoulder': None})
    assert 'shoulder_sources' in parts and 'shoulder_sources' not in plain
    for frame in ('front/01', 'front/05', 'back/01', 'back/05'):
        selected = PlayerSprites._compose_layered_frame(parts, frame, (64, 128), draw_order=('shoulder',))
        assert selected.get_bounding_rect()
        empty = PlayerSprites._compose_layered_frame(plain, frame, (64, 128), draw_order=('shoulder',))
        assert not empty.get_bounding_rect()
    assert maker.appearance.resolve({'body': 'mura1', 'face': 'standard', 'hair': 'standard'})['shoulder'] is None


def test_npc_selection_accepts_key_events_without_unicode(tmp_path):
    pygame.init()
    screen = pygame.display.set_mode((840, 580))
    save = SaveData(tmp_path / 'savedata.yml')
    maker = CharacterMaker(screen, save)

    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(550, 110)))
    assert maker.target == 'NPC' and maker.editing_id
    for key in (pygame.K_n, pygame.K_p, pygame.K_c, pygame.K_1):
        maker.handle_event(pygame.event.Event(pygame.KEYDOWN, key=key, unicode=''))
        maker.finish_id_input()
    assert maker.npc_id == 'npc1'

    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(480, 505)))
    assert 'npc1' in save.load_npcs()


def test_choose_saved_npc_from_dropdown_and_save_changes(tmp_path):
    pygame.init()
    screen = pygame.display.set_mode((840, 580))
    save = SaveData(tmp_path / 'savedata.yml')
    save.save_npc('merchant01', {'body': 'mura2', 'hair': 'hair9', 'face': 'standard'})
    save.save_npc('innkeeper', {'body': 'mura1', 'hair': 'hair4', 'face': 'eyes1'})
    maker = CharacterMaker(screen, save)

    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(550, 110)))
    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(660, 110)))
    assert maker.npc_list_open and maker.npc_list == ['innkeeper', 'merchant01']
    maker.draw(0)
    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(660, 178)))
    assert not maker.npc_list_open and maker.npc_id == 'merchant01'
    assert maker.choice['equipment'] == 'mura2' and maker.choice['hair'] == 'hair9'
    maker._change('face', maker.appearance.faces, 1)
    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(480, 505)))
    assert save.load_npcs()['merchant01']['face'] == 'eyes1'
    assert save.load_npcs()['innkeeper']['face'] == 'eyes1'
    assert save.load_npcs()['merchant01']['equipment'] == 'mura2'
    assert 'body' not in save.load_npcs()['merchant01']


def test_saved_npc_dropdown_scrolls_to_later_entries(tmp_path):
    pygame.init()
    screen = pygame.display.set_mode((840, 580))
    save = SaveData(tmp_path / 'savedata.yml')
    for index in range(11):
        save.save_npc(f'npc{index:02}', {'body': 'adventures', 'hair': 'standard', 'face': 'standard'})
    maker = CharacterMaker(screen, save)
    maker._select('NPC')
    maker._select('Saved NPCs v')
    maker.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, y=-3, x=0))
    assert maker.npc_list_scroll == 3
    maker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(650, 370)))
    assert maker.npc_id == 'npc10' and maker.status == 'Loaded'


def test_woman_switch_save_load_and_all_directions(tmp_path):
    pygame.init()
    try:
        save = SaveData(tmp_path / 'save.yml')
        maker = CharacterMaker(pygame.display.set_mode((840, 630)), save)
        maker._select('Woman')
        assert maker.choice['gender'] == 'woman'
        assert maker.choice['equipment'] == 'woman_pilgrim_armor'
        for direction in ('SE', 'SW', 'NE', 'NW'):
            maker.sprites.direction = direction
            for moving in (False, True):
                maker.sprites.update(200, moving)
                assert maker.sprites.images[direction].get_bounding_rect().width > 0
        maker._select('Save')
        maker._select('Man')
        maker._select('Load')
        assert maker.choice['gender'] == 'woman'
        assert save.load_character()['gender'] == 'woman'
    finally:
        pygame.quit()


def test_gender_switch_limits_equipment_to_its_own_assets(tmp_path):
    pygame.init()
    try:
        maker = CharacterMaker(pygame.display.set_mode((840, 630)), SaveData(Path(tmp_path) / 'save.yml'))
        for gender in ('woman', 'man'):
            maker._select(gender.title())
            armor = next(options for _, key, options, _ in maker._fields() if key == 'equipment')
            assert armor == maker.appearance.gender_options[gender]['equipment']
            assert all(maker.appearance.equipment[item]['gender'] == gender for item in armor)
            for item in armor:
                maker.choice['equipment'] = item
                parts = maker.appearance.sprite_parts(maker.choice)
                assert parts['directory'] == f'assets/characters/{gender}'
                for images in parts['outfit_sources'].values():
                    assert all(path.startswith(f'assets/characters/{gender}/') for path in images.values())
                maker.sprites = maker._sprites()
            wrong = 'adventure_cloth' if gender == 'woman' else 'woman_body_pattern2'
            assert maker.appearance.resolve({'gender': gender, 'equipment': wrong})['equipment'] == armor[0]
    finally:
        pygame.quit()


def test_woman_hair_patterns_are_selectable_in_every_direction(tmp_path):
    from game.system.renderer import PlayerSprites

    pygame.init()
    try:
        maker = CharacterMaker(pygame.display.set_mode((840, 630)), SaveData(Path(tmp_path) / 'save.yml'))
        maker._select('Woman')
        for index in range(1, 6):
            hair = f'hair_pattern{index}'
            assert hair in maker.appearance.gender_options['woman']['hair']
            maker.choice['hair'] = hair
            maker.sprites = maker._sprites()
            parts = maker.appearance.sprite_parts(maker.choice)
            for side in ('front', 'back'):
                actual = PlayerSprites._compose_layered_frame(parts, f'{side}/01', (64, 128), draw_order=('hair',))
                path = Path(__file__).resolve().parents[2] / 'game/assets/characters/woman/hair' / side / f'{hair}_01.png'
                assert pygame.image.tobytes(actual, 'RGBA') == pygame.image.tobytes(pygame.image.load(str(path)), 'RGBA')
            for direction in ('SE', 'SW', 'NE', 'NW'):
                maker.sprites.direction = direction
                for moving in (False, True):
                    maker.sprites.update(200, moving)
                    assert maker.sprites.images[direction].get_bounding_rect()
    finally:
        pygame.quit()


def test_woman_body_and_shoulder_patterns_can_be_combined_and_saved(tmp_path):
    from game.system.renderer import PlayerSprites

    pygame.init()
    try:
        save = SaveData(Path(tmp_path) / 'save.yml')
        maker = CharacterMaker(pygame.display.set_mode((840, 630)), save)
        maker._select('Woman')
        for body, shoulder in ((2, 3), (3, 2)):
            choice = {**maker.choice, 'equipment': f'woman_body_pattern{body}',
                      'shoulder': f'woman_pattern{shoulder}'}
            assert maker.appearance.resolve(choice)['shoulder'] == choice['shoulder']
            parts = maker.appearance.sprite_parts(choice)
            for side in ('front', 'back'):
                for part, index in (('body', body), ('shoulder', shoulder)):
                    actual = PlayerSprites._compose_layered_frame(parts, f'{side}/01', (64, 128), draw_order=(part,))
                    path = Path(__file__).resolve().parents[2] / 'game/assets/characters/woman' / part / side / f'pattern{index}_01.png'
                    assert pygame.image.tobytes(actual, 'RGBA') == pygame.image.tobytes(pygame.image.load(str(path)), 'RGBA')
            maker.choice = choice
            maker.sprites = maker._sprites()
            for direction in ('SE', 'SW', 'NE', 'NW'):
                maker.sprites.direction = direction
                maker.sprites.update(200, True)
                assert maker.sprites.images[direction].get_bounding_rect()
            maker._select('Save')
            assert maker.appearance.resolve(save.load_character())['shoulder'] == choice['shoulder']
        default_body = maker.appearance.sprite_parts({**maker.choice, 'equipment': 'woman_pilgrim_armor'})
        assert 'shoulder' not in default_body['outfit_sources']
    finally:
        pygame.quit()
