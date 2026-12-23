"""前後の髪・胴装備と配色を選び、主人公やNPCの外見を保存する。"""

import sys
from pathlib import Path

import pygame

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.system.character_appearance import CharacterAppearance
from game.system.configuration import load_settings
from game.system.renderer import PlayerSprites
from game.save import SaveData


class CharacterMaker:
    def __init__(self, screen: pygame.Surface, save: SaveData) -> None:
        self.screen = screen
        self.save = save
        self.settings = load_settings('renderer.yml')['player_sprite']
        self.motion = load_settings('player.yml')
        self.appearance = CharacterAppearance(self.settings['parts'])
        self.choice = self.appearance.resolve(save.load_character())
        self.npc_id = ''
        self.editing_id = False
        self.target = 'Player'
        self.direction = 'SE'
        self.walking = False
        self.status = ''
        self.font = pygame.font.Font(None, 25)
        self.id_font = pygame.font.Font(load_settings('renderer.yml')['battle']['font_path'], 20)
        self._pending_id_text = ''
        self.npc_list_open = False
        self.npc_list = []
        self.npc_list_scroll = 0
        self.title = pygame.font.Font(None, 38)
        self.sprites = self._sprites()

    def _sprites(self) -> PlayerSprites:
        return PlayerSprites(self.settings, self.appearance.sprite_parts(self.choice),
                             (255, 255, 255), 255, player=self.motion, mode='dungeon')

    def _buttons(self):
        groups = (
            (('Player', 'NPC'), 95, 84, self.target),
            (('Man', 'Woman'), 535, 115, self.choice['gender'].title()),
            (('SE', 'SW', 'NW', 'NE'), 387, 68, self.direction),
            (('Idle', 'Walk'), 430, 115, 'Walk' if self.walking else 'Idle'),
            (('Save', 'Load'), 490, 115, ''),
        )
        for labels, y, width, selected in groups:
            for index, label in enumerate(labels):
                rect = pygame.Rect(438 + index * (width + 8), y, width, 32)
                yield label, rect, label == selected
        if self.target == 'NPC':
            yield 'Saved NPCs v', pygame.Rect(625, 95, 163, 32), self.npc_list_open

    def _fields(self):
        for index, (label, key, options) in enumerate((
            ('Armor', 'equipment', self.appearance.gender_options[self.choice['gender']]['equipment']),
            ('Hair', 'hair', self.appearance.gender_options[self.choice['gender']]['hair']),
            ('Eyes', 'face', self.appearance.gender_options[self.choice['gender']]['face']),
            ('Shoulder', 'shoulder', [None, *self.appearance.config['gender_defaults'][self.choice['gender']]['shoulders']]),
            ('Armor color', 'armor_color', self.appearance.colors(self.choice['equipment'])),
        )):
            yield label, key, options, 200 + index * 35

    def _change(self, key: str, options: list[str], step: int) -> None:
        index = options.index(self.choice[key])
        self.choice[key] = options[(index + step) % len(options)]
        self.choice = self.appearance.resolve(self.choice)
        self.sprites = self._sprites()
        self.status = ''

    def _select(self, label: str) -> None:
        if label in ('Player', 'NPC'):
            self.target = label
            self.npc_list_open = False
            self.status = ''
            self.editing_id = label == 'NPC'
            if self.editing_id:
                pygame.key.start_text_input()
            else:
                pygame.key.stop_text_input()
        elif label in ('Man', 'Woman'):
            self.choice = self.appearance.resolve({'gender': label.lower()})
            self.sprites = self._sprites()
            self.status = ''
        elif label in ('SE', 'SW', 'NW', 'NE'):
            self.direction = label
        elif label in ('Idle', 'Walk'):
            self.walking = label == 'Walk'
        elif label == 'Saved NPCs v':
            try:
                self.npc_list = sorted(self.save.load_npcs())
                if not self.npc_list:
                    raise ValueError('No saved NPCs yet.')
                self.npc_list_scroll = 0
                self.npc_list_open = not self.npc_list_open
                self.status = ''
            except (OSError, ValueError) as error:
                self.status = str(error)
        elif label in ('Save', 'Load'):
            try:
                if self.target == 'NPC':
                    npc_id = self.npc_id.strip()
                    if not npc_id:
                        raise ValueError('Enter an NPC ID.')
                    if label == 'Save':
                        self.save.save_npc(npc_id, self.choice)
                    else:
                        saved = self.save.load_npcs().get(npc_id)
                        if saved is None:
                            raise ValueError('No NPC found with that ID.')
                        self.choice = self.appearance.resolve(saved)
                elif label == 'Save':
                    self.save.save_character(self.choice)
                else:
                    self.choice = self.appearance.resolve(self.save.load_character())
                if label == 'Load':
                    self.sprites = self._sprites()
                self.status = 'Saved' if label == 'Save' else 'Loaded'
            except (OSError, ValueError) as error:
                self.status = str(error)

    def handle_event(self, event: pygame.event.Event) -> None:
        if self.npc_list_open and event.type == pygame.MOUSEWHEEL:
            self.npc_list_scroll = max(0, min(
                max(0, len(self.npc_list) - 8), self.npc_list_scroll - event.y))
            return
        if self.npc_list_open and event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if pygame.Rect(625, 95, 163, 32).collidepoint(event.pos):
                self.npc_list_open = False
                return
            for index, npc_id in enumerate(self.npc_list[self.npc_list_scroll:self.npc_list_scroll + 8]):
                if pygame.Rect(625, 130 + index * 32, 195, 32).collidepoint(event.pos):
                    self.npc_list_open = False
                    self.editing_id = False
                    self._pending_id_text = ''
                    pygame.key.stop_text_input()
                    self.npc_id = npc_id
                    self._select('Load')
                    return
            self.npc_list_open = False
        if event.type == pygame.TEXTINPUT and self.editing_id:
            self._pending_id_text = ''
            self.npc_id = (self.npc_id + event.text)[:32]
        elif event.type == pygame.KEYDOWN and self.editing_id:
            if event.key == pygame.K_BACKSPACE:
                if self._pending_id_text:
                    self._pending_id_text = self._pending_id_text[:-1]
                else:
                    self.npc_id = self.npc_id[:-1]
            elif event.key == pygame.K_RETURN:
                self.finish_id_input()
                self.editing_id = False
                pygame.key.stop_text_input()
            elif (getattr(event, 'unicode', '') and event.unicode.isascii()
                  and event.unicode.isprintable()):
                self._pending_id_text += event.unicode
            elif not getattr(event, 'unicode', '') and pygame.K_a <= event.key <= pygame.K_z:
                letter = chr(event.key)
                if getattr(event, 'mod', 0) & pygame.KMOD_SHIFT:
                    letter = letter.upper()
                self._pending_id_text += letter
            elif not getattr(event, 'unicode', '') and pygame.K_0 <= event.key <= pygame.K_9:
                self._pending_id_text += chr(event.key)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self.finish_id_input()
            self.editing_id = self.target == 'NPC' and pygame.Rect(438, 158, 350, 32).collidepoint(event.pos)
            if self.editing_id:
                pygame.key.start_text_input()
            else:
                pygame.key.stop_text_input()
            for label, rect, _ in self._buttons():
                if rect.collidepoint(event.pos):
                    self._select(label)
                    return
            for _, key, options, y in self._fields():
                for x, step in ((438, -1), (750, 1)):
                    if pygame.Rect(x, y, 38, 30).collidepoint(event.pos):
                        self._change(key, options, step)
                        return

    def finish_id_input(self) -> None:
        """TEXTINPUTが届かない環境でもキー入力を反映する。"""
        if self._pending_id_text:
            self.npc_id = (self.npc_id + self._pending_id_text)[:32]
            self._pending_id_text = ''

    def _text(self, value: str, position: tuple[int, int], *, heading=False) -> None:
        font = self.title if heading else self.font
        self.screen.blit(font.render(value, True, (233, 238, 245)), position)

    def _button(self, label: str, rect: pygame.Rect, selected: bool = False) -> None:
        pygame.draw.rect(self.screen, (42, 122, 104) if selected else (52, 62, 80), rect, border_radius=6)
        text = self.font.render(label, True, (233, 238, 245))
        self.screen.blit(text, text.get_rect(center=rect.center))

    def draw(self, now_ms: int) -> None:
        self.screen.fill((21, 25, 34))
        pygame.draw.rect(self.screen, (31, 38, 52), (16, 16, 390, 548), border_radius=14)
        self._text('Character maker', (33, 38), heading=True)
        self.sprites.direction = self.direction
        self.sprites.update(now_ms, self.walking)
        frame = pygame.transform.scale_by(self.sprites.images[self.direction], 5)
        pygame.draw.ellipse(self.screen, (53, 65, 83), (129, 444, 162, 22), 2)
        anchor_x, anchor_y = (value * 5 for value in self.sprites.anchor)
        self.screen.blit(frame, (210 - anchor_x, 454 - anchor_y))
        self._text('Profile', (438, 63), heading=True)
        for label, rect, selected in self._buttons():
            self._button(label, rect, selected or label == 'Save')
        if self.target == 'NPC':
            self._text('NPC ID', (438, 136))
            rect = pygame.Rect(438, 158, 350, 32)
            pygame.draw.rect(self.screen, (42, 122, 104) if self.editing_id else (52, 62, 80), rect, border_radius=6)
            text = self.id_font.render(self.npc_id or 'Click to enter an ID', True, (233, 238, 245))
            width = min(text.get_width(), rect.width - 22)
            self.screen.blit(text, (449, rect.centery - text.get_height() // 2),
                             pygame.Rect(text.get_width() - width, 0, width, text.get_height()))
        for label, key, _, y in self._fields():
            self._text(f'{label}   {self.choice[key]}', (489, y + 7))
            self._button('<', pygame.Rect(438, y, 38, 30))
            self._button('>', pygame.Rect(750, y, 38, 30))
        self._text(self.status, (438, 585))
        if self.npc_list_open:
            for index, npc_id in enumerate(self.npc_list[self.npc_list_scroll:self.npc_list_scroll + 8]):
                rect = pygame.Rect(625, 130 + index * 32, 195, 32)
                pygame.draw.rect(self.screen, (42, 122, 104) if npc_id == self.npc_id else (52, 62, 80),
                                 rect, border_radius=3)
                text = self.id_font.render(npc_id, True, (233, 238, 245))
                width = min(text.get_width(), rect.width - 16)
                self.screen.blit(text, (rect.x + 8, rect.centery - text.get_height() // 2),
                                 pygame.Rect(0, 0, width, text.get_height()))
        pygame.display.flip()


def run_character_maker() -> None:
    pygame.init()
    try:
        pygame.display.set_caption('Character maker')
        maker = CharacterMaker(pygame.display.set_mode((840, 630)), SaveData())
        clock = pygame.time.Clock()
        running = True
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    running = False
                else:
                    maker.handle_event(event)
            maker.finish_id_input()
            maker.draw(pygame.time.get_ticks())
            clock.tick(60)
    finally:
        pygame.quit()


if __name__ == '__main__':
    run_character_maker()


# .venv/bin/python tool/character_maker.py
