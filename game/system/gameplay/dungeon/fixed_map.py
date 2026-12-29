"""固定マップの編集・読み込みに使う地形配列と配置情報。"""

from math import isfinite
from pathlib import Path, PurePosixPath
from random import Random
from tempfile import NamedTemporaryFile

import yaml

from game.system.configuration import SETTINGS_DIR
from game.system.texture_sprite import building_footprint, load_building_grid
from .dungeon import OVERLAY_SHAPES, Building, Dungeon, Item, MapObject, Npc, Player, Tile

VILLAGE_PATH = SETTINGS_DIR / 'maps' / 'village.yml'
TEXTURE_ROOT = SETTINGS_DIR.parent / 'assets' / 'texture'
BUILDING_ROOT = SETTINGS_DIR.parent / 'assets' / 'buildings'
OBJECT_ROOT = TEXTURE_ROOT / 'village' / 'exterior'
STAIR_DIRECTIONS = {'N': (0, -1), 'E': (1, 0), 'S': (0, 1), 'W': (-1, 0)}
VOID_STYLES = ('black', 'water', 'magma')
REVERSED_WATER = 'water_reversed'
TEXTURE_FLIPS = ('horizontal', 'vertical')


def split_texture_ref(value: str) -> tuple[str, str | None]:
    """素材名と、保存された反転方向を取り出す。"""
    name, direction, _ = parse_texture_ref(value)
    return name, direction


def parse_texture_ref(value: str) -> tuple[str, str | None, int | None]:
    """素材のパス、反転方向、配置時に選んだコマ番号を取り出す。"""
    if value == REVERSED_WATER:
        return 'water', 'horizontal', None
    direction = frame = None
    side_seen = False
    name = value
    while ':' in name:
        prefix, rest = name.split(':', 1)
        if prefix in TEXTURE_FLIPS and direction is None:
            direction = prefix
        elif prefix.startswith('frame=') and frame is None and prefix[6:].isdigit():
            frame = int(prefix[6:])
        elif prefix.startswith('side=') and not side_seen:
            parts = prefix[5:].split(',')
            try:
                weights = [float(part) for part in parts[1:]]
            except ValueError:
                break
            if (not parts[0].isdigit() or len(weights) < 2 or
                    any(not isfinite(weight) or weight < 0 for weight in weights) or sum(weights) <= 0):
                break
            side_seen = True
        else:
            break
        name = rest
    return name, direction, frame


def side_texture_ref(value: str, segment: int) -> str:
    """保存済みの抽選情報から、側面の段に対応する固定コマを返す。"""
    parts = value.split(':')
    side = next((part for part in parts[:-1] if part.startswith('side=')), None)
    if side is None:
        return value
    fields = side[5:].split(',')
    weights = [float(field) for field in fields[1:]]
    frame = Random(int(fields[0])).choices(range(len(weights)), weights=weights, k=segment + 1)[segment]
    name, direction, _ = parse_texture_ref(value)
    return f'frame={frame}:' + (f'{direction}:' if direction else '') + name


class _GridRow(list):
    pass


class _MapDumper(yaml.SafeDumper):
    pass


_MapDumper.add_representer(
    _GridRow, lambda dumper, row: dumper.represent_sequence('tag:yaml.org,2002:seq', row, flow_style=True)
)


def load_fixed_map(path: Path = VILLAGE_PATH) -> dict:
    with path.open(encoding='utf-8') as stream:
        data = yaml.safe_load(stream)
    build_fixed_map(data)
    data.setdefault('textures', [[None for _ in row] for row in data['terrain']])
    return data


def build_fixed_map(data: dict, player_name: str = 'Player') -> Dungeon:
    """地形配列を共通盤面に変換し、NPCと入口の配置を検証する。"""
    if not isinstance(data, dict) or not {'terrain', 'elevations', 'stairs', 'player_start', 'npcs', 'portals'} <= data.keys():
        raise ValueError('Map needs terrain, elevations, stairs, player_start, npcs and portals.')
    terrain, elevations = data['terrain'], data['elevations']
    if (not isinstance(terrain, list) or not terrain or not isinstance(terrain[0], list) or not terrain[0]
            or not isinstance(elevations, list) or len(elevations) != len(terrain)):
        raise ValueError('Terrain and elevations need matching non-empty grids.')
    width, height = len(terrain[0]), len(terrain)
    textures = data.get('textures', [[None] * width for _ in range(height)])
    if (not isinstance(textures, list) or len(textures) != height
            or any(not isinstance(row, list) or len(row) != width for row in textures)):
        raise ValueError('Textures need a grid matching the terrain.')
    world = Dungeon(width, height)
    bgm = data.get('bgm')
    if bgm is not None and (not isinstance(bgm, str) or not bgm.strip()
                            or Path(bgm).name != bgm or bgm.startswith('.')):
        raise ValueError('Map bgm needs a filename in assets/music/bgm or null.')
    world.bgm = bgm
    allow_half_tile_steps = data.get('allow_half_tile_steps', False)
    if type(allow_half_tile_steps) is not bool:
        raise ValueError('allow_half_tile_steps must be true or false.')
    world.allow_half_tile_steps = allow_half_tile_steps
    level_wall_tops = data.get('level_wall_tops', False)
    if type(level_wall_tops) is not bool:
        raise ValueError('level_wall_tops must be true or false.')
    world.level_wall_tops = level_wall_tops
    boundary_walls = data.get('boundary_walls', True)
    if type(boundary_walls) is not bool:
        raise ValueError('boundary_walls must be true or false.')
    world.boundary_walls = boundary_walls
    void_boundary_walls = data.get('void_boundary_walls', False)
    if type(void_boundary_walls) is not bool:
        raise ValueError('void_boundary_walls must be true or false.')
    world.void_boundary_walls = void_boundary_walls
    void_wall_texture = data.get('void_wall_texture')
    if void_wall_texture is not None:
        _validate_texture(void_wall_texture, 'Void wall texture')
    world.void_wall_texture = void_wall_texture
    brightness = data.get('floor_brightness_by_elevation', {})
    if not isinstance(brightness, dict) or any(
        type(level) is not int or level < 0 or type(factor) not in (int, float) or not 0 < factor <= 2
        for level, factor in brightness.items()
    ):
        raise ValueError('Floor brightness requires non-negative elevation indices and factors between 0 and 2.')
    world.floor_brightness_by_elevation = dict(brightness)
    show_floor_grid = data.get('show_floor_grid', True)
    if type(show_floor_grid) is not bool:
        raise ValueError('show_floor_grid must be true or false.')
    world.show_floor_grid = show_floor_grid
    if 'void_color' in data:
        color = data['void_color']
        if (not isinstance(color, list) or len(color) != 3
                or any(type(channel) is not int or not 0 <= channel <= 255 for channel in color)):
            raise ValueError('void_color must contain three RGB values between 0 and 255.')
        world.void_color = tuple(color)
    pillar_texture = data.get('pillar_texture')
    if pillar_texture is not None:
        _validate_texture(pillar_texture, 'Pillar texture')
    world.pillar_texture = pillar_texture
    for y, (tiles, heights) in enumerate(zip(terrain, elevations)):
        if any(not isinstance(row, list) or len(row) != width for row in (tiles, heights)):
            raise ValueError('Every grid row needs the same width.')
        for x, (tile, elevation) in enumerate(zip(tiles, heights)):
            if type(tile) is not int or tile not in (Tile.FLOOR, Tile.WALL, Tile.VOID):
                raise ValueError(f'Unknown tile at ({x}, {y}).')
            tile = Tile(tile)
            if type(elevation) is not int or tile.clamp_elevation(elevation) != elevation:
                raise ValueError(f'Invalid elevation at ({x}, {y}).')
            world.set_tile(x, y, tile)
            texture = textures[y][x]
            if texture is not None:
                if tile == Tile.VOID:
                    if not isinstance(texture, str):
                        raise ValueError(f'Invalid void surface at ({x}, {y}).')
                    name, _ = split_texture_ref(texture)
                    if name not in VOID_STYLES:
                        _validate_texture(texture, f'Void texture at ({x}, {y})')
                    world.void_styles[x, y] = texture
                else:
                    _validate_texture(texture, f'Texture at ({x}, {y})')
                    if tile == Tile.WALL:
                        world.set_wall_texture(x, y, texture)
                    else:
                        world.set_floor_texture(x, y, texture)
            if elevation:
                world.set_elevation(x, y, elevation)
    pass_through = data.get('conversation_pass_through', [])
    if not isinstance(pass_through, list):
        raise ValueError('conversation_pass_through needs a list of wall positions.')
    cells = []
    for point in pass_through:
        if (not isinstance(point, list) or len(point) != 2 or any(type(v) is not int for v in point)
                or not world.in_bounds(*point) or terrain[point[1]][point[0]] != Tile.WALL):
            raise ValueError('conversation_pass_through must contain wall positions on the map.')
        cells.append(tuple(point))
    world.conversation_pass_through = frozenset(cells)
    occupied = set()
    stairs = data['stairs']
    if not isinstance(stairs, list):
        raise ValueError('Stairs need a list of placements.')
    for stair in stairs:
        if not isinstance(stair, dict) or not {'position', 'up', 'base_height'} <= stair.keys():
            raise ValueError('A stair needs position, up and base_height.')
        x, y = _floor_point(stair['position'], terrain, 'Stair')
        if (x, y) in occupied or not isinstance(stair['up'], str) or stair['up'] not in STAIR_DIRECTIONS:
            raise ValueError('Overlapping stair or invalid up direction.')
        if textures[y][x] is not None:
            raise ValueError('Remove the floor texture before placing a stair.')
        texture = stair.get('texture')
        if texture is not None:
            _validate_texture(texture, f'Stair texture at ({x}, {y})')
        world.set_stair_block(x, y, stair['base_height'], STAIR_DIRECTIONS[stair['up']], texture=texture)
        occupied.add((x, y))

    level_stairs = data.get('level_stairs', [])
    if not isinstance(level_stairs, list):
        raise ValueError('Level stairs need a list of placements.')
    for entry in level_stairs:
        if not isinstance(entry, dict) or not {'position', 'direction', 'visible_treads', 'kind'} <= entry.keys():
            raise ValueError('A level stair needs position, direction, visible_treads and kind.')
        point = _floor_point(entry['position'], terrain, 'Level stair')
        direction = entry['direction']
        size = entry.get('size', 1)  # 省略は従来の1マス階段。2以上は(position)を左上とするsize×size
        if type(size) is not int or size < 1:
            raise ValueError('Level stair size must be a positive integer.')
        footprint = {(point[0] + dx, point[1] + dy) for dy in range(size) for dx in range(size)}
        if footprint & occupied or not isinstance(direction, str) or direction not in STAIR_DIRECTIONS:
            raise ValueError('Overlapping level stair or invalid direction.')
        world.set_level_stair(*point, STAIR_DIRECTIONS[direction], entry['visible_treads'],
                              kind=entry['kind'], size=size)
        occupied |= footprint

    overlays = data.get('surface_overlays', [])
    if not isinstance(overlays, list):
        raise ValueError('Surface overlays need a list of placements.')
    for entry in overlays:
        position = entry.get('position') if isinstance(entry, dict) else None
        if (not isinstance(position, list) or len(position) != 2
                or any(type(value) is not int for value in position)):
            raise ValueError('Surface overlay needs a tile position.')
        x, y = position
        if (not world.in_bounds(x, y) or terrain[y][x] == Tile.WALL or (x, y) in occupied
                or (x, y) in world.surface_overlays):
            raise ValueError(f'Surface overlay at ({x}, {y}) needs a floor or Void tile.')
        texture, height_offset, opacity = entry.get('texture'), entry.get('height'), entry.get('opacity')
        _validate_texture(texture, 'Surface overlay texture')
        frames = entry.get('frames')
        if frames is not None:
            if not isinstance(frames, list) or not frames:
                raise ValueError('Surface overlay frames need a non-empty list.')
            for frame in frames:
                _validate_texture(frame, 'Surface overlay frame')
            texture = tuple(frames)
        if type(height_offset) is not int or height_offset < 0 or type(opacity) is not int or not 0 <= opacity <= 100:
            raise ValueError('Surface overlay needs a non-negative height and opacity between 0 and 100.')
        shape = entry.get('shape', 'full')
        if not isinstance(shape, str) or shape not in OVERLAY_SHAPES:
            raise ValueError(f'Unknown overlay shape at ({x}, {y}): {shape}')
        world.surface_overlays[x, y] = texture, height_offset, opacity, shape

    side_textures = data.get('elevation_textures', [])
    if not isinstance(side_textures, list):
        raise ValueError('Elevation textures need a list of placements.')
    textured_sides = set()
    for entry in side_textures:
        if not isinstance(entry, dict):
            raise ValueError('Elevation texture needs a position and image.')
        x, y = _floor_point(entry.get('position'), terrain, 'Elevation texture')
        if (x, y) in textured_sides:
            raise ValueError(f'Duplicate elevation texture at ({x}, {y}).')
        texture = entry.get('texture')
        _validate_texture(texture, f'Elevation texture at ({x}, {y})')
        world.set_elevation_texture(x, y, texture)
        textured_sides.add((x, y))

    buildings = data.get('buildings', [])
    building_cells = set()
    if not isinstance(buildings, list):
        raise ValueError('Buildings need a list of placements.')
    for entry in buildings:
        if not isinstance(entry, dict) or not {'origin', 'size', 'sprite', 'anchor_tile', 'anchor_uv', 'width_tiles'} <= entry.keys():
            raise ValueError('A building needs a footprint, sprite, anchor and display width.')
        origin = _floor_point(entry['origin'], terrain, 'Building origin')
        anchor = _floor_point(entry['anchor_tile'], terrain, 'Building anchor')
        size, uv, width_tiles = entry['size'], entry['anchor_uv'], entry['width_tiles']
        if (not isinstance(size, list) or len(size) != 2 or
                any(type(n) is not int or n <= 0 for n in size)
                or origin[0] + size[0] > width or origin[1] + size[1] > height):
            raise ValueError('Building footprint must fit inside the map.')
        if (not isinstance(uv, list) or len(uv) != 2
                or any(type(n) not in (int, float) or not 0 <= n <= 1 for n in uv)
                or type(width_tiles) not in (int, float) or not 0 < width_tiles <= width + height
                or not isfinite(width_tiles)):
            raise ValueError('Building anchor and display width are invalid.')
        sprite = entry['sprite']
        if not isinstance(sprite, str) or Path(sprite).name != sprite or not sprite.lower().endswith('.png'):
            raise ValueError('Building sprite needs a PNG filename in assets/buildings.')
        rotation = entry.get('rotation_degrees', 0)
        if type(rotation) not in (int, float) or not -180 <= rotation <= 180:
            raise ValueError('Building rotation must be between -180 and 180 degrees.')
        flip_x = entry.get('flip_x', False)
        flip_y = entry.get('flip_y', False)
        grid_aligned = entry.get('grid_aligned', False)
        if type(flip_x) is not bool or type(flip_y) is not bool or (flip_x and flip_y):
            raise ValueError('Building needs at most one flip direction.')
        if type(grid_aligned) is not bool:
            raise ValueError('grid_aligned must be true or false.')
        if grid_aligned:
            if (rotation != 0 or flip_y or (flip_x and size[0] != size[1])
                    or anchor != (origin[0] + size[0] - 1, origin[1] + size[1] - 1)):
                raise ValueError('Grid-aligned buildings need their native footprint and front anchor.')
            levels = {elevations[y][x] for y in range(origin[1], origin[1] + size[1])
                      for x in range(origin[0], origin[0] + size[0])}
            if len(levels) != 1:
                raise ValueError('Grid-aligned buildings need level ground.')
        decorations = entry.get('decorations', [])
        if not isinstance(decorations, list):
            raise ValueError('Building decorations need a list of images.')
        overlays = []
        for decoration in decorations:
            if not isinstance(decoration, dict):
                raise ValueError('Invalid building decoration.')
            image = decoration.get('sprite')
            offset = decoration.get('offset', [0, 0])
            if not isinstance(image, str) or Path(image).name != image or not image.lower().endswith('.png'):
                raise ValueError('Building decoration needs a PNG filename in assets/buildings.')
            if (not isinstance(offset, list) or len(offset) != 2
                    or any(type(n) not in (int, float) or not isfinite(n) for n in offset)):
                raise ValueError('Building decoration offset needs two finite pixel coordinates.')
            overlays.append((image, tuple(offset)))
        building_cells.update(world.place_building(Building(sprite, origin, tuple(size), anchor, tuple(uv),
                                                             width_tiles, rotation, tuple(overlays),
                                                             flip_x=flip_x, flip_y=flip_y, grid_aligned=grid_aligned)))
        sprite_path = BUILDING_ROOT / sprite
        if grid_aligned and sprite_path.is_file():
            grid = load_building_grid(sprite_path)
            if grid is not None and building_footprint(grid) == tuple(size) and 'ground_cells' in grid:
                for x, y in grid['ground_cells']:
                    if flip_x:
                        x, y = y, x
                    world._building_solid_cells.add((origin[0] + x, origin[1] + y))

    foundations = data.get('building_foundations', [])
    if not isinstance(foundations, list):
        raise ValueError('Building foundations need a list of placements.')
    for entry in foundations:
        if not isinstance(entry, dict):
            raise ValueError('Invalid building foundation.')
        x, y = _floor_point(entry.get('position'), terrain, 'Building foundation')
        kind, height = entry.get('kind'), entry.get('height')
        direction = entry.get('up')
        if kind == 'stair':
            if not isinstance(direction, str) or direction not in STAIR_DIRECTIONS:
                raise ValueError('Building foundation stair needs an up direction.')
            direction = STAIR_DIRECTIONS[direction]
        elif direction is not None:
            raise ValueError('Only a foundation stair can have an up direction.')
        world.set_building_foundation(x, y, kind, height, direction)

    objects = data.get('objects', [])
    if not isinstance(objects, list):
        raise ValueError('Map objects need a list of placements.')
    for entry in objects:
        if not isinstance(entry, dict):
            raise ValueError('Invalid map object.')
        sprite = entry.get('sprite')
        if (not isinstance(sprite, str) or not sprite.endswith('.png') or PurePosixPath(sprite).name != sprite
                or sprite.startswith('.') or not (OBJECT_ROOT / sprite).is_file()):
            raise ValueError('Map object sprite needs a PNG filename in assets/texture/village/exterior.')
        flip_x = entry.get('flip_x', False)
        if type(flip_x) is not bool:
            raise ValueError('Map object flip_x must be true or false.')
        size = entry.get('size', [1, 1])
        if (not isinstance(size, list) or len(size) != 2 or
                any(type(value) is not int or value < 1 for value in size)):
            raise ValueError('Map object size needs two positive integers.')
        world.place_object(MapObject(sprite, _floor_point(entry.get('position'), terrain, 'Map object'), flip_x, tuple(size)))

    start = _floor_point(data['player_start'], terrain, 'Player start')
    foundation_stairs = {point for point, foundation in world.building_foundations.items() if foundation.kind == 'stair'}
    if start in occupied or start in foundation_stairs:
        raise ValueError('Player start overlaps a stair.')
    returns = []
    for key in ('npcs', 'portals'):
        records = data[key]
        if not isinstance(records, dict):
            raise ValueError(f'{key} needs an ID-to-placement mapping.')
        for record_id, record in records.items():
            if not isinstance(record_id, str) or not record_id.strip() or not isinstance(record, dict):
                raise ValueError(f'Invalid {key} entry.')
            point = _floor_point(record.get('position'), terrain, record_id)
            if point in occupied or (key == 'npcs' and (point == start or point in foundation_stairs
                                                       or world._building_blocks(point))):
                raise ValueError(f'{record_id} overlaps another placement.')
            occupied.add(point)
            if key == 'npcs':
                world.place(Npc(record_id), *point)
            else:
                for field in ('destination_map', 'destination_portal', 'destination_dungeon'):
                    if field in record and (not isinstance(record[field], str) or not record[field].isidentifier()):
                        raise ValueError(f'{record_id}.{field} needs a map or portal ID.')
                if 'destination_portal' in record and 'destination_map' not in record:
                    raise ValueError(f'{record_id}.destination_portal requires destination_map.')
                if 'destination_map' in record and 'destination_dungeon' in record:
                    raise ValueError(f'{record_id} cannot target both a map and a dungeon.')
                if ('destination_dungeon' in record
                        and not (SETTINGS_DIR / 'dungeons' / f"{record['destination_dungeon']}.yml").is_file()):
                    raise ValueError(f'{record_id}.destination_dungeon does not exist.')
                world.open_building_entrance(point)
                returns.append((record_id, _floor_point(record.get('return_position'), terrain, 'Return point')))
    for portal_id, point in returns:
        own_position = tuple(data['portals'][portal_id]['position'])
        if (point in occupied or world._building_blocks(point)) and point not in (start, own_position):
            raise ValueError(f'{portal_id} return point overlaps another placement.')
    world.place(Player(player_name), *start)
    items = data.get('items', {})
    if not isinstance(items, dict):
        raise ValueError('items needs an ID-to-placement mapping.')
    for placement_id, record in items.items():
        if (not isinstance(placement_id, str) or not placement_id
                or not isinstance(record, dict) or not isinstance(record.get('item'), str)
                or not record['item']):
            raise ValueError('Invalid item placement.')
        point = _floor_point(record.get('position'), terrain, placement_id)
        if point in occupied or point == start or point in foundation_stairs or world._building_blocks(point):
            raise ValueError(f'{placement_id} overlaps another placement.')
        world.place(Item(record['item'], placement_id), *point)
        occupied.add(point)
    return world


def _floor_point(value: object, terrain: list, label: str) -> tuple[int, int]:
    if isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value):
        x, y = value
        if 0 <= y < len(terrain) and 0 <= x < len(terrain[y]) and terrain[y][x] == Tile.FLOOR:
            return x, y
    raise ValueError(f'{label} needs a position on a floor tile.')


def _validate_texture(value: object, label: str) -> None:
    if isinstance(value, str) and '\\' not in value:
        name, _ = split_texture_ref(value)
        path = PurePosixPath(name)
        if ':' not in name and path.suffix.lower() == '.png' and not path.is_absolute() and '..' not in path.parts:
            return
    raise ValueError(f'{label} needs a relative PNG path in assets/texture.')


def save_fixed_map(data: dict, path: Path = VILLAGE_PATH, *, create_only: bool = False) -> None:
    """検証済みの配列と配置を一時ファイル経由で保存する。"""
    build_fixed_map(data)
    grids = ('terrain', 'elevations', 'textures')
    output = {key: [_GridRow(row) for row in value] if key in grids else value for key, value in data.items()}
    temporary = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            yaml.dump(output, stream, Dumper=_MapDumper, allow_unicode=True, sort_keys=False)
        if create_only:
            path.hardlink_to(temporary)
        else:
            temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
