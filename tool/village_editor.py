"""固定村の地形と配置を編集する。python -m tool.village_editor"""

# .venv/bin/python -m tool.village_editor
from argparse import ArgumentParser
from copy import deepcopy
from math import ceil, isfinite
from pathlib import Path
from random import choice, choices, getrandbits

import pygame
import yaml

from game.save import SaveData
from game.system.configuration import SETTINGS_DIR, load_settings
from game.system.gameplay.dungeon import Tile
from game.system.gameplay.dungeon.dungeon import OVERLAY_SHAPES
from game.system.gameplay.dungeon.fixed_map import (
    BUILDING_ROOT, OBJECT_ROOT, STAIR_DIRECTIONS, TEXTURE_FLIPS, TEXTURE_ROOT, VILLAGE_PATH, VOID_STYLES,
    build_fixed_map, load_fixed_map, parse_texture_ref, save_fixed_map, split_texture_ref,
)
from game.system.renderer import DungeonRenderer
from game.system.texture_sprite import building_footprint, editor_texture_paths, load_building_grid, load_texture_sprite
from game.system.texture_export import export_texture_sprites, refresh_map_sprites


class VillageEditor:
    QUARTER_PAN_KEYS = {
        pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0),
        pygame.K_UP: (0, -1), pygame.K_DOWN: (0, 1),
    }
    TOOLS = ('Floor', 'Wall', 'Void', 'Elevation', 'Vertical', 'Stair', 'Start', 'NPC', 'Portal', 'Erase NPC/stair',
             'Pillar', 'Building', 'Overlay', 'Erase area', 'Cut / paste', 'Foundation', 'Object')
    AREA_BRUSHES = ('Floor', 'Wall', 'Void', 'Elevation', 'Vertical', 'Clear textures', 'Overlay', 'Erase area', 'Cut / paste', 'Object')
    TEXTURE_CLEAR_BRUSHES = ('Floor', 'Wall', 'Void', 'Elevation', 'Vertical', 'Stair', 'Clear textures')
    TEXTURE_BRUSHES = {'Floor': ('', Tile.FLOOR), 'Wall': ('', Tile.WALL), 'Pillar': ('', None),
                       'Stair': ('', None), 'Vertical': ('', None), 'Void': ('', Tile.VOID),
                       'Overlay': ('', None)}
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
        self.void_style = VOID_STYLES[0]
        self.texture_flips: dict[str, str | None] = {}
        renderer_settings = load_settings('renderer.yml')
        self.building_grids = renderer_settings['building_grid']
        self.contact_shadow_enabled = renderer_settings['contact_shadow']['enabled']
        self.map_shadow_enabled = renderer_settings['cast_shadow']['enabled']
        self.texture_frame_weights = self._validate_texture_frame_choice(renderer_settings['texture_frame_choice'])
        self.void_surfaces = renderer_settings['void_surfaces']
        self.overlay_settings = dict(renderer_settings['surface_overlay'])
        self.overlay_frames = []
        self.overlay_frame_duration = renderer_settings['texture_frame_duration_ms']
        self.quarter_animation_tick = None
        self.overlay_shape = 'full'
        self.overlay_shape_buttons = tuple(
            (shape, pygame.Rect(773 + 56 * index, 431, 51, 29))
            for index, shape in enumerate(OVERLAY_SHAPES)
        )
        self.overlay_buttons = (
            ('height', -1, pygame.Rect(773, 356, 28, 30)), ('height', 1, pygame.Rect(875, 356, 28, 30)),
            ('opacity', -5, pygame.Rect(920, 356, 28, 30)), ('opacity', 5, pygame.Rect(1025, 356, 28, 30)),
        )
        self.plan_elevation_style = renderer_settings['elevation_style']['plan_preview']
        save = SaveData()
        self.npc_appearances = save.load_npcs()
        self.npc_ids = sorted(self.npc_appearances)
        self.player_appearance = save.load_character()
        self.npc_id = next(iter(self.npc_ids), '')
        self.erasing_npc = False
        self.portal_destination = None
        self.erasing_portal = False
        settings = load_settings('setting.yml')
        self.quarter_settings = settings
        self.foundation_height = settings['village_editor']['foundation_height']
        if type(self.foundation_height) is not int or self.foundation_height < 0:
            raise ValueError('village_editor.foundation_height must be a non-negative integer.')
        self.foundation_kind = 'normal'
        self.foundation_buttons = tuple((kind, pygame.Rect(773 + index * 94, 395, 90, 29))
                                        for index, kind in enumerate(('normal', 'entrance', 'stair')))
        self.foundation_height_buttons = (pygame.Rect(773, 435, 35, 30), pygame.Rect(1018, 435, 35, 30))
        self.foundation_direction_button = pygame.Rect(773, 475, 180, 30)
        self.foundation_erase_button = pygame.Rect(773, 515, 180, 30)
        self.dungeon_entrance_id = settings['dungeon']['entrance_id']
        self.dungeon_entrance_maps = {VILLAGE_PATH.stem, settings['start_map']}
        self.stair_direction = 'N'
        self.editing_id = False
        self.status = 'Paint tiles, or select an object to place.'
        self.font = pygame.font.Font(None, 22)
        self.heading = pygame.font.Font(None, 33)
        self.small = pygame.font.Font(None, 18)
        self.canvas = pygame.Rect(24, 100, 725, 535)
        self.view_zoom = 1.0
        self.plan_pan = [0.0, 0.0]
        self.quarter_center = None
        self._update_grid()
        self.map_size_buttons = (
            (pygame.Rect(773, 53, 30, 30), -1, 0),
            (pygame.Rect(877, 53, 30, 30), 1, 0),
            (pygame.Rect(919, 53, 30, 30), 0, -1),
            (pygame.Rect(1023, 53, 30, 30), 0, 1),
        )
        self.save_button = pygame.Rect(24, 53, 86, 30)
        self.undo_button = pygame.Rect(119, 53, 76, 30)
        self.maps_button = pygame.Rect(487, 13, 75, 30)
        self.map_dialog = pygame.Rect(315, 113, 458, 477)
        self.map_name_field = pygame.Rect(339, 474, 278, 34)
        self.map_create_button = pygame.Rect(629, 474, 120, 34)
        self.map_close_button = pygame.Rect(665, 128, 84, 30)
        self.map_no_wall_button = pygame.Rect(339, 520, 170, 28)
        self.map_no_wall = False
        self.maps_open = False
        self.map_name_active = False
        self.map_name = ''
        self.map_scroll = 0
        self.map_notice = ''
        self.area_dragging = False
        self.area_selection = None
        self.area_key_anchor = None
        self.cut_bounds = None
        self.pending_heights: dict[tuple[int, int], int] = {}
        self.pending_elevation_offset = 0
        self.pending_elevation_reset = False
        self.elevation_reset_button = pygame.Rect(942, 355, 112, 30)
        self.plan_button = pygame.Rect(572, 53, 75, 30)
        self.quarter_button = pygame.Rect(651, 53, 100, 30)
        self.zoom_out_button = pygame.Rect(270, 13, 32, 30)
        self.zoom_in_button = pygame.Rect(310, 13, 32, 30)
        self.outer_wall_button = pygame.Rect(572, 13, 90, 30)
        self.edge_wall_button = pygame.Rect(667, 13, 84, 30)
        self.shadow_button = pygame.Rect(390, 13, 88, 30)
        self.quarter_view = False
        self.quarter_surface = None
        self.quarter_renderer = None
        self.quarter_buildings = []
        self.map_repeat_at = 0
        self.quarter_tiles = {}
        self.id_button = pygame.Rect(773, 435, 280, 30)
        self.options_button = pygame.Rect(773, 480, 280, 30)
        self.erase_npc_button = pygame.Rect(773, 552, 180, 30)
        self.void_buttons = tuple((style, pygame.Rect(773 + index * 94, 358, 86, 30))
                                  for index, style in enumerate(VOID_STYLES))
        self.stair_direction_button = pygame.Rect(773, 358, 280, 30)
        self.reload_button = pygame.Rect(773, 598, 132, 28)
        self.texture_page_button = pygame.Rect(913, 598, 140, 28)
        self.clear_textures_button = pygame.Rect(773, 641, 280, 28)
        self.wall_clear_textures_button = pygame.Rect(773, 641, 136, 28)
        self.erase_wall_button = pygame.Rect(913, 641, 140, 28)
        self.void_wall_button = pygame.Rect(913, 641, 140, 28)
        self.void_wall_texture_button = pygame.Rect(773, 356, 136, 30)
        self.all_wall_texture_button = pygame.Rect(913, 356, 140, 30)
        self.erasing_wall = False
        self.erase_building_button = pygame.Rect(773, 641, 136, 28)
        self.align_building_button = pygame.Rect(913, 641, 140, 28)
        self.erasing_building = False
        self.object_flip = False
        self.selected_building_origin = None
        self.building_image_pending = False
        self.placement_rotation = 0
        self.rotation_buttons = (pygame.Rect(773, 395, 43, 30), pygame.Rect(1009, 395, 44, 30))
        self.erase_portal_button = pygame.Rect(773, 641, 136, 28)
        self.texture_index = 0
        self.texture_ids = ()
        self._reload_textures()

    def _map_paths(self) -> list[Path]:
        return sorted(path for path in self.path.parent.glob('*.yml') if path.stem.isidentifier())

    def _map_choices(self):
        for index, path in enumerate(self._map_paths()[self.map_scroll:self.map_scroll + 8]):
            yield path, pygame.Rect(339, 170 + index * 34, 410, 30)

    def _open_map(self, path: Path) -> None:
        if path == self.path:
            self._close_maps()
            return
        if self.data != self.saved:
            self.map_notice = 'Save your edits before switching maps.'
            return
        try:
            replacement = VillageEditor(self.screen, path)
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.map_notice = str(error)
            return
        pygame.key.stop_text_input()
        self.__dict__.update(replacement.__dict__)
        self.status = f'Opened {path.name}.'

    def _create_map(self) -> None:
        name = self.map_name.strip()
        if not name.isidentifier():
            self.map_notice = 'Use a map ID such as inn or village_east.'
            return
        if self.data != self.saved:
            self.map_notice = 'Save your edits before creating a map.'
            return
        width, height = 12, 10
        terrain = [[int(Tile.WALL if not self.map_no_wall and (x in (0, width - 1) or y in (0, height - 1))
                        else Tile.FLOOR)
                    for x in range(width)] for y in range(height)]
        data = {'terrain': terrain, 'elevations': [[0] * width for _ in range(height)], 'stairs': [],
                'player_start': [1, 1], 'npcs': {}, 'portals': {}}
        path = self.path.with_name(f'{name}.yml')
        try:
            save_fixed_map(data, path, create_only=True)
        except FileExistsError:
            self.map_notice = f'{path.name} already exists. Choose it in the list.'
            return
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.map_notice = str(error)
            return
        self._open_map(path)

    def _close_maps(self) -> None:
        self.maps_open = False
        self.map_name_active = False
        pygame.key.stop_text_input()

    def _handle_maps(self, event: pygame.event.Event) -> None:
        if event.type == pygame.TEXTINPUT and self.map_name_active:
            self.map_name = (self.map_name + event.text)[:64]
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self._close_maps()
            elif self.map_name_active and event.key == pygame.K_BACKSPACE:
                self.map_name = self.map_name[:-1]
            elif self.map_name_active and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._create_map()
        elif event.type == pygame.MOUSEWHEEL:
            self.map_scroll = min(max(0, len(self._map_paths()) - 8), max(0, self.map_scroll - event.y))
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.map_close_button.collidepoint(event.pos) or not self.map_dialog.collidepoint(event.pos):
                self._close_maps()
            elif self.map_name_field.collidepoint(event.pos):
                self.map_name_active = True
                pygame.key.start_text_input()
            elif self.map_no_wall_button.collidepoint(event.pos):
                self.map_no_wall = not self.map_no_wall
            elif self.map_create_button.collidepoint(event.pos):
                self._create_map()
            else:
                for path, rect in self._map_choices():
                    if rect.collidepoint(event.pos):
                        self._open_map(path)
                        break

    def _update_grid(self) -> None:
        self.width, self.height = len(self.data['terrain'][0]), len(self.data['terrain'])
        if self.quarter_center is not None:
            x, y = self.quarter_center
            self.quarter_center = min(x, self.width - 1), min(y, self.height - 1)
        self.cell_size = min(self.canvas.width / self.width, self.canvas.height / self.height) * self.view_zoom
        width, height = round(self.width * self.cell_size), round(self.height * self.cell_size)
        excess_x = max(0, width - self.canvas.width)
        excess_y = max(0, height - self.canvas.height)
        self.plan_pan[0] = max(-excess_x / 2, min(excess_x / 2, self.plan_pan[0]))
        self.plan_pan[1] = max(-excess_y / 2, min(excess_y / 2, self.plan_pan[1]))
        self.grid = pygame.Rect(round(self.canvas.x - excess_x / 2 + self.plan_pan[0]),
                                round(self.canvas.y - excess_y / 2 + self.plan_pan[1]), width, height)
        shade_size = ceil(self.cell_size)
        self.elevation_shades = {}
        for raised, color in ((True, 'white'), (False, self.plan_elevation_style['below_ground_color'])):
            shade = pygame.Surface((shade_size, shade_size))
            shade.fill(color)
            self.elevation_shades[raised] = shade
        self.quarter_surface = None

    def _quarter_preview(self) -> pygame.Surface:
        self.quarter_buildings = []
        cached_world = getattr(self, '_quarter_world', None)
        if cached_world is None or cached_world[0] != self.data:
            cached_world = deepcopy(self.data), build_fixed_map(self.data)
            self._quarter_world = cached_world
        world = cached_world[1]
        settings = self.quarter_settings
        window = settings['window']
        # 縮小時は描画範囲そのものを広げ、俯瞰で全体を見渡せるようにする。
        wide = 1 / min(self.view_zoom, 1.0)
        frame_size = (round(window['width'] * wide), round(window['height'] * wide))
        if self.quarter_renderer is None or self.quarter_renderer.screen.get_size() != frame_size:
            # macOS の画面形式を継承すると半透明の水面の合成で下地が欠ける。
            game_frame = pygame.Surface(frame_size, depth=32)
            self.quarter_renderer = DungeonRenderer(game_frame, appearance=self.player_appearance,
                                                     zoom=settings['dungeon']['zoom'],
                                                     npc_appearances=self.npc_appearances)
        renderer = self.quarter_renderer
        renderer.contact_shadows.enabled = self.contact_shadow_enabled
        renderer.map_shadows.enabled = self.map_shadow_enabled
        game_frame = renderer.screen
        portals = {tuple(entry['position']) for entry in self.data['portals'].values()}
        renderer.draw(world, pygame.time.get_ticks(), show_hud=False, portals=portals, view_center=self.quarter_center)
        viewport = pygame.Surface(self.canvas.size)
        fit = game_frame.get_rect().fit(viewport.get_rect())
        zoom_in = max(self.view_zoom, 1.0)
        size = (max(1, round(fit.width * zoom_in)), max(1, round(fit.height * zoom_in)))
        fit = pygame.Rect((0, 0), size)
        fit.center = viewport.get_rect().center
        viewport.blit(pygame.transform.scale(game_frame, fit.size), fit)
        for building in sorted(world.buildings, key=lambda building: sum(building.anchor_tile)):
            image, rect, _ = renderer._building_pose(world, building)
            self.quarter_buildings.append((building.origin, image, rect))
        self.quarter_frame_fit = fit.move(self.canvas.topleft)
        self.quarter_frame_size = game_frame.get_size()
        self.quarter_tile_size = renderer.tile_width, renderer.tile_height
        pick_key = (world, renderer, renderer.camera, renderer.camera_height, game_frame.get_size())
        if getattr(self, '_quarter_pick_key', None) != pick_key:
            self.quarter_tiles = {}
            self.quarter_pick = pygame.Surface(game_frame.get_size())
            self.quarter_pick.fill('black')
            visible = game_frame.get_rect().inflate(renderer.tile_width, renderer.tile_height)
            elevations, stairs = world.elevations, world.stair_blocks
            camera_x, camera_y = renderer.camera
            horizontal_limit = visible.width / renderer.tile_width + 2
            for x, y in sorted(((x, y) for y in range(world.height) for x in range(world.width)), key=sum):
                if abs((x - camera_x) - (y - camera_y)) > horizontal_limit:
                    continue
                height = world.surface_height(x, y) if stairs[y][x] is not None else elevations[y][x] / 2
                cx, cy = renderer.map_to_screen(x, y, world, height)
                if not visible.collidepoint(cx, cy):
                    continue
                diamond = renderer._diamond(cx, cy)
                self.quarter_tiles[x, y] = diamond
                tile_id = 1 + y * world.width + x
                pygame.draw.polygon(self.quarter_pick, (tile_id >> 16, tile_id >> 8 & 255, tile_id & 255), diamond)
            self._quarter_pick_key = pick_key
        return viewport

    def _quarter_frame_point(self, position: tuple[int, int]) -> tuple[int, int] | None:
        if (self.quarter_surface is None or not self.quarter_tiles or not self.canvas.collidepoint(position)
                or not self.quarter_frame_fit.collidepoint(position)):
            return None
        fit = self.quarter_frame_fit
        width, height = self.quarter_frame_size
        return ((position[0] - fit.x) * width // fit.width,
                (position[1] - fit.y) * height // fit.height)

    def _select_quarter_building(self, position: tuple[int, int]) -> bool:
        point = self._quarter_frame_point(position)
        if point is None:
            return False
        x, y = point
        for origin, image, rect in reversed(self.quarter_buildings):
            if rect.collidepoint(x, y) and image.get_at((x - rect.x, y - rect.y)).a:
                if self.brush != 'Building':
                    self.brush = 'Building'
                    self._reload_textures()
                self.erasing_building = False
                self.selected_building_origin = origin
                self.status = 'Building selected. Use Angle - / +.'
                return True
        return False

    def _set_quarter_center(self, x: float, y: float) -> None:
        center = max(0, min(self.width - 1, x)), max(0, min(self.height - 1, y))
        if center != (self.quarter_center or tuple(self.data['player_start'])):
            self.quarter_center = center
            self.quarter_surface = None

    def _pan_quarter_key(self, key: int) -> None:
        dx, dy = self.QUARTER_PAN_KEYS[key]
        x, y = self.quarter_center or self.data['player_start']
        self._set_quarter_center(x + dx + dy, y - dx + dy)

    def _outer_wall_enabled(self) -> bool:
        terrain = self.data['terrain']
        return any(tile == Tile.WALL for tile in (*terrain[0], *terrain[-1], *(row[0] for row in terrain),
                                                  *(row[-1] for row in terrain)))

    def _toggle_outer_wall(self) -> None:
        """外周1マスを壁と床で切り替える。"""
        candidate = deepcopy(self.data)
        terrain, heights, textures = candidate['terrain'], candidate['elevations'], candidate['textures']
        width, height = self.width, self.height
        walled = self._outer_wall_enabled()
        tile = Tile.FLOOR if walled else Tile.WALL
        border = {(x, y) for y in range(height) for x in range(width)
                  if x in (0, width - 1) or y in (0, height - 1)}
        texture = None
        if not walled and self.brush == 'Wall':
            texture = self._oriented_texture(self._texture_id())
        for x, y in border:
            if terrain[y][x] == Tile.VOID:
                continue
            terrain[y][x] = int(tile)
            heights[y][x] = 0
            textures[y][x] = texture
        candidate['stairs'] = [stair for stair in candidate['stairs'] if tuple(stair['position']) not in border]
        if 'elevation_textures' in candidate and not walled:
            candidate['elevation_textures'] = [entry for entry in candidate['elevation_textures']
                                               if tuple(entry['position']) not in border]
        if 'surface_overlays' in candidate and not walled:
            candidate['surface_overlays'] = [entry for entry in candidate['surface_overlays']
                                             if tuple(entry['position']) not in border]
        if self._apply_candidate(candidate, 'Outer wall not changed: '):
            self.quarter_surface = None
            self.status = 'Outer wall removed.' if walled else 'Outer wall added (Wall brush texture applied).' if texture else 'Outer wall added.'

    def _toggle_edge_wall(self) -> None:
        """マップ端の床に出る壁面の描画を切り替える。"""
        candidate = deepcopy(self.data)
        candidate['boundary_walls'] = not candidate.get('boundary_walls', True)
        if self._apply_candidate(candidate, 'Edge wall not changed: '):
            self.quarter_surface = None
            self.status = 'Edge wall shown.' if candidate['boundary_walls'] else 'Edge wall hidden.'

    def _adjust_zoom(self, direction: int) -> None:
        step = 0.25 if self.view_zoom + direction * 0.25 >= 1 else 0.125
        self.view_zoom = max(0.25, min(4.0, round(self.view_zoom + direction * step, 3)))
        self._update_grid()
        self.status = f'Map zoom: {self.view_zoom:g}x.'

    def _pan_plan_key(self, key: int) -> None:
        dx, dy = self.QUARTER_PAN_KEYS[key]
        self.plan_pan[0] -= dx * self.cell_size
        self.plan_pan[1] -= dy * self.cell_size
        self._update_grid()

    def update_map_pan(self, now_ms: int) -> None:
        if ((not self.quarter_view and self.view_zoom <= 1) or self.maps_open or self.editing_id
                or self.area_selection is not None or now_ms < self.map_repeat_at
                or pygame.key.get_mods() & (pygame.KMOD_CTRL | pygame.KMOD_META)):
            return
        held = pygame.key.get_pressed()
        for key in self.QUARTER_PAN_KEYS:
            if held[key]:
                if self.quarter_view:
                    self._pan_quarter_key(key)
                else:
                    self._pan_plan_key(key)
                self.map_repeat_at = now_ms + 80
                break

    def _draw_quarter_selection(self) -> None:
        if self.area_selection is None or not self.quarter_tiles:
            return
        left, top, right, bottom = self._area_bounds()
        fit = self.quarter_frame_fit
        width, height = self.quarter_frame_size
        clip = self.screen.get_clip()
        self.screen.set_clip(fit.clip(self.canvas))
        for (x, y), diamond in self.quarter_tiles.items():
            if left <= x <= right and top <= y <= bottom:
                original = self.data['elevations'][y][x]
                change = self.pending_heights.get((x, y), original) - original
                offset = change * self.quarter_tile_size[1] / 2
                corners = [(fit.x + round(px * fit.width / width),
                            fit.y + round((py - offset) * fit.height / height)) for px, py in diamond]
                if change:
                    original_corners = [(sx, sy + round(offset * fit.height / height)) for sx, sy in corners]
                    pygame.draw.polygon(self.screen, self.ACCENT, original_corners, 1)
                color = '#f3ce80' if change else self.ACCENT
                if self.brush == 'Overlay' and self._texture_id() is not None:
                    corners = [corners[i] for i in OVERLAY_SHAPES[self.overlay_shape]]
                pygame.draw.polygon(self.screen, color, corners, 2)
                if (x, y) == self.area_selection[1]:
                    pygame.draw.polygon(self.screen, '#f3ce80', corners, 2)
        self.screen.set_clip(clip)

    def _draw_cut_preview(self) -> None:
        if self.cut_bounds is None or (self.quarter_view and not self.quarter_tiles):
            return
        left, top, right, bottom = self.cut_bounds
        bounds = [(self.cut_bounds, self.ACCENT)]
        if (point := self._view_point(pygame.mouse.get_pos())) is not None:
            x, y = point
            target = (x, y, x + right - left, y + bottom - top)
            color = '#f3ce80' if target[2] < self.width and target[3] < self.height else '#e9a47b'
            bounds.append((target, color))
        old_clip = self.screen.get_clip()
        self.screen.set_clip(self.canvas)
        for (x1, y1, x2, y2), color in bounds:
            if not self.quarter_view:
                rect = self._cell_rect(x1, y1).union(self._cell_rect(x2, y2))
                pygame.draw.rect(self.screen, color, rect, 2)
            else:
                fit = self.quarter_frame_fit
                width, height = self.quarter_frame_size
                for (x, y), diamond in self.quarter_tiles.items():
                    if x1 <= x <= x2 and y1 <= y <= y2:
                        corners = [(fit.x + round(px * fit.width / width),
                                    fit.y + round(py * fit.height / height)) for px, py in diamond]
                        pygame.draw.polygon(self.screen, color, corners, 2)
        self.screen.set_clip(old_clip)

    def _resize_map(self, width: int, height: int) -> None:
        if not (1 <= width <= self.canvas.width and 1 <= height <= self.canvas.height):
            self.status = 'Map size is at the editor limit.'
            return
        if (width, height) == (self.width, self.height):
            self.status = f'Map is already {width} x {height}.'
            return
        resized = deepcopy(self.data)
        for field, fill in (('terrain', int(Tile.FLOOR)), ('elevations', 0), ('textures', None)):
            rows = self.data[field]
            resized[field] = [row[:width] + [fill] * max(0, width - self.width) for row in rows[:height]]
            resized[field].extend([[fill] * width for _ in range(max(0, height - self.height))])
        if 'elevation_textures' in resized:
            resized['elevation_textures'] = [entry for entry in resized['elevation_textures']
                                             if entry['position'][0] < width and entry['position'][1] < height]
        if 'surface_overlays' in resized:
            resized['surface_overlays'] = [entry for entry in resized['surface_overlays']
                                           if entry['position'][0] < width and entry['position'][1] < height]
        self._extend_enclosed_map(resized, width, height)
        if not self._apply_candidate(resized, 'Cannot resize: '):
            return
        self._update_grid()
        self.status = f'Resized to {width} x {height}. Save to keep it.'

    def _extend_enclosed_map(self, resized: dict, width: int, height: int) -> None:
        """閉じた外周を広げ、元の外壁の位置を床につなぐ。"""
        terrain = self.data['terrain']
        used_rows = [y for y, row in enumerate(terrain) if any(tile != Tile.VOID for tile in row)]
        if not used_rows:
            return
        right = max(x for row in terrain for x, tile in enumerate(row) if tile != Tile.VOID)
        bottom = used_rows[-1]
        if min(right, bottom) < 2 or width <= right or height <= bottom:
            return
        if width == right + 1 and height == bottom + 1:
            return
        if (any(terrain[y][0] != Tile.WALL or terrain[y][right] != Tile.WALL for y in range(bottom + 1))
                or any(terrain[0][x] != Tile.WALL or terrain[bottom][x] != Tile.WALL for x in range(right + 1))):
            return
        for y in range(height):
            for x in range(width):
                if x < right and y < bottom:
                    continue
                wall = x in (0, width - 1) or y in (0, height - 1)
                sx = min(x, right if wall else right - 1)
                sy = min(y, bottom if wall else bottom - 1)
                if x == width - 1:
                    sx = right
                if y == height - 1:
                    sy = bottom
                resized['terrain'][y][x] = int(Tile.WALL if wall else Tile.FLOOR)
                resized['elevations'][y][x] = 0 if wall else self.data['elevations'][sy][sx]
                resized['textures'][y][x] = (self.data['textures'][sy][sx]
                                             if terrain[sy][sx] == resized['terrain'][y][x] else None)

    def _reload_textures(self) -> None:
        selected = self._texture_id()
        if self.brush == 'Pillar':
            reference = self.data.get('pillar_texture')
            selected, self.texture_flips['Pillar'] = split_texture_ref(reference) if reference else (None, None)
        self.texture_images = {}
        self.texture_frames = {}
        self.texture_previews = {}
        self.building_size_cache = {}
        failed = 0
        root = {'Building': BUILDING_ROOT, 'Object': OBJECT_ROOT}.get(self.brush, TEXTURE_ROOT)
        paths = root.glob('*') if self.brush in ('Building', 'Object') else editor_texture_paths(root, 'village')
        for path in sorted(paths):
            if path.is_file() and path.suffix.lower() == '.png':
                try:
                    frames = load_texture_sprite(path)
                except (OSError, ValueError, pygame.error):
                    failed += 1
                    continue
                name = path.relative_to(root).as_posix()
                self.texture_images[name] = frames[0]
                self.texture_frames[name] = frames
        prefix = self.TEXTURE_BRUSHES.get(self.brush, ('', None))[0]
        images = tuple(name for name in self.texture_images
                       if name.startswith(prefix) and f'{name[:-4]}.sprite.png' not in self.texture_images)
        self.texture_ids = images if self.brush in ('Building', 'Object') else (None, *images)
        self.texture_index = self.texture_ids.index(selected) if selected in self.texture_ids else 0
        if failed:
            self.status = f'{failed} PNG file(s) could not be read.'

    def _texture_id(self) -> str | None:
        return self.texture_ids[self.texture_index] if self.texture_ids else None

    @staticmethod
    def _validate_texture_frame_choice(config):
        """コマ数ごとの重みと、未指定時の均等抽選を検証する。"""
        if not isinstance(config, dict) or config.get('default') != 'uniform':
            raise ValueError('texture_frame_choice.default must be uniform.')
        weights = config.get('weights_by_frame_count')
        if not isinstance(weights, dict):
            raise ValueError('texture_frame_choice.weights_by_frame_count must be a mapping.')
        for count, values in weights.items():
            if (type(count) is not int or count < 2 or not isinstance(values, list) or len(values) != count
                    or any(type(value) not in (int, float) or not isfinite(value) or value < 0 for value in values)
                    or sum(values) <= 0):
                raise ValueError(f'Invalid texture frame weights for {count!r}.')
        return weights

    def _oriented_texture(self, name: str | None, *, preview=False) -> str | None:
        if name is None:
            return None
        direction = self._selected_flip()
        if direction == 'random':
            direction = None if preview else choice((None, *TEXTURE_FLIPS))
        reference = f'{direction}:{name}' if direction else name
        frames = self.texture_frames.get(name, ())
        if not preview and self.brush not in ('Overlay', 'Building') and len(frames) > 1:
            frame = choices(range(len(frames)), weights=self.texture_frame_weights.get(len(frames)), k=1)[0]
            reference = f'frame={frame}:{reference}'
        return reference

    def _with_side_frames(self, reference: str | None) -> str | None:
        """段差の各段を配置時の確率で再現できる抽選情報を保存する。"""
        if reference is None or any(part.startswith('side=') for part in reference.split(':')[:-1]):
            return reference
        name, _, _ = parse_texture_ref(reference)
        frames = self.texture_frames.get(name, ())
        if len(frames) < 2:
            return reference
        weights = self.texture_frame_weights.get(len(frames), [1] * len(frames))
        return f"side={getrandbits(64)},{','.join(map(str, weights))}:{reference}"

    def _reroll_map_textures(self, bounds=None) -> tuple[int | None, int]:
        """指定範囲（省略時は全体）の地形を再抽選し、Undo に登録する。"""
        candidate = deepcopy(self.data)
        counts = {}
        changed = skipped = 0

        def reroll(reference, *, sides=False):
            nonlocal changed, skipped
            if reference is None:
                return None
            name, direction, _ = parse_texture_ref(reference)
            if name in VOID_STYLES:
                return reference
            if name not in counts:
                try:
                    counts[name] = len(load_texture_sprite(TEXTURE_ROOT / name))
                except (OSError, ValueError, pygame.error):
                    counts[name] = None
            count = counts[name]
            if count is None:
                skipped += 1
                return reference
            if count < 2:
                result = (f'{direction}:' if direction else '') + name
                if result != reference:
                    changed += 1
                return result
            weights = self.texture_frame_weights.get(count, [1] * count)
            frame = choices(range(count), weights=weights, k=1)[0]
            result = f'frame={frame}:' + (f'{direction}:' if direction else '') + name
            if sides:
                result = f"side={getrandbits(64)},{','.join(map(str, weights))}:{result}"
            changed += 1
            return result

        def included(x, y):
            return bounds is None or (bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3])

        for y, row in enumerate(candidate['textures']):
            for x, reference in enumerate(row):
                if included(x, y):
                    row[x] = reroll(reference, sides=candidate['terrain'][y][x] != Tile.WALL)
        for entry in candidate.get('stairs', ()):
            if 'texture' in entry and included(*entry['position']):
                entry['texture'] = reroll(entry['texture'])
        for entry in candidate.get('elevation_textures', ()):
            if included(*entry['position']):
                entry['texture'] = reroll(entry['texture'], sides=True)
        if bounds is None and candidate.get('pillar_texture') is not None:
            candidate['pillar_texture'] = reroll(candidate['pillar_texture'])
        if not self._apply_candidate(candidate, 'Cannot reroll textures: '):
            return None, skipped
        return changed, skipped

    def _reload_sprites(self) -> None:
        """素材を更新し、選択範囲またはマップ全体のテクスチャを再抽選する。"""
        self._plan_cache = None
        try:
            export_texture_sprites(TEXTURE_ROOT)
            if self.brush == 'Building':
                export_texture_sprites(BUILDING_ROOT)
            settings = load_settings('renderer.yml')
            weights = self._validate_texture_frame_choice(settings['texture_frame_choice'])
        except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
            self.status = str(error)
        else:
            self.texture_frame_weights = weights
            if self._image_brush():
                self._reload_textures()
            bounds = self._area_bounds() if self.area_selection is not None else None
            count, skipped = self._reroll_map_textures(bounds)
            if count is not None:
                scope = 'selection' if bounds is not None else 'map'
                self.status = f'Sprites reloaded; {count} texture(s) rerolled in {scope}.'
                if skipped:
                    self.status += f' {skipped} missing texture(s) skipped.'
        self.quarter_renderer = None
        self.quarter_surface = None

    def _texture_choices(self):
        start = self.texture_index // 8 * 8
        top = 468 if self.brush in ('Building', 'Overlay') else 434
        for index in range(start, min(start + 8, len(self.texture_ids))):
            row, column = divmod(index - start, 4)
            yield index, pygame.Rect(773 + column * 70, top + row * 65, 59, 59)

    def _select_texture(self, index: int) -> None:
        self.texture_index = index
        if self.brush == 'Wall':
            self.erasing_wall = False
        if self.brush == 'Overlay':
            name = self._texture_id()
            if name is None:
                self.overlay_frames.clear()
            elif name in self.overlay_frames:
                self.overlay_frames.remove(name)
            else:
                self.overlay_frames.append(name)
        if self.brush == 'Building':
            self.erasing_building = False
            building = self._selected_building()
            self.building_image_pending = building is None
            sprite = self._texture_id()
            if building is not None and sprite is not None and building['sprite'] != sprite:
                size = self._native_building_size(sprite)
                if size is None or building['size'] != list(size):
                    if building['sprite'] in self.texture_ids:
                        self.texture_index = self.texture_ids.index(building['sprite'])
                    self.status = 'Different building size: remove and place the building again.'
                else:
                    self.history.append(deepcopy(self.data))
                    building['sprite'] = sprite
                    self.quarter_surface = None
                    self.status = f'Building image changed to {sprite}.'
        if self.brush == 'Pillar':
            texture = self._oriented_texture(self._texture_id())
            if self.data.get('pillar_texture') != texture:
                self.history.append(deepcopy(self.data))
                self.data['pillar_texture'] = texture
                self.quarter_surface = None
                self.status = 'Pillar texture updated for this map.'

    def _draw_texture(self, name: str, rect: pygame.Rect, *, opacity=100, shape='full') -> None:
        name, direction, frame = parse_texture_ref(name)
        if name not in self.texture_images and not name.startswith(('floor/', 'wall/')):
            name = f'floor/{name}'
        if name not in self.texture_images:
            pygame.draw.line(self.screen, '#f4d188', rect.topleft, rect.bottomright, 2)
            return
        frame = 0 if frame is None else frame
        if frame >= len(self.texture_frames[name]):
            raise ValueError(f'Texture frame is out of range: {name}, {frame}')
        key = name, frame, rect.size, direction, opacity, shape
        if key not in self.texture_previews:
            image = pygame.transform.scale(self.texture_frames[name][frame], rect.size)
            if direction is not None:
                image = pygame.transform.flip(image, direction == 'horizontal', direction == 'vertical')
            if shape != 'full':
                image = image.convert_alpha(self.screen)
                mask = pygame.Surface(rect.size, pygame.SRCALPHA)
                edge = ((0, 0), (rect.width - 1, 0),
                        (rect.width - 1, rect.height - 1), (0, rect.height - 1))
                pygame.draw.polygon(mask, 'white', [edge[i] for i in OVERLAY_SHAPES[shape]])
                image.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            if opacity != 100:
                image.set_alpha(round(255 * opacity / 100))
            self.texture_previews[key] = image
        self.screen.blit(self.texture_previews[key], rect)

    def _tools(self):
        for index, label in enumerate(self.TOOLS):
            row, column = divmod(index, 2)
            yield label, pygame.Rect(773 + column * 142, 107 + row * 26, 137, 24)

    def _image_brush(self) -> bool:
        return self.brush in self.TEXTURE_BRUSHES or self.brush in ('Building', 'Object')

    def _option(self, offset: int) -> None:
        if self.texture_ids and self.brush != 'Stair' and (
                self._image_brush()):
            self._select_texture((self.texture_index + offset) % len(self.texture_ids))
        elif self.brush == 'Portal':
            destinations = self._portal_destinations()
            if destinations:
                index = destinations.index(self.portal_destination) if self.portal_destination in destinations else -1
                self.portal_destination = destinations[(index + offset) % len(destinations)]
                self.erasing_portal = False
        elif self.brush == 'Stair':
            directions = tuple(STAIR_DIRECTIONS)
            self.stair_direction = directions[(directions.index(self.stair_direction) + offset) % len(directions)]
        elif self.brush == 'NPC' and self.npc_ids:
            index = self.npc_ids.index(self.npc_id) if self.npc_id in self.npc_ids else -1
            self.npc_id = self.npc_ids[(index + offset) % len(self.npc_ids)]

    def _portal_destinations(self) -> list[str | None]:
        maps = [path.stem for path in self._map_paths() if path.stem != self.path.stem]
        dungeons = [f'dungeon:{path.stem}' for path in sorted((SETTINGS_DIR / 'dungeons').glob('*.yml'))]
        stairs = ['level_stair:up', 'level_stair:down']
        return ([None, *stairs, *maps, *dungeons] if self.path.stem in self.dungeon_entrance_maps
                else [*stairs, *maps, *dungeons])

    def _portal_choices(self):
        destinations = self._portal_destinations()
        index = destinations.index(self.portal_destination) if self.portal_destination in destinations else 0
        start = index // 7 * 7
        for row, destination in enumerate(destinations[start:start + 7]):
            yield destination, pygame.Rect(773, 380 + row * 34, 280, 30)

    def _portal_at(self, point: tuple[int, int]) -> str | None:
        return next((key for key, portal in self.data['portals'].items()
                     if tuple(portal['position']) == point), None)

    def _erase_portal(self, portal_id: str | None) -> None:
        portals = self.data['portals']
        if portal_id not in portals:
            return
        self.history.append(deepcopy(self.data))
        del portals[portal_id]
        self.status = f'Removed {portal_id}. Undo to restore it.'

    def _erase_portal_at(self, point: tuple[int, int]) -> None:
        portal_id = self._portal_at(point)
        if portal_id is not None:
            self._erase_portal(portal_id)
            return
        stairs = self.data.get('level_stairs', [])
        if any(tuple(entry['position']) == point for entry in stairs):
            self.history.append(deepcopy(self.data))
            self.data['level_stairs'] = [entry for entry in stairs if tuple(entry['position']) != point]
            self.quarter_surface = None
            self.status = 'Removed level stair. Undo to restore it.'

    def _erase_npc(self, point: tuple[int, int]) -> None:
        npc_id = next((key for key, npc in self.data['npcs'].items()
                       if tuple(npc['position']) == point), None)
        if npc_id is None:
            self.status = 'No NPC at this tile.'
            return
        self.history.append(deepcopy(self.data))
        del self.data['npcs'][npc_id]
        self.quarter_surface = None
        self.status = f'Removed NPC {npc_id}. Undo to restore it.'

    def _place_portal(self, point: tuple[int, int]) -> None:
        destination = self.portal_destination
        if destination not in self._portal_destinations():
            self.status = 'Choose a destination map first.'
            return
        if isinstance(destination, str) and destination.startswith('level_stair:'):
            candidate = deepcopy(self.data)
            stairs = [entry for entry in candidate.get('level_stairs', []) if tuple(entry['position']) != point]
            config = load_settings('setting.yml')['dungeon']['generation']['level_stair']
            stairs.append({'position': list(point), 'direction': config['direction'][0].upper(),
                           'visible_treads': config['visible_treads'],
                           'kind': destination.removeprefix('level_stair:')})
            candidate['level_stairs'] = stairs
            if self._apply_candidate(candidate, 'Level stair not applied: '):
                self.quarter_surface = None
                self.status = f'Level stair at {point}.'
            return
        portals = self.data['portals']
        previous_id = self._portal_at(point)
        if destination is None:
            portal_id = self.dungeon_entrance_id
        elif previous_id is not None and previous_id != self.dungeon_entrance_id:
            portal_id = previous_id
        else:
            number = 1
            while f'portal_{number}' in portals:
                number += 1
            portal_id = f'portal_{number}'
        previous = portals.get(previous_id, {})
        arrival = previous.get('destination_portal') if destination == previous.get('destination_map') else None
        is_dungeon = isinstance(destination, str) and destination.startswith('dungeon:')
        if destination is not None and not is_dungeon and arrival is None:
            try:
                target = load_fixed_map(self.path.with_name(f'{destination}.yml'))
            except (OSError, ValueError, yaml.YAMLError) as error:
                self.status = str(error)
                return
            reciprocal = [key for key, portal in target['portals'].items()
                          if portal.get('destination_map') == self.path.stem
                          and portal.get('destination_portal') in (None, portal_id)]
            if len(reciprocal) == 1:
                arrival = reciprocal[0]
        updated = dict(portals)
        if previous_id is not None and previous_id != portal_id:
            del updated[previous_id]
        x, y = point
        portal = {'position': [x, y], 'return_position': [x, y]}
        if is_dungeon:
            portal['destination_dungeon'] = destination.removeprefix('dungeon:')
        elif destination is not None:
            portal['destination_map'] = destination
        if arrival is not None:
            portal['destination_portal'] = arrival
        updated[portal_id] = portal
        candidate = {**self.data, 'portals': updated}
        building = self._building_at(point)
        if building is not None and not building.get('grid_aligned', False):
            candidate['buildings'] = [
                {**entry, 'anchor_tile': [x, y], 'anchor_uv': [0.74, 0.92]} if entry is building else entry
                for entry in self.data['buildings']
            ]
        if self._apply_candidate(candidate):
            self.status = f'Portal to {destination or "Generated dungeon"} at ({x}, {y}).'

    def _native_building_size(self, sprite: str) -> tuple[int, int] | None:
        """PNGの基礎情報、または登録済みの画像規格から原寸のマス数を得る。"""
        if sprite in self.building_size_cache:
            return self.building_size_cache[sprite]
        try:
            grid = load_building_grid(BUILDING_ROOT / sprite)
        except (OSError, ValueError):
            self.building_size_cache[sprite] = None
            return None
        if grid is None and (image := self.texture_images.get(sprite)) is not None:
            grid = next((entry for entry in self.building_grids if tuple(entry['canvas']) == image.get_size()), None)
        size = building_footprint(grid) if grid is not None else None
        self.building_size_cache[sprite] = size
        return size

    def _place_building(self, bounds: tuple[int, int, int, int]) -> None:
        sprite = self._texture_id()
        if sprite is None:
            self.status = 'Add a building PNG to game/assets/buildings.'
            return
        size = self._native_building_size(sprite)
        if size is None:
            self.status = 'Building image needs footprint information.'
            return
        x, y = bounds[:2]
        width, height = size
        right, bottom = x + width - 1, y + height - 1
        if right >= self.width or bottom >= self.height:
            self.status = 'Building footprint extends outside the map.'
            return
        origin = [x, y]
        buildings = list(self.data.get('buildings', ()))
        direction = self._selected_flip()
        if direction == 'random':
            direction = choice((None, 'horizontal')) if width == height else None
        if direction == 'vertical' or (direction == 'horizontal' and width != height) or self.placement_rotation:
            self.status = 'Grid-aligned buildings require angle 0 and no vertical flip.'
            return
        buildings.append({
            'sprite': sprite, 'origin': origin, 'size': [width, height],
            'anchor_tile': [right, bottom],
            'anchor_uv': [0.5, 1],
            'width_tiles': max(size),
            'rotation_degrees': 0,
            'flip_x': direction == 'horizontal',
            'flip_y': False, 'grid_aligned': True,
        })
        candidate = {**self.data, 'buildings': buildings}
        if not self._apply_candidate(candidate):
            return
        self.selected_building_origin = x, y
        self.building_image_pending = False
        self.quarter_surface = None
        self.status = f'Placed {width} x {height} building at ({x}, {y}).'

    def _building_at(self, point: tuple[int, int]):
        px, py = point
        for entry in self.data.get('buildings', ()):
            x, y = entry['origin']
            width, height = entry['size']
            if x <= px < x + width and y <= py < y + height:
                return entry
        return None

    def _align_selected_building(self) -> None:
        """既存建物を素材の原寸とマス基準へ変更し、配置を検証する。"""
        building = self._selected_building()
        if building is None:
            return
        size = self._native_building_size(building['sprite'])
        if size is None:
            self.status = 'Building image needs footprint information.'
            return
        x, y = building['origin']
        width, height = size
        if x + width > self.width or y + height > self.height:
            self.status = 'Building footprint extends outside the map.'
            return
        candidate = deepcopy(self.data)
        entry = next(item for item in candidate['buildings'] if item['origin'] == building['origin'])
        entry.update(size=[width, height], anchor_tile=[x + width - 1, y + height - 1],
                     anchor_uv=[0.5, 1], width_tiles=max(size), rotation_degrees=0,
                     flip_x=entry.get('flip_x', False) if width == height else False,
                     flip_y=False, grid_aligned=True)
        if self._apply_candidate(candidate, 'Cannot fit building: '):
            self.quarter_surface = None
            self.status = f'Building aligned to {width} x {height} tiles.'

    def _selected_building(self):
        origin = self.selected_building_origin
        return self._building_at(origin) if origin is not None else None

    def _adjust_building_rotation(self, offset: int) -> None:
        building = self._selected_building()
        if building is None or building.get('grid_aligned', False):
            self.status = 'Grid-aligned buildings have a fixed angle.'
            return
        angle = max(-180, min(180, building.get('rotation_degrees', 0) + offset))
        self.history.append(deepcopy(self.data))
        building['rotation_degrees'] = angle
        self.quarter_surface = None
        self.status = f'Building rotation: {angle:+g} degrees.'

    def _flip_choices(self):
        top = 431 if self.brush == 'Building' else 395
        for index, direction in enumerate((*TEXTURE_FLIPS, 'random')):
            yield direction, pygame.Rect(773 + 94 * index, top, 90, 29)

    def _selected_flip(self) -> str | None:
        if self.brush == 'Building' and (building := self._selected_building()) is not None:
            if building.get('flip_x'):
                return 'horizontal'
            if building.get('flip_y'):
                return 'vertical'
            return None
        return self.texture_flips.get(self.brush)

    def _toggle_flip(self, direction: str) -> None:
        current = self._selected_flip()
        new_direction = None if direction == current else direction
        if self.brush == 'Building' and (building := self._selected_building()) is not None:
            if (building.get('grid_aligned', False) and
                    (new_direction == 'vertical' or (new_direction in ('horizontal', 'random')
                     and building['size'][0] != building['size'][1]))):
                self.status = 'This grid-aligned building cannot use that flip.'
                return
            if new_direction == 'random':
                new_direction = choice((None, 'horizontal') if building.get('grid_aligned', False)
                                       else (None, *TEXTURE_FLIPS))
            if new_direction == current:
                return
            self.history.append(deepcopy(self.data))
            building['flip_x'] = new_direction == 'horizontal'
            building['flip_y'] = new_direction == 'vertical'
            self.quarter_surface = None
            return
        if self.brush == 'Building' and new_direction == 'vertical':
            self.status = 'Grid-aligned buildings support left/right flip only.'
            return
        self.texture_flips[self.brush] = new_direction
        if self.brush == 'Pillar':
            self._select_texture(self.texture_index)

    def _place_object(self, point: tuple[int, int]) -> None:
        sprite = self._texture_id()
        if sprite is None:
            self.status = 'Add a PNG to game/assets/texture/exterior.'
            return
        if len(point) == 2:
            left, top = point
            right, bottom = point
        else:
            left, top, right, bottom = point
        size = [right - left + 1, bottom - top + 1]
        entries = [entry for entry in self.data.get('objects', ()) if tuple(entry['position']) != (left, top)]
        entries.append({'sprite': sprite, 'position': [left, top], **({'size': size} if size != [1, 1] else {}),
                        **({'flip_x': True} if self.object_flip else {})})
        candidate = {**self.data, 'objects': entries}
        if self._apply_candidate(candidate, 'Object not placed: '):
            self.quarter_surface = None
            self.status = f'Placed {sprite} at {left}, {top} ({size[0]} x {size[1]}). Right-click removes it.'

    def _erase_object(self, point: tuple[int, int]) -> None:
        objects = self.data.get('objects', [])
        kept = [entry for entry in objects if not self._object_overlap(entry, (*point, *point))[0]]
        if kept != objects:
            self.history.append(deepcopy(self.data))
            self.data['objects'] = kept
            self.status = 'Object removed.'

    def _erase_building(self, point: tuple[int, int]) -> None:
        px, py = point
        buildings = self.data.get('buildings', [])
        kept = []
        for entry in buildings:
            x, y = entry['origin']
            width, height = entry['size']
            if not (x <= px < x + width and y <= py < y + height):
                kept.append(entry)
        if kept != buildings:
            self.history.append(deepcopy(self.data))
            self.data['buildings'] = kept
            if 'building_foundations' in self.data:
                self.data['building_foundations'] = [entry for entry in self.data['building_foundations']
                                                     if self._building_at(tuple(entry['position'])) is not None]
            self.selected_building_origin = None
            self.status = 'Building removed.'

    def _paint(self, point: tuple[int, int]) -> None:
        x, y = point
        cell = [x, y]
        terrain, heights = self.data['terrain'], self.data['elevations']
        textures = self.data['textures']
        stairs, npcs = self.data['stairs'], self.data['npcs']
        brush = self.brush
        if brush == 'Foundation':
            if self._building_at(point) is None:
                self.status = 'Foundations can only be placed inside a building.'
                return
            candidate = deepcopy(self.data)
            foundations = [entry for entry in candidate.get('building_foundations', ()) if entry['position'] != cell]
            if self.foundation_kind != 'erase':
                entry = {'position': cell, 'kind': self.foundation_kind, 'height': self.foundation_height}
                if self.foundation_kind == 'stair':
                    entry['up'] = self.stair_direction
                foundations.append(entry)
            candidate['building_foundations'] = foundations
            if self._apply_candidate(candidate, 'Foundation not applied: '):
                self.quarter_surface = None
                self.status = f'Foundation at ({x}, {y}).'
            return
        if brush == 'Object':
            self._place_object(point)
            return
        if brush == 'Portal':
            if self.erasing_portal:
                self._erase_portal_at(point)
            else:
                self._place_portal(point)
            return
        if brush == 'NPC' and self.erasing_npc:
            self._erase_npc(point)
            return
        if brush == 'Building':
            if self.erasing_building:
                self._erase_building(point)
            elif (building := self._building_at(point)) is not None:
                self.selected_building_origin = tuple(building['origin'])
                self.status = 'Building selected. Choose an image or adjust its angle.'
                if self.building_image_pending and self._texture_id() is not None:
                    self._select_texture(self.texture_index)
                elif building['sprite'] in self.texture_ids:
                    self.texture_index = self.texture_ids.index(building['sprite'])
            return
        if brush == 'Pillar' or brush in self.AREA_BRUSHES:
            return
        before = deepcopy(self.data)
        if brush == 'Erase NPC/stair':
            stairs[:] = [stair for stair in stairs if stair['position'] != cell]
            for npc_id, npc in tuple(npcs.items()):
                if npc['position'] == cell:
                    del npcs[npc_id]
        elif terrain[y][x] != Tile.FLOOR:
            self.status = 'Choose a floor tile for this placement.'
            return
        elif brush == 'Stair':
            textures[y][x] = None
            self._clear_elevation_textures(self.data, (x, y, x, y))
            if 'surface_overlays' in self.data:
                self.data['surface_overlays'] = [
                    entry for entry in self.data['surface_overlays'] if entry['position'] != cell
                ]
            stairs[:] = [stair for stair in stairs if stair['position'] != cell]
            stair = {'position': cell, 'base_height': heights[y][x] // 2, 'up': self.stair_direction}
            if texture := self._oriented_texture(self._texture_id()):
                stair['texture'] = texture
            stairs.append(stair)
        elif brush == 'Start':
            self.data['player_start'] = cell
        elif brush == 'NPC':
            if not self.npc_id.strip():
                self.status = 'Enter an NPC ID first.'
                return
            before['npcs'].setdefault(self.npc_id.strip(), {})['position'] = cell
            if self._apply_candidate(before):
                self.status = f'NPC {self.npc_id.strip()} at ({x}, {y})'
            return
        if self.data != before:
            self.history.append(before)
            self.status = f'{brush} at ({x}, {y})'

    def _paint_ground(self, data: dict, bounds: tuple[int, int, int, int]) -> None:
        left, top, right, bottom = bounds
        terrain, heights, textures = data['terrain'], data['elevations'], data['textures']
        tile = self.TEXTURE_BRUSHES[self.brush][1]
        if tile != Tile.FLOOR:
            self._clear_elevation_textures(data, bounds)
        texture = self._texture_id()
        if texture is None and tile == Tile.VOID:
            texture = self.void_style
        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                previous = terrain[y][x]
                terrain[y][x] = int(tile)
                reference = self._oriented_texture(texture)
                textures[y][x] = self._with_side_frames(reference) if tile != Tile.WALL else reference
                if tile == Tile.WALL or (tile == Tile.FLOOR and previous == Tile.VOID):
                    heights[y][x] = 0
        data['stairs'] = [stair for stair in data['stairs']
                          if not (left <= stair['position'][0] <= right and top <= stair['position'][1] <= bottom)]
        if tile != Tile.FLOOR and 'level_stairs' in data:
            data['level_stairs'] = [stair for stair in data['level_stairs']
                                    if not (left <= stair['position'][0] <= right
                                            and top <= stair['position'][1] <= bottom)]
        if tile == Tile.WALL and 'surface_overlays' in data:
            data['surface_overlays'] = [
                entry for entry in data['surface_overlays']
                if not (left <= entry['position'][0] <= right and top <= entry['position'][1] <= bottom)
            ]

    def _paint_overlay(self, data: dict, bounds: tuple[int, int, int, int]) -> None:
        left, top, right, bottom = bounds
        frames = self.overlay_frames
        overlays = {tuple(entry['position']): entry for entry in data.get('surface_overlays', ())}
        stairs = {tuple(entry['position']) for entry in data['stairs']}
        stairs.update(tuple(entry['position']) for entry in data.get('level_stairs', ()))
        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                if data['terrain'][y][x] == Tile.WALL or (x, y) in stairs:
                    continue
                if not frames:
                    overlays.pop((x, y), None)
                else:
                    direction = self._selected_flip()
                    if direction == 'random':
                        direction = choice((None, *TEXTURE_FLIPS))
                    oriented = [f'{direction}:{name}' if direction else name for name in frames]
                    entry = {'position': [x, y], 'texture': oriented[0],
                             **self.overlay_settings, 'shape': self.overlay_shape}
                    if len(oriented) > 1:
                        entry['frames'] = oriented
                    overlays[x, y] = entry
        if overlays or 'surface_overlays' in data:
            data['surface_overlays'] = list(overlays.values())

    def _erase_area(self, data: dict, bounds: tuple[int, int, int, int]) -> None:
        left, top, right, bottom = bounds

        def inside(position):
            x, y = position
            return left <= x <= right and top <= y <= bottom

        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                data['terrain'][y][x] = int(Tile.FLOOR)
                data['elevations'][y][x] = 0
                data['textures'][y][x] = None
        for key in ('stairs', 'level_stairs', 'surface_overlays', 'elevation_textures', 'building_foundations'):
            if key in data:
                data[key] = [entry for entry in data[key] if not inside(entry['position'])]
        if 'objects' in data:
            data['objects'] = [entry for entry in data['objects'] if not self._object_overlap(entry, bounds)[0]]
        for key in ('npcs', 'items', 'portals'):
            if key in data:
                data[key] = {name: entry for name, entry in data[key].items() if not inside(entry['position'])}
        if 'buildings' in data:
            def overlaps(building):
                x, y = building['origin']
                width, height = building['size']
                return x <= right and x + width - 1 >= left and y <= bottom and y + height - 1 >= top
            data['buildings'] = [building for building in data['buildings'] if not overlaps(building)]
            if 'building_foundations' in data:
                data['building_foundations'] = [entry for entry in data['building_foundations']
                    if any(building['origin'][0] <= entry['position'][0] < building['origin'][0] + building['size'][0]
                           and building['origin'][1] <= entry['position'][1] < building['origin'][1] + building['size'][1]
                           for building in data['buildings'])]

    @staticmethod
    def _building_overlap(building, bounds):
        left, top, right, bottom = bounds
        x, y = building['origin']
        width, height = building['size']
        overlaps = x <= right and x + width - 1 >= left and y <= bottom and y + height - 1 >= top
        contained = left <= x and x + width - 1 <= right and top <= y and y + height - 1 <= bottom
        return overlaps, contained

    @staticmethod
    def _object_overlap(obj, bounds):
        return VillageEditor._building_overlap({'origin': obj['position'], 'size': obj.get('size', [1, 1])}, bounds)

    def _select_cut_area(self, bounds):
        if any(overlap and not contained for overlap, contained in
               (self._building_overlap(building, bounds) for building in self.data.get('buildings', ()))):
            self.status = 'Select the entire footprint of each building.'
            return
        if any(overlap and not contained for overlap, contained in
               (self._object_overlap(obj, bounds) for obj in self.data.get('objects', ()))):
            self.status = 'Select the entire footprint of each object.'
            return
        self.cut_bounds = bounds
        self.status = 'Click the destination top-left tile. Esc cancels.'

    def _paste_cut_area(self, point):
        left, top, right, bottom = source = self.cut_bounds
        x, y = point
        destination = (x, y, x + right - left, y + bottom - top)
        if destination[2] >= self.width or destination[3] >= self.height:
            self.status = 'Paste does not fit inside the map.'
            return

        def inside(position, bounds):
            return bounds[0] <= position[0] <= bounds[2] and bounds[1] <= position[1] <= bounds[3]

        start = self.data['player_start']
        if inside(start, destination) and not inside(start, source):
            self.status = 'Destination contains the player start.'
            return
        for building in self.data.get('buildings', ()):
            _, from_source = self._building_overlap(building, source)
            overlaps, contained = self._building_overlap(building, destination)
            if not from_source and overlaps and not contained:
                self.status = 'Destination must cover entire buildings.'
                return
        for obj in self.data.get('objects', ()):
            _, from_source = self._object_overlap(obj, source)
            overlaps, contained = self._object_overlap(obj, destination)
            if not from_source and overlaps and not contained:
                self.status = 'Destination must cover entire objects.'
                return
        dx, dy = x - left, y - top

        def shift(position):
            return [position[0] + dx, position[1] + dy]

        original = self.data
        candidate = deepcopy(original)
        self._erase_area(candidate, source)
        self._erase_area(candidate, destination)
        for name in ('terrain', 'elevations', 'textures'):
            for sy in range(top, bottom + 1):
                for sx in range(left, right + 1):
                    candidate[name][sy + dy][sx + dx] = original[name][sy][sx]
        for name in ('stairs', 'level_stairs', 'surface_overlays', 'elevation_textures', 'building_foundations', 'objects'):
            for entry in original.get(name, ()):
                if inside(entry['position'], source):
                    moved = deepcopy(entry)
                    moved['position'] = shift(entry['position'])
                    candidate.setdefault(name, []).append(moved)
        for name in ('npcs', 'items', 'portals'):
            for entry_id, entry in original.get(name, {}).items():
                if inside(entry['position'], source):
                    moved = deepcopy(entry)
                    moved['position'] = shift(entry['position'])
                    candidate.setdefault(name, {})[entry_id] = moved
        for portal in candidate.get('portals', {}).values():
            if inside(portal['return_position'], source):
                portal['return_position'] = shift(portal['return_position'])
        for building in original.get('buildings', ()):
            if self._building_overlap(building, source)[1]:
                moved = deepcopy(building)
                moved['origin'] = shift(building['origin'])
                moved['anchor_tile'] = shift(building['anchor_tile'])
                candidate.setdefault('buildings', []).append(moved)
        if inside(start, source):
            candidate['player_start'] = shift(start)
        if self._apply_candidate(candidate, 'Cannot paste: '):
            self.cut_bounds = None
            self.selected_building_origin = None
            self.quarter_surface = None
            self.status = 'Area moved. Undo is available.'

    @staticmethod
    def _clear_elevation_textures(data: dict, bounds: tuple[int, int, int, int]) -> None:
        if 'elevation_textures' not in data:
            return
        left, top, right, bottom = bounds
        data['elevation_textures'] = [
            entry for entry in data['elevation_textures']
            if not (left <= entry['position'][0] <= right and top <= entry['position'][1] <= bottom)
        ]

    @staticmethod
    def _clear_area_textures(data: dict, bounds: tuple[int, int, int, int]) -> None:
        """地形や標高を残し、範囲内の地形・階段・側面画像だけを外す。"""
        left, top, right, bottom = bounds
        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                reference = data['textures'][y][x]
                if reference is not None and split_texture_ref(reference)[0] not in VOID_STYLES:
                    data['textures'][y][x] = None
        for stair in data['stairs']:
            x, y = stair['position']
            if left <= x <= right and top <= y <= bottom:
                stair.pop('texture', None)
        VillageEditor._clear_elevation_textures(data, bounds)

    def _area_bounds(self) -> tuple[int, int, int, int]:
        (x1, y1), (x2, y2) = self.area_selection
        return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)

    def _update_area_drag(self, position: tuple[int, int]) -> None:
        if not self.quarter_view:
            position = (max(self.grid.left, min(self.grid.right - 1, position[0])),
                        max(self.grid.top, min(self.grid.bottom - 1, position[1])))
        if (point := self._view_point(position)) is not None:
            self.area_selection = self.area_selection[0], point

    def _move_area_cursor(self, key: int, extend: bool) -> None:
        dx, dy = self.QUARTER_PAN_KEYS[key]
        current = self.area_selection[1]
        point = (max(0, min(self.width - 1, current[0] + dx)),
                 max(0, min(self.height - 1, current[1] + dy)))
        if point == current:
            return
        if extend:
            if self.area_key_anchor is None:
                self.area_key_anchor = current
            self.area_selection = self.area_key_anchor, point
        else:
            self.area_key_anchor = None
            self.area_selection = point, point
        self.pending_heights.clear()
        self.pending_elevation_offset = 0
        self.pending_elevation_reset = False
        self.status = 'Arrows move; Shift + arrows selects. Click inside to apply.'

    def _finish_area(self, point: tuple[int, int] | None) -> None:
        left, top, right, bottom = self._area_bounds()
        self.area_selection = None
        self.area_key_anchor = None
        pending_heights = self.pending_heights
        self.pending_heights = {}
        self.pending_elevation_offset = 0
        self.pending_elevation_reset = False
        if point is None or not (left <= point[0] <= right and top <= point[1] <= bottom):
            self.status = 'Area cancelled.'
            return
        if self.brush == 'Building':
            self._place_building((left, top, right, bottom))
            return
        if self.brush == 'Object':
            self._place_object((left, top, right, bottom))
            return
        if self.brush == 'Cut / paste':
            self._select_cut_area((left, top, right, bottom))
            return
        candidate = deepcopy(self.data)
        if self.brush == 'Elevation':
            heights = candidate['elevations']
            for (x, y), height in pending_heights.items():
                heights[y][x] = height
        elif self.brush == 'Vertical':
            sides = {tuple(entry['position']): entry['texture']
                     for entry in candidate.get('elevation_textures', ())}
            texture = self._texture_id()
            stairs = {tuple(stair['position']) for stair in candidate['stairs']}
            for y in range(top, bottom + 1):
                for x in range(left, right + 1):
                    if candidate['terrain'][y][x] != Tile.FLOOR or (x, y) in stairs:
                        continue
                    if texture is None:
                        sides.pop((x, y), None)
                    else:
                        sides[x, y] = self._with_side_frames(self._oriented_texture(texture))
            if sides or 'elevation_textures' in candidate:
                candidate['elevation_textures'] = [
                    {'position': list(cell), 'texture': name} for cell, name in sides.items()
                ]
        elif self.brush == 'Overlay':
            self._paint_overlay(candidate, (left, top, right, bottom))
        elif self.brush == 'Clear textures':
            self._clear_area_textures(candidate, (left, top, right, bottom))
        elif self.brush == 'Wall' and self.erasing_wall:
            for y in range(top, bottom + 1):
                for x in range(left, right + 1):
                    if candidate['terrain'][y][x] == Tile.WALL:
                        candidate['terrain'][y][x] = int(Tile.FLOOR)
                        candidate['textures'][y][x] = None
        elif self.brush == 'Erase area':
            self._erase_area(candidate, (left, top, right, bottom))
        else:
            self._paint_ground(candidate, (left, top, right, bottom))
        if self._apply_candidate(candidate, 'Area not applied: '):
            self.quarter_surface = None
            self.status = f'{self.brush} applied to {right-left+1} x {bottom-top+1} tiles.'

    def _adjust_area_elevation(self, offset: int) -> None:
        left, top, right, bottom = self._area_bounds()
        terrain, heights = self.data['terrain'], self.data['elevations']
        stairs = {tuple(stair['position']) for stair in self.data['stairs']}
        original = {(x, y): (Tile(terrain[y][x]), 0 if self.pending_elevation_reset else heights[y][x])
                    for y in range(top, bottom + 1) for x in range(left, right + 1)
                    if terrain[y][x] != Tile.WALL and (x, y) not in stairs}
        if not original:
            self.status = 'The selection has no adjustable floor or Void tiles.'
            return
        self.pending_elevation_offset += offset
        lower_offsets = [minimum - height for tile, height in original.values()
                         if (minimum := tile.minimum_elevation) is not None]
        if len(lower_offsets) == len(original):
            self.pending_elevation_offset = max(min(lower_offsets), self.pending_elevation_offset)
        self.pending_heights = {
            point: tile.clamp_elevation(height + self.pending_elevation_offset)
            for point, (tile, height) in original.items()
        }
        self.status = 'Click inside to apply or outside to cancel.'

    def _reset_area_elevation(self) -> None:
        left, top, right, bottom = self._area_bounds()
        stairs = {tuple(stair['position']) for stair in self.data['stairs']}
        self.pending_heights = {(x, y): 0 for y in range(top, bottom + 1)
                                for x in range(left, right + 1)
                                if self.data['terrain'][y][x] != Tile.WALL and (x, y) not in stairs}
        if not self.pending_heights:
            self.status = 'The selection has no adjustable floor or Void tiles.'
            return
        self.pending_elevation_reset = True
        self.pending_elevation_offset = 0
        self.status = 'Reset to 0. Click inside to apply or outside to cancel.'

    def _apply_candidate(self, data: dict, error_prefix: str = '') -> bool:
        if 'conversation_pass_through' in data:
            terrain = data['terrain']
            data['conversation_pass_through'] = [point for point in data['conversation_pass_through']
                if (0 <= point[1] < len(terrain) and 0 <= point[0] < len(terrain[point[1]])
                    and terrain[point[1]][point[0]] == Tile.WALL)]
        try:
            build_fixed_map(data)
        except ValueError as error:
            self.status = f'{error_prefix}{error}'
            return False
        if data != self.data:
            self.history.append(deepcopy(self.data))
            self.data = data
        return True

    def _apply_all_wall_textures(self) -> None:
        """選択素材を既存の壁・外周壁・柱へまとめて設定する。"""
        texture = self._texture_id()
        if texture is None:
            self.status = 'Choose a wall texture first.'
            return
        candidate = deepcopy(self.data)
        for y, row in enumerate(candidate['terrain']):
            for x, tile in enumerate(row):
                if tile == Tile.WALL:
                    candidate['textures'][y][x] = self._oriented_texture(texture)
        candidate['void_wall_texture'] = self._oriented_texture(texture)
        candidate['pillar_texture'] = self._oriented_texture(texture)
        if self._apply_candidate(candidate, 'Wall texture not applied: '):
            self.quarter_surface = None
            self.status = 'Texture applied to all walls and pillars. Save to keep changes.'

    def _save(self) -> None:
        try:
            for portal_id, portal in self.data['portals'].items():
                if (portal_id != self.dungeon_entrance_id and 'destination_map' not in portal
                        and 'destination_dungeon' not in portal):
                    raise ValueError(f'Select a destination map for {portal_id}.')
            save_fixed_map(self.data, self.path)
        except (OSError, ValueError, yaml.YAMLError) as error:
            self.status = str(error)
        else:
            self.saved = deepcopy(self.data)
            self.status = f'Saved {self.path.name}'

    def _undo(self) -> None:
        self.cut_bounds = None
        if self.history:
            self.data = self.history.pop()
            self._update_grid()
            self.area_selection = None
            self.area_key_anchor = None
            self.pending_heights.clear()
            self.pending_elevation_offset = 0
            self.pending_elevation_reset = False
            self.area_dragging = False
            if self.brush == 'Pillar':
                self._reload_textures()
            self.status = 'Edit undone'

    def _grid_point(self, position) -> tuple[int, int] | None:
        if not self.canvas.collidepoint(position) or not self.grid.collidepoint(position):
            return None
        x = min(self.width - 1, int((position[0] - self.grid.x) / self.cell_size))
        y = min(self.height - 1, int((position[1] - self.grid.y) / self.cell_size))
        if x + 1 < self.width and position[0] >= self._cell_rect(x, y).right:
            x += 1
        if y + 1 < self.height and position[1] >= self._cell_rect(x, y).bottom:
            y += 1
        return x, y

    def _view_point(self, position) -> tuple[int, int] | None:
        if not self.quarter_view:
            return self._grid_point(position)
        if (point := self._quarter_frame_point(position)) is None:
            return None
        red, green, blue, _ = self.quarter_pick.get_at(point)
        index = (red << 16 | green << 8 | blue) - 1
        if index >= 0:
            y, x = divmod(index, self.width)
            return x, y
        return None

    def handle(self, event: pygame.event.Event) -> None:
        if self.maps_open:
            self._handle_maps(event)
            return
        if event.type == pygame.TEXTINPUT and self.editing_id:
            self.npc_id += event.text
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE and self.cut_bounds is not None:
                self.cut_bounds = None
                self.status = 'Cut cancelled.'
            elif event.key == pygame.K_ESCAPE and self.area_selection is not None:
                self.area_selection = None
                self.area_key_anchor = None
                self.pending_heights.clear()
                self.pending_elevation_offset = 0
                self.pending_elevation_reset = False
                self.area_dragging = False
                self.status = 'Area cancelled.'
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
            elif self.area_selection is not None and not self.area_dragging and event.key in self.QUARTER_PAN_KEYS:
                self._move_area_cursor(event.key, bool(event.mod & pygame.KMOD_SHIFT))
            elif self.quarter_view and event.key in self.QUARTER_PAN_KEYS:
                if self.area_selection is None:
                    self._pan_quarter_key(event.key)
                    self.map_repeat_at = pygame.time.get_ticks() + 250
            elif not self.quarter_view and self.view_zoom > 1 and event.key in self.QUARTER_PAN_KEYS:
                if self.area_selection is None:
                    self._pan_plan_key(event.key)
                    self.map_repeat_at = pygame.time.get_ticks() + 250
            elif event.key in (pygame.K_TAB, pygame.K_LEFT, pygame.K_RIGHT):
                self._option(-1 if event.key == pygame.K_LEFT else 1)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            point = self._view_point(event.pos)
            if self.quarter_view and self.shadow_button.collidepoint(event.pos):
                enabled = not (self.contact_shadow_enabled or self.map_shadow_enabled)
                self.contact_shadow_enabled = self.map_shadow_enabled = enabled
                self.quarter_surface = None
                self.status = f"Contact shadow {'on' if self.contact_shadow_enabled else 'off'}."
                return
            if self.brush == 'Foundation':
                for kind, button in self.foundation_buttons:
                    if button.collidepoint(event.pos):
                        self.foundation_kind = kind
                        return
                for index, button in enumerate(self.foundation_height_buttons):
                    if button.collidepoint(event.pos):
                        self.foundation_height = max(0, self.foundation_height + (-1 if index == 0 else 1))
                        return
                if self.foundation_direction_button.collidepoint(event.pos):
                    directions = tuple(STAIR_DIRECTIONS)
                    self.stair_direction = directions[(directions.index(self.stair_direction) + 1) % len(directions)]
                    return
                if self.foundation_erase_button.collidepoint(event.pos):
                    self.foundation_kind = 'erase'
                    return
            if self.cut_bounds is not None and point is not None:
                self._paste_cut_area(point)
                return
            if self.area_selection is None and self.edge_wall_button.collidepoint(event.pos):
                self._toggle_edge_wall()
                return
            if self.area_selection is None and self.outer_wall_button.collidepoint(event.pos):
                self._toggle_outer_wall()
                return
            if self.area_selection is None and (self.zoom_out_button.collidepoint(event.pos)
                                                or self.zoom_in_button.collidepoint(event.pos)):
                self._adjust_zoom(1 if self.zoom_in_button.collidepoint(event.pos) else -1)
                return
            if (self.brush == 'Elevation' and self.area_selection is not None and not self.area_dragging
                    and self.elevation_reset_button.collidepoint(event.pos)):
                self._reset_area_elevation()
                return
            if self.brush == 'Overlay':
                for shape, button in self.overlay_shape_buttons:
                    if button.collidepoint(event.pos):
                        self.overlay_shape = shape
                        return
                for setting, change, button in self.overlay_buttons:
                    if button.collidepoint(event.pos):
                        value = max(0, self.overlay_settings[setting] + change)
                        self.overlay_settings[setting] = min(100, value) if setting == 'opacity' else value
                        return
            if self.brush in self.TEXTURE_BRUSHES or self.brush == 'Building':
                for direction, button in self._flip_choices():
                    if button.collidepoint(event.pos):
                        self._toggle_flip(direction)
                        return
            if self.brush == 'Building':
                for button, offset in zip(self.rotation_buttons, (-1, 1)):
                    if button.collidepoint(event.pos):
                        self._adjust_building_rotation(offset)
                        return
            if (self.reload_button.collidepoint(event.pos)
                    and (self.area_selection is not None or self._image_brush())):
                self._reload_sprites()
                return
            if self.area_selection is not None:
                if self._image_brush():
                    for index, rect in self._texture_choices():
                        if rect.collidepoint(event.pos):
                            self._select_texture(index)
                            return
                    if self.texture_page_button.collidepoint(event.pos) and self.texture_ids:
                        self.texture_index = (self.texture_index // 8 * 8 + 8) % ((len(self.texture_ids) + 7) // 8 * 8)
                        return
                self._finish_area(point)
                return
            if self.maps_button.collidepoint(event.pos):
                self.maps_open = True
                self.map_notice = ''
                self.editing_id = False
                pygame.key.stop_text_input()
                return
            if point is not None and self.brush in self.AREA_BRUSHES:
                self.area_selection = point, point
                self.area_key_anchor = None
                self.area_dragging = True
                return
            if self.brush == 'Building' and not self.erasing_building:
                if self.quarter_view and self._select_quarter_building(event.pos):
                    return
                if point is not None and self._building_at(point) is None:
                    self.selected_building_origin = None
                    self._place_building((*point, *point))
                    return
            for button, dx, dy in self.map_size_buttons:
                if button.collidepoint(event.pos):
                    self.editing_id = False
                    pygame.key.stop_text_input()
                    self._resize_map(self.width + dx, self.height + dy)
                    return
            if self.plan_button.collidepoint(event.pos) or self.quarter_button.collidepoint(event.pos):
                self.quarter_view = self.quarter_button.collidepoint(event.pos)
                self.quarter_surface = None
                self.editing_id = False
                pygame.key.stop_text_input()
                return
            if self.brush == 'Void':
                for style, button in self.void_buttons:
                    if button.collidepoint(event.pos):
                        self.void_style = style
                        self.texture_index = 0
                        return
            self.editing_id = self.brush == 'NPC' and self.id_button.collidepoint(event.pos)
            if self.editing_id:
                pygame.key.start_text_input()
                return
            pygame.key.stop_text_input()
            image_brush = self._image_brush()
            if self.save_button.collidepoint(event.pos):
                self._save()
            elif self.undo_button.collidepoint(event.pos):
                self._undo()
            elif self.brush == 'Wall' and self.erase_wall_button.collidepoint(event.pos):
                self.erasing_wall = not self.erasing_wall
                self.status = ('Select an area of walls to erase.' if self.erasing_wall
                               else 'Select an area to place walls.')
            elif self.brush == 'Void' and self.void_wall_button.collidepoint(event.pos):
                candidate = deepcopy(self.data)
                candidate['void_boundary_walls'] = not candidate.get('void_boundary_walls', False)
                if self._apply_candidate(candidate):
                    self.quarter_surface = None
                    self.status = 'Void boundary walls enabled.' if candidate['void_boundary_walls'] else 'Void boundary walls disabled.'
            elif self.brush == 'Wall' and self.void_wall_texture_button.collidepoint(event.pos):
                candidate = deepcopy(self.data)
                candidate['void_wall_texture'] = self._oriented_texture(self._texture_id())
                if self._apply_candidate(candidate):
                    self.quarter_surface = None
                    self.status = 'Void boundary wall texture updated.'
            elif self.brush == 'Wall' and self.all_wall_texture_button.collidepoint(event.pos):
                self._apply_all_wall_textures()
            elif (self.brush in self.TEXTURE_CLEAR_BRUSHES and
                  (self.wall_clear_textures_button if self.brush in ('Wall', 'Void') else self.clear_textures_button).collidepoint(event.pos)):
                self.brush = 'Clear textures'
                self.status = 'Select an area to clear its ground and side textures.'
            elif self.brush == 'Building' and self.erase_building_button.collidepoint(event.pos):
                self.erasing_building = not self.erasing_building
                self.status = ('Click a building to remove it.' if self.erasing_building
                               else 'Click to place the building.')
            elif self.brush == 'Object' and self.align_building_button.collidepoint(event.pos):
                self.object_flip = not self.object_flip
                self.status = 'Next objects are flipped.' if self.object_flip else 'Next objects face forward.'
            elif self.brush == 'Building' and self.align_building_button.collidepoint(event.pos):
                self._align_selected_building()
            elif image_brush and self.texture_page_button.collidepoint(event.pos):
                if self.texture_ids:
                    self.texture_index = (self.texture_index // 8 * 8 + 8) % ((len(self.texture_ids) + 7) // 8 * 8)
            elif self.brush == 'Stair' and self.stair_direction_button.collidepoint(event.pos):
                self._option(1)
            elif self.brush == 'NPC' and self.options_button.collidepoint(event.pos):
                self._option(1)
            elif self.brush == 'NPC' and self.erase_npc_button.collidepoint(event.pos):
                self.erasing_npc = not self.erasing_npc
                self.status = ('Click an NPC to remove it.' if self.erasing_npc
                               else 'Click a tile to place the NPC.')
            elif self.brush == 'Portal' and self.erase_portal_button.collidepoint(event.pos):
                self.erasing_portal = not self.erasing_portal
                self.status = 'Click a portal to remove it.' if self.erasing_portal else 'Click a tile to place the portal.'
            else:
                if self.brush == 'Portal':
                    for destination, rect in self._portal_choices():
                        if rect.collidepoint(event.pos):
                            self.portal_destination = destination
                            self.erasing_portal = False
                            return
                if image_brush:
                    for index, rect in self._texture_choices():
                        if rect.collidepoint(event.pos):
                            self._select_texture(index)
                            self.erasing_building = False
                            return
                for tool, rect in self._tools():
                    if rect.collidepoint(event.pos):
                        self.cut_bounds = None
                        self.brush = tool
                        self.erasing_wall = False
                        if tool == 'Building':
                            self.selected_building_origin = None
                            self.building_image_pending = False
                        self.erasing_building = False
                        self.erasing_npc = False
                        if tool == 'Portal':
                            self.erasing_portal = False
                        if tool in self.TEXTURE_BRUSHES or tool in ('Building', 'Object'):
                            self._reload_textures()
                        return
                if point is not None:
                    self._paint(point)
                    self.quarter_surface = None
        elif (event.type == pygame.MOUSEBUTTONDOWN and event.button == 3
              and self.brush in ('Building', 'Portal', 'Object', 'NPC')):
            if (point := self._view_point(event.pos)) is not None:
                if self.brush == 'Building':
                    self._erase_building(point)
                elif self.brush == 'Object':
                    self._erase_object(point)
                elif self.brush == 'NPC':
                    self._erase_npc(point)
                else:
                    self._erase_portal_at(point)
                self.quarter_surface = None
        elif event.type == pygame.KEYUP and event.key in (pygame.K_LSHIFT, pygame.K_RSHIFT):
            self.area_key_anchor = None
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            if self.area_dragging:
                self._update_area_drag(event.pos)
                self.area_dragging = False
                self.status = ('Scroll up or down to adjust. Click inside to apply or outside to cancel.'
                               if self.brush == 'Elevation' else 'Click inside to apply, or outside to cancel.')
        elif event.type == pygame.MOUSEWHEEL:
            if (self.brush == 'Elevation' and self.area_selection is not None
                    and not self.area_dragging and event.y):
                self._adjust_area_elevation(event.y)
            elif self.brush == 'Portal':
                self._option(-event.y)
        elif event.type == pygame.MOUSEMOTION and self.area_dragging:
            self._update_area_drag(event.pos)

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

    def _draw_building_controls(self) -> None:
        building = self._selected_building()
        size_label = 'Select a building image'
        if building is not None:
            width, height = building['size']
            size_label = f'Size: {width} x {height} tiles'
            self._text(f'Selected: {building["sprite"]}'[:34], (773, 337), color=self.MUTED)
        elif (sprite := self._texture_id()) is not None:
            size = self._native_building_size(sprite)
            size_label = f'Size: {size[0]} x {size[1]} tiles; click to place' if size else 'Footprint information missing'
        self._text(size_label, (773, 367))
        if building is not None and not building.get('grid_aligned', False):
            for label, rect in zip(('-', '+'), self.rotation_buttons):
                self._button(label, rect)
            self._text(f'Angle: {building.get("rotation_degrees", 0):+g} deg', (838, 404))

    def draw(self) -> None:
        self._draw_editor()
        if not self.maps_open:
            return
        dim = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
        dim.fill((12, 16, 22, 175))
        self.screen.blit(dim, (0, 0))
        pygame.draw.rect(self.screen, self.PANEL, self.map_dialog, border_radius=9)
        self._text('Maps', (339, 130), font=self.heading)
        self._button('Close', self.map_close_button)
        for path, rect in self._map_choices():
            self._button(path.name[:45], rect, active=path.stem == self.path.stem)
        self._text('New map ID', (339, 454), color=self.MUTED)
        self._button(self.map_name[-26:] or 'e.g. inn', self.map_name_field, active=self.map_name_active)
        self._button('No outer wall', self.map_no_wall_button, active=self.map_no_wall)
        self._button('Create', self.map_create_button)
        self._text(self.map_notice[:55], (339, 556), color=self.MUTED)

    def _elevation_readout(self, position, stairs, overlays):
        if (point := self._view_point(position)) is None:
            return None
        x, y = point
        tile = Tile(self.data['terrain'][y][x])
        if tile == Tile.WALL:
            return f'Wall ({x}, {y})'
        if (stair := stairs.get(point)) is not None:
            base = stair['base_height']
            return f'Stair ({x}, {y})   Z {base:g} → {base + 1:g}'
        height = self.pending_heights.get(point, self.data['elevations'][y][x])
        label = f'{tile.name.title()} ({x}, {y})   Z {height / 2:g}'
        if (overlay := overlays.get(point)) is not None:
            label += f"   Overlay Z {(height + overlay['height']) / 2:g}"
        return label

    def _plan_elevation_regions(self, stairs, overlays):
        """上下左右につながる同じ高さの領域と、その間の境界を返す。"""
        heights = {}
        for y, row in enumerate(self.data['terrain']):
            for x, value in enumerate(row):
                if value == Tile.WALL:
                    continue
                stair = stairs.get((x, y))
                original = stair['base_height'] * 2 + 1 if stair else self.data['elevations'][y][x]
                height = self.pending_heights.get((x, y), original)
                if self.brush == 'Overlay' and (overlay := overlays.get((x, y))):
                    height += overlay['height']
                heights[x, y] = height
        remaining = set(heights)
        regions = []
        while remaining:
            start = remaining.pop()
            height = heights[start]
            cells, stack = [start], [start]
            while stack:
                x, y = stack.pop()
                for point in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                    if point in remaining and heights[point] == height:
                        remaining.remove(point)
                        cells.append(point)
                        stack.append(point)
            regions.append((height, cells))
        boundaries = [(x, y, direction) for (x, y), height in heights.items()
                      for direction, point in (('east', (x + 1, y)), ('south', (x, y + 1)))
                      if point in heights and heights[point] != height]
        return regions, boundaries

    def _draw_plan_elevations(self, stairs, overlays):
        regions, boundaries = self._plan_elevation_regions(stairs, overlays)
        style = self.plan_elevation_style
        for x, y, direction in boundaries:
            rect = self._cell_rect(x, y)
            if direction == 'east':
                start, end = rect.topright, rect.bottomright
            else:
                start, end = rect.bottomleft, rect.bottomright
            pygame.draw.line(self.screen, style['boundary_color'], start, end, style['boundary_width'])
        for height, cells in regions:
            visible = [cell for cell in cells if self.canvas.colliderect(self._cell_rect(*cell))]
            if not visible:
                continue
            center_x = sum(x for x, _ in cells) / len(cells)
            center_y = sum(y for _, y in cells) / len(cells)
            x, y = min(visible, key=lambda point: (point[0] - center_x) ** 2 + (point[1] - center_y) ** 2)
            label = self.small.render(f'{height / 2:g}', True, style['label_color'])
            rect = label.get_rect(center=self._cell_rect(x, y).center).inflate(6, 2)
            background = pygame.Surface(rect.size, pygame.SRCALPHA)
            background.fill(style['label_background'])
            self.screen.blit(background, rect)
            self.screen.blit(label, label.get_rect(center=rect.center))

    def _draw_editor(self) -> None:
        self.screen.fill(self.BACKGROUND)
        self._text('Village editor', (24, 17), font=self.heading)
        self._button('Maps', self.maps_button)
        self._button('Outer wall', self.outer_wall_button, active=self._outer_wall_enabled())
        self._button('Edge wall', self.edge_wall_button, active=self.data.get('boundary_walls', True))
        self._button('-', self.zoom_out_button)
        self._button('+', self.zoom_in_button)
        self._text(f'{self.view_zoom:g}x', (350, 21), color=self.MUTED)
        if self.quarter_view:
            self._button('Shadow', self.shadow_button, active=self.contact_shadow_enabled or self.map_shadow_enabled)
        self._button('Save', self.save_button, active=True)
        self._button('Undo', self.undo_button)
        self._text(f'{self.path.name}  ·  {self.width} × {self.height}'
                   + ('  ·  Unsaved' if self.data != self.saved else ''), (211, 61), color=self.MUTED)
        self._button('Plan', self.plan_button, active=not self.quarter_view)
        self._button('Quarter', self.quarter_button, active=self.quarter_view)
        for rect, dx, dy in self.map_size_buttons:
            self._button('+' if dx + dy > 0 else '-', rect)
        self._text('Width', (814, 61), color=self.MUTED)
        self._text('Height', (957, 61), color=self.MUTED)
        if self.quarter_view:
            tick = pygame.time.get_ticks() // self.overlay_frame_duration
            if tick != self.quarter_animation_tick and any('frames' in entry for entry in self.data.get('surface_overlays', ())):
                self.quarter_surface = None
                self.quarter_animation_tick = tick
            if self.quarter_surface is None:
                try:
                    self.quarter_surface = self._quarter_preview()
                except (OSError, ValueError, pygame.error) as error:
                    self.quarter_tiles.clear()
                    self.quarter_surface = pygame.Surface(self.canvas.size)
                    self.status = f'Preview unavailable: {error}'
            self.screen.blit(self.quarter_surface, self.canvas)
            self._draw_quarter_selection()
            self._draw_cut_preview()
        pygame.draw.rect(self.screen, self.PANEL, (761, 91, 307, 547), border_radius=8)
        for tool, rect in self._tools():
            self._button(tool, rect, tool == self.brush)
        if self.brush == 'NPC':
            shown_id = self.npc_id or 'Enter NPC ID'
            self._button(shown_id[-25:], self.id_button, active=self.editing_id)
        if self.brush == 'Building':
            self._draw_building_controls()
            if self._selected_building() is not None:
                self._button('Fit to grid', self.align_building_button)
        if self.brush == 'Object':
            self._button('Flip left/right', self.align_building_button, active=self.object_flip)
        if self.brush == 'Foundation':
            for kind, rect in self.foundation_buttons:
                self._button({'normal': 'Blocked', 'entrance': 'Walkable', 'stair': 'Stair'}[kind], rect,
                             active=self.foundation_kind == kind)
            for index, rect in enumerate(self.foundation_height_buttons):
                self._button('-' if index == 0 else '+', rect)
            self._text(f'Height +{self.foundation_height / 2:g}', (820, 442), font=self.small)
            self._button(f'Stair up: {self.stair_direction}', self.foundation_direction_button)
            self._button('Erase foundation', self.foundation_erase_button, active=self.foundation_kind == 'erase')
            self._text('Inside building only', (773, 558), font=self.small, color=self.MUTED)
        if self.brush == 'Stair':
            self._button(f'Up direction: {self.stair_direction}', self.stair_direction_button)
        if self.brush == 'Void':
            for style, rect in self.void_buttons:
                self._button(style.title(), rect, active=self.void_style == style and self._texture_id() is None)
            self._button('Void walls', self.void_wall_button, active=self.data.get('void_boundary_walls', False))
        if self.brush == 'Wall':
            self._button('Set boundary', self.void_wall_texture_button)
            self._button('Apply to all', self.all_wall_texture_button)
        if self.brush == 'Overlay':
            for _, change, button in self.overlay_buttons:
                self._button('+' if change > 0 else '-', button)
            self._text(f"Z +{self.overlay_settings['height'] / 2:g}", (809, 365), font=self.small)
            self._text(f"{self.overlay_settings['opacity']}%", (958, 365), font=self.small)
            for shape, rect in self.overlay_shape_buttons:
                active = self.overlay_shape == shape
                pygame.draw.rect(self.screen, self.ACCENT if active else '#354153', rect, border_radius=5)
                x, y = rect.center
                corners = ((x, y - 8), (x + 15, y), (x, y + 8), (x - 15, y))
                pygame.draw.polygon(self.screen, self.BACKGROUND if active else self.TEXT,
                                    [corners[i] for i in OVERLAY_SHAPES[shape]])
        if self.brush == 'Elevation':
            if self.area_selection is not None:
                label = 'Height' if self.pending_elevation_reset else 'Change'
                self._text(f'{label}: {self.pending_elevation_offset / 2:+g}', (773, 357))
                self._text('Scroll up / down', (773, 379), font=self.small, color=self.MUTED)
                self._button('Reset to 0', self.elevation_reset_button)
            else:
                self._text('Drag to select an area', (773, 367))
        if self.brush == 'Clear textures':
            self._text('Drag to select an area', (773, 367))
        if self.brush in self.TEXTURE_CLEAR_BRUSHES:
            self._button('Clear textures' if self.brush in ('Wall', 'Void') else 'Clear area textures',
                         self.wall_clear_textures_button if self.brush in ('Wall', 'Void') else self.clear_textures_button,
                         active=self.brush == 'Clear textures')
        if self.brush == 'Wall':
            self._button('Erase wall', self.erase_wall_button, active=self.erasing_wall)
        if self.brush in self.TEXTURE_BRUSHES or self.brush == 'Building':
            labels = {'horizontal': 'Left/right', 'vertical': 'Up/down', 'random': 'Random'}
            for direction, rect in self._flip_choices():
                active = direction == self._selected_flip()
                pygame.draw.rect(self.screen, '#354153', rect, border_radius=5)
                center = rect.x + 13, rect.centery
                pygame.draw.circle(self.screen, self.ACCENT if active else self.MUTED, center, 5, 1)
                if active:
                    pygame.draw.circle(self.screen, self.ACCENT, center, 3)
                self._text(labels[direction], (rect.x + 24, rect.y + 7), font=self.small)
        if self._image_brush():
            self._button('Reload sprites', self.reload_button)
            selected = self._texture_id()
            for index, rect in self._texture_choices():
                pygame.draw.rect(self.screen, '#354153', rect)
                if name := self.texture_ids[index]:
                    self._draw_texture(self._oriented_texture(name, preview=True), rect.inflate(-6, -6))
                else:
                    tile = self.TEXTURE_BRUSHES[self.brush][1]
                    if tile == Tile.VOID:
                        color = self.void_surfaces[self.void_style]['color']
                        label = self.void_style.title()
                    else:
                        color = self.TILE_COLORS.get(tile, self.TILE_COLORS[Tile.WALL])
                        label = 'Erase' if self.brush == 'Overlay' else 'Default'
                    pygame.draw.rect(self.screen, color, rect.inflate(-6, -6))
                    self._text(label, (rect.x + 5, rect.y + 23), font=self.small)
                active = (self.texture_ids[index] in self.overlay_frames if self.brush == 'Overlay'
                          and self.texture_ids[index] is not None else self.texture_ids[index] == selected)
                if active:
                    pygame.draw.rect(self.screen, self.ACCENT, rect, width=2)
                    if self.brush == 'Overlay' and self.texture_ids[index] is not None:
                        self._text(str(self.overlay_frames.index(self.texture_ids[index]) + 1), rect.topleft, font=self.small)
            label = selected or {'Building': 'Add a building PNG', 'Object': 'Add a PNG to texture/exterior'}.get(self.brush, 'Default')
            if self.brush == 'Void' and selected is None:
                label = self.void_style.title()
            if self.brush == 'Overlay':
                label = f'{len(self.overlay_frames)} frames (click to toggle)' if self.overlay_frames else 'Erase overlay'
            if self.brush in ('Building', 'Overlay'):
                self._text(label[-32:], (773, 628), color=self.MUTED, font=self.small)
            else:
                self._text(label[-32:], (773, 574), color=self.MUTED)
            if len(self.texture_ids) > 8:
                self._button(f'Next page ({self.texture_index // 8 + 1}/{(len(self.texture_ids) + 7) // 8})',
                             self.texture_page_button)
        elif self.area_selection is not None:
            self._button('Reload sprites', self.reload_button)
        if self.brush == 'NPC':
            self._button('Cycle saved NPC IDs', self.options_button)
            self._text('Click or use Left / Right to change', (773, 522), font=self.small, color=self.MUTED)
            self._button('Remove NPC', self.erase_npc_button, active=self.erasing_npc)
        if self.brush == 'Portal':
            self._text('Choose destination', (773, 354), color=self.MUTED)
            for destination, rect in self._portal_choices():
                label = {'level_stair:up': 'Level stair: Up',
                         'level_stair:down': 'Level stair: Down'}.get(destination, destination or 'Generated dungeon')
                self._button(label, rect,
                             destination == self.portal_destination and not self.erasing_portal)
            self._button('Erase portal', self.erase_portal_button, active=self.erasing_portal)
        overlays = {tuple(entry['position']): entry for entry in self.data.get('surface_overlays', ())}
        stairs = {tuple(entry['position']): entry for entry in self.data['stairs']}
        foundations = {tuple(entry['position']): entry for entry in self.data.get('building_foundations', ())}
        if readout := self._elevation_readout(pygame.mouse.get_pos(), stairs, overlays):
            self._text(readout, (325, 643))
        if self.quarter_view:
            self._text('Arrow keys to pan', (24, 643), color=self.MUTED)
            if self.brush == 'Building':
                self._button('Erase building', self.erase_building_button, active=self.erasing_building)
            self._text(self.status[:135], (24, 675))
            return
        previous_clip = self.screen.get_clip()
        self.screen.set_clip(self.canvas)
        animated = any('frames' in entry for entry in self.data.get('surface_overlays', ()))
        tick = pygame.time.get_ticks() // self.overlay_frame_duration if animated else None
        plan_key = (tuple(self.grid), self.cell_size, self.brush, tuple(self.pending_heights.items()), tick)
        cache = getattr(self, '_plan_cache', None)
        if cache is not None and cache[0] == plan_key and cache[1] == self.data:
            self.screen.blit(cache[2], self.canvas)
        else:
            alpha_step = self.plan_elevation_style['alpha_per_half_tile']
            maximum_alpha = self.plan_elevation_style['maximum_alpha']
            for y, row in enumerate(self.data['terrain']):
                for x, value in enumerate(row):
                    rect = self._cell_rect(x, y)
                    pygame.draw.rect(self.screen, self.TILE_COLORS[value], rect)
                    if texture := self.data['textures'][y][x]:
                        if value == Tile.VOID:
                            style, direction = split_texture_ref(texture)
                            if style in self.void_surfaces:
                                pygame.draw.rect(self.screen, self.void_surfaces[style]['color'], rect)
                            else:
                                self._draw_texture(texture, rect)
                            if self.brush == 'Void' and direction and rect.width >= 8:
                                cx, cy = rect.center
                                if direction == 'horizontal':
                                    points = [(cx - 2, cy), (cx + 2, cy - 2), (cx + 2, cy + 2)]
                                else:
                                    points = [(cx, cy - 2), (cx - 2, cy + 2), (cx + 2, cy + 2)]
                                pygame.draw.polygon(self.screen, self.TEXT, points)
                        else:
                            self._draw_texture(texture, rect)
                    if (overlay := overlays.get((x, y))) is not None:
                        frames = overlay.get('frames', [overlay['texture']])
                        frame = frames[(tick or 0) % len(frames)]
                        self._draw_texture(frame, rect, opacity=overlay['opacity'],
                                           shape=overlay.get('shape', 'full'))
                    stair = stairs.get((x, y))
                    original_height = stair['base_height'] * 2 + 1 if stair else self.data['elevations'][y][x]
                    elevation = self.pending_heights.get((x, y), original_height)
                    display_height = elevation + overlay['height'] if self.brush == 'Overlay' and overlay else elevation
                    if display_height:
                        shade = self.elevation_shades[display_height > 0]
                        shade.set_alpha(min(maximum_alpha, abs(display_height) * alpha_step))
                        self.screen.blit(shade, rect, pygame.Rect((0, 0), rect.size))
                    pygame.draw.rect(self.screen, self.BACKGROUND, rect, 1)
                    if self.brush == 'Foundation' and (foundation := foundations.get((x, y))) is not None:
                        label = {'normal': 'X', 'entrance': 'O', 'stair': foundation.get('up', '?')}[foundation['kind']]
                        self._text(label, (rect.x + 3, rect.y + 2), font=self.small, color=self.ACCENT)
                    if elevation != original_height:
                        color = '#9ee8b5' if elevation > original_height else '#e9a47b'
                        pygame.draw.rect(self.screen, color, rect, 2)
            self._draw_plan_elevations(stairs, overlays)
            self._plan_cache = (plan_key, deepcopy(self.data), self.screen.subsurface(self.canvas).copy())
        for building in self.data.get('buildings', ()):
            left, top = building['origin']
            width, height = building['size']
            footprint = self._cell_rect(left, top).union(self._cell_rect(left + width - 1, top + height - 1))
            color = self.ACCENT if tuple(building['origin']) == self.selected_building_origin else '#ebc18e'
            pygame.draw.rect(self.screen, color, footprint, width=2)
        for entry in self.data.get('objects', ()):
            x, y = entry['position']
            width, height = entry.get('size', [1, 1])
            bounds = self._cell_rect(x, y).union(self._cell_rect(x + width - 1, y + height - 1))
            pygame.draw.rect(self.screen, '#c99a5b', bounds.inflate(-8, -8), width=2)
        markers = [(self.data['player_start'], 'P', '#a0dcfa')]
        markers += [(row['position'], row['up'], '#f4d188') for row in self.data['stairs']]
        markers += [(row['position'], 'U' if row['kind'] == 'up' else 'D', '#f4d188')
                    for row in self.data.get('level_stairs', ())]
        markers += [(row['position'], 'N', '#efa8cc') for row in self.data['npcs'].values()]
        for row in self.data['portals'].values():
            markers.append((row['position'], 'D', '#afafff'))
        for (x, y), label, color in markers:
            rect = self._cell_rect(x, y)
            pygame.draw.circle(self.screen, color, rect.center, max(2, min(rect.size) // 3))
            if rect.width >= 16:
                text = self.small.render(label, True, self.BACKGROUND)
                self.screen.blit(text, text.get_rect(center=rect.center))
        if self.area_selection is not None:
            left, top, right, bottom = self._area_bounds()
            selection = self._cell_rect(left, top).union(self._cell_rect(right, bottom))
            overlay = pygame.Surface(selection.size, pygame.SRCALPHA)
            overlay.fill((*pygame.Color(self.ACCENT)[:3], 64))
            self.screen.blit(overlay, selection)
            pygame.draw.rect(self.screen, self.ACCENT, selection, width=2)
            pygame.draw.rect(self.screen, '#f3ce80', self._cell_rect(*self.area_selection[1]), width=2)
        self._draw_cut_preview()
        self.screen.set_clip(previous_clip)
        self._text('P  Start   N  NPC   D  Portal    Arrow keys to pan when zoomed', (24, 643), color=self.MUTED)
        if self.brush == 'Building':
            self._button('Erase building', self.erase_building_button, active=self.erasing_building)
        self._text(self.status[:135], (24, 675))


def run_village_editor(path: Path | None = None) -> None:
    export_errors = refresh_map_sprites()
    pygame.init()
    try:
        screen = pygame.display.set_mode((1088, 708))
        pygame.display.set_caption('Village editor')
        if path is None:
            path = VILLAGE_PATH.with_name(f"{load_settings('setting.yml')['start_map']}.yml")
        editor = VillageEditor(screen, path)
        if export_errors:
            editor.status = 'Sprite export: ' + ' / '.join(export_errors)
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
            editor.update_map_pan(pygame.time.get_ticks())
            editor.draw()
            pygame.display.flip()
            clock.tick(60)
    finally:
        pygame.quit()


if __name__ == '__main__':
    parser = ArgumentParser(description='Edit a fixed village map.')
    parser.add_argument('--map', type=Path, help='YAML map to edit. Defaults to the game start map.')
    run_village_editor(parser.parse_args().map)
