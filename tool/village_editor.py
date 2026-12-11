"""固定村の地形と配置を編集する。python -m tool.village_editor"""

from argparse import ArgumentParser
from copy import deepcopy
from pathlib import Path

import pygame
import yaml

from game.save import SaveData
from game.system.configuration import load_settings
from game.system.gameplay.dungeon import Tile
from game.system.gameplay.dungeon.fixed_map import (
    STAIR_DIRECTIONS, TEXTURE_ROOT, VILLAGE_PATH, build_fixed_map, load_fixed_map, save_fixed_map,
)


class VillageEditor:
    TOOLS = ('Floor', 'Wall', 'Void', 'Elevation', 'Stair', 'Start', 'NPC', 'Portal', 'Return', 'Erase NPC/stair',
             'Pillar')
    TEXTURE_BRUSHES = {'Floor': ('floor/', Tile.FLOOR), 'Wall': ('wall/', Tile.WALL), 'Pillar': ('pillar/', None)}
    TILE_COLORS = {Tile.FLOOR: '#526b58', Tile.WALL: '#414955', Tile.VOID: '#212632'}
    BACKGROUND = '#161b24'
    PANEL = '#222a38'
    TEXT = '#e5eee9'
    MUTED = '#aebdc5'
    ACCENT = '#7bd3a7'

    def __init__(self, screen: pygame.Surface, path: Path = VILLAGE_PATH) -> None:
        self.screen, self.path = screen, path
        self.data = load_fixed_map(path)
        self.saved = deepcopy(self.data)
        self.history = []
        self.brush = 'Floor'
        self.npc_ids = sorted(SaveData().load_npcs())
        self.npc_id = next(iter(self.npc_ids), '')
        self.portal_index = 0
        self.dungeon_entrance_id = load_settings('setting.yml')['dungeon']['entrance_id']
        self.elevation = 0
        self.stair_direction = 'N'
        self.editing_id = False
        self.status = 'Paint tiles, or select an object to place.'
        self.font = pygame.font.Font(None, 22)
        self.heading = pygame.font.Font(None, 33)
        self.small = pygame.font.Font(None, 18)
        self.canvas = pygame.Rect(24, 100, 725, 535)
        self._update_grid()
        self.size_input = [str(self.width), str(self.height)]
        self.editing_size = None
        self.size_fields = (pygame.Rect(773, 53, 74, 30), pygame.Rect(853, 53, 74, 30))
        self.resize_button = pygame.Rect(933, 53, 120, 30)
        self.save_button = pygame.Rect(24, 53, 86, 30)
        self.undo_button = pygame.Rect(119, 53, 76, 30)
        self.id_button = pygame.Rect(773, 435, 280, 30)
        self.options_button = pygame.Rect(773, 480, 280, 30)
        self.reload_button = pygame.Rect(773, 398, 280, 30)
        self.texture_page_button = pygame.Rect(773, 598, 280, 28)
        self.destination_button = pygame.Rect(773, 547, 280, 32)
        self.arrival_button = pygame.Rect(773, 588, 280, 32)
        self.last_cell = None
        self.painting = False
        self.texture_index = 0
        self.texture_ids = ()
        self._reload_textures()

    def _update_grid(self) -> None:
        self.width, self.height = len(self.data['terrain'][0]), len(self.data['terrain'])
        self.cell_size = min(self.canvas.width / self.width, self.canvas.height / self.height)
        self.grid = pygame.Rect(self.canvas.x, self.canvas.y, round(self.width * self.cell_size),
                                round(self.height * self.cell_size))

    def _resize_map(self) -> None:
        if not all(self.size_input) or not all(value.isascii() and value.isdecimal() for value in self.size_input):
            self.status = 'Enter a width and height in tiles.'
            return
        width, height = map(int, self.size_input)
        if not (1 <= width <= self.canvas.width and 1 <= height <= self.canvas.height):
            self.status = f'Enter 1-{self.canvas.width} columns and 1-{self.canvas.height} rows.'
            return
        if (width, height) == (self.width, self.height):
            return
        resized = deepcopy(self.data)
        for field, fill in (('terrain', int(Tile.VOID)), ('elevations', 0), ('textures', None)):
            rows = self.data[field]
            resized[field] = [row[:width] + [fill] * max(0, width - self.width) for row in rows[:height]]
            resized[field].extend([[fill] * width for _ in range(max(0, height - self.height))])
        try:
            build_fixed_map(resized)
        except ValueError as error:
            self.status = f'Cannot resize: {error}'
            return
        self.history.append(self.data)
        self.data = resized
        self._update_grid()
        self.size_input = [str(width), str(height)]
        self.status = f'Resized to {width} x {height}. Save to keep it.'

    def _reload_textures(self) -> None:
        selected = self.data.get('pillar_texture') if self.brush == 'Pillar' else self._texture_id()
        self.texture_images = {}
        self.texture_previews = {}
        failed = 0
        for path in sorted(TEXTURE_ROOT.rglob('*')):
            if path.is_file() and path.suffix.lower() == '.png':
                try:
                    image = pygame.image.load(path)
                except (OSError, pygame.error):
                    failed += 1
                    continue
                self.texture_images[path.relative_to(TEXTURE_ROOT).as_posix()] = image
        prefix = self.TEXTURE_BRUSHES.get(self.brush, ('', None))[0]
        self.texture_ids = (None, *(name for name in self.texture_images if name.startswith(prefix)))
        self.texture_index = self.texture_ids.index(selected) if selected in self.texture_ids else 0
        if failed:
            self.status = f'{failed} PNG file(s) could not be read.'

    def _texture_id(self) -> str | None:
        return self.texture_ids[self.texture_index] if self.texture_ids else None

    def _texture_choices(self):
        start = self.texture_index // 8 * 8
        for index in range(start, min(start + 8, len(self.texture_ids))):
            row, column = divmod(index - start, 4)
            yield index, pygame.Rect(773 + column * 70, 434 + row * 65, 59, 59)

    def _select_texture(self, index: int) -> None:
        self.texture_index = index
        if self.brush == 'Pillar' and self.data.get('pillar_texture') != self._texture_id():
            self.history.append(deepcopy(self.data))
            self.data['pillar_texture'] = self._texture_id()
            self.status = 'Pillar texture updated for this map.'

    def _draw_texture(self, name: str, rect: pygame.Rect) -> None:
        if name not in self.texture_images and not name.startswith(('floor/', 'wall/')):
            name = f'floor/{name}'
        if name not in self.texture_images:
            pygame.draw.line(self.screen, '#f4d188', rect.topleft, rect.bottomright, 2)
            return
        key = name, rect.size
        if key not in self.texture_previews:
            self.texture_previews[key] = pygame.transform.scale(self.texture_images[name], rect.size)
        self.screen.blit(self.texture_previews[key], rect)

    def _tools(self):
        for index, label in enumerate(self.TOOLS):
            row, column = divmod(index, 2)
            yield label, pygame.Rect(773 + column * 142, 107 + row * 40, 137, 33)

    def _option(self, offset: int) -> None:
        if self.brush in self.TEXTURE_BRUSHES:
            self._select_texture((self.texture_index + offset) % len(self.texture_ids))
        elif self.brush == 'Portal':
            self.portal_index = (self.portal_index + offset) % (len(self.data['portals']) + 1)
        elif self.brush == 'Return' and self.data['portals']:
            self.portal_index = (self.portal_index + offset) % len(self.data['portals'])
        elif self.brush == 'Stair':
            directions = tuple(STAIR_DIRECTIONS)
            self.stair_direction = directions[(directions.index(self.stair_direction) + offset) % len(directions)]
        elif self.brush == 'Elevation':
            self.elevation = max(0, self.elevation + offset)
        elif self.brush == 'NPC' and self.npc_ids:
            index = self.npc_ids.index(self.npc_id) if self.npc_id in self.npc_ids else -1
            self.npc_id = self.npc_ids[(index + offset) % len(self.npc_ids)]

    def _option_label(self) -> str:
        if self.brush in ('Portal', 'Return'):
            portal_id = self._portal_id()
            return f'Portal: {portal_id}' if portal_id else 'New portal' if self.brush == 'Portal' else 'No portals'
        if self.brush == 'Elevation':
            return f'Height: {self.elevation / 2:g} tiles'
        if self.brush == 'Stair':
            return f'Up direction: {self.stair_direction}'
        if self.brush == 'NPC':
            return 'Cycle saved NPC IDs'
        return ''

    def _portal_id(self) -> str | None:
        ids = tuple(self.data['portals'])
        return ids[self.portal_index] if self.portal_index < len(ids) else None

    def _change_portal_link(self, *, arrival: bool = False) -> None:
        portal_id = self._portal_id()
        if portal_id is None:
            return
        portal = self.data['portals'][portal_id]
        destination = portal.get('destination_map')
        before = deepcopy(self.data)
        try:
            if arrival:
                if destination is None:
                    return
                path = self.path.with_name(f'{destination}.yml')
                target = self.data if path == self.path else load_fixed_map(path)
                field, choices = 'destination_portal', [None, *target['portals']]
            else:
                maps = sorted(path.stem for path in self.path.parent.glob('*.yml') if path.stem.isidentifier())
                field = 'destination_map'
                choices = [None, *maps] if portal_id == self.dungeon_entrance_id else maps
                portal.pop('destination_portal', None)
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.status = str(error)
            return
        if not choices:
            self.status = 'No destination maps in this folder.'
            return
        current = portal.get(field)
        next_value = choices[(choices.index(current) + 1) % len(choices)] if current in choices else choices[0]
        if next_value is None:
            portal.pop(field, None)
        else:
            portal[field] = next_value
        if before != self.data:
            self.history.append(before)

    def _add_portal(self, x: int, y: int) -> None:
        blocked = {tuple(self.data['player_start'])}
        blocked.update(tuple(stair['position']) for stair in self.data['stairs'])
        for key in ('npcs', 'portals'):
            blocked.update(tuple(record['position']) for record in self.data[key].values())
        portals = self.data['portals']
        if (x, y) in blocked or any(portal['return_position'] == [x, y] for portal in portals.values()):
            self.status = 'Choose a free floor tile for the portal.'
            return
        for dx, dy in STAIR_DIRECTIONS.values():
            nx, ny = x + dx, y + dy
            if (0 <= nx < self.width and 0 <= ny < self.height and (nx, ny) not in blocked
                    and self.data['terrain'][ny][nx] == Tile.FLOOR):
                number = 1
                while f'portal_{number}' in portals:
                    number += 1
                self.portal_index = len(portals)
                portals[f'portal_{number}'] = {'position': [x, y], 'return_position': [nx, ny]}
                return
        self.status = 'A new portal needs a free adjacent floor tile for its return point.'

    def _paint(self, point: tuple[int, int]) -> None:
        x, y = point
        cell = [x, y]
        terrain, heights = self.data['terrain'], self.data['elevations']
        textures = self.data['textures']
        stairs, npcs, portals = self.data['stairs'], self.data['npcs'], self.data['portals']
        brush = self.brush
        if brush == 'Pillar':
            return
        before = deepcopy(self.data)
        if brush in self.TEXTURE_BRUSHES or brush == 'Void':
            tile = self.TEXTURE_BRUSHES[brush][1] if brush != 'Void' else Tile.VOID
            terrain[y][x] = int(tile)
            textures[y][x] = self._texture_id() if brush != 'Void' else None
            stairs[:] = [stair for stair in stairs if stair['position'] != cell]
            if tile != Tile.FLOOR:
                heights[y][x] = 0
        elif brush == 'Erase NPC/stair':
            stairs[:] = [stair for stair in stairs if stair['position'] != cell]
            for npc_id, npc in tuple(npcs.items()):
                if npc['position'] == cell:
                    del npcs[npc_id]
        elif terrain[y][x] != Tile.FLOOR:
            self.status = 'Choose a floor tile for this placement.'
            return
        elif brush == 'Elevation':
            heights[y][x] = self.elevation
        elif brush == 'Stair':
            textures[y][x] = None
            stairs[:] = [stair for stair in stairs if stair['position'] != cell]
            stairs.append({'position': cell, 'base_height': heights[y][x] // 2, 'up': self.stair_direction})
        elif brush == 'Start':
            self.data['player_start'] = cell
        elif brush == 'NPC':
            if not self.npc_id.strip():
                self.status = 'Enter an NPC ID first.'
                return
            npcs.setdefault(self.npc_id.strip(), {})['position'] = cell
        elif brush == 'Portal' and self._portal_id() is None:
            self._add_portal(x, y)
        elif (portal_id := self._portal_id()) is not None:
            portal = portals[portal_id]
            portal['position' if brush == 'Portal' else 'return_position'] = cell
        if self.data != before:
            self.history.append(before)
            self.status = f'{brush} at ({x}, {y})'

    def _save(self) -> None:
        try:
            for portal_id, portal in self.data['portals'].items():
                if portal_id != self.dungeon_entrance_id and 'destination_map' not in portal:
                    raise ValueError(f'Select a destination map for {portal_id}.')
            save_fixed_map(self.data, self.path)
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.status = str(error)
        else:
            self.saved = deepcopy(self.data)
            self.status = f'Saved {self.path.name}'

    def _undo(self) -> None:
        if self.history:
            self.data = self.history.pop()
            self._update_grid()
            self.size_input = [str(self.width), str(self.height)]
            if self.brush == 'Pillar':
                self._reload_textures()
            self.portal_index = min(self.portal_index, len(self.data['portals']))
            self.status = 'Edit undone'

    def _paint_mouse(self, position) -> None:
        if not self.grid.collidepoint(position):
            return
        x = min(self.width - 1, int((position[0] - self.grid.x) / self.cell_size))
        y = min(self.height - 1, int((position[1] - self.grid.y) / self.cell_size))
        point = x, y
        if point != self.last_cell:
            self._paint(point)
            self.last_cell = point

    def handle(self, event: pygame.event.Event) -> None:
        if event.type == pygame.TEXTINPUT:
            if self.editing_size is not None:
                index = self.editing_size
                digits = ''.join(char for char in event.text if char in '0123456789')
                self.size_input[index] = (self.size_input[index] + digits)[:3]
            elif self.editing_id:
                self.npc_id += event.text
        elif event.type == pygame.KEYDOWN:
            if self.editing_size is not None:
                if event.key == pygame.K_BACKSPACE:
                    index = self.editing_size
                    self.size_input[index] = self.size_input[index][:-1]
                elif event.key == pygame.K_TAB:
                    self.editing_size = 1 - self.editing_size
                    self.size_input[self.editing_size] = ''
                elif event.key in (pygame.K_RETURN, pygame.K_ESCAPE):
                    self.editing_size = None
                    pygame.key.stop_text_input()
                    if event.key == pygame.K_RETURN:
                        self._resize_map()
                    else:
                        self.size_input = [str(self.width), str(self.height)]
            elif self.editing_id:
                if event.key == pygame.K_BACKSPACE:
                    self.npc_id = self.npc_id[:-1]
                elif event.key in (pygame.K_RETURN, pygame.K_ESCAPE):
                    self.editing_id = False
                    pygame.key.stop_text_input()
            elif event.mod & (pygame.KMOD_CTRL | pygame.KMOD_META):
                if event.key == pygame.K_s:
                    self._save()
                elif event.key == pygame.K_z:
                    self._undo()
            elif event.key in (pygame.K_TAB, pygame.K_LEFT, pygame.K_RIGHT):
                self._option(-1 if event.key == pygame.K_LEFT else 1)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self.last_cell = None
            self.painting = self.grid.collidepoint(event.pos)
            self.editing_size = None
            for index, field in enumerate(self.size_fields):
                if field.collidepoint(event.pos):
                    self.editing_size = index
                    self.editing_id = False
                    self.size_input[index] = ''
                    pygame.key.start_text_input()
                    return
            self.editing_id = self.brush == 'NPC' and self.id_button.collidepoint(event.pos)
            if self.editing_id:
                pygame.key.start_text_input()
                return
            pygame.key.stop_text_input()
            if self.save_button.collidepoint(event.pos):
                self._save()
            elif self.resize_button.collidepoint(event.pos):
                self._resize_map()
            elif self.undo_button.collidepoint(event.pos):
                self._undo()
            elif self.brush in self.TEXTURE_BRUSHES and self.reload_button.collidepoint(event.pos):
                self.status = 'Texture library reloaded.'
                self._reload_textures()
            elif self.brush in self.TEXTURE_BRUSHES and self.texture_page_button.collidepoint(event.pos):
                if self.texture_ids:
                    self.texture_index = (self.texture_index // 8 * 8 + 8) % ((len(self.texture_ids) + 7) // 8 * 8)
            elif self.brush not in self.TEXTURE_BRUSHES and self.options_button.collidepoint(event.pos):
                self._option(1)
            elif self.brush == 'Portal' and self.destination_button.collidepoint(event.pos):
                self._change_portal_link()
            elif self.brush == 'Portal' and self.arrival_button.collidepoint(event.pos):
                self._change_portal_link(arrival=True)
            else:
                if self.brush in self.TEXTURE_BRUSHES:
                    for index, rect in self._texture_choices():
                        if rect.collidepoint(event.pos):
                            self._select_texture(index)
                            return
                for tool, rect in self._tools():
                    if rect.collidepoint(event.pos):
                        self.brush = tool
                        if tool == 'Return':
                            self.portal_index = min(self.portal_index, max(0, len(self.data['portals']) - 1))
                        if tool in self.TEXTURE_BRUSHES:
                            self._reload_textures()
                        return
                self._paint_mouse(event.pos)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.painting = False
        elif (event.type == pygame.MOUSEMOTION and self.painting and event.buttons[0]
              and self.brush in self.TOOLS[:4]):
            self._paint_mouse(event.pos)

    def _text(self, text: str, position, *, font=None, color: str = TEXT) -> None:
        self.screen.blit((font or self.font).render(text, True, color), position)

    def _button(self, label: str, rect: pygame.Rect, active: bool = False) -> None:
        pygame.draw.rect(self.screen, self.ACCENT if active else '#354153', rect, border_radius=5)
        self._text(label, (rect.x + 9, rect.y + 7), color=self.BACKGROUND if active else self.TEXT)

    def _cell_rect(self, x: int, y: int) -> pygame.Rect:
        size = self.cell_size
        left, top = round(x * size), round(y * size)
        return pygame.Rect(self.grid.x + left, self.grid.y + top,
                           round((x + 1) * size) - left, round((y + 1) * size) - top)

    def draw(self) -> None:
        self.screen.fill(self.BACKGROUND)
        self._text('Village editor', (24, 17), font=self.heading)
        self._button('Save', self.save_button, active=True)
        self._button('Undo', self.undo_button)
        self._text(f'{self.path.name}  ·  {self.width} × {self.height}'
                   + ('  ·  Unsaved' if self.data != self.saved else ''), (211, 61), color=self.MUTED)
        for index, (label, field) in enumerate(zip(('W', 'H'), self.size_fields)):
            self._button(f'{label} {self.size_input[index]}', field, self.editing_size == index)
        self._button('Resize', self.resize_button)
        pygame.draw.rect(self.screen, self.PANEL, (761, 91, 307, 547), border_radius=8)
        for tool, rect in self._tools():
            self._button(tool, rect, tool == self.brush)
        if self.brush == 'NPC':
            shown_id = self.npc_id or 'Enter NPC ID'
            self._button(shown_id[-25:], self.id_button, active=self.editing_id)
        if self.brush in self.TEXTURE_BRUSHES:
            self._button('Reload PNGs', self.reload_button)
            selected = self.data.get('pillar_texture') if self.brush == 'Pillar' else self._texture_id()
            for index, rect in self._texture_choices():
                pygame.draw.rect(self.screen, '#354153', rect)
                if name := self.texture_ids[index]:
                    self._draw_texture(name, rect.inflate(-6, -6))
                else:
                    tile = self.TEXTURE_BRUSHES[self.brush][1]
                    pygame.draw.rect(self.screen, self.TILE_COLORS.get(tile, self.TILE_COLORS[Tile.WALL]),
                                     rect.inflate(-6, -6))
                    self._text('Default', (rect.x + 5, rect.y + 23), font=self.small)
                if self.texture_ids[index] == selected:
                    pygame.draw.rect(self.screen, self.ACCENT, rect, width=2)
            self._text((selected or 'Default')[-32:], (773, 574), color=self.MUTED)
            if len(self.texture_ids) > 8:
                self._button(f'Next page ({self.texture_index // 8 + 1}/{(len(self.texture_ids) + 7) // 8})',
                             self.texture_page_button)
        if option := self._option_label():
            self._button(option[:31], self.options_button)
            self._text('Click or use Left / Right to change', (773, 522), font=self.small, color=self.MUTED)
        if self.brush == 'Portal' and (portal_id := self._portal_id()) is not None:
            portal = self.data['portals'][portal_id]
            destination = portal.get('destination_map')
            if destination is None:
                destination = 'Generated dungeon' if portal_id == self.dungeon_entrance_id else 'Choose map'
            self._button(f'To: {destination}'[:30], self.destination_button)
            if 'destination_map' in portal:
                self._button(f'Arrive: {portal.get("destination_portal", "Map start")}'[:30], self.arrival_button)
        for y, row in enumerate(self.data['terrain']):
            for x, value in enumerate(row):
                rect = self._cell_rect(x, y)
                pygame.draw.rect(self.screen, self.TILE_COLORS[value], rect)
                if texture := self.data['textures'][y][x]:
                    self._draw_texture(texture, rect)
                pygame.draw.rect(self.screen, self.BACKGROUND, rect, 1)
                elevation = self.data['elevations'][y][x]
                if elevation and rect.width >= 18:
                    self._text(f'{elevation / 2:g}', (rect.x + 3, rect.y + 3), font=self.small)
        markers = [(self.data['player_start'], 'P', '#a0dcfa')]
        markers += [(row['position'], row['up'], '#f4d188') for row in self.data['stairs']]
        markers += [(row['position'], 'N', '#efa8cc') for row in self.data['npcs'].values()]
        for index, row in enumerate(self.data['portals'].values(), 1):
            markers += [(row['position'], str(index), '#afafff'), (row['return_position'], 'R', '#a5c6ff')]
        for (x, y), label, color in markers:
            rect = self._cell_rect(x, y)
            pygame.draw.circle(self.screen, color, rect.center, max(2, min(rect.size) // 3))
            if rect.width >= 16:
                text = self.small.render(label, True, self.BACKGROUND)
                self.screen.blit(text, text.get_rect(center=rect.center))
        self._text('P  Start     N  NPC     Numbers  Portals     R  Return', (24, 643), color=self.MUTED)
        self._text(self.status[:135], (24, 675))


def run_village_editor(path: Path = VILLAGE_PATH) -> None:
    pygame.init()
    try:
        screen = pygame.display.set_mode((1088, 708))
        pygame.display.set_caption('Village editor')
        editor = VillageEditor(screen, path)
        clock = pygame.time.Clock()
        confirm_close = False
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    if editor.data == editor.saved or confirm_close:
                        return
                    editor.status = 'Unsaved edits. Save, or close again to discard them.'
                    confirm_close = True
                    continue
                editor.handle(event)
            editor.draw()
            pygame.display.flip()
            clock.tick(60)
    finally:
        pygame.quit()


if __name__ == '__main__':
    parser = ArgumentParser(description='Edit a fixed village map.')
    parser.add_argument('--map', type=Path, default=VILLAGE_PATH, help='YAML map to edit')
    run_village_editor(parser.parse_args().map)
