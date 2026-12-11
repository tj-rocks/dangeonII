"""固定マップの編集・読み込みに使う地形配列と配置情報。"""

from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

import yaml

from game.system.configuration import SETTINGS_DIR
from .dungeon import Dungeon, Player, Tile

VILLAGE_PATH = SETTINGS_DIR / 'maps' / 'village.yml'
TEXTURE_ROOT = SETTINGS_DIR.parent / 'assets' / 'texture'
STAIR_DIRECTIONS = {'N': (0, -1), 'E': (1, 0), 'S': (0, 1), 'W': (-1, 0)}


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
            if type(elevation) is not int or elevation < 0 or (tile != Tile.FLOOR and elevation):
                raise ValueError(f'Invalid elevation at ({x}, {y}).')
            world.set_tile(x, y, Tile(tile))
            texture = textures[y][x]
            if texture is not None:
                _validate_texture(texture, f'Texture at ({x}, {y})')
                if tile == Tile.WALL:
                    world.set_wall_texture(x, y, texture)
                else:
                    world.set_floor_texture(x, y, texture)
            if elevation:
                world.set_elevation(x, y, elevation)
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
        world.set_stair_block(x, y, stair['base_height'], STAIR_DIRECTIONS[stair['up']])
        occupied.add((x, y))

    start = _floor_point(data['player_start'], terrain, 'Player start')
    if start in occupied:
        raise ValueError('Player start overlaps a stair.')
    occupied.add(start)
    returns = []
    for key in ('npcs', 'portals'):
        records = data[key]
        if not isinstance(records, dict):
            raise ValueError(f'{key} needs an ID-to-placement mapping.')
        for record_id, record in records.items():
            if not isinstance(record_id, str) or not record_id.strip() or not isinstance(record, dict):
                raise ValueError(f'Invalid {key} entry.')
            point = _floor_point(record.get('position'), terrain, record_id)
            if point in occupied:
                raise ValueError(f'{record_id} overlaps another placement.')
            occupied.add(point)
            if key == 'portals':
                for field in ('destination_map', 'destination_portal'):
                    if field in record and (not isinstance(record[field], str) or not record[field].isidentifier()):
                        raise ValueError(f'{record_id}.{field} needs a map or portal ID.')
                if 'destination_portal' in record and 'destination_map' not in record:
                    raise ValueError(f'{record_id}.destination_portal requires destination_map.')
                returns.append((record_id, _floor_point(record.get('return_position'), terrain, 'Return point')))
    for portal_id, point in returns:
        if point in occupied and point != start:
            raise ValueError(f'{portal_id} return point overlaps another placement.')
    world.place(Player(player_name), *start)
    return world


def _floor_point(value: object, terrain: list, label: str) -> tuple[int, int]:
    if isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value):
        x, y = value
        if 0 <= y < len(terrain) and 0 <= x < len(terrain[y]) and terrain[y][x] == Tile.FLOOR:
            return x, y
    raise ValueError(f'{label} needs a position on a floor tile.')


def _validate_texture(value: object, label: str) -> None:
    if isinstance(value, str) and '\\' not in value:
        path = PurePosixPath(value)
        if path.suffix.lower() == '.png' and not path.is_absolute() and '..' not in path.parts:
            return
    raise ValueError(f'{label} needs a relative PNG path in assets/texture.')


def save_fixed_map(data: dict, path: Path = VILLAGE_PATH) -> None:
    """検証済みの配列と配置を一時ファイル経由で保存する。"""
    build_fixed_map(data)
    grids = ('terrain', 'elevations', 'textures')
    output = {key: [_GridRow(row) for row in value] if key in grids else value for key, value in data.items()}
    temporary = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            yaml.dump(output, stream, Dumper=_MapDumper, allow_unicode=True, sort_keys=False)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
