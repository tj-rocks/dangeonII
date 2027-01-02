"""マップ座標を画面座標に変換して描画する。ゲーム状態は変更しない。"""

import pygame
from collections import Counter, OrderedDict
from collections.abc import Collection
from functools import cache
from pathlib import Path
from random import Random
from math import ceil, cos, floor, gcd, hypot, isfinite, pi, radians, sin, sqrt
from typing import Any, Protocol, TypeAlias
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from game.system.gameplay.dungeon import Dungeon, Enemy, Player, Tile
from game.system.gameplay.dungeon.dungeon import OVERLAY_SHAPES, Building, Npc
from game.system.gameplay.dungeon.fixed_map import (
    BUILDING_ROOT, OBJECT_ROOT, TEXTURE_ROOT, parse_texture_ref, side_texture_ref, split_texture_ref,
)
from game.system.texture_sprite import building_footprint, load_building_grid, load_texture_sprite, validate_frame_choice
from game.system.gameplay.enemy.catalog import resolve_enemies
from game.system.logs.tracing import trace_class
from game.system.configuration import load_settings
from game.system.character_appearance import CharacterAppearance
from game.system.gameplay.combat.battle import BattleAction, BattleActor, BattleSession, PHASE_KEYS, REACTION_NAMES, positive
from game.system.operate import BattleReactionOperate, OperateSettings

ScreenPoint: TypeAlias = tuple[int, int]
DrawPosition: TypeAlias = tuple[float, float]
Direction: TypeAlias = tuple[int, int]
Color: TypeAlias = pygame.Color | tuple[int, int, int] | list[int]
RenderConfig: TypeAlias = dict[str, Any]
PoseKey: TypeAlias = tuple[str, int, int, int, bool]
WeaponArm: TypeAlias = tuple[pygame.Surface | None, pygame.Vector2, pygame.Vector2]


def battle_sprite_assets(settings: RenderConfig) -> tuple[RenderConfig, RenderConfig]:
    """戦闘試遊と武器調整画面に同じ装備素材を選ぶ。"""
    parts = settings['player_sprite']['parts']
    combat = settings['battle']['player_sprite']
    sword = combat['one_handed_sword']
    outfit_name = combat['outfit']
    if outfit_name is None:
        return parts, sword
    return CharacterAppearance(parts).sprite_parts({'equipment': outfit_name}), sword


@trace_class(info_methods=('__init__', 'face_move', 'update'))
class PlayerSprites:
    """方向別の待機・歩行コマと同一コマの遮蔽シルエットを保持する。"""

    DIRECTIONS = {(0,-1): 'N', (1,-1): 'NE', (1,0): 'E', (1,1): 'SE',
                  (0,1): 'S', (-1,1): 'SW', (-1,0): 'W', (-1,-1): 'NW'}

    def __init__(self, settings: RenderConfig, parts: RenderConfig, color: Color, alpha: int,
                 *, player: RenderConfig, mode: str) -> None:
        scale = settings['scale']
        if type(scale) is not int or scale < 1:
            raise ValueError('player_sprite.scaleは正の整数にしてください')
        self.direction = settings['initial_direction']
        if self.direction not in self.DIRECTIONS.values():
            raise ValueError('player_sprite.initial_directionが不正です')
        source_size = tuple(parts['canvas'])
        feet = parts['feet_anchor']
        display_size = settings['display_size']
        if len(display_size) != 2 or any(type(v) is not int or v <= 0 for v in display_size):
            raise ValueError('player_sprite.display_sizeは正の整数2個にしてください')
        if source_size[0] * display_size[1] != source_size[1] * display_size[0]:
            raise ValueError('player_sprite.display_sizeは原寸の縦横比を維持してください')
        display_scale = parts.get('display_scale', 1.0)
        if type(display_scale) not in (int, float) or not isfinite(display_scale) or display_scale <= 0:
            raise ValueError('character_appearance.ymlのdisplay_scaleは正の数にしてください')
        units = gcd(*display_size)
        scaled_units = max(1, round(units * display_scale))
        display_size = tuple(value // units * scaled_units for value in display_size)
        self.anchor = tuple(round(v * display_size[i] / source_size[i]) * scale
                            for i, v in enumerate(feet))
        animation = settings['animation']
        animated = animation['enabled']
        walk = player['walk']['breathing']
        idle = player['idle']['breathing']
        self.durations = {'idle': idle['frame_duration_ms'], 'walk': walk['frame_duration_ms'][mode]}
        if any(type(self.durations[action]) is not int or self.durations[action] <= 0 for action in ('idle', 'walk')):
            raise ValueError('player.ymlの呼吸コマ間隔は正の整数にしてください')
        direction_map = parts['direction_map']
        frame_sources = parts['frames']['walk']
        if (set(direction_map) != set(self.DIRECTIONS.values())
                or not set(direction_map.values()) <= frame_sources.keys()):
            raise ValueError('player_sprite.parts.direction_mapは全8方向を素材の向きに割り当ててください')
        frame_count = len(frame_sources['SE'])
        if not frame_count or any(len(names) != frame_count for names in frame_sources.values()):
            raise ValueError('player_sprite.parts.frames.walkのコマ数を揃えてください')
        flipped_sources = parts['walk_flip_sources']
        if (not flipped_sources.keys() <= direction_map.keys()
                or not set(flipped_sources.values()) <= frame_sources.keys()):
            raise ValueError('player_sprite.parts.walk_flip_sourcesの方向が不正です')
        squash = idle['squash_pixels']
        if type(squash) is not int or not 0 <= squash < source_size[1] // 2:
            raise ValueError('player.ymlのidle.breathing.squash_pixelsが不正です')
        self.frame_counts = {
            'idle': 2 if animated and squash else 1,
            'walk': frame_count if animated else 1,
        }
        target_size = tuple(value * scale for value in display_size)
        frames = {
            source: [self._compose_layered_frame(parts, name, source_size,
                                                 walk_offsets=walk['offsets_y'])
                     for name in names[:self.frame_counts['walk']]]
            for source, names in frame_sources.items()
        }
        self.frames: dict[str, dict[str, list[pygame.Surface]]] = {'idle': {}, 'walk': {}}
        self.masks: dict[str, dict[str, list[pygame.Surface]]] = {'idle': {}, 'walk': {}}
        for direction, default_source in direction_map.items():
            source = flipped_sources.get(direction, default_source)
            originals = frames[source]
            walking = [pygame.transform.scale(image, target_size) for image in originals]
            idle = walking[:1]
            if self.frame_counts['idle'] == 2:
                compressed = self._squash_upper_half(originals[0], squash)
                idle.append(pygame.transform.scale(compressed, target_size))
            if direction in flipped_sources:
                walking = [pygame.transform.flip(image, True, False) for image in walking]
                idle = [walking[0], *(pygame.transform.flip(image, True, False) for image in idle[1:])]
            self.frames['walk'][direction] = walking
            self.frames['idle'][direction] = idle
            for action, images in (('walk', walking), ('idle', idle)):
                self.masks[action][direction] = [
                    pygame.mask.from_surface(image, 0).to_surface(setcolor=(*color, alpha), unsetcolor=(0, 0, 0, 0))
                    for image in images
                ]
        self.action, self.frame_index, self._started_ms = 'idle', 0, None
        self.images, self.shapes = {}, {}
        self.update(0, False)
        self._started_ms = None

    @staticmethod
    def _squash_upper_half(image: pygame.Surface, pixels: int) -> pygame.Surface:
        """原寸の上半分だけを縮め、下半分との境目に揃える。"""
        width, height = image.get_size()
        midpoint = height // 2
        upper = image.subsurface((0, 0, width, midpoint))
        compressed = pygame.transform.scale(upper, (width, midpoint - pixels))
        result = image.copy()
        result.fill((0, 0, 0, 0), upper.get_rect())
        result.blit(compressed, (0, pixels))
        return result

    @staticmethod
    def _compose_layered_frame(settings: RenderConfig, frame: str, canvas: ScreenPoint,
                               *, draw_order: tuple[str, ...] | None = None,
                               arm_rotation: tuple[str, ScreenPoint, float] | None = None,
                               walk_offsets: RenderConfig | None = None,
                               leg_frame: str | None = None, leg_offset_y: int = 0) -> pygame.Surface:
        """パーツのキャンバス座標を保ち、Asepriteと同じ順に重ねる。"""
        root = Path(__file__).resolve().parent.parent / settings['directory']
        image = pygame.Surface(canvas, pygame.SRCALPHA)
        folder, number = frame.rsplit('/', 1)
        if draw_order is None:
            draw_order = settings['draw_order_by_folder'].get(folder, settings['draw_order'])
        upper_body = settings['walk_upper_body']
        bob = walk_offsets.get(folder, {}).get(number, 0) if walk_offsets is not None else 0
        outfit_parts = settings.get('outfit_parts', {})
        outfit_sources = settings.get('outfit_sources', {})
        for part in draw_order:
            if part == 'shoulder' and 'shoulder_sources' not in settings and part not in outfit_sources:
                continue
            prefix = settings['part_prefixes'][part]
            shared = part in upper_body['shared_parts']
            part_number = '01' if shared else number
            part_folder = folder
            if part in outfit_parts:
                prefix = outfit_parts[part]
            if part in upper_body['shared_parts']:
                part_folder, part_number = folder.split('/')[0], '01'
            elif part in ('left_arm', 'right_arm') and part_number == '05':
                part_number = '02'
            if part == 'eyes' and folder.split('/')[0] == 'front' and 'eye_variant' in settings:
                part_folder, part_number, prefix = 'front', '01', settings['eye_variant']
            if part in ('left_leg', 'right_leg'):
                if leg_frame is not None:
                    part_number = leg_frame
                action = 'attack' if part_number == '05' else 'walk'
                part_folder = f'{part_folder}/{action}'
                if action == 'attack':
                    part_number = '01'
            elif part in ('left_arm', 'right_arm'):
                part_folder = f'{part_folder}/walk'
            filename = (settings['shoulder_sources'][part_folder] if part == 'shoulder' and 'shoulder_sources' in settings
                        else f'{prefix}_{part_number}.png')
            path = (Path(__file__).resolve().parent.parent / outfit_sources[part][folder.split('/')[0]]
                    if part in outfit_sources else root / part / part_folder / filename)
            layer = pygame.image.load(str(path))
            if layer.get_size() != canvas:
                raise ValueError(f'パーツのキャンバス寸法が一致しません: {path}')
            if part == 'body' and 'body_tint' in settings:
                CharacterAppearance.tint_body(layer, settings['body_tint'])
            offset_y = bob if part in upper_body['parts'] else 0
            if part in ('left_leg', 'right_leg'):
                offset_y += leg_offset_y
            if arm_rotation is not None and part == arm_rotation[0]:
                _, anchor, angle = arm_rotation
                pivot = pygame.Vector2(anchor)
                center = pivot + (pygame.Vector2(layer.get_rect().center) - pivot).rotate(angle)
                rotated = pygame.transform.rotate(layer, -angle)
                image.blit(rotated, rotated.get_rect(center=(round(center.x), round(center.y) + offset_y)))
            else:
                image.blit(layer, (0, offset_y))
        return image

    def face_move(self, delta: DrawPosition) -> None:
        """マップの移動ベクトルを投影して画面方向の画像を選ぶ。"""
        dx,dy = delta
        sx,sy = dx-dy,dx+dy
        vector = ((sx>0)-(sx<0), (sy>0)-(sy<0))
        if vector != (0,0):
            self.direction = self.DIRECTIONS[vector]

    def update(self, now_ms: float, moving: bool) -> None:
        """待機・歩行を切り替え、経過時間から表示画像と遮蔽形状を同時に選ぶ。"""
        action = 'walk' if moving else 'idle'
        previous_action = self.action
        if action != self.action or self._started_ms is None:
            self.action, self._started_ms = action, now_ms
        elapsed_frames = int(max(0, now_ms - self._started_ms) // self.durations[action])
        frame_index = elapsed_frames % self.frame_counts[action]
        if action == previous_action and frame_index == self.frame_index and self.images:
            return
        self.frame_index = frame_index
        self.images = {direction: frames[self.frame_index] for direction, frames in self.frames[action].items()}
        self.shapes = {direction: masks[self.frame_index] for direction, masks in self.masks[action].items()}

    def rect(self, cx: int, cy: int) -> pygame.Rect:
        return self.images[self.direction].get_rect(topleft=(cx-self.anchor[0],cy-self.anchor[1]))


# 生成地形の素材が複数コマを持つときの使い方。
# first=1コマ目を固定 / animate=時間で順に切り替え / random=マスごとにランダムに固定 / alternate=マスごとに交互に固定
TEXTURE_PLAYBACK_MODES = ('first', 'animate', 'random', 'alternate')
PILLAR_PLAYBACK_MODES = ('first', 'animate')  # 柱は共通の1本の素材なので、マスごとの選択はない


class TextureCell(int):
    """マス座標を持つテクスチャ番号。値は従来どおり x+y（素材の選択に使う）で、座標はコマの選択に使う。"""

    def __new__(cls, x, y):
        value = super().__new__(cls, x + y)
        value.cell = (x, y)
        return value


class TexturePalette:
    """画像配列の選択・面への投影・投影結果の再利用。"""

    KINDS = ("wall_upper", "wall_lower", "wall_base", "floor", "corridor", "stairs")

    def __init__(self, settings, root, cache_size, frame_duration_ms, *, playback=None, frame_weights=None):
        if type(cache_size) is not int or cache_size < 1:
            raise ValueError("texture_cache_sizeは正の整数にしてください")
        self.cache_size = cache_size
        if type(frame_duration_ms) is not int or frame_duration_ms <= 0:
            raise ValueError("texture_frame_duration_msは正の整数にしてください")
        self.frame_duration_ms = frame_duration_ms
        if playback is None:
            defaults = load_settings('renderer.yml')['texture_playback']
            playback = {kind: defaults[kind] for kind in self.KINDS}
        if (not isinstance(playback, dict) or set(playback) != set(self.KINDS)
                or any(mode not in TEXTURE_PLAYBACK_MODES for mode in playback.values())):
            raise ValueError(f'texture_playbackは各地形に{"・".join(TEXTURE_PLAYBACK_MODES)}のいずれかを指定してください')
        self.playback = dict(playback)
        self.frame_weights = {} if frame_weights is None else frame_weights  # コマ数ごとの重み。無ければ均等
        self.now_ms = 0
        self.images = {}
        self.fixed_images = {}
        self.cache = OrderedDict()
        for kind in self.KINDS:
            paths = settings[kind]
            if not isinstance(paths, list) or any(not isinstance(p, str) or not p.strip() for p in paths):
                raise ValueError(f"textures.{kind}は画像パスの配列にしてください")
            self.images[kind] = []
            for path in paths:
                filename = Path(root) / path
                try:
                    self.images[kind].append(load_texture_sprite(filename))
                except (OSError, ValueError, pygame.error) as error:
                    raise ValueError(f"textures.{kind}: 画像を読み込めません: {filename}") from error

    def draw(self, target, kind, index, points, *, brightness=1, flip=None, opacity=100, outline=None,
             vertical_fraction=1, rotation=0, repeat=(1, 1)):
        if (not isinstance(repeat, (list, tuple)) or len(repeat) != 2
                or any(type(value) is not int or value < 1 for value in repeat)):
            raise ValueError('テクスチャの繰り返し回数は横・縦とも1以上の整数にしてください')
        repeat = tuple(repeat)
        selected_frame = None
        if kind in ("fixed_floor", "fixed_wall", "fixed_pillar", "fixed_stair", "fixed_elevation", "fixed_void",
                    "fixed_overlay"):
            variant, saved_flip, selected_frame = parse_texture_ref(index)
            flip = flip or saved_flip
            if variant not in self.fixed_images:
                path = TEXTURE_ROOT / variant
                if kind == "fixed_floor" and not path.is_file():
                    path = TEXTURE_ROOT / "floor" / variant
                try:
                    self.fixed_images[variant] = load_texture_sprite(path)
                except (OSError, ValueError, pygame.error):
                    self.fixed_images[variant] = None
            frames = self.fixed_images[variant]
            if frames is None:
                return
        else:
            images = self.images[kind]
            if not images:
                return
            variant = index % len(images)
            frames = images[variant]
            mode = self.playback[kind]
            if mode == 'first':
                selected_frame = 0
            elif mode == 'alternate':
                # 素材が複数あるときは素材の選択（index % 素材数）と組が偏らないよう、素材を一巡するごとに送る
                selected_frame = (index // len(images)) % len(frames)
            elif mode == 'random':
                x, y = getattr(index, 'cell', (index, 0))
                # 村の配置と同じ重み（renderer.ymlのtexture_frame_choice）で、マスごとに決まった値を選ぶ
                selected_frame = Random(x * 100003 + y).choices(
                    range(len(frames)), weights=self.frame_weights.get(len(frames)), k=1)[0]
        frame = (int(self.now_ms // self.frame_duration_ms) % len(frames)
                 if selected_frame is None else selected_frame)
        if frame >= len(frames):
            raise ValueError(f'テクスチャのコマ番号が範囲外です: {variant}, {frame}')
        source = frames[frame]
        if rotation not in (0, 90, 180, 270):
            raise ValueError('テクスチャの回転は90度単位で指定してください')
        points = tuple((round(x), round(y)) for x,y in points)
        left,top = min(x for x,y in points),min(y for x,y in points)
        shape = tuple((x-left,y-top) for x,y in points)
        clip = tuple((x - left, y - top) for x, y in outline) if outline is not None else None
        key = kind,variant,frame,shape,brightness,flip,opacity,clip,vertical_fraction,rotation,repeat
        if key not in self.cache:
            if rotation:
                source = pygame.transform.rotate(source, -rotation)
            width,height = max(x for x,y in shape)+1,max(y for x,y in shape)+1
            projected = pygame.Surface((width,height),pygame.SRCALPHA)
            ax,ay = shape[0]
            ux,uy = shape[1][0]-ax,shape[1][1]-ay
            vx,vy = shape[3][0]-ax,shape[3][1]-ay
            determinant = ux*vy-uy*vx
            if not determinant:
                return
            source_height = max(1, round(source.get_height() * vertical_fraction))
            floor_mask = None
            if kind in ('floor', 'corridor', 'fixed_floor'):
                floor_mask = pygame.Surface((width, height), pygame.SRCALPHA)
                pygame.draw.polygon(floor_mask, 'white', shape)
            for y in range(height):
                for x in range(width):
                    u = ((x-ax)*vy-(y-ay)*vx)/determinant
                    v = (ux*(y-ay)-uy*(x-ax))/determinant
                    inside = 0 <= u <= 1 and 0 <= v <= 1
                    if inside or (floor_mask is not None and floor_mask.get_at((x, y)).a):
                        u = max(0, min(1, u))
                        v = max(0, min(1, v))
                        # マス面の右端・下端は最後の反復画像の端に合わせる。
                        ru = (u * repeat[0]) % 1 if u < 1 else 1
                        rv = (v * repeat[1]) % 1 if v < 1 else 1
                        sx = min(source.get_width()-1,int(ru*source.get_width()))
                        sy = min(source_height-1,int(rv*source_height))
                        if flip == 'horizontal':
                            sx = source.get_width() - 1 - sx
                        elif flip == 'vertical':
                            sy = source.get_height() - 1 - sy
                        color = source.get_at((sx,sy))
                        if brightness > 1:
                            color = (*(min(255, round(channel * brightness)) for channel in color[:3]), color.a)
                        projected.set_at((x,y),color)
            if brightness < 1:
                shade = round(255 * brightness)
                projected.fill((shade, shade, shade, 255), special_flags=pygame.BLEND_RGBA_MULT)
            if clip is not None:
                mask = pygame.Surface(projected.get_size(), pygame.SRCALPHA)
                pygame.draw.polygon(mask, 'white', clip)
                projected.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            if opacity != 100:
                projected.set_alpha(round(255 * opacity / 100))
            self.cache[key] = projected
            if len(self.cache) > self.cache_size:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        target.blit(self.cache[key],(left,top))


@trace_class(info_methods=("__init__", "start"))
class MoveAnimation:
    def __init__(self, duration_ms: int) -> None:
        if type(duration_ms) is not int or duration_ms <= 0:
            raise ValueError("duration_msは正の整数にしてください")
        self.duration_ms = duration_ms
        self._start: DrawPosition | None = None
        self._end: DrawPosition | None = None
        self._started_ms: float = 0
        self._start_height = self._end_height = 0.0
        self.facing_override: Direction | None = None
        self._direction: Direction | None = None

    def start(self, start: DrawPosition, end: DrawPosition, now_ms: float,
              start_height: float = 0, end_height: float = 0, *, facing: Direction | None = None) -> None:
        self._start = start
        self._end = end
        self._started_ms = now_ms
        self._start_height, self._end_height = start_height, end_height
        self.facing_override = facing
        self._direction = end[0] - start[0], end[1] - start[1]

    def face(self, direction: Direction) -> None:
        """移動せずに主人公の向きを更新する。"""
        self._direction = direction
        self.facing_override = None

    def is_active(self, now_ms: float) -> bool:
        return self._end is not None and now_ms - self._started_ms < self.duration_ms

    def position(self, now_ms: float) -> DrawPosition | None:
        if self._end is None:
            return None
        if not self.is_active(now_ms):
            return self._end
        elapsed = max(0, now_ms - self._started_ms)
        progress = elapsed / self.duration_ms
        sx, sy = self._start
        ex, ey = self._end
        return sx + (ex - sx) * progress, sy + (ey - sy) * progress

    def height(self, now_ms: float) -> float | None:
        if self._end is None:
            return None
        progress = min(1, max(0, (now_ms - self._started_ms) / self.duration_ms))
        return self._start_height + (self._end_height - self._start_height) * progress

    def terrain_height(self, dungeon: Dungeon, stairs, now_ms: float) -> float:
        """平床間の段差を補間し、階段上では地形の斜面に沿う。"""
        position = self.position(now_ms)
        if position is None:
            return dungeon.surface_height(*dungeon.player_position)
        if self.is_active(now_ms):
            start, end = self._start, self._end
            if (all(type(value) is int for value in (*start, *end))
                    and abs(start[0] - end[0]) + abs(start[1] - end[1]) == 1
                    and stairs[start[1]][start[0]] is None and stairs[end[1]][end[0]] is None):
                return self.height(now_ms)
        return dungeon.surface_height(*position)

    def floor_restore_heights(self, stairs, now_ms: float) -> tuple[float, ...]:
        """直近の半マス段差の両端を描画復元の対象にする。"""
        if self._end is None:
            return ()
        start, end = self._start, self._end
        if (all(type(value) is int for value in (*start, *end))
                and abs(start[0] - end[0]) + abs(start[1] - end[1]) == 1
                and stairs[start[1]][start[0]] is None and stairs[end[1]][end[0]] is None
                and abs(self._end_height - self._start_height) == 0.5):
            return self._start_height, self._end_height
        return ()

    def matches_terrain(self, dungeon: Dungeon) -> bool:
        """直近の移動両端が現在の盤面と高さに一致するか判定する。"""
        return (self._end == dungeon.player_position and self._start is not None
                and all(type(v) is int for point in (self._start, self._end) for v in point)
                and all(0 <= x < dungeon.width and 0 <= y < dungeon.height
                        for x, y in (self._start, self._end))
                and dungeon.surface_height(*self._start) == self._start_height
                and dungeon.surface_height(*self._end) == self._end_height)

    def half_step_face(self, stairs, now_ms: float):
        """通過中の半マス段差のうち、手前に描かれる側面を返す。"""
        if not self.floor_restore_heights(stairs, now_ms):
            return None
        high, low = ((self._start, self._end) if self._start_height > self._end_height
                     else (self._end, self._start))
        direction = (low[0] - high[0], low[1] - high[1])
        face = {(0, 1): 'south', (1, 0): 'east'}.get(direction)
        return (high, face) if face else None

    @property
    def direction(self) -> DrawPosition | None:
        """最後の移動または向き変更のベクトル。"""
        return self._direction


class AttackStepAction:
    """敵味方共通の踏み込みと残心を描画座標だけに反映する。"""

    def __init__(self, distance_tiles: float):
        if type(distance_tiles) not in (int, float) or not isfinite(distance_tiles) or distance_tiles < 0:
            raise ValueError('battle.attack_step_tilesは有限の0以上の数値にしてください')
        self.distance_tiles = distance_tiles

    def position(self, origin: tuple[float, float], direction: tuple[int, int],
                 action: BattleAction | None, now_ms: float, *, plant_fraction: float = 1, retreat_ms: int = 0,
                 retreat_fraction: float = 1, forward_tiles: float | None = None,
                 step_delay_ms: float = 0
                 ) -> tuple[float, float]:
        if action is None or action.interrupted:
            return origin
        elapsed = now_ms - action.active_at
        attack_ms, recovery_ms = action.spec.phases_ms[2:]
        if elapsed < -retreat_ms or elapsed >= attack_ms + recovery_ms:
            return origin
        forward = self.distance_tiles if forward_tiles is None else forward_tiles
        if elapsed < 0:
            distance = -self.distance_tiles * (elapsed + retreat_ms) / retreat_ms
        elif elapsed < attack_ms:
            step_ms = attack_ms * plant_fraction
            progress = max(0, min(1, (elapsed - step_delay_ms) / step_ms)) if step_ms else 1
            start = -self.distance_tiles * retreat_fraction if retreat_ms else 0
            distance = start + (forward - start) * progress
        else:
            distance = forward * (1 - (elapsed - attack_ms) / recovery_ms)
        x, y = origin
        dx, dy = direction
        return x + dx * distance, y + dy * distance


class EvadeEffect:
    """回避成立時に、主人公の左右に短い残光を描く。"""

    def __init__(self, config: RenderConfig) -> None:
        self.config = config
        self.style = config['style']
        if self.style not in ('lines', 'afterimage', 'clones', 'none'):
            raise ValueError('evade_effect.styleはlines・afterimage・clones・noneから選んでください')
        self.stroke_width = positive(config['stroke_width_pixels'], 'evade_effect.stroke_width_pixels')
        for key in ('ring_radius_pixels', 'guard_radius_pixels', 'height_pixels', 'clone_count'):
            positive(config[key], f'evade_effect.{key}')
        self._canvas = pygame.Surface((config['ring_radius_pixels'] * 6, config['ring_radius_pixels'] * 6),
                                      pygame.SRCALPHA)

    @property
    def uses_sprite(self) -> bool:
        """本体の絵を複製して描くスタイルか。"""
        return self.style in ('afterimage', 'clones')

    def progress(self, now_ms: float, started_ms: float | None, *,
                 peak_delay_ms: float | None = None) -> float | None:
        if started_ms is None:
            return None
        elapsed = now_ms - started_ms
        duration = self.config['duration_ms']
        if peak_delay_ms is not None:
            normal_peak = duration * self.config['retreat_peak']
            if elapsed < peak_delay_ms:
                elapsed = elapsed * normal_peak / peak_delay_ms
            else:
                elapsed -= peak_delay_ms - normal_peak
        return elapsed / duration if 0 <= elapsed < duration else None

    def position(self, origin: DrawPosition, direction: Direction, progress: float | None) -> DrawPosition:
        """回避の前半で後退し、残りの時間で元の描画位置へ戻す。"""
        if progress is None:
            return origin
        peak = self.config['retreat_peak']
        amount = progress / peak if progress < peak else (1 - progress) / (1 - peak)
        distance = self.config['retreat_tiles'] * amount
        x, y = origin
        dx, dy = direction
        return x - dx * distance, y - dy * distance

    def draw(self, target: pygame.Surface, position: ScreenPoint, progress: float | None, *,
             sprite: pygame.Surface | None = None, sprite_rect: pygame.Rect | None = None,
             direction: tuple[float, float] = (1, 0)) -> None:
        if progress is None or self.style == 'none':
            return
        if self.style == 'clones':
            if sprite is None or sprite_rect is None:
                return
            self._draw_clones(target, sprite, sprite_rect, progress, direction)
            return
        if self.style == 'afterimage':
            if sprite is None or sprite_rect is None:
                return
            dx, dy = direction
            length = hypot(dx, dy)
            if not length:
                return
            ghost = sprite.copy()
            ghost.fill((*self.config['color'], 255), special_flags=pygame.BLEND_RGBA_MULT)
            spread = self.config['spread_pixels']
            for distance, opacity in ((2, 70), (1, 120)):
                ghost.set_alpha(round(opacity * (1 - progress)))
                offset = (round(dx / length * spread * distance), round(dy / length * spread * distance))
                target.blit(ghost, sprite_rect.move(*offset))
            return
        image = self._canvas
        image.fill((0, 0, 0, 0))
        cx, cy = image.get_rect().center
        config = self.config
        fade = 1 - progress
        color = config['color']
        # 足元に広がる衝撃の輪。
        ring = config['ring_radius_pixels'] * (0.3 + 0.7 * (1 - fade ** 2))
        rect = pygame.Rect(0, 0, round(ring * 2), max(2, round(ring)))
        rect.center = (cx, cy)
        pygame.draw.ellipse(image, (*color, round(210 * fade)), rect, max(1, round(self.stroke_width * fade + 1)))
        x, y = position
        target.blit(image, image.get_rect(center=(x, y)))

    def _draw_clones(self, target: pygame.Surface, sprite: pygame.Surface, rect: pygame.Rect,
                     progress: float, direction: tuple[float, float]) -> None:
        """本体の左右に半透明の分身を出し、ゆらめかせながら消す。"""
        config = self.config
        vector = pygame.Vector2(direction)
        if vector.length_squared() == 0:
            vector = pygame.Vector2(1, 0.5)
        # 回避の前後（向いている方向の軸）へ並べる。1体なら前側（回避前にいた側）に残る。
        side = vector.normalize()
        count = config['clone_count']
        spread = config['clone_spread_pixels']
        # 開き切ったあと、本体へ重なるように戻る。
        open_amount = min(1.0, progress / 0.35) if progress < 0.35 else 1 - (progress - 0.35) / 0.65 * 0.6
        fade = 1 - progress ** 2
        ghost = sprite.copy()
        ghost.fill((*config['clone_glow'], 0), special_flags=pygame.BLEND_RGB_ADD)
        for index in range(count):
            lane = 1 if count == 1 else index - (count - 1) / 2
            wobble = sin(progress * config['clone_flicker_cycles'] * 2 * pi + index * 1.7)
            offset = side * (lane * spread * open_amount) + pygame.Vector2(0, wobble)
            opacity = config['clone_alpha'] * fade * (0.65 + 0.35 * (wobble + 1) / 2)
            ghost.set_alpha(max(0, round(opacity)))
            target.blit(ghost, rect.move(round(offset.x), round(offset.y)))

    def draw_guard(self, target: pygame.Surface, position: ScreenPoint,
                   facing: tuple[float, float] = (1, 0.5), now_ms: float = 0) -> None:
        """防御中は、向いている正面に半透明の盾の面を張る。"""
        vector = pygame.Vector2(facing)
        if vector.length_squared() == 0:
            vector = pygame.Vector2(1, 0.5)
        forward = vector.normalize()
        side = pygame.Vector2(-forward.y, forward.x)
        image = self._canvas
        image.fill((0, 0, 0, 0))
        cx, cy = image.get_rect().center
        config = self.config
        pulse = 0.85 + 0.15 * sin(now_ms / 90)
        radius = config['guard_radius_pixels']
        base = pygame.Vector2(cx, cy - config['height_pixels']) + forward * radius * 0.6
        points = []
        for step in range(-6, 7):
            t = step / 6
            points.append(base + pygame.Vector2(side.x, side.y * 0.5) * (t * radius)
                          + forward * (radius * 0.35 * (1 - t * t)))
        # 上下にずらした2本の弧を結び、盾の面にする。
        top = [point + pygame.Vector2(0, -radius * 1.1) for point in points]
        bottom = [point + pygame.Vector2(0, radius * 0.5) for point in points]
        face = top + bottom[::-1]
        alpha = config['guard_alpha']
        pygame.draw.polygon(image, (*config['guard_color'], round(alpha * 0.35 * pulse)), face)
        pygame.draw.lines(image, (*config['guard_color'], round(alpha * pulse)), False, top, 2)
        pygame.draw.lines(image, (255, 255, 255, round(alpha * 0.8 * pulse)), False, bottom, 1)
        x, y = position
        target.blit(image, image.get_rect(center=(x, y)))


class SlashEffect:
    """剣の実際の振りを辿る軌跡を描く。"""

    def __init__(self, config: RenderConfig) -> None:
        self.config = config
        for key in ('radius_pixels', 'width_pixels', 'duration_ms'):
            positive(config[key], f'slash_effect.{key}')

    def draw(self, target: pygame.Surface, poses: list[tuple[pygame.Vector2, float]],
                  *, fade: float = 1.0) -> None:
        """実際の手元と剣角度から、振りの通過位置に軌跡を描く。"""
        if len(poses) < 2 or fade <= 0:
            return
        radius = self.config['radius_pixels']
        width = min(radius, self.config['width_pixels'])
        outer, inner, edge = [], [], []
        for index, (grip, angle) in enumerate(poses):
            fraction = index / (len(poses) - 1)
            thickness = width * sin(fraction * radians(180))
            unit = pygame.Vector2(cos(radians(angle)), sin(radians(angle)))
            for points, length in ((outer, radius), (inner, radius - thickness),
                                   (edge, radius - thickness * 0.35)):
                point = grip + unit * length
                points.append((round(point.x), round(point.y)))
        bounds = pygame.Rect(min(x for x, _ in outer + inner) - 2, min(y for _, y in outer + inner) - 2,
                             max(x for x, _ in outer + inner) - min(x for x, _ in outer + inner) + 5,
                             max(y for _, y in outer + inner) - min(y for _, y in outer + inner) + 5)
        layer = pygame.Surface(bounds.size, pygame.SRCALPHA)
        local = lambda points: [(x - bounds.x, y - bounds.y) for x, y in points]
        pygame.draw.polygon(layer, (*self.config['color'], round(220 * fade)), local(outer + inner[::-1]))
        pygame.draw.polygon(layer, (*self.config['edge_color'], round(255 * fade)), local(outer + edge[::-1]))
        target.blit(layer, bounds.topleft)


class ThrustEffect:
    """剣先から伸びる三角形の突きの光を描く。"""

    def __init__(self, config: RenderConfig) -> None:
        self.config = config
        for key in ('length_pixels', 'width_pixels', 'duration_ms'):
            positive(config[key], f'thrust_effect.{key}')

    def draw(self, target: pygame.Surface, tip: pygame.Vector2, angle: float, elapsed_ms: float) -> None:
        progress = elapsed_ms / self.config['duration_ms']
        if not 0 <= progress < 1:
            return
        forward = pygame.Vector2(cos(radians(angle)), sin(radians(angle)))
        side = pygame.Vector2(-forward.y, forward.x)
        length = self.config['length_pixels'] * (1 - progress)
        width = self.config['width_pixels'] / 2 * (1 - progress)
        points = [tip + side * width, tip + forward * length, tip - side * width]
        bounds = pygame.Rect(floor(min(p.x for p in points)) - 2, floor(min(p.y for p in points)) - 2,
                             ceil(max(p.x for p in points)) - floor(min(p.x for p in points)) + 5,
                             ceil(max(p.y for p in points)) - floor(min(p.y for p in points)) + 5)
        layer = pygame.Surface(bounds.size, pygame.SRCALPHA)
        local = [(round(p.x - bounds.x), round(p.y - bounds.y)) for p in points]
        alpha = round(220 * (1 - progress))
        pygame.draw.polygon(layer, (*self.config['color'], alpha), local)
        pygame.draw.lines(layer, (*self.config['edge_color'], round(255 * (1 - progress))), True, local, 1)
        target.blit(layer, bounds.topleft)


class TipGlowEffect:
    """装備の先端に短い光を描く。"""

    def __init__(self, config):
        self.config = config
        self.radius = positive(config['radius_pixels'], 'tip_glow.radius_pixels')
        self.duration = positive(config['duration_ms'], 'tip_glow.duration_ms')

    def draw(self, target, tip, elapsed_ms=0):
        if not 0 <= elapsed_ms < self.duration:
            return
        radius = self.radius
        alpha = round(230 * (1 - elapsed_ms / self.duration))
        layer = pygame.Surface((radius * 4 + 1, radius * 4 + 1), pygame.SRCALPHA)
        center = (radius * 2, radius * 2)
        pygame.draw.circle(layer, (*self.config['color'], alpha // 3), center, radius * 2)
        pygame.draw.circle(layer, (*self.config['color'], alpha), center, radius)
        pygame.draw.line(layer, (*self.config['core_color'], alpha), (center[0] - radius, center[1]), (center[0] + radius, center[1]), 1)
        pygame.draw.line(layer, (*self.config['core_color'], alpha), (center[0], center[1] - radius), (center[0], center[1] + radius), 1)
        target.blit(layer, layer.get_rect(center=(round(tip.x), round(tip.y))))


class MagicEffect:
    """魔法の種類別の一時的な光を共通描画する。"""

    def __init__(self, config):
        self.config = config
        self.duration_ms = positive(config['duration_ms'], 'magic_effects.duration_ms')
        self.radius = positive(config['radius_pixels'], 'magic_effects.radius_pixels')

    def draw(self, target, position, kind, elapsed_ms, direction=(1, 0)):
        if kind not in self.config['colors']:
            raise ValueError(f'未知の魔法エフェクト: {kind}')
        progress = elapsed_ms / self.duration_ms
        if not 0 <= progress < 1:
            return
        radius = self.radius
        layer = pygame.Surface((radius * 4 + 4, radius * 4 + 4), pygame.SRCALPHA)
        center = pygame.Vector2(layer.get_rect().center)
        color = (*self.config['colors'][kind], round(210 * (1 - progress)))
        if kind in ('heal', 'light'):
            pygame.draw.circle(layer, color, center, max(1, round(radius * (0.4 + progress * 0.6))), 2)
            pygame.draw.line(layer, color, center + (-radius // 2, 0), center + (radius // 2, 0), 2)
            pygame.draw.line(layer, color, center + (0, -radius // 2), center + (0, radius // 2), 2)
        elif kind == 'barrier':
            pygame.draw.circle(layer, color, center, radius, 4)
        else:
            vector = pygame.Vector2(direction)
            if vector.length_squared() == 0:
                vector = pygame.Vector2(1, 0)
            vector = vector.normalize()
            side = pygame.Vector2(-vector.y, vector.x)
            tip = center + vector * radius * (1 + progress)
            pygame.draw.polygon(layer, color, [center + side * radius / 2, tip, center - side * radius / 2])
        target.blit(layer, layer.get_rect(center=position))


class KnockbackImpactEffect:
    """術者の前方へ三日月形の衝撃波が重なって広がる、圧縮空気の吹き飛ばしを描く。"""

    def __init__(self, config):
        self.config = config
        self.duration_ms = positive(config['duration_ms'], 'knockback_impact.duration_ms')
        for key in ('wave_count', 'arc_thickness_pixels', 'streak_count'):
            positive(config[key], f'knockback_impact.{key}')
        for key in ('wave_delay', 'arc_start_half_width_pixels', 'arc_end_half_width_pixels',
                    'arc_bow_pixels', 'cone_alpha', 'streak_length_pixels'):
            value = config[key]
            if type(value) not in (int, float) or not isfinite(value) or value < 0:
                raise ValueError(f'knockback_impact.{key}は0以上の数値にしてください')

    def draw(self, target, position, elapsed_ms, direction=(1, 0), range_tiles=3):
        progress = elapsed_ms / self.duration_ms
        if not 0 <= progress < 1:
            return
        vector = pygame.Vector2(direction)
        if vector.length_squared() == 0:
            return
        config = self.config
        reach = vector * range_tiles
        forward = vector.normalize()
        side = pygame.Vector2(-forward.y, forward.x)
        margin = config['arc_end_half_width_pixels'] + config['arc_bow_pixels'] + 8
        extent = ceil(reach.length() + margin)
        layer = pygame.Surface((extent * 2, extent * 2), pygame.SRCALPHA)
        origin = pygame.Vector2(extent, extent)
        outer, core = config['outer_color'], config['core_color']
        waves = config['wave_count']
        wave_span = 1 - config['wave_delay'] * (waves - 1)
        end_width = config['arc_end_half_width_pixels']
        start_width = config['arc_start_half_width_pixels']
        # 前方に広がる薄い扇。空気の塊が押し出される範囲を示す。
        front = min(1.0, progress * 1.6)
        cone = [origin, origin + reach * front + side * end_width * front,
                origin + reach * front - side * end_width * front]
        pygame.draw.polygon(layer, (*outer, round(config['cone_alpha'] * (1 - progress))), cone)
        for index in range(waves):
            phase = (progress - config['wave_delay'] * index) / wave_span
            if not 0 < phase < 1:
                continue
            ease = 1 - (1 - phase) ** 2
            alpha = round(255 * (1 - phase) ** 1.2)
            half_width = start_width + (end_width - start_width) * ease
            center = origin + reach * ease
            points = []
            for step in range(-8, 9):
                t = step / 8
                bow = config['arc_bow_pixels'] * (1 - t * t)
                points.append(center + side * (t * half_width) + forward * bow)
            thickness = max(1, round(config['arc_thickness_pixels'] * (1 - phase * 0.6)))
            pygame.draw.lines(layer, (*outer, alpha), False, points, thickness + 2)
            pygame.draw.lines(layer, (*core, alpha), False, points, thickness)
        streaks = config['streak_count']
        for index in range(streaks):
            lane = (index + 0.5) / streaks * 2 - 1
            phase = (progress * 1.3 + index * 0.07) % 1
            head = origin + reach * phase + side * lane * (start_width + (end_width - start_width) * phase)
            tail = head - forward * config['streak_length_pixels'] * (1 - phase * 0.5)
            pygame.draw.line(layer, (*core, round(200 * (1 - phase))), tail, head, 1)
        target.blit(layer, layer.get_rect(center=position))


class FireExplosionEffect:
    """マスごとに炎が立ち上がって消える爆発を描く。"""

    def __init__(self, config):
        self.config = config
        self.duration_ms = positive(config['duration_ms'], 'fire_explosion.duration_ms')
        self.width = positive(config['width_pixels'], 'fire_explosion.width_pixels')
        self.height = positive(config['height_pixels'], 'fire_explosion.height_pixels')

    def draw(self, target, position, elapsed_ms):
        progress = elapsed_ms / self.duration_ms
        if not 0 <= progress < 1:
            return
        width, height = self.width, self.height
        rise = min(1.0, progress * 5)
        fade = 1 if progress < 0.45 else (1 - progress) / 0.55
        layer = pygame.Surface((width * 2 + 4, height + width + 4), pygame.SRCALPHA)
        cx, base = layer.get_width() // 2, height
        for scale, name in ((1.0, 'outer_color'), (0.68, 'inner_color'), (0.36, 'core_color')):
            w, h = width * scale, height * scale * rise
            points = [(cx - w, base), (cx - w * .8, base - h * .45),
                      (cx - w * .25, base - h * .33), (cx, base - h),
                      (cx + w * .3, base - h * .45), (cx + w * .8, base - h * .55),
                      (cx + w, base)]
            pygame.draw.polygon(layer, (*self.config[name], round(235 * fade)), points)
            pygame.draw.ellipse(layer, (*self.config[name], round(200 * fade)),
                                (round(cx - w), round(base - w * .25), max(1, round(w * 2)),
                                 max(1, round(w * .5))))
        target.blit(layer, (round(position[0] - cx), round(position[1] - base)))


class DarknessOverlay:
    """主人公の周りだけ明るくし、遠くを暗くする。光の形の明るさはLightFieldが決める。"""

    def __init__(self):
        self._mask_key = None
        self._mask = None
        self._overlay = None

    def _build_mask(self, field, unit):
        """中心が明るく、外側ほど暗い楕円のアルファ画像を作る（中心の暗さ=0）。"""
        settings = field.settings
        outer = field.dim_radius + field.blend
        radius_x = ceil(outer * unit) + 2
        radius_y = ceil(outer * unit * field.vertical_ratio) + 2
        mask = pygame.Surface((radius_x * 2 + 1, radius_y * 2 + 1), pygame.SRCALPHA)
        mask.fill((*settings.color, round(255 * (1 - settings.dark_brightness))))  # 楕円の外（四隅）も暗闇にする
        step = 2  # px。外側から内側へ楕円を塗り重ねる
        for r in range(radius_x, 0, -step):
            distance = min(r / unit, outer)
            alpha = round(255 * (1 - field.brightness(distance)))
            ry = max(1, round(r * field.vertical_ratio))
            pygame.draw.ellipse(mask, (*settings.color, alpha), (radius_x - r, radius_y - ry, r * 2, ry * 2))
        return mask

    def draw(self, screen, center, field):
        unit = field.tile_width / sqrt(2)  # 1マス分の横方向のpx
        if self._mask_key != field.key:
            self._mask, self._mask_key = self._build_mask(field, unit), field.key
        if self._overlay is None or self._overlay.get_size() != screen.get_size():
            self._overlay = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        settings = field.settings
        dark_alpha = round(255 * (1 - settings.dark_brightness))
        self._overlay.fill((*settings.color, dark_alpha))
        self._overlay.blit(self._mask, self._mask.get_rect(center=center), special_flags=pygame.BLEND_RGBA_MIN)
        screen.blit(self._overlay, (0, 0))


class MiniMapView:
    """発見済みの地形・敵・アイテムと現在位置を、画面右上の小さな地図に描く。"""

    def __init__(self, config):
        keys = {'enabled', 'margin', 'size_cells', 'cell_pixels', 'marker_pixels', 'player_pixels',
                'background', 'border', 'colors'}
        if not isinstance(config, dict) or set(config) != keys:
            raise ValueError(f'minimap.yml: {", ".join(sorted(keys))}を持つマッピングにしてください')
        for key in ('cell_pixels', 'marker_pixels', 'player_pixels'):
            positive(config[key], f'minimap.{key}')
        if (not isinstance(config['size_cells'], list) or len(config['size_cells']) != 2
                or any(type(v) is not int or v <= 0 for v in config['size_cells'])):
            raise ValueError('minimap.yml: size_cellsは正の整数2つにしてください')
        if (not isinstance(config['margin'], list) or len(config['margin']) != 2
                or any(type(v) is not int or v < 0 for v in config['margin'])):
            raise ValueError('minimap.yml: marginは0以上の整数2つにしてください')
        required = {'floor', 'wall', 'stair', 'stair_up', 'stair_down', 'player', 'enemy', 'item'}
        if not isinstance(config['colors'], dict) or set(config['colors']) != required:
            raise ValueError(f'minimap.yml: colorsは{", ".join(sorted(required))}を持ってください')
        self.config = config
        self.enabled = config['enabled']
        cols, rows = config['size_cells']
        cell = config['cell_pixels']
        self.size = (cols * cell, rows * cell)
        self._surface = pygame.Surface(self.size, pygame.SRCALPHA)

    def draw(self, screen, memory, dungeon):
        """階全体を枠に収め、発見済みの場所だけを描く。"""
        if not self.enabled or dungeon.player_position is None:
            return
        config, colors = self.config, self.config['colors']
        cell, marker = config['cell_pixels'], config['marker_pixels']
        px, py = dungeon.player_position
        scale = min(cell, self.size[0] / dungeon.width, self.size[1] / dungeon.height)
        left = (self.size[0] - dungeon.width * scale) / 2
        top = (self.size[1] - dungeon.height * scale) / 2
        surface = self._surface
        surface.fill(config['background'])
        terrain, stairs, level_stairs = dungeon.terrain, dungeon.stair_blocks, dungeon.level_stairs
        for x, y in memory.seen:
            if not (0 <= x < dungeon.width and 0 <= y < dungeon.height):
                continue
            level = level_stairs[y][x]
            if level is not None:
                color = colors['stair_up' if level.kind == 'up' else 'stair_down']
            elif terrain[y][x] == Tile.WALL:
                color = colors['wall']
            elif stairs[y][x] is not None:
                color = colors['stair']
            else:
                color = colors['floor']
            if len(color) == 4 and color[3] == 0:
                continue
            x1, y1 = round(left + x * scale), round(top + y * scale)
            x2, y2 = round(left + (x + 1) * scale), round(top + (y + 1) * scale)
            surface.fill(color, (x1, y1, max(1, x2 - x1), max(1, y2 - y1)))

        def mark(cell_xy, color, size):
            x, y = cell_xy
            if 0 <= x < dungeon.width and 0 <= y < dungeon.height:
                cx, cy = round(left + (x + 0.5) * scale), round(top + (y + 0.5) * scale)
                surface.fill(color, (cx - size // 2, cy - size // 2, size, size))

        for item in memory.items:
            mark(item, colors['item'], marker)
        for enemy_cell in memory.enemies.values():
            mark(enemy_cell, colors['enemy'], marker)
        mark((px, py), colors['player'], config['player_pixels'])
        rect = surface.get_rect(topright=(screen.get_width() - config['margin'][0], config['margin'][1]))
        screen.blit(surface, rect)
        if len(config['border']) != 4 or config['border'][3]:
            pygame.draw.rect(screen, config['border'], rect.inflate(2, 2), 1)


class MagicUI:
    """探索と戦闘Tryで魔法HUD・障壁・効果を共通描画する。"""

    def __init__(self, config):
        battle = config['battle']
        self.config = battle['magic_effects']
        self.effect = MagicEffect(self.config)
        self.fire_explosion = FireExplosionEffect(self.config['fire_explosion'])
        self.knockback_impact = KnockbackImpactEffect(self.config['knockback_impact'])
        self.font = pygame.font.Font(battle['font_path'], battle['small_font_size'])
        self.light_radius = positive(self.config['light_radius_pixels'], 'magic_effects.light_radius_pixels')
        alpha = self.config['light_alpha']
        if type(alpha) is not int or not 0 <= alpha <= 255:
            raise ValueError('magic_effects.light_alphaは0〜255にしてください')
        self.light_alpha = alpha
        radius = self.light_radius
        self._light = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
        for r in range(radius, 0, -2):
            a = round(alpha * (1 - r / radius) ** 2)
            color = tuple(round(channel * a / 255) for channel in self.config['colors']['light'])
            pygame.draw.circle(self._light, (*color, 255), (radius, radius), r)

    def _draw(self, screen, magic, project):
        if magic is None:
            return
        if magic.time_ms < magic.light_until_ms:
            center = project(magic.world.player_position)
            screen.blit(self._light, self._light.get_rect(center=center), special_flags=pygame.BLEND_RGB_ADD)
        if magic.barrier_cell is not None and magic.blocks(*magic.barrier_cell):
            self.effect.draw(screen, project(magic.barrier_cell), 'barrier', 0)
        event = magic.last_effect
        if event is not None:
            kind = event['kind']
            elapsed = magic.time_ms - event['at_ms']
            if kind == 'fire':
                for point in sorted((project(cell) for cell in event['cells']), key=lambda p: p[1]):
                    self.fire_explosion.draw(screen, point, elapsed)
            elif kind == 'knockback':
                dx, dy = event['direction']
                p0 = project(event['origin'])
                p1 = project((event['origin'][0] + dx, event['origin'][1] + dy))
                self.knockback_impact.draw(screen, p0, elapsed, (p1[0] - p0[0], p1[1] - p0[1]),
                                           magic.effects['knockback']['range_tiles'])
            else:
                cell = event['origin'] if kind in ('heal', 'light') else event['target']
                dx, dy = event['direction']
                p0 = project(event['origin'])
                p1 = project((event['origin'][0] + dx, event['origin'][1] + dy))
                self.effect.draw(screen, project(cell), kind, elapsed,
                                 (p1[0] - p0[0], p1[1] - p0[1]))
        selected = magic.selected_id
        label = f"魔法: {magic.effects[selected]['name']}  {magic.player_state.magic_uses[selected]}回"
        image = self.font.render(label, True, (245, 245, 235))
        rect = image.get_rect(bottomright=(screen.get_width() - 12, screen.get_height() - 12))
        bg = pygame.Surface((rect.width + 12, rect.height + 8), pygame.SRCALPHA)
        bg.fill((12, 18, 29, 190))
        screen.blit(bg, (rect.x - 6, rect.y - 4))
        screen.blit(image, rect)

    def draw_exploration(self, screen, renderer, dungeon, magic):
        def project(cell):
            x, y = cell
            height = dungeon.surface_height(x, y) if dungeon.in_bounds(x, y) else 0
            return renderer.map_to_screen(x, y, dungeon, height)
        self._draw(screen, magic, project)

    def draw_battle(self, screen, renderer, magic):
        self._draw(screen, magic, renderer.map_to_screen)


class HitFlashEffect:
    """命中した時刻から、被弾したキャラの表示色を短く点滅させる。"""

    def __init__(self, config: RenderConfig) -> None:
        self.duration_ms = config['duration_ms']
        self.interval_ms = config['interval_ms']
        self.flash_color = config['color']
        self.retreat_tiles = config['retreat_tiles']
        self.waist_sink_pixels = config['waist_sink_pixels']
        self.stagger_waist_sink_pixels = config['stagger_waist_sink_pixels']
        self._sparks = config['sparks']
        self._spark_surface = pygame.Surface(tuple(self._sparks['size_pixels']), pygame.SRCALPHA)
        if self.duration_ms <= 0 or self.interval_ms <= 0:
            raise ValueError('battle.hit_flashの時間は正の値にしてください')

    def color_at(self, base_color: Color, now_ms: float, hit_at: float | None) -> Color:
        return self.flash_color if self.is_flashing(now_ms, hit_at) else base_color

    def is_flashing(self, now_ms: float, hit_at: float | None) -> bool:
        return (hit_at is not None and self.is_active(now_ms, hit_at)
                and int((now_ms - hit_at) // self.interval_ms) % 2 == 0)

    def is_active(self, now_ms: float, hit_at: float | None) -> bool:
        return hit_at is not None and 0 <= now_ms - hit_at < self.duration_ms

    def tint(self, image: pygame.Surface) -> pygame.Surface:
        """合成済みのスプライトを輪郭に沿って点滅色で描く。"""
        return pygame.mask.from_surface(image, 0).to_surface(
            setcolor=(*self.flash_color, 255), unsetcolor=(0, 0, 0, 0)
        )

    def draw_sparks(self, target: pygame.Surface, position: ScreenPoint, now_ms: float,
                    hit_at: float | None) -> None:
        """被弾した位置から短い火花を散らして薄くする。"""
        if hit_at is None:
            return
        elapsed = now_ms - hit_at
        duration = self._sparks['duration_ms']
        if not 0 <= elapsed < duration:
            return
        progress = elapsed / duration
        image = self._spark_surface
        image.fill((0, 0, 0, 0))
        cx, cy = image.get_rect().center
        color = (*self._sparks['color'], round(255 * (1 - progress)))
        inner = 0.25 + 0.5 * progress
        outer = 0.7 + 0.5 * progress
        for dx, dy in self._sparks['rays']:
            pygame.draw.line(image, color, (cx + dx * inner, cy + dy * inner),
                             (cx + dx * outer, cy + dy * outer))
        x, y = position
        target.blit(image, image.get_rect(center=(x, y - self._sparks['height_pixels'])))

    def position(self, origin: DrawPosition, direction: Direction, now_ms: float,
                 hit_at: float | None) -> DrawPosition:
        if hit_at is None or not self.is_active(now_ms, hit_at):
            return origin
        elapsed = now_ms - hit_at
        peak_ms = min(self.interval_ms, self.duration_ms)
        progress = (elapsed / peak_ms if elapsed < peak_ms
                    else (self.duration_ms - elapsed) / (self.duration_ms - peak_ms))
        distance = self.retreat_tiles * progress
        x, y = origin
        dx, dy = direction
        return x + dx * distance, y + dy * distance


class WaistSinkEffect:
    """下半身を足元の線に揃えて縦に縮める。"""

    @staticmethod
    def apply(body: pygame.Surface, waist: int, feet: int, pixels: int) -> pygame.Surface:
        width, height = body.get_size()
        legs_height = feet - waist
        if type(pixels) is not int or not 0 <= pixels < legs_height:
            raise ValueError('腰を落とす高さは腰から足元までの高さ未満にしてください')
        lowered = pygame.Surface(body.get_size(), pygame.SRCALPHA)
        lowered.blit(body, (0, pixels), (0, 0, width, waist))
        legs = body.subsurface((0, waist, width, legs_height))
        lowered.blit(pygame.transform.scale(legs, (width, legs_height - pixels)), (0, waist + pixels))
        lowered.blit(body, (0, feet), (0, feet, width, height - feet))
        return lowered


class EnemyDefeatEffect:
    """撃破から短時間だけ敵の表示をオン・オフする。"""

    def __init__(self, config: RenderConfig) -> None:
        self.duration_ms = positive(config['duration_ms'], 'defeat_blink.duration_ms')
        self.interval_ms = positive(config['interval_ms'], 'defeat_blink.interval_ms')

    def visible(self, now_ms: float, defeated_at: float | None) -> bool:
        if defeated_at is None:
            return False
        elapsed = now_ms - defeated_at
        return 0 <= elapsed < self.duration_ms and int(elapsed // self.interval_ms) % 2 == 0


class ChargeWarningEffect:
    """敵の溜めを前半はゆっくり、後半は速く明滅させる。"""

    def __init__(self, config: RenderConfig) -> None:
        self.early_interval_ms = positive(config['early_interval_ms'], 'charge_warning.early_interval_ms')
        self.late_interval_ms = positive(config['late_interval_ms'], 'charge_warning.late_interval_ms')
        self.dim_alpha = config['dim_alpha']
        if type(self.dim_alpha) is not int or not 0 <= self.dim_alpha <= 255:
            raise ValueError('charge_warning.dim_alphaは0〜255の整数にしてください')
        if self.late_interval_ms >= self.early_interval_ms:
            raise ValueError('charge_warningの後半の点滅間隔は前半より短くしてください')

    def apply(self, image: pygame.Surface, action, now_ms: float) -> pygame.Surface:
        if action is None or action.suppressed or action.phase_at(now_ms) != 1:
            return image
        if not action.is_late_charge(now_ms):
            elapsed = max(0, now_ms - action.started_ms - action.spec.phases_ms[0])
            if int(elapsed // self.early_interval_ms) % 2:
                result = image.copy()
                result.set_alpha(self.dim_alpha)
                return result
            return image
        elapsed = max(0, now_ms - action.started_ms - action.spec.phases_ms[0] - action.late_charge_start_ms)
        if int(elapsed // self.late_interval_ms) % 2:
            return image
        result = image.copy()
        result.set_alpha(self.dim_alpha)
        return result


class EnemySprites:
    """探索と戦闘試遊で、敵の向きと攻撃段階に対応する画像を共用する。"""

    def __init__(self, config: RenderConfig, hit_flash: HitFlashEffect, counter_step: AttackStepAction,
                 zoom: float = 1) -> None:
        self._root = Path(__file__).resolve().parent.parent / config['asset_dir']
        self._size = tuple(max(1, round(length * zoom)) for length in config['display_size'])
        self._source_anchor = config['anchor']
        self._preview_enemy_id = config['preview_enemy_id']
        self._enemies = resolve_enemies(load_settings('enemies.yml'))
        self._variants = {}
        self._hit_flash = hit_flash
        self._charge_warning = ChargeWarningEffect(config['charge_warning'])
        self._defeat = EnemyDefeatEffect(config['defeat_blink'])
        self._counter_step = counter_step
        self._attack_motions = {
            key: (AttackStepAction(motion['step_tiles']), positive(motion['lunge_ms'], 'lunge_ms'))
            for key, motion in config['attack_motions'].items()
        }

    def _attack_motion(self, actor: BattleActor):
        enemy_id = actor.entity.enemy_id or self._preview_enemy_id
        name = actor.profile.get('attack_motion', self._enemies[enemy_id].get('attack_motion'))
        return self._attack_motions[name] if name is not None else None

    def attack_position(self, origin: DrawPosition, actor: BattleActor, now_ms: float,
                        counter_retreat_ms: int) -> DrawPosition | None:
        """溜めで引いた位置から斬撃で踏み込み、残心で足元に戻す。"""
        action = actor.action
        if action is None or actor.hp <= 0 or action.reaction == 'feint':
            return None
        if action.reaction == 'retaliate':
            attack_ms = action.spec.phases_ms[2]
            plant = action.spec.impact_delay_ms / attack_ms
            return self._counter_step.position(origin, actor.direction, action, now_ms,
                                               plant_fraction=plant, retreat_ms=counter_retreat_ms)
        motion = self._attack_motion(actor)
        if motion is None:
            if action.dodge_synced:
                fraction = action.charge_elapsed_ms / action.spec.phases_ms[1]
                return self._counter_step.position(
                    origin, actor.direction, action, now_ms,
                    plant_fraction=action.spec.impact_delay_ms / action.spec.phases_ms[2],
                    retreat_ms=action.spec.phases_ms[1], retreat_fraction=fraction)
            return None
        step, lunge_ms = motion
        charge = action.spec.phases_ms[1]
        fraction = 1 if action.charge_elapsed_ms is None else action.charge_elapsed_ms / charge
        attack_ms = action.spec.phases_ms[2]
        impact_ms = action.spec.impact_delay_ms
        step_ms = min(lunge_ms, impact_ms)
        return step.position(origin, actor.direction, action, now_ms,
                             plant_fraction=step_ms / attack_ms, retreat_ms=charge, retreat_fraction=fraction,
                             forward_tiles=action.lunge_tiles, step_delay_ms=impact_ms - step_ms)

    def battle_pose(self, position: ScreenPoint, actor: BattleActor,
                    now_ms: float) -> tuple[pygame.Surface, pygame.Rect]:
        action = actor.action
        phase = action.phase_at(now_ms) if action is not None else -1
        image, rect = self.pose(position, actor.direction, phase, now_ms, actor.last_hit_at,
                                enemy_id=actor.entity.enemy_id)
        if not self._hit_flash.is_flashing(now_ms, actor.last_hit_at):
            image = self._charge_warning.apply(image, action, now_ms)
        return image, rect

    def defeat_pose(self, position: ScreenPoint, actor: BattleActor,
                    now_ms: float) -> tuple[pygame.Surface, pygame.Rect] | None:
        """通常の被弾色を使って、撃破時の点灯フレームを返す。"""
        if not self._defeat.visible(now_ms, actor.last_hit_at):
            return None
        action = actor.action
        phase = action.phase_at(actor.last_hit_at) if action is not None else -1
        return self.pose(position, actor.direction, phase, actor.last_hit_at, actor.last_hit_at,
                         enemy_id=actor.entity.enemy_id)

    def _load_variant(self, sprite: str, hue: int | float | None) -> tuple:
        """画像セットと色が同じ敵の描画素材を共有する。"""
        images = {}
        for name in ('front', 'front_attack', 'back', 'back_attack'):
            source = pygame.image.load(self._root / sprite / f'{name}.png')
            if hue:
                for y in range(source.get_height()):
                    for x in range(source.get_width()):
                        color = source.get_at((x, y))
                        if color.a and max(color.r, color.g, color.b) != min(color.r, color.g, color.b):
                            angle, saturation, value, _ = color.hsva
                            alpha = color.a
                            color.hsva = ((angle + hue) % 360, saturation, value, 100)
                            color.a = alpha
                            source.set_at((x, y), color)
            image = pygame.transform.scale(source, self._size)
            images[name, False] = image
            images[name, True] = pygame.transform.flip(image, True, False)
            if name == 'front':
                anchor = tuple(round(point * scaled / original) for point, scaled, original
                               in zip(self._source_anchor, self._size, source.get_size()))
        return images, {}, anchor

    def pose(self, position: ScreenPoint, direction: Direction, phase: int,
             now_ms: float, hit_at: float | None, *, enemy_id: str | None = None) -> tuple[pygame.Surface, pygame.Rect]:
        enemy = self._enemies[self._preview_enemy_id if enemy_id is None else enemy_id]
        hue = enemy['hue_shift_deg']
        key = enemy['sprite'], hue % 360 if hue is not None else None
        if key not in self._variants:
            self._variants[key] = self._load_variant(*key)
        images, flashes, anchor = self._variants[key]
        dx, dy = direction
        name = 'back' if dx + dy < 0 else 'front'
        if phase >= 0:
            name += '_attack'
        frame = name, dx < dy
        image = images[frame]
        if self._hit_flash.is_flashing(now_ms, hit_at):
            if frame not in flashes:
                flashes[frame] = self._hit_flash.tint(image)
            image = flashes[frame]
        return image, image.get_rect(topleft=(position[0] - anchor[0], position[1] - anchor[1]))


class ContactShadowCache:
    """接地形状から平面タイルごとの影を作り、形状と表示倍率で再利用する。"""

    def __init__(self, settings, tile_width, tile_height, zoom, capacity):
        color = settings['color']
        opacity = settings['max_opacity']
        width, blur = settings['width_pixels'], settings['blur_pixels']
        if (type(settings['enabled']) is not bool or not isinstance(color, list) or len(color) != 3
                or any(type(c) is not int or not 0 <= c <= 255 for c in color)
                or type(opacity) not in (int, float) or not isfinite(opacity) or not 0 <= opacity <= 1
                or type(width) is not int or width <= 0 or type(blur) is not int or blur < 0):
            raise ValueError('contact_shadowの設定が不正です')
        self.enabled, self.color, self.opacity = settings['enabled'], tuple(color), opacity
        self.width = max(1, round(width * zoom))
        self.blur = round(blur * zoom)
        self.tile_width, self.tile_height = tile_width, tile_height
        self.capacity, self.cache = capacity, OrderedDict()

    def patches(self, building, grid, aligned):
        """建物の原点からのタイル座標と、ひし形に切り抜いた影画像を返す。"""
        bw, bh = building.size
        footprint = building_footprint(grid) if aligned else None
        cells = (tuple(map(tuple, grid.get('ground_cells',
                      ((x, y) for y in range(footprint[1]) for x in range(footprint[0])))))
                 if aligned else tuple((x, y) for y in range(bh) for x in range(bw)))
        source_geometry = ((grid['canvas'][1], grid['front_corner'][1], grid['tile_pixels'][1])
                           if aligned else None)
        key = (building.size, cells, footprint, source_geometry, building.flip_x, building.flip_y,
               building.rotation_degrees, aligned)
        if key not in self.cache:
            self.cache[key] = self._make_patches(building, cells, footprint, source_geometry, aligned)
            if len(self.cache) > self.capacity:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        return self.cache[key]

    def _make_patches(self, building, cells, footprint, source_geometry, aligned):
        if not cells:
            return ()
        bw, bh = building.size
        tw, th = self.tile_width, self.tile_height
        ratio = bw / footprint[0] if aligned else 1
        def point(x, y):
            if aligned:
                px = (x - y - footprint[0] + footprint[1]) * tw * ratio / 2
                py = (x + y - sum(footprint)) * th * ratio / 2
                if building.flip_x:
                    px = -px
                if building.flip_y:
                    height, anchor, source_tile_height = source_geometry
                    py = (height - 2 * anchor) * th * ratio / source_tile_height - py
            else:
                px, py = (x - y - (bw - bh)) * tw / 2, (x + y - bw - bh) * th / 2
                if building.flip_x:
                    px = -px
                if building.flip_y:
                    py = -py
            return pygame.Vector2(px, py).rotate(building.rotation_degrees)

        polygons = [[point(x, y), point(x + 1, y), point(x + 1, y + 1), point(x, y + 1)]
                    for x, y in cells]
        margin = self.width + 2 * self.blur + 2
        left = floor(min(p.x for poly in polygons for p in poly)) - margin
        top = floor(min(p.y for poly in polygons for p in poly)) - margin
        right = ceil(max(p.x for poly in polygons for p in poly)) + margin + 1
        bottom = ceil(max(p.y for poly in polygons for p in poly)) + margin + 1
        silhouette = Image.new('L', (right - left, bottom - top))
        draw = ImageDraw.Draw(silhouette)
        for poly in polygons:
            draw.polygon([(round(p.x - left), round(p.y - top)) for p in poly], fill=255)
        shadow = silhouette.filter(ImageFilter.MaxFilter(self.width * 2 + 1))
        if self.blur:
            shadow = shadow.filter(ImageFilter.GaussianBlur(self.blur))
        shadow = ImageChops.subtract(shadow, silhouette).point(lambda a: round(a * self.opacity))
        corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
        coords = [(px / tw + py / th + bw - 0.5, py / th - px / tw + bh - 0.5)
                  for px, py in corners]
        patches = []
        for y in range(floor(min(p[1] for p in coords)) - 1, ceil(max(p[1] for p in coords)) + 2):
            for x in range(floor(min(p[0] for p in coords)) - 1, ceil(max(p[0] for p in coords)) + 2):
                cx = round((x - y - bw + bh) * tw / 2)
                cy = round((x + y - bw - bh + 1) * th / 2)
                tile_left, tile_top = cx - tw // 2, cy - th // 2
                alpha = shadow.crop((tile_left - left, tile_top - top,
                                     tile_left - left + tw + 1, tile_top - top + th + 1))
                tile = Image.new('L', alpha.size)
                ImageDraw.Draw(tile).polygon([(tw // 2, 0), (tw, th // 2),
                                              (tw // 2, th), (0, th // 2)], fill=255)
                alpha = ImageChops.multiply(alpha, tile)
                if alpha.getbbox():
                    image = Image.new('RGBA', alpha.size, (*self.color, 0))
                    image.putalpha(alpha)
                    patches.append((x, y, pygame.image.frombytes(image.tobytes(), image.size, 'RGBA')))
        return tuple(patches)


class MapShadowCache:
    """固定方向の光で地形・建物から地面へ落ちる薄い影をキャッシュする。"""

    def __init__(self, settings, tile_width, tile_height, zoom, capacity):
        color, opacity = settings['color'], settings['opacity']
        direction, length = settings['direction'], settings['length_per_height']
        maximum, samples, blur = (settings['max_length_tiles'], settings['samples_per_tile'],
                                  settings['blur_pixels'])
        legacy = settings['legacy_building_height_tiles']
        if (type(settings['enabled']) is not bool or not isinstance(color, list) or len(color) != 3
                or any(type(c) is not int or not 0 <= c <= 255 for c in color)
                or type(opacity) not in (int, float) or not isfinite(opacity) or not 0 <= opacity <= 1
                or not isinstance(direction, list) or len(direction) != 2
                or any(type(v) not in (int, float) or not isfinite(v) for v in direction)
                or not any(direction) or type(length) not in (int, float) or not isfinite(length) or length <= 0
                or type(maximum) not in (int, float) or not isfinite(maximum) or maximum <= 0
                or type(samples) is not int or not 1 <= samples <= 8 or type(blur) is not int or blur < 0
                or type(legacy) not in (int, float) or not isfinite(legacy) or legacy <= 0):
            raise ValueError('cast_shadowの設定が不正です')
        self.enabled, self.color, self.opacity = settings['enabled'], tuple(color), opacity
        scale = hypot(*direction)
        self.direction = direction[0] / scale, direction[1] / scale
        self.length, self.maximum, self.samples = length, maximum, samples
        self.blur, self.legacy_height = round(blur * zoom), legacy
        self.tile_width, self.tile_height = tile_width, tile_height
        self.capacity = capacity
        self.patterns = OrderedDict()
        self.key = self.result = None

    @staticmethod
    def _building_cells(building, grid):
        """新形式の接地マスを使い、閉じた室内を屋根で覆われた領域として補う。"""
        width, height = building.size
        if (grid is None or building_footprint(grid) != (width, height)
                or 'ground_cells' not in grid or building.rotation_degrees or building.flip_y
                or (building.flip_x and width != height)):
            return {(x, y) for y in range(height) for x in range(width)}
        cells = {tuple(cell) for cell in grid['ground_cells']}
        if building.flip_x:
            cells = {(y, x) for x, y in cells}
        outside, pending = set(), [(-1, -1)]
        while pending:
            x, y = pending.pop()
            if (x, y) in outside or (x, y) in cells or not (-1 <= x <= width and -1 <= y <= height):
                continue
            outside.add((x, y))
            pending.extend(((x-1, y), (x+1, y), (x, y-1), (x, y+1)))
        return cells | {(x, y) for y in range(height) for x in range(width) if (x, y) not in outside}

    def _pattern(self, bits):
        if bits not in self.patterns:
            tw, th, n = self.tile_width, self.tile_height, self.samples
            alpha = Image.new('L', (tw + 1, th + 1))
            draw = ImageDraw.Draw(alpha)
            for y in range(n):
                for x in range(n):
                    if not bits & (1 << (y * n + x)):
                        continue
                    def point(u, v):
                        return (round(tw / 2 + (u - v) * tw / 2), round((u + v) * th / 2))
                    draw.polygon([point(x/n, y/n), point((x+1)/n, y/n),
                                  point((x+1)/n, (y+1)/n), point(x/n, (y+1)/n)],
                                 fill=round(255 * self.opacity))
            if self.blur:
                alpha = alpha.filter(ImageFilter.GaussianBlur(self.blur))
            clip = Image.new('L', alpha.size)
            ImageDraw.Draw(clip).polygon([(tw//2, 0), (tw, th//2), (tw//2, th), (0, th//2)], fill=255)
            alpha = ImageChops.multiply(alpha, clip)
            image = Image.new('RGBA', alpha.size, (*self.color, 0))
            image.putalpha(alpha)
            self.patterns[bits] = pygame.image.frombytes(image.tobytes(), image.size, 'RGBA')
            if len(self.patterns) > self.capacity:
                self.patterns.popitem(last=False)
        self.patterns.move_to_end(bits)
        return self.patterns[bits]

    def patches(self, dungeon, grids, wall_thickness):
        """地形と建物が変わったときだけ、地面の各マスの影を更新する。"""
        terrain, elevations, stairs = dungeon.terrain, dungeon.elevations, dungeon.stair_blocks
        grid_keys = tuple((b, repr(grids.get(b.sprite))) for b in dungeon.buildings)
        key = (tuple(map(tuple, terrain)), tuple(map(tuple, elevations)),
               tuple(tuple((s.base_height, s.up_direction) if s else None for s in row) for row in stairs),
               grid_keys, wall_thickness, dungeon.void_boundary_walls)
        if key == self.key:
            return self.result
        width, height = dungeon.width, dungeon.height
        buildings = {}
        for building in dungeon.buildings:
            grid = grids.get(building.sprite)
            top = (grid.get('shadow_height_tiles', self.legacy_height) if grid else self.legacy_height)
            if grid:
                original_width, original_depth = building_footprint(grid)
                if building.size[0] * original_depth == building.size[1] * original_width:
                    top *= building.size[0] / original_width
            top += dungeon.floor_height(*building.anchor_tile)
            for x, y in self._building_cells(building, grid):
                position = building.origin[0] + x, building.origin[1] + y
                buildings[position] = max(top, buildings.get(position, top))

        def ground(x, y, u, v):
            stair = stairs[y][x]
            if stair is not None:
                dx, dy = stair.up_direction
                return stair.base_height + max(0, min(1, (u - .5) * dx + (v - .5) * dy + .5))
            return elevations[y][x] / 2

        def obstacle(px, py):
            x, y = floor(px), floor(py)
            if not (0 <= x < width and 0 <= y < height):
                return None
            value = buildings.get((x, y))
            if terrain[y][x] == Tile.VOID and not dungeon.void_boundary_walls:
                return value
            if terrain[y][x] == Tile.FLOOR:
                surface = ground(x, y, px-x, py-y)
                return max(value, surface) if value is not None else surface
            # 壁はマス全体ではなく、床との境界にある薄い面として扱う。
            for dx, dy, near in ((-1, 0, px-x <= wall_thickness), (1, 0, 1-(px-x) <= wall_thickness),
                                 (0, -1, py-y <= wall_thickness), (0, 1, 1-(py-y) <= wall_thickness)):
                nx, ny = x + dx, y + dy
                if near and 0 <= nx < width and 0 <= ny < height and terrain[ny][nx] == Tile.FLOOR:
                    top = elevations[ny][nx] / 2 + 2
                    value = top if value is None else max(value, top)
            return value

        result = []
        n = self.samples
        step = 1 / n
        dx, dy = self.direction
        distances = [step * i for i in range(1, floor(self.maximum / step) + 1)]
        for y in range(height):
            for x in range(width):
                if terrain[y][x] != Tile.FLOOR or stairs[y][x] is not None:
                    continue
                bits = 0
                for j in range(n):
                    for i in range(n):
                        u, v = (i + .5) / n, (j + .5) / n
                        z = ground(x, y, u, v)
                        for distance in distances:
                            px, py = x + u - dx * distance, y + v - dy * distance
                            top = obstacle(px, py)
                            if top is not None and top > z + distance / self.length:
                                bits |= 1 << (j * n + i)
                                break
                if bits:
                    result.append((x, y, self._pattern(bits)))
        self.key, self.result = key, tuple(result)
        return self.result


@trace_class(info_methods=("__init__", "draw"))
class DungeonRenderer:
    LIQUID_EDGES = (
        (0, 1, (3, 2), (0, 1)), (1, 0, (2, 1), (3, 0)),
        (0, -1, (0, 1), (3, 2)), (-1, 0, (3, 0), (2, 1)),
    )

    def __init__(self, screen: pygame.Surface, operate_settings: OperateSettings | None = None,
                 *, preview_walk: bool = False, appearance: dict[str, str] | None = None,
                 armed: bool = False, zoom: float = 1.0,
                 npc_appearances: dict[str, dict[str, str]] | None = None):
        if type(zoom) not in (int, float) or not isfinite(zoom) or zoom <= 0:
            raise ValueError('dungeon.zoomは有限の正の数値にしてください')
        self.screen = screen
        self.game_progress = load_settings('setting.yml')['initial_game_progress']
        self._zoom = zoom
        self.config = load_settings("renderer.yml")
        for name, surface in self.config['void_surfaces'].items():
            if not surface.get('liquid'):
                continue
            if type(surface['frame_duration_ms']) is not int or surface['frame_duration_ms'] <= 0:
                raise ValueError(f'void_surfaces.{name}.frame_duration_ms must be a positive integer.')
            if not isinstance(surface['frames'], list) or any(
                not isinstance(frame, str) or not frame for frame in surface['frames']
            ):
                raise ValueError(f'void_surfaces.{name}.frames must be a list of PNG paths.')
        if zoom != 1:
            self._scale_scene_pixels()
        player = load_settings("player.yml")
        self.textures = TexturePalette(self.config["textures"],Path(__file__).resolve().parent.parent,
                                       self.config["texture_cache_size"], self.config["texture_frame_duration_ms"],
                                       frame_weights=validate_frame_choice(self.config["texture_frame_choice"]))
        self._level_stair_source_images = {
            kind: pygame.image.load(Path(__file__).resolve().parent.parent / path)
            for kind, path in self.config['level_stairs']['images'].items()
        }
        self._level_stair_images = {}  # (種類, 1辺のマス数) -> 拡大済み画像
        self._building_images = {}
        self._building_grids = {}
        self._item_definitions = load_settings('items.yml')
        self._item_images = {}
        self._building_sprites = OrderedDict()
        self._object_sprites = OrderedDict()
        self._darkness = DarknessOverlay()
        self.contact_shadows = ContactShadowCache(self.config['contact_shadow'], self.config['tile_width'],
                                                   self.config['tile_height'], zoom, self.config['texture_cache_size'])
        self.map_shadows = MapShadowCache(self.config['cast_shadow'], self.config['tile_width'],
                                          self.config['tile_height'], zoom, self.config['texture_cache_size'])
        self._cliff_outlines = {}
        self.colors = self.config["colors"]
        sprite = self.config['player_sprite']
        parts = sprite['parts']
        character = CharacterAppearance(parts) if appearance is not None or npc_appearances else None
        if appearance is not None:
            parts = character.sprite_parts(appearance)
        self._battle_player_sprite = None
        self._swing_selector = None
        self._evade_effect = EvadeEffect(self.config['battle']['evade_effect'])
        self._hit_flash = HitFlashEffect(self.config['battle']['hit_flash'])
        self._attack_step = AttackStepAction(self.config['battle']['attack_step_tiles'])
        self._enemy_sprites = EnemySprites(self.config['enemy_sprite'], self._hit_flash, self._attack_step, zoom)
        self._armed = armed
        self.weapon_id = load_settings('player.yml')['initial_equipment']['weapon']
        self._weapon_definition = None  # 生成武器の定義。weapons.ymlの武器はNone
        self.shield_id = load_settings('player.yml')['initial_equipment']['shield']
        self.staff_id = None
        self._battle_sprite_parts = parts
        self._player_settings = player
        self.move_animation = MoveAnimation(player['walk']['duration_ms'])
        self.player_sprites = None
        self._npc_sprites = {}
        self._npc_motion: dict[str, MoveAnimation] = {}
        if preview_walk or sprite['enabled'] or npc_appearances:
            units = gcd(*sprite['display_size'])
            scaled_units = max(1, round(units * zoom))
            walking_sprite = {**sprite, 'display_size': [
                length // units * scaled_units for length in sprite['display_size']
            ]}
            if preview_walk or sprite['enabled']:
                self.player_sprites = PlayerSprites(
                    walking_sprite, parts, self.colors['player'], self.config['player_occlusion']['alpha'],
                    player=player, mode='dungeon',
                )
            for npc_id, outfit in (npc_appearances or {}).items():
                self._npc_sprites[npc_id] = PlayerSprites(
                    walking_sprite, character.sprite_parts(outfit), self.colors['player'],
                    self.config['player_occlusion']['alpha'], player=player, mode='dungeon',
                )
        self.operate_settings = operate_settings if operate_settings is not None else OperateSettings.load()
        self.tile_width = self.config["tile_width"]
        self.tile_height = self.config["tile_height"]
        self.font = pygame.font.Font(None, self.config["font_size"])
        self.small_font = pygame.font.Font(None, self.config["small_font_size"])
        self._actor_font = pygame.font.Font(None, max(1, round(self.config["small_font_size"] * zoom)))
        self.camera = None
        self.camera_height = 0.0
        self._wall_profile_source = None
        self.boundary_walls = True
        self.void_boundary_walls = False
        self._wall_profile_cache = None
        self._wall_end_source = None
        self._wall_end_cache = None
        self._wall_cap_end_cache = None
        self._wall_join_post_cache = ()
        self._fade_mask = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        self._fade_circle = self._make_fade_circle()
        self.wall_height = sum(round(layer["height_tiles"] * self.tile_height)
                               for layer in self.config["wall_layers"])

    def set_dungeon_textures(self, textures, *, playback=None):
        """ダンジョンの床・通路・壁・柱の素材を共通描画へ反映する。"""
        if playback is not None and not isinstance(playback, dict):
            raise ValueError('texture_playbackは地形別のマッピングにしてください')
        surfaces = {kind: list(paths) for kind, paths in textures.items() if kind != 'pillar'}
        surfaces.setdefault('wall_base', [])  # 壁の土台は任意の指定。空なら従来どおり壁色の単色
        pillars = textures['pillar']
        modes = {**self.config['texture_playback'], **(playback or {})}
        if (set(modes) != set(TexturePalette.KINDS) | {'pillar'}
                or any(mode not in TEXTURE_PLAYBACK_MODES for kind, mode in modes.items() if kind != 'pillar')
                or modes['pillar'] not in PILLAR_PLAYBACK_MODES):
            raise ValueError(f'texture_playbackは各地形に{"・".join(TEXTURE_PLAYBACK_MODES)}のいずれかを指定してください'
                             f'（柱は{"・".join(PILLAR_PLAYBACK_MODES)}のみ）')
        self.config['textures'] = surfaces
        pillar = pillars[0].removeprefix('assets/texture/') if pillars else None
        self.config['wall_corner_post']['texture'] = (
            f'frame=0:{pillar}' if pillar and modes['pillar'] == 'first' else pillar)
        self.textures = TexturePalette(surfaces, Path(__file__).resolve().parent.parent,
                                       self.config['texture_cache_size'], self.config['texture_frame_duration_ms'],
                                       playback={kind: modes[kind] for kind in TexturePalette.KINDS},
                                       frame_weights=validate_frame_choice(self.config['texture_frame_choice']))

    def _scale_scene_pixels(self):
        """タイルの共有頂点と線を画面解像度で描けるよう、描画寸法を調整する。"""
        config, zoom = self.config, self._zoom
        for key in ('tile_width', 'tile_height'):
            config[key] = 2 * max(1, round(config[key] * zoom / 2))
        for key in ('shadow_rect', 'body_rect', 'head_offset'):
            config[key] = tuple(round(value * zoom) for value in config[key])
        for key in ('origin_y', 'body_radius', 'head_radius', 'label_offset_y'):
            config[key] = round(config[key] * zoom)
        config['item_points'] = [tuple(round(value * zoom) for value in point)
                                 for point in config['item_points']]
        for group, keys in (
            ('wall_occlusion', ('radius_pixels',)),
            ('wall_corner_post', ('width_pixels', 'cap_width_pixels', 'cap_depth_pixels',
                                  'cap_height_pixels', 'height_offset_pixels')),
        ):
            for key in keys:
                config[group][key] = max(1, round(config[group][key] * zoom))

    def _draw_texture(self, target, kind, index, points, *, brightness=1, repeat=(1, 1)):
        if not self.config["surface_debug"]["enabled"]:
            self.textures.draw(target,kind,index,points,brightness=brightness,repeat=repeat)

    def _make_fade_circle(self):
        setting = self.config["wall_occlusion"]
        radius, softness = setting["radius_pixels"], setting["softness"]
        if type(radius) is not int or radius <= 0 or not 0 < softness <= 1:
            raise ValueError("円の半径は正の整数、softnessは0より大きく1以下にしてください")
        circle = pygame.Surface((radius * 2 + 1, radius * 2 + 1), pygame.SRCALPHA)
        circle.fill((255, 255, 255, 255))
        for r in range(radius, -1, -1):
            t = max(0, min(1, (r / radius - (1 - softness)) / softness))
            alpha = round(setting["alpha"] + (255 - setting["alpha"]) * t * t * (3 - 2 * t))
            pygame.draw.circle(circle, (255, 255, 255, alpha), (radius, radius), r)
        return circle

    def _prepare_fade_mask(self, dungeon):
        self._fade_mask.fill((255, 255, 255, 255))
        if self.camera is not None and self.config["wall_occlusion"]["enabled"]:
            center = self.map_to_screen(*self.camera, dungeon, self.camera_height)
            self._fade_mask.blit(self._fade_circle, self._fade_circle.get_rect(center=center),
                                 special_flags=pygame.BLEND_RGBA_MIN)

    def map_to_screen(self, x: float, y: float, dungeon: Dungeon, elevation: float = 0) -> tuple[int, int]:
        """マス中心の画面座標。論理座標は常に整数のまま管理する。"""
        origin_x = self.screen.get_width() // 2 - (
            dungeon.width - dungeon.height
        ) * self.tile_width // 4
        if self.camera is not None:
            x -= self.camera[0]
            y -= self.camera[1]
            return (round(self.screen.get_width() / 2 + (x - y) * self.tile_width / 2),
                    round(self.screen.get_height() / 2 + (x + y) * self.tile_height / 2
                          - (elevation - self.camera_height) * self.tile_height))
        return (
            round(origin_x + (x - y) * self.tile_width / 2),
            round(self.config["origin_y"] + (x + y) * self.tile_height / 2 - elevation * self.tile_height),
        )

    def _diamond(self, cx: int, cy: int) -> list[tuple[int, int]]:
        hw, hh = self.tile_width // 2, self.tile_height // 2
        return [(cx, cy - hh), (cx + hw, cy),
                (cx, cy + hh), (cx - hw, cy)]

    def wall_faces(self, terrain, x, y):
        if terrain[y][x] != Tile.FLOOR:
            return []
        height, width = len(terrain), len(terrain[0])
        faces = []
        for name, dx, dy in (("north", 0, -1), ("west", -1, 0),
                             ("south", 0, 1), ("east", 1, 0)):
            nx, ny = x + dx, y + dy
            outside = not (0 <= nx < width and 0 <= ny < height)
            if ((outside and self.boundary_walls) or
                    (not outside and (terrain[ny][nx] == Tile.WALL or
                     (terrain[ny][nx] == Tile.VOID and getattr(self, 'void_boundary_walls', False))))):
                faces.append((name, dx, dy))
        return faces

    def wall_corners(self, terrain, x, y):
        """隣り合う2つの壁面がある角を必ずつなぐ。"""
        faces = {name:(dx,dy) for name,dx,dy in self.wall_faces(terrain,x,y)}
        result = []
        for vertex,first,second in ((0,"north","west"),(1,"north","east"),
                                    (2,"south","east"),(3,"south","west")):
            if first not in faces or second not in faces:
                continue
            result.append((vertex,first,second))
        return result

    def _surface_color(self, kind, normal):
        """診断表示のときだけ面の種類ごとの色を返す。"""
        debug = self.config["surface_debug"]
        return debug["colors"][kind] if debug["enabled"] else normal

    def _wall_profiles(self, terrain, elevations, stairs, level_wall_tops=False):
        """床標高から壁の両端を求め、階段上では連続した斜面にする。"""
        source = (terrain, elevations, stairs, level_wall_tops, self.boundary_walls, self.void_boundary_walls)
        if source == self._wall_profile_source:
            return self._wall_profile_cache
        corners = ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))
        edges = {"north": (0, 1), "west": (3, 0), "south": (3, 2), "east": (2, 1)}
        profiles = {}
        for y, row in enumerate(terrain):
            for x, tile in enumerate(row):
                for name, _, _ in self.wall_faces(terrain, x, y):
                    block = stairs[y][x]
                    if block is None:
                        heights = (elevations[y][x]/2,) * 2
                    else:
                        dx, dy = block.up_direction
                        heights = tuple(block.base_height + .5 + corners[i][0]*dx + corners[i][1]*dy
                                        for i in edges[name])
                    profiles[x, y, name] = heights
        if level_wall_tops:
            self._level_wall_profiles(profiles, stairs, corners, edges)
        self._wall_profile_source = source
        self._wall_profile_cache = profiles
        return profiles

    def _level_wall_profiles(self, profiles, stairs, corners, edges):
        """階段で区切られた壁の連なりを、最も高い壁に揃える。"""
        vertices = {}
        faces_at = {}
        for face in profiles:
            x, y, name = face
            if stairs[y][x] is not None:
                continue
            vertices[face] = tuple((x + corners[i][0], y + corners[i][1]) for i in edges[name])
            for vertex in vertices[face]:
                faces_at.setdefault(vertex, []).append(face)
        pending = set(vertices)
        while pending:
            component = [pending.pop()]
            for face in component:
                for vertex in vertices[face]:
                    for neighbor in faces_at.pop(vertex, ()):
                        if neighbor in pending:
                            pending.remove(neighbor)
                            component.append(neighbor)
            height = max(max(profiles[face]) for face in component)
            for face in component:
                profiles[face] = (height, height)

    def _wall_ends(self, profiles):
        """共有頂点から、開放端と天面を輪郭へ切り揃える端を求める。"""
        if profiles is self._wall_end_source:
            return self._wall_end_cache
        vertices = ((-1,-1),(1,-1),(1,1),(-1,1))
        edges = {"north":(0,1),"west":(3,0),"south":(3,2),"east":(2,1)}
        joins = {}
        corner_heights = {}
        for (x,y,name),heights in profiles.items():
            for end,(vertex,z) in enumerate(zip(edges[name],heights)):
                ox,oy = vertices[vertex]
                other_x,other_y = vertices[edges[name][1-end]]
                screen_dx = (other_x-other_y)-(ox-oy)
                corner = (2*x+ox, 2*y+oy)
                joins.setdefault((*corner, z), []).append(((x,y,name),end,screen_dx))
                corner_heights.setdefault(corner, set()).add(z)
        ends = {key:[] for key in profiles}
        raised_ends = {key:{} for key in profiles}
        cap_ends = {key:[] for key in profiles}
        posts = []
        normals = {"north":(0,-1),"west":(-1,0),"south":(0,1),"east":(1,0)}
        for (vx,vy,z),entries in joins.items():
            if len(entries) == 1:
                key,end,_ = entries[0]
                ends[key].append(end)
                adjacent = corner_heights[vx, vy] - {z}
                if adjacent:
                    raised_ends[key][end] = max(0, z - max(adjacent))
            elif len({dx > 0 for _,_,dx in entries}) == 1:
                # 別マスの壁が回り込む角も、共有する縦の輪郭で天面を止める。
                # 直線の継ぎ目は左右へ辺が続くため、切り欠かない。
                for key,end,_ in entries:
                    cap_ends[key].append(end)
        post_joins = [(vertex, entries) for vertex, entries in joins.items() if len(entries) == 2]
        for (vx, vy), heights in corner_heights.items():
            if len(heights) == 2:
                low, high = sorted(heights)
                lower = joins[vx, vy, low]
                upper = joins[vx, vy, high]
                if len(lower) == len(upper) == 1:
                    post_joins.append(((vx, vy, high), lower + upper))
        for (vx, vy, z), entries in post_joins:
            first, second = (entry[0] for entry in entries)
            ax, ay = normals[first[2]]
            bx, by = normals[second[2]]
            if first[:2] != second[:2] and ax * bx + ay * by == 0:
                depth = max(x + y + sum(normals[name]) / 2 for x, y, name in (first, second))
                fade = any(name in ("south", "east") for _, _, name in (first, second))
                left_corner = all(screen_dx > 0 for _, _, screen_dx in entries)
                posts.append((vx / 2, vy / 2, z, depth, fade, left_corner))
        self._wall_end_source = profiles
        self._wall_end_cache = {key:tuple(value) for key,value in ends.items()}
        self._wall_raised_end_cache = raised_ends
        self._wall_cap_end_cache = {key:tuple(value) for key,value in cap_ends.items()}
        self._wall_join_post_cache = tuple(posts)
        return self._wall_end_cache

    def _wall_join_posts(self, profiles):
        """別の床マスに属する壁が直角につながる位置を返す。"""
        self._wall_ends(profiles)
        return self._wall_join_post_cache

    def _draw_wall_join_post(self, cx, cy, elevation, fade, left_corner=False, texture_index=0, *, pillar_texture=None):
        """共有頂点へ細い柱を重ね、別マスの壁の継ぎ目を閉じる。"""
        post = self.config["wall_corner_post"]
        if not post["enabled"]:
            return
        top = cy-self.wall_height-post["height_offset_pixels"]
        ground = cy+round(elevation*self.tile_height)
        half_cap = max(post["width_pixels"],post["cap_width_pixels"])//2
        half_depth = post["cap_depth_pixels"]//2
        rect = pygame.Rect(cx-half_cap,top-half_depth,2*half_cap+1,ground-top+half_depth+1)
        target = pygame.Surface(rect.size,pygame.SRCALPHA)
        side = "right" if left_corner else post["color_side"]
        self._paint_wall_post(target,cx-rect.x,cy-rect.y,elevation,side,pillar_texture,texture_index)
        self._blit_wall_surface(target,rect,fade)

    def _paint_wall_post(self, target, cx, cy, elevation, side, texture=None, cap_texture=0):
        """柱本体と、壁より高い丸い柱頭を同じ座標系で描く。"""
        post = self.config["wall_corner_post"]
        width = post["width_pixels"]
        extra = post["height_offset_pixels"]
        top = cy-self.wall_height-extra
        ground = cy+round(elevation*self.tile_height)
        body_x = cx-width//2
        pygame.draw.rect(target,self._surface_color("wall",self.config["wall_layers"][0]["colors"][side]),
                         (body_x,top,width,ground-top+1))
        offset = 0
        for index,layer in enumerate(self.config["wall_layers"]):
            height = round(layer["height_tiles"]*self.tile_height)
            if index == len(self.config["wall_layers"])-1:
                height += extra
            offset += height
            pygame.draw.rect(target,self._surface_color("wall",layer["colors"][side]),
                             (body_x,cy-offset,width,height))
        texture = post['texture'] if texture is None else texture
        if texture is not None:
            right = body_x + width - 1
            self._draw_texture(target, 'fixed_pillar', texture,
                               [(body_x, top), (right, top), (right, ground), (body_x, ground)])
        self._draw_post_cap(target,cx,top,side,texture if texture is not None else cap_texture)

    def _draw_post_cap(self, target, cx, cy, side, texture_index=0):
        """円形の柱頭を斜めから見た楕円と、その厚みを描く。"""
        post = self.config["wall_corner_post"]
        hw,hh = post["cap_width_pixels"]//2,post["cap_depth_pixels"]//2
        depth = post["cap_height_pixels"]
        roof = pygame.Rect(cx-hw,cy-hh,2*hw+1,2*hh+1)
        colors = self.config["wall_layers"][-1]["colors"]
        side_color = self._surface_color("wall",colors[side])
        pygame.draw.ellipse(target,side_color,roof.move(0,depth))
        pygame.draw.rect(target,side_color,(cx-hw,cy,roof.width,depth))
        pygame.draw.ellipse(target,self._surface_color("wall",colors["top"]),roof)
        self._draw_wall_cap_texture(target, roof, texture_index, ellipse=True)

    def _draw_wall_cap_texture(self, target, shape, texture_index, *, ellipse=False):
        """天面の形に壁素材を切り抜き、暗くして重ねる。"""
        if self.config['surface_debug']['enabled']:
            return
        if not isinstance(texture_index, str) and not self.textures.images['wall_upper']:
            return
        rect = pygame.Rect(shape) if ellipse else pygame.Rect(
            min(x for x, _ in shape), min(y for _, y in shape),
            max(x for x, _ in shape) - min(x for x, _ in shape) + 1,
            max(y for _, y in shape) - min(y for _, y in shape) + 1)
        if rect.width < 2 or rect.height < 2:
            return
        image = pygame.Surface(rect.size, pygame.SRCALPHA)
        kind = 'fixed_wall' if isinstance(texture_index, str) else 'wall_upper'
        points = [(0, 0), (rect.width - 1, 0), (rect.width - 1, rect.height - 1), (0, rect.height - 1)]
        self._draw_texture(image, kind, texture_index, points, brightness=self.config['wall_cap_brightness'])
        mask = pygame.Surface(rect.size, pygame.SRCALPHA)
        if ellipse:
            pygame.draw.ellipse(mask, 'white', mask.get_rect())
        else:
            pygame.draw.polygon(mask, 'white', [(x - rect.x, y - rect.y) for x, y in shape])
        image.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        target.blit(image, rect)

    def _wall_cap_ends(self, profiles):
        """接続する壁面が共有する左右の輪郭端を返す。"""
        self._wall_ends(profiles)
        return self._wall_cap_end_cache

    def _trim_wall_cap_end(self, points, boundary, keep_right):
        """壁の縦輪郭から天面だけが飛び出さないように切る。"""
        clipped = []
        previous = points[-1]
        previous_inside = previous[0] >= boundary if keep_right else previous[0] <= boundary
        for point in points:
            inside = point[0] >= boundary if keep_right else point[0] <= boundary
            if inside != previous_inside:
                t = (boundary-previous[0])/(point[0]-previous[0])
                clipped.append((boundary,previous[1]+t*(point[1]-previous[1])))
            if inside:
                clipped.append(point)
            previous,previous_inside = point,inside
        return clipped

    def _draw_wall_face(self, cx, cy, direction, dx, dy, endpoint_heights=(0, 0), exposed_ends=(),
                        support_depths=(0, 0), cap_ends=(), texture_index=0, raised_ends=None,
                        texture_support=False):
        corners = self._diamond(cx, cy)
        edges = {"north": (0, 1), "west": (3, 0), "south": (3, 2), "east": (2, 1)}
        a, b = ((corners[i][0], corners[i][1]-round(z*self.tile_height))
                for i, z in zip(edges[direction], endpoint_heights))
        cap = self.config["wall_cap_width_tiles"]
        shift = (-(dx - dy) * self.tile_width / 2 * cap,
                 -(dx + dy) * self.tile_height / 2 * cap)
        top_a, top_b = (a[0], a[1] - self.wall_height), (b[0], b[1] - self.wall_height)
        cap_points = [top_a, top_b, (top_b[0] + shift[0], top_b[1] + shift[1]),
                      (top_a[0] + shift[0], top_a[1] + shift[1])]
        visible_end = 1 if direction in ("north","south") else 0
        trim_ends = set(cap_ends) | {end for end in exposed_ends if end != visible_end}
        for end in sorted(trim_ends):
            endpoint,other = ((a,b)[end],(a,b)[1-end])
            cap_points = self._trim_wall_cap_end(cap_points,endpoint[0],other[0]>endpoint[0])
        feet = [(p[0],p[1]+round(depth*self.tile_height)) for p,depth in zip((a,b),support_depths)]
        points = [a,b,*cap_points,*feet,
                  *[(x+shift[0],y+shift[1]) for x,y in feet]]
        left, right = int(min(p[0] for p in points)) - 1, int(max(p[0] for p in points)) + 2
        top, bottom = int(min(p[1] for p in points)) - 1, int(max(p[1] for p in points)) + 2
        rect = pygame.Rect(left, top, right - left, bottom - top)
        target = pygame.Surface(rect.size, pygame.SRCALPHA)
        local = lambda points: [(round(x - rect.x), round(y - rect.y)) for x, y in points]
        offset = 0
        side = "right" if direction in ("north", "south") else "left"
        if any(support_depths):
            support = local([a, b, feet[1], feet[0]])
            pygame.draw.polygon(target, self._surface_color("wall", self.config["wall_layers"][0]["colors"][side]),
                                support)
            if texture_support and isinstance(texture_index, str):
                self._draw_texture(target, 'fixed_wall', texture_index, support,
                                   repeat=self.config['wall_texture_repeat'])
            elif not isinstance(texture_index, str):
                rows = max(1, ceil(max(support_depths)))  # 1マスの深さごとに素材を1回繰り返す
                self._draw_texture(target, 'wall_base', texture_index, support,
                                   repeat=(self.config['wall_texture_repeat'][0],
                                           self.config['wall_texture_repeat'][1] * rows))
        for layer_index,layer in enumerate(self.config["wall_layers"]):
            height = round(layer["height_tiles"] * self.tile_height)
            base = [(a[0], a[1] - offset), (b[0], b[1] - offset)]
            raised = [(px, py - height) for px, py in base]
            pygame.draw.polygon(target, self._surface_color("wall", layer["colors"][side]), local([*base, raised[1], raised[0]]))
            kind = "wall_lower" if layer_index == 0 else "wall_upper"
            if isinstance(texture_index, str):
                kind = "fixed_wall"
            self._draw_texture(target,kind,texture_index,local([raised[0],raised[1],base[1],base[0]]),
                               repeat=self.config['wall_texture_repeat'])
            offset += height
        # 天端と同じ内向きの厚みで、壁の切り口を閉じる。
        end_side = side
        for end in exposed_ends:
            if end != visible_end:
                continue
            px,py = (a,b)[end]
            depth = round(support_depths[end]*self.tile_height)
            exposed_height = self.wall_height + depth
            if raised_ends is not None and end in raised_ends:
                exposed_height = min(exposed_height, round(raised_ends[end] * self.tile_height))
            cutoff = py - self.wall_height + exposed_height
            depth = min(depth, cutoff - py)
            if depth > 0:
                points = [(px,py),(px+shift[0],py+shift[1]),
                          (px+shift[0],py+shift[1]+depth),(px,py+depth)]
                pygame.draw.polygon(target,self._surface_color("wall",self.config["wall_layers"][0]["colors"][end_side]),local(points))
            offset = 0
            for layer in self.config["wall_layers"]:
                height = round(layer["height_tiles"]*self.tile_height)
                top_y = py - offset - height
                bottom_y = min(py - offset, cutoff)
                offset += height
                if bottom_y <= top_y:
                    continue
                points = [(px,bottom_y),(px+shift[0],bottom_y+shift[1]),
                          (px+shift[0],top_y+shift[1]),(px,top_y)]
                pygame.draw.polygon(target,self._surface_color("wall",layer["colors"][end_side]),local(points))
        pygame.draw.polygon(target, self._surface_color("wall", self.config["wall_layers"][-1]["colors"]["top"]), local(cap_points))
        self._draw_wall_cap_texture(target, local(cap_points), texture_index)
        self._blit_wall_surface(target,rect,direction in ("south","east"))

    def _blit_wall_surface(self, target, rect, fade):
        """壁面と角を同じ円形透過マスクで合成する。"""
        if (fade and self.camera is not None
                and self.config["wall_occlusion"]["enabled"]
                and not self.config["surface_debug"]["enabled"]):
            mask = pygame.Surface(rect.size, pygame.SRCALPHA)
            mask.fill((255, 255, 255, 255))
            mask.blit(self._fade_mask, (-rect.x, -rect.y), special_flags=pygame.BLEND_RGBA_MIN)
            target.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        self.screen.blit(target, rect)

    def _draw_wall_corner(self, cx, cy, vertex, first, second, elevation, texture_index=0, *, pillar_texture=None):
        """既存壁面の共有頂点に天端と細い縦柱を合わせる。"""
        vectors = {"north":(0,-1),"west":(-1,0),"south":(0,1),"east":(1,0)}
        cap = self.config["wall_cap_width_tiles"]
        shifts = [(-(dx-dy)*self.tile_width/2*cap,-(dx+dy)*self.tile_height/2*cap)
                  for dx,dy in (vectors[first],vectors[second])]
        px,py = self._diamond(cx,cy)[vertex]
        py -= round(elevation*self.tile_height)
        a,b = shifts
        # 外側へ2方向分張り出す頂点を作らず、両壁の縁を面取りでつなぐ。
        base = [(px,py),(px+a[0],py+a[1]),(px+b[0],py+b[1])]
        top = [(x,y-self.wall_height) for x,y in base]
        post = self.config["wall_corner_post"]
        ground_y = py+round(elevation*self.tile_height)
        all_points = list(top)
        if post["enabled"]:
            all_points += [(px-post["width_pixels"],top[0][1]),
                           (px+post["width_pixels"],ground_y)]
            all_points += [(px-post["cap_width_pixels"]//2,top[0][1]-post["height_offset_pixels"]-post["cap_depth_pixels"]//2),
                           (px+post["cap_width_pixels"]//2,ground_y)]
        left,upper = int(min(x for x,y in all_points))-1,int(min(y for x,y in all_points))-1
        right,lower = int(max(x for x,y in all_points))+2,int(max(y for x,y in all_points))+2
        rect = pygame.Rect(left,upper,right-left,lower-upper)
        target = pygame.Surface(rect.size,pygame.SRCALPHA)
        local = lambda points: [(round(x-left),round(y-upper)) for x,y in points]
        pygame.draw.polygon(target,self._surface_color("wall",self.config["wall_layers"][-1]["colors"]["top"]),local(top))
        self._draw_wall_cap_texture(target, local(top), texture_index)
        if post["enabled"]:
            side = "right" if vertex == 3 else post["color_side"]
            self._paint_wall_post(target,round(px-left),round(py-upper),elevation,side,pillar_texture,texture_index)
        self._blit_wall_surface(target,rect,first in ("south","east") or second in ("south","east"))

    def _draw_actor(self, actor, cx, cy, pose=None, *, color=None):
        is_player = isinstance(actor, Player)
        if color is None:
            color = self.colors["player"] if is_player else self.colors["enemy"]
        pygame.draw.ellipse(self.screen, self.colors["shadow"],
                            pygame.Rect(self.config["shadow_rect"]).move(cx, cy))
        if pose is not None:
            image, rect = pose
            self.screen.blit(image, rect)
            return
        if is_player and self.player_sprites is not None:
            sprites = self.player_sprites
            self.screen.blit(sprites.images[sprites.direction],sprites.rect(cx,cy))
            return
        pygame.draw.rect(self.screen, color,
                         pygame.Rect(self.config["body_rect"]).move(cx, cy),
                         border_radius=self.config["body_radius"])
        pygame.draw.circle(self.screen, color,
                           (cx + self.config["head_offset"][0], cy + self.config["head_offset"][1]),
                           self.config["head_radius"])
        marker = "P" if is_player else "N" if isinstance(actor, Npc) else "E"
        label = self._actor_font.render(marker, True, self.colors["label"])
        self.screen.blit(label, label.get_rect(center=(cx, cy + self.config["label_offset_y"])))

    def _player_visibility_snapshot(self, cx, cy, pose=None):
        """主人公の形と、遮蔽物が重なる前の画素を保存する。影は含めない。"""
        if pose is not None:
            image, full = pose
            rect = full.clip(self.screen.get_rect())
            if not rect:
                return None
            mask = pygame.mask.from_surface(image, 0)
            shape = mask.to_surface(setcolor=(*self.colors["player"], self.config["player_occlusion"]["alpha"]),
                                    unsetcolor=(0, 0, 0, 0))
            area = rect.move(-full.x, -full.y)
            return rect, self.screen.subsurface(rect).copy(), shape.subsurface(area).copy()
        if self.player_sprites is not None:
            sprites = self.player_sprites
            full = sprites.rect(cx,cy)
            rect = full.clip(self.screen.get_rect())
            if not rect:
                return None
            shape = pygame.Surface(rect.size,pygame.SRCALPHA)
            shape.blit(sprites.shapes[sprites.direction],(full.x-rect.x,full.y-rect.y))
            return rect,self.screen.subsurface(rect).copy(),shape
        return self._marker_visibility_snapshot(cx, cy)

    def _marker_visibility_snapshot(self, cx, cy, *, include_shadow=False, pose=None):
        """床への復元に使うキャラと足元の影を保存する。"""
        shadow = pygame.Rect(self.config["shadow_rect"]).move(cx, cy)
        if pose is not None:
            image, full = pose
            rect = full.union(shadow) if include_shadow else full
            rect = rect.clip(self.screen.get_rect())
            if not rect:
                return None
            shape = pygame.Surface(rect.size, pygame.SRCALPHA)
            if include_shadow:
                pygame.draw.ellipse(shape, (255, 255, 255, 255), shadow.move(-rect.x, -rect.y))
            shape.blit(image, full.move(-rect.x, -rect.y))
            return rect, self.screen.subsurface(rect).copy(), shape
        body = pygame.Rect(self.config["body_rect"]).move(cx, cy)
        hx, hy = cx+self.config["head_offset"][0], cy+self.config["head_offset"][1]
        radius = self.config["head_radius"]
        rect = body.union(pygame.Rect(hx-radius, hy-radius, radius*2+1, radius*2+1))
        if include_shadow:
            rect.union_ip(shadow)
        rect = rect.clip(self.screen.get_rect())
        if not rect:
            return None
        shape = pygame.Surface(rect.size, pygame.SRCALPHA)
        color = (*self.colors["player"], self.config["player_occlusion"]["alpha"])
        if include_shadow:
            pygame.draw.ellipse(shape, (255, 255, 255, 255), shadow.move(-rect.x, -rect.y))
        pygame.draw.rect(shape, color, body.move(-rect.x, -rect.y),
                         border_radius=self.config["body_radius"])
        pygame.draw.circle(shape, color, (hx-rect.x, hy-rect.y), radius)
        return rect, self.screen.subsurface(rect).copy(), shape

    def _draw_occluded_player(self, snapshot):
        """後から重なった地形の裏に、隠れた部分だけシルエットを描く。"""
        if snapshot is None or not self.config["player_occlusion"]["enabled"]:
            return
        rect, original, shape = snapshot
        overlay = pygame.Surface(rect.size, pygame.SRCALPHA)
        for y in range(rect.height):
            for x in range(rect.width):
                color = shape.get_at((x, y))
                if color.a and self.screen.get_at((rect.x+x, rect.y+y)) != original.get_at((x, y)):
                    overlay.set_at((x, y), color)
        self.screen.blit(overlay, rect)

    def _draw_building(self, image, rect, foreground_actors):
        """建物の手前にいるキャラクターの画素を残す。"""
        overlaps = []
        for actor_rect, _, shape in foreground_actors:
            overlap = rect.clip(actor_rect)
            if overlap:
                overlaps.append((actor_rect, shape, overlap, self.screen.subsurface(overlap).copy()))
        self.screen.blit(image, rect)
        for actor_rect, shape, overlap, pixels in overlaps:
            for y in range(overlap.height):
                for x in range(overlap.width):
                    sx, sy = overlap.x + x, overlap.y + y
                    if shape.get_at((sx - actor_rect.x, sy - actor_rect.y)).a:
                        self.screen.set_at((sx, sy), pixels.get_at((x, y)))

    @staticmethod
    def _actor_in_front_of_building(building, grid, position):
        """建物の接地マスに沿って、キャラクターが手前側にいるか判定する。"""
        if position is None:
            return False
        ox, oy = building.origin
        width, height = building.size
        px, py = position
        if ((px >= ox + width - 0.5 and py >= oy - 0.5)
                or (py >= oy + height - 0.5 and px >= ox - 0.5)):
            return True
        if (not building.grid_aligned or grid is None or 'ground_cells' not in grid
                or building_footprint(grid) != building.size):
            return False
        cells = {tuple(cell) for cell in grid['ground_cells']}
        if building.flip_x:
            cells = {(y, x) for x, y in cells}
        x, y = px - ox, py - oy
        row = [cx for cx, cy in cells if cy - 0.5 <= y < cy + 0.5]
        column = [cy for cx, cy in cells if cx - 0.5 <= x < cx + 0.5]
        return bool((row and x >= max(row) + 0.5) or (column and y >= max(column) + 0.5))

    def _actor_in_front_of_obstacle(self, obstacle, position):
        """建物とObjectのどちらも、主人公・NPC共通の位置で判定する。"""
        if isinstance(obstacle, Building):
            return self._actor_in_front_of_building(
                obstacle, self._building_grids.get(obstacle.sprite), position)
        ox, oy = obstacle.position
        width, height = obstacle.size
        x, y = position
        return ((x >= ox + width - 0.5 and y >= oy - 0.5)
                or (y >= oy + height - 0.5 and x >= ox - 0.5))

    def _restore_actor_over_floor(self, snapshot, cx, cy, cliff_edges=(), *, show_grid=True):
        """同じ標高の床が覆ったキャラクターの画素を戻す。"""
        if snapshot is None:
            return
        rect = snapshot[0]
        floor_rect = pygame.Rect(cx-self.tile_width//2, cy-self.tile_height//2,
                                 self.tile_width+1,self.tile_height+1)
        floor_rect.inflate_ip(self.config["elevation_style"]["edge_width"]*2,
                              self.config["elevation_style"]["edge_width"]*2)
        overlap = rect.clip(floor_rect)
        if not overlap.width or not overlap.height:
            return
        mask = pygame.Surface(floor_rect.size, pygame.SRCALPHA)
        points = [(x-floor_rect.x,y-floor_rect.y) for x,y in self._diamond(cx,cy)]
        pygame.draw.polygon(mask, (255,255,255,255), points)
        if show_grid:
            pygame.draw.polygon(mask, (255,255,255,255), points, self.config["grid_line_width"])
        vertices = {"north":(0,1),"west":(3,0),"south":(3,2),"east":(2,1)}
        for name in cliff_edges:
            a,b = (points[i] for i in vertices[name])
            pygame.draw.line(mask,(255,255,255,255),a,b,self.config["elevation_style"]["edge_width"])
        self._restore_actor_in_mask(snapshot, mask, floor_rect, overlap)

    def _restore_actor_over_riser(self, snapshot, cx, cy, direction, drop_pixels):
        if snapshot is None:
            return
        corners = self._diamond(cx, cy)
        a, b = (corners[i] for i in ((3, 2) if direction == 'south' else (2, 1)))
        points = (a, b, (b[0], b[1] + drop_pixels), (a[0], a[1] + drop_pixels))
        left, top = min(p[0] for p in points), min(p[1] for p in points)
        right, bottom = max(p[0] for p in points), max(p[1] for p in points)
        rect = pygame.Rect(left, top, right - left + 1, bottom - top + 1)
        overlap = snapshot[0].clip(rect)
        if not overlap:
            return
        mask = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.polygon(mask, (255, 255, 255, 255), [(x - left, y - top) for x, y in points])
        self._restore_actor_in_mask(snapshot, mask, rect, overlap)

    def _restore_actor_in_mask(self, snapshot, mask, mask_rect, overlap):
        rect, original, shape = snapshot
        for y in range(overlap.height):
            for x in range(overlap.width):
                point = overlap.x+x, overlap.y+y
                local = point[0]-rect.x, point[1]-rect.y
                if mask.get_at((point[0]-mask_rect.x,point[1]-mask_rect.y)).a and shape.get_at(local).a:
                    self.screen.set_at(point,original.get_at(local))

    def _floor_color(self, raised, parity, elevation):
        """床と階段に共通の、標高に応じた明るさを返す。"""
        prefix = "platform" if raised else "floor"
        color = self.colors[prefix + ("_odd" if parity else "_even")]
        setting = self.config["elevation_style"]
        gain = min(setting["maximum_brightness_gain"],
                   max(0,elevation-setting["reference_height"])*setting["brightness_per_height"])
        return tuple(min(255,round(channel+gain)) for channel in color)

    def _cliff_edges(self, terrain, elevations, stairs, x, y, outline_free=()):
        """隣の床より高い、歩いて通過できない境界だけを返す。"""
        height,width = len(terrain),len(terrain[0])
        z = elevations[y][x]/2
        edges = []
        for name,dx,dy in (("north",0,-1),("west",-1,0),("south",0,1),("east",1,0)):
            nx,ny = x+dx,y+dy
            if not (0<=nx<width and 0<=ny<height):
                continue
            if (x, y, dx, dy) in outline_free:
                continue
            tile = terrain[ny][nx]
            if tile != Tile.FLOOR and not (tile == Tile.VOID and elevations[ny][nx] < 0):
                continue
            block = stairs[ny][nx]
            neighbor = block.base_height+1 if block else elevations[ny][nx]/2
            if z > neighbor:
                edges.append(name)
        return tuple(edges)

    def _draw_floor(self, cx, cy, raised, parity, elevation=0, cliff_edges=(), texture_kind="floor",
                    texture_index=0, brightness=1, *, show_grid=True):
        color = self._floor_color(raised,parity,elevation)
        if brightness != 1:
            color = tuple(min(255, round(channel * brightness)) for channel in color)
        corners = self._diamond(cx, cy)
        pygame.draw.polygon(self.screen, self._surface_color("floor", color), corners)
        self._draw_texture(self.screen,texture_kind,texture_index,corners,brightness=brightness)
        if show_grid:
            pygame.draw.polygon(self.screen, self.colors["grid"], corners, self.config["grid_line_width"])
        if cliff_edges:
            self._draw_cliff_outline(cx, cy, cliff_edges)

    def _draw_cliff_outline(self, cx, cy, edges):
        style = self.config['elevation_style']
        width = style['edge_width']
        color = tuple(self._surface_color('floor', style['edge_color']))
        opacity = 255 if self.config['surface_debug']['enabled'] else style['edge_opacity']
        key = tuple(edges), width, color, opacity
        center = self.tile_width // 2 + width, self.tile_height // 2 + width
        if key not in self._cliff_outlines:
            layer = pygame.Surface((2 * center[0] + 1, 2 * center[1] + 1), pygame.SRCALPHA)
            corners = self._diamond(*center)
            vertices = {'north': (0, 1), 'west': (3, 0), 'south': (3, 2), 'east': (2, 1)}
            for edge in edges:
                start, end = vertices[edge]
                pygame.draw.line(layer, (*color, opacity), corners[start], corners[end], width)
            self._cliff_outlines[key] = layer
        self.screen.blit(self._cliff_outlines[key], (cx - center[0], cy - center[1]))

    def _draw_stair_block(self, x, y, block, dungeon):
        count = self.config["stairs"]["treads_per_block"]
        if type(count) is not int or count <= 0:
            raise ValueError("treads_per_blockは正の整数にしてください")
        dx, dy = block.up_direction
        texture = ("fixed_stair", block.texture) if block.texture is not None else ("stairs", TextureCell(x, y))
        treads = []
        for index in range(count):
            low, high = index / count, (index + 1) / count
            if dx:
                left = x - 0.5 + low if dx > 0 else x + 0.5 - high
                right = x - 0.5 + high if dx > 0 else x + 0.5 - low
                back, front = y - 0.5, y + 0.5
            else:
                back = y - 0.5 + low if dy > 0 else y + 0.5 - high
                front = y - 0.5 + high if dy > 0 else y + 0.5 - low
                left, right = x - 0.5, x + 0.5
            treads.append(((left + right + back + front) / 2,
                           [(left, back), (right, back), (right, front), (left, front)],
                           block.base_height + high))
        for _, corners, height in sorted(treads, key=lambda value: value[0]):
            top = [self.map_to_screen(px, py, dungeon, height) for px, py in corners]
            base = [self.map_to_screen(px, py, dungeon, 0) for px, py in corners]
            for a, b, side in ((3, 2, "left"), (2, 1, "right")):
                pygame.draw.polygon(self.screen, self._surface_color("stair_side", self.colors["platform_side_" + side]),
                                    [top[a], top[b], base[b], base[a]])
                self._draw_texture(self.screen, *texture, [top[a],top[b],base[b],base[a]])
            pygame.draw.polygon(self.screen, self._surface_color("stair_top", self._floor_color(True,(x+y)%2,height)), top)
            self._draw_texture(self.screen, *texture, top)
            pygame.draw.polygon(self.screen, self.colors["grid"], top,
                                self.config["grid_line_width"])

    @staticmethod
    def _level_stair_depth(stair):
        """階段の絵を描く奥行き。範囲の最も手前のマスの床より後に描く。"""
        return sum(stair.origin) + 2 * (stair.size - 1) + 0.1

    def _level_stair_image(self, stair):
        key = (stair.kind, stair.size)
        if key not in self._level_stair_images:  # 1枚絵をsize×sizeの範囲へ拡大して使う
            self._level_stair_images[key] = pygame.transform.scale(
                self._level_stair_source_images[stair.kind],
                (self.config['tile_width'] * stair.size, self.config['tile_height'] * stair.size))
        return self._level_stair_images[key]

    def _level_stair_rect(self, cx, cy, stair):
        """左上マスの画面座標(cx, cy)から見た、階段画像の画面上の範囲。"""
        center = (cx, cy + (stair.size - 1) * self.config['tile_height'] // 2)  # 左上マスから範囲の中心へ
        return self._level_stair_image(stair).get_rect(center=center)

    def _draw_level_stair(self, cx, cy, stair):
        """階層移動用の上り・下り画像を、左上マスの座標(cx, cy)から範囲全体に1枚だけ描く。"""
        self.screen.blit(self._level_stair_image(stair), self._level_stair_rect(cx, cy, stair))

    def _support_faces(self, terrain, elevations, depths, x, y):
        """基準地面より下の土台で、隣の土台に隠れない南・東面を返す。"""
        bottom = min(0, elevations[y][x] / 2 - depths[y][x])
        faces = []
        for name, dx, dy in (("south", 0, 1), ("east", 1, 0)):
            nx, ny = x + dx, y + dy
            top = 0
            if (0 <= ny < len(terrain) and 0 <= nx < len(terrain[0])
                    and terrain[ny][nx] == Tile.FLOOR):
                top = min(0, elevations[ny][nx] / 2 - depths[ny][nx])
            if bottom < top:
                faces.append((name, top, bottom))
        return faces

    def _draw_riser(self, cx, cy, direction, drop_pixels, texture=None):
        corners = self._diamond(cx, cy)
        a, b = (corners[i] for i in ((3, 2) if direction == "south" else (2, 1)))
        color = self.colors["platform_side_left" if direction == "south" else "platform_side_right"]
        points = [a, b, (b[0], b[1] + drop_pixels), (a[0], a[1] + drop_pixels)]
        pygame.draw.polygon(self.screen, self._surface_color("floor_side", color), points)
        if texture is not None and not self.config["surface_debug"]["enabled"]:
            brightness = 1 if texture[0] == 'fixed_elevation' else self.config["elevation_style"]["side_texture_brightness"]
            offset = 0
            while offset < drop_pixels:
                segment = min(drop_pixels - offset, self.tile_height)
                top_a = (a[0], a[1] + offset)
                top_b = (b[0], b[1] + offset)
                segment_points = [top_a, top_b, (top_b[0], top_b[1] + segment),
                                  (top_a[0], top_a[1] + segment)]
                segment_texture = texture
                if texture[0].startswith('fixed_') and isinstance(texture[1], str):
                    segment_texture = (texture[0], side_texture_ref(texture[1], offset // self.tile_height))
                self.textures.draw(self.screen, *segment_texture, segment_points, brightness=brightness,
                                   vertical_fraction=segment / self.tile_height)
                offset += segment

    def _queue_risers(self, commands, dungeon, stairs, x, y, cx, cy, height, texture):
        """床とVoidの南・東側の段差を、共通の側面として描画する。"""
        for name, dx, dy in (('south', 0, 1), ('east', 1, 0)):
            nx, ny = x + dx, y + dy
            neighbor = dungeon.edge_height(nx, ny, -dx, -dy) if dungeon.in_bounds(nx, ny) else 0
            if neighbor is None:
                neighbor = stairs[ny][nx].base_height + 1
            if height > neighbor:
                commands.append((x + y + 0.5, 'riser',
                                 (cx, cy, name, round((height - neighbor) * self.tile_height), *texture)))

    def start_npc_move(self, npc_id, start, end, now_ms, dungeon, duration_ms):
        if npc_id not in self._npc_motion:
            self._npc_motion[npc_id] = MoveAnimation(duration_ms)
        motion = self._npc_motion[npc_id]
        motion.start(start, end, now_ms, dungeon.floor_height(*start), dungeon.floor_height(*end))
        if (sprites := self._npc_sprites.get(npc_id)) is not None:
            sprites.face_move(motion.direction)

    def face_npc(self, npc_id, direction):
        if (sprites := self._npc_sprites.get(npc_id)) is not None:
            sprites.face_move(direction)

    def set_equipment(self, weapon_id: str | None, shield_id: str | None, staff_id: str | None = None,
                      weapon_definition: RenderConfig | None = None) -> None:
        """装備表示とキャッシュをまとめて更新する。"""
        self.weapon_id, self.shield_id = weapon_id, shield_id
        self.staff_id = staff_id
        self._weapon_definition = weapon_definition
        self._armed = bool(weapon_id or shield_id)
        self._battle_player_sprite = None

    def _battle_player_pose(self, battle: BattleSession | None, cx: int, cy: int, now_ms: int, magic=None):
        if self._battle_player_sprite is None:
            parts = self._battle_sprite_parts
            combat = self.config['battle']
            sprite = combat['player_sprite']
            sword = dict(sprite['one_handed_sword'])
            sword['equipment_weapon'] = (self._weapon_definition or load_settings('weapons.yml')[self.weapon_id]
                                         if self.weapon_id is not None else None)
            sword['equipment_staff'] = (load_settings('weapons.yml')[self.staff_id]
                                        if self.staff_id is not None else None)
            sword['equipment_shield'] = (load_settings('shields.yml')[self.shield_id]
                                         if self.shield_id is not None else None)
            self._battle_player_sprite = BattlePlayerSprite(
                self.config, self._player_settings, parts, sword,
                self._hit_flash, self._evade_effect,
                swing_selector=self._swing_selector, zoom=self._zoom,
            )
            self._swing_selector = self._battle_player_sprite._swing_selector
        sprite = self._battle_player_sprite
        image = sprite.surface
        image.fill((0, 0, 0, 0))
        moving = self.move_animation.is_active(now_ms)
        direction = (battle.player.direction if battle is not None and not moving
                     else self.move_animation.facing_override or self.move_animation.direction)
        if battle is not None and moving and battle.backstep_origin() is not None:
            direction = battle.last_backstep_direction
        sprite.draw(image, image.get_rect().center, battle, moving=moving,
                    walk_time_ms=now_ms, facing=direction, magic=magic)
        if battle is not None and self._hit_flash.is_flashing(battle.visual_time_ms, battle.player.last_hit_at):
            image = self._hit_flash.tint(image)
        bounds = image.get_bounding_rect()
        center_x, center_y = image.get_rect().center
        pose = image.subsurface(bounds)  # すでに画面に出す大きさで組み立てているので、引き伸ばさない
        return pose, pose.get_rect(topleft=(cx + bounds.x - center_x, cy + bounds.y - center_y))

    def _draw_village_portal(self, cx: int, cy: int) -> None:
        """四角い台座と光る石で入口のマスを示す。"""
        colors = self.config['village_portal']
        unit = max(1, self.tile_height // 8)
        pygame.draw.polygon(self.screen, colors['base_color'],
                            [(cx, cy - 2 * unit), (cx + 3 * unit, cy),
                             (cx, cy + 2 * unit), (cx - 3 * unit, cy)])
        stone = pygame.Rect(cx - unit, cy - 7 * unit, 2 * unit, 7 * unit)
        pygame.draw.rect(self.screen, colors['stone_color'], stone, border_radius=unit)
        pygame.draw.line(self.screen, colors['glow_color'], (cx, cy - 6 * unit), (cx, cy - unit), unit)

    def _draw_surface_overlay(self, cx, cy, overlay):
        texture, height, opacity, shape = overlay
        if isinstance(texture, tuple):
            texture = texture[int(self.textures.now_ms // self.textures.frame_duration_ms) % len(texture)]
        if opacity and not self.config['surface_debug']['enabled']:
            corners = self._diamond(cx, cy - round(height * self.tile_height / 2))
            outline = None if shape == 'full' else tuple(corners[i] for i in OVERLAY_SHAPES[shape])
            self.textures.draw(self.screen, 'fixed_overlay', texture, corners, opacity=opacity, outline=outline)

    @staticmethod
    def _command_order(command):
        """描画物を奥行き順に並べる。同じ奥行きでは主人公を地形の後に描く。"""
        depth, kind, args = command
        return depth, 1 if kind == 'actor' and isinstance(args[0], Player) else 0

    def _liquid_surfaces(self, dungeon, elevations, void_frames):
        """Void と Overlay のうち、液体として設定された素材と水準を返す。"""
        liquids = {name: style for name, style in self.config['void_surfaces'].items() if style.get('liquid')}
        by_texture = {frame: name for name, style in liquids.items() for frame in style['frames']}
        surfaces = {}
        for (x, y), reference in dungeon.void_styles.items():
            name, _ = split_texture_ref(reference)
            kind = name if name in liquids else by_texture.get(name)
            if kind is not None:
                frame = void_frames.get(name) if name in liquids else reference
                surfaces[x, y] = kind, elevations[y][x] / 2, frame, OVERLAY_SHAPES['full']
        for (x, y), (reference, offset, opacity, shape) in dungeon.surface_overlays.items():
            if isinstance(reference, tuple):
                reference = reference[int(self.textures.now_ms // self.textures.frame_duration_ms) % len(reference)]
            name, _ = split_texture_ref(reference)
            if opacity and (kind := by_texture.get(name)) is not None:
                surfaces[x, y] = kind, (elevations[y][x] + offset) / 2, name, OVERLAY_SHAPES[shape]
        return surfaces

    def _queue_liquid_drops(self, dungeon, liquids, cells, commands):
        """隣接する同じ液体の間で、手前から見える落下面を描画リストに積む。"""
        for x, y in cells:
            if (surface := liquids.get((x, y))) is None:
                continue
            kind, height, frame, covered = surface
            cx, cy = self.map_to_screen(x, y, dungeon, height)
            corners = self._diamond(cx, cy)
            for dx, dy, edge, adjacent_edge in self.LIQUID_EDGES[:2]:
                neighbor = liquids.get((x + dx, y + dy))
                if (neighbor is None or neighbor[0] != kind or neighbor[1] >= height
                        or not all(index in covered for index in edge)
                        or not all(index in neighbor[3] for index in adjacent_edge)):
                    continue
                a, b = (corners[index] for index in edge)
                drop = round((height - neighbor[1]) * self.tile_height)
                bottom_a = a[0], a[1] + drop
                bottom_b = b[0], b[1] + drop
                commands.append((x + y + 0.5, "liquid_drop", (a, bottom_a, bottom_b, b, frame, kind)))

    def _draw_liquid_drop(self, top_a, bottom_a, bottom_b, top_b, frame, kind):
        colors = self.config['waterfall']
        palette = self.config['void_surfaces'][kind].get('drop_colors', {})
        points = (top_a, bottom_a, bottom_b, top_b)
        left, top = min(x for x, _ in points), min(y for _, y in points)
        width = max(x for x, _ in points) - left + 1
        height = max(y for _, y in points) - top + 1
        rect = pygame.Rect(left, top, width, height)
        if not rect.colliderect(self.screen.get_rect()):
            return
        corners = tuple((x - left, y - top) for x, y in points)
        layer = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.polygon(layer, palette.get('face_color', colors['face_color']), corners)
        if frame is not None:
            # 素材の左から右への流れを、落ちる方向に投影する。
            self.textures.draw(layer, 'fixed_void', frame, corners)
        pygame.draw.line(layer, palette.get('crest_color', colors['crest_color']), corners[0], corners[-1])
        radius = colors['corner_radius_pixels'] * self._zoom
        if radius > 0:
            mask = pygame.Surface(rect.size, pygame.SRCALPHA)
            pygame.draw.polygon(mask, (255, 255, 255, 255), self._rounded_liquid_outline(corners, radius))
            layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        self.screen.blit(layer, rect)

    def _rounded_liquid_outline(self, points, radius):
        corners = tuple(pygame.Vector2(point) for point in points)
        outline = []
        for index, corner in enumerate(corners):
            before, after = corners[index - 1], corners[(index + 1) % len(corners)]
            start = corner.lerp(before, min(0.45, radius / max(1, corner.distance_to(before))))
            end = corner.lerp(after, min(0.45, radius / max(1, corner.distance_to(after))))
            for t in (0, 0.25, 0.5, 0.75, 1):
                point = start.lerp(corner, t).lerp(corner.lerp(end, t), t)
                outline.append((round(point.x), round(point.y)))
        return outline

    def _object_pose(self, dungeon: Dungeon, obj):
        """立てて置く飾りを、選択範囲の中心に足元を合わせて拡縮する。"""
        settings = self.config['map_objects']
        entry = {**settings['default'], **settings.get('sprites', {}).get(obj.sprite, {})}
        tick = int(self.textures.now_ms // self.textures.frame_duration_ms)
        if obj.sprite not in self._building_images:
            self._building_images[obj.sprite] = load_texture_sprite(OBJECT_ROOT / obj.sprite)
        frames = self._building_images[obj.sprite]
        key = obj.sprite, tick % len(frames), obj.flip_x, obj.size
        if key not in self._object_sprites:
            source = frames[key[1]]
            factor = max(1, round(self.tile_width * entry['width_tiles'] * sum(obj.size) / 2)) / source.get_width()
            size = (max(1, round(source.get_width() * factor)), max(1, round(source.get_height() * factor)))
            image = pygame.transform.scale(source.convert_alpha(self.screen), size)
            if obj.flip_x:
                image = pygame.transform.flip(image, True, False)
            u, v = entry['anchor']
            if obj.flip_x:
                u = 1 - u
            rect = pygame.Rect(-round(u * size[0]), -round(v * size[1]), *size)
            self._object_sprites[key] = image, rect
            if len(self._object_sprites) > self.textures.cache_size:
                self._object_sprites.popitem(last=False)
        image, rect = self._object_sprites[key]
        x, y = obj.position
        cx, cy = self.map_to_screen(x + (obj.size[0] - 1) / 2, y + (obj.size[1] - 1) / 2,
                                    dungeon, dungeon.floor_height(x, y))
        return image, rect.move(cx, cy)

    def _building_pose(self, dungeon: Dungeon, building):
        """本体と装飾の現在のコマを、建物の配置マスに合わせる。"""
        x, y = building.anchor_tile
        elevation = dungeon.floor_height(x, y)
        cx, cy = self.map_to_screen(x, y, dungeon, elevation)
        ox, oy = building.origin
        bw, bh = building.size
        sprite_names = (building.sprite, *(name for name, _ in building.decorations))
        for name in sprite_names:
            if name not in self._building_images:
                self._building_images[name] = load_texture_sprite(BUILDING_ROOT / name)
                self._building_grids[name] = load_building_grid(BUILDING_ROOT / name)
        tick = int(self.textures.now_ms // self.textures.frame_duration_ms)
        if type(self.game_progress) is not int or self.game_progress < 1:
            raise ValueError('game_progressは1以上の整数にしてください')
        frames = (min(self.game_progress - 1, len(self._building_images[building.sprite]) - 1),
                  *(tick % len(self._building_images[name]) for name in sprite_names[1:]))
        key = building, frames
        if key not in self._building_sprites:
            source = self._building_images[building.sprite][frames[0]]
            grid = self._building_grids.get(building.sprite)
            if grid is None:
                grid = next((entry for entry in self.config['building_grid']
                             if source.get_size() == tuple(entry['canvas'])), None)
            footprint = building_footprint(grid) if grid is not None else None
            if building.grid_aligned and (footprint is None or (bw, bh) != footprint):
                raise ValueError(f'建物のマス数が素材の基礎情報と一致しません: {building.sprite}')
            aligned = footprint is not None and bw * footprint[1] == bh * footprint[0]
            if aligned:
                ratio = bw / footprint[0]
                scale = (self.tile_width * ratio / grid['tile_pixels'][0],
                         self.tile_height * ratio / grid['tile_pixels'][1])
                anchor = pygame.Vector2(grid['front_corner'])
            else:
                factor = max(1, round(self.tile_width * building.width_tiles)) / source.get_width()
                scale = (factor, factor)
                u, v = building.anchor_uv
                anchor = pygame.Vector2(u * source.get_width(), v * source.get_height())
            angle = building.rotation_degrees

            def pose(image, offset):
                center = pygame.Vector2(offset) + pygame.Vector2(image.get_size()) / 2 - anchor
                if building.flip_x:
                    center.x = -center.x
                if building.flip_y:
                    center.y = source.get_height() - 2 * anchor.y - center.y
                if building.flip_x or building.flip_y:
                    image = pygame.transform.flip(image, building.flip_x, building.flip_y)
                center = pygame.Vector2(center.x * scale[0], center.y * scale[1])
                size = tuple(max(1, round(length * factor)) for length, factor in zip(image.get_size(), scale))
                image = pygame.transform.scale(image.convert_alpha(self.screen), size)
                if angle:
                    image = pygame.transform.rotate(image, -angle)
                    center = center.rotate(angle)
                return image, image.get_rect(center=(round(center.x), round(center.y)))

            image, body = pose(source, (0, 0))
            if aligned:
                front_x, front_y = -body.x, -body.y
                base_top = front_y - round(max(bw, bh) * self.tile_height / 2)
                for column in range(body.width):
                    edge = front_y - abs(column - front_x) * self.tile_height / self.tile_width
                    cutoff = max(0, base_top, int(edge // 1) + 1)
                    if cutoff < body.height:
                        pygame.draw.line(image, (0, 0, 0, 0), (column, cutoff), (column, body.height - 1))
            layers = [(image, body)]
            for (sprite, offset), frame in zip(building.decorations, frames[1:]):
                layers.append(pose(self._building_images[sprite][frame], offset))
            bounds = body.unionall([rect for _, rect in layers[1:]])
            combined = pygame.Surface(bounds.size, pygame.SRCALPHA)
            for image, rect in layers:
                combined.blit(image, rect.move(-bounds.x, -bounds.y))
            self._building_sprites[key] = combined, bounds, aligned
            if len(self._building_sprites) > self.textures.cache_size:
                self._building_sprites.popitem(last=False)
        image, rect, aligned = self._building_sprites[key]
        self._building_sprites.move_to_end(key)
        if aligned:
            cx, cy = self.map_to_screen(ox + bw - 0.5, oy + bh - 0.5, dungeon, elevation)
        return image, rect.move(cx, cy), aligned

    def _draw_player_health(self, hp: int, max_hp: int) -> int:
        hud = self.config['hud']
        style = hud['health_bar']
        bar = pygame.Rect(hud['x'], hud['y'], *style['size'])
        pygame.draw.rect(self.screen, style['background'], bar, border_radius=style['radius'])
        filled = bar.copy()
        filled.width = round(bar.width * max(0, min(hp, max_hp)) / max_hp)
        if filled.width:
            pygame.draw.rect(self.screen, style['fill'], filled, border_radius=style['radius'])
        pygame.draw.rect(self.screen, style['border'], bar, width=1, border_radius=style['radius'])
        label = self.small_font.render(f'HP  {hp} / {max_hp}', True, self.colors['hud'])
        self.screen.blit(label, label.get_rect(center=bar.center))
        return bar.height + style['gap']

    def _player_effect_position(self, dungeon: Dungeon, battle: BattleSession | None,
                                position: DrawPosition | None, now_ms: float) -> DrawPosition | None:
        """移動位置に踏み込み・回避・後退・被弾の描画効果を順に反映する。"""
        if battle is not None and position is not None and battle.player.hp > 0:
            action, direction = BattlePlayerSprite.visual_action(battle, battle.player)
            sword = self.config['battle']['player_sprite']['one_handed_sword']
            plant = sword['plant_at'] if sword['enabled'] else 1
            position = self._attack_step.position(position, direction, action, battle.visual_time_ms,
                                                  plant_fraction=plant)
            if battle.evades_in_place:
                progress = self._evade_effect.progress(battle.visual_time_ms, battle.last_evade_at,
                                                       peak_delay_ms=battle.evade_peak_delay_ms)
                position = self._evade_effect.position(position, battle.last_evade_direction, progress)
            elif (backstep := battle.backstep_origin()) is not None and self.move_animation.is_active(now_ms):
                x, y = position
                end_x, end_y = dungeon.player_position
                start_x, start_y = battle.player.move_from
                distance = abs(end_x - start_x) + abs(end_y - start_y)
                remaining = (abs(end_x - x) + abs(end_y - y)) / distance
                position = (x + (backstep[0] - start_x) * remaining,
                                   y + (backstep[1] - start_y) * remaining)
        if battle is not None and position is not None:
            position = self._hit_flash.position(
                position, battle.player.last_hit_direction, battle.visual_time_ms, battle.player.last_hit_at)
        return position

    def draw(self, dungeon: Dungeon, now_ms: int | None = None, *, show_hud: bool = True,
             battle: BattleSession | None = None, battle_key: str | None = None,
             attack_key: str | None = None, step_keys: tuple[str, ...] = (),
             portals: Collection[tuple[int, int]] = (),
             view_center: tuple[float, float] | None = None,
             player_health: tuple[int, int] | None = None, player_gold: int | None = None,
             menu_key: str | None = None, light=None) -> None:
        """lightにLightFieldを渡すと、主人公の周りを残して暗闇を重ねる（HUDには重ねない）。"""
        now_ms = pygame.time.get_ticks() if now_ms is None else now_ms
        self.textures.now_ms = now_ms
        magic = getattr(dungeon, 'magic', None)
        armed = self.player_sprites is not None and (self._armed or battle is not None or self.shield_id is not None
                                                       or (magic is not None and magic.busy))
        if self.player_sprites is not None and not armed:
            if battle is not None and not self.move_animation.is_active(now_ms) and not battle.finished:
                self.player_sprites.face_move(battle.player.direction)
            elif self.move_animation.direction is not None:
                self.player_sprites.face_move(self.move_animation.direction)
            self.player_sprites.update(now_ms, self.move_animation.is_active(now_ms))
        player_position = self.move_animation.position(now_ms) or dungeon.player_position
        self.camera = view_center if view_center is not None else player_position
        stairs = dungeon.stair_blocks
        self.camera_height = (self.move_animation.terrain_height(dungeon, stairs, now_ms)
                              if player_position is not None else 0)
        enemies = {enemy.entity: enemy for enemy in battle.enemies} if battle is not None else {}
        battle_ms = battle.visual_time_ms if battle is not None else 0
        player_position = self._player_effect_position(dungeon, battle, player_position, now_ms)
        self._prepare_fade_mask(dungeon)
        self.screen.fill(self.colors["background"])
        void_surfaces = self.config['void_surfaces']
        void_frames = {style: frames[(now_ms // surface['frame_duration_ms']) % len(frames)]
                       for style, surface in void_surfaces.items() if (frames := surface.get('frames'))}
        terrain, actors, items = dungeon.terrain, dungeon.actors, dungeon.items
        level_stairs = dungeon.level_stairs
        elevations = dungeon.elevations
        floor_kinds = dungeon.floor_kinds
        floor_textures = dungeon.floor_textures
        elevation_textures = dungeon.elevation_textures
        wall_textures = dungeon.wall_textures
        boundary_texture = dungeon.void_wall_texture
        if boundary_texture is None and wall_textures:
            boundary_texture = Counter(wall_textures.values()).most_common(1)[0][0]
        support_depths = dungeon.support_depths
        self.boundary_walls = dungeon.boundary_walls
        self.void_boundary_walls = dungeon.void_boundary_walls
        wall_profiles = self._wall_profiles(terrain, elevations, stairs, dungeon.level_wall_tops)
        wall_ends = self._wall_ends(wall_profiles)
        wall_cap_ends = self._wall_cap_ends(wall_profiles)
        vertical_extent = (self.wall_height + ((max(max(row) for row in elevations)
                           - min(0, min(min(row) for row in elevations))) / 2
                           + max(max(row) for row in support_depths)) * self.tile_height)
        # 奥のマスから描くことで、手前の物体が奥の物体に重なる。
        # 画面サイズから余裕を持った探索範囲を求め、画面外を描かない。
        if self.camera is None:
            bounds = (0, dungeon.width, 0, dungeon.height)
        else:
            radius = (self.screen.get_width() / self.tile_width +
                      self.screen.get_height() / self.tile_height +
                      vertical_extent / self.tile_height)
            px, py = self.camera
            bounds = (max(0, int(px - radius)), min(dungeon.width, int(px + radius) + 1),
                      max(0, int(py - radius)), min(dungeon.height, int(py + radius) + 1))
        visible = self.screen.get_rect().inflate(self.tile_width * 2,
                                                 vertical_extent * 2)
        cells = sorted(((x, y) for y in range(bounds[2], bounds[3])
                        for x in range(bounds[0], bounds[1])
                        if visible.collidepoint(self.map_to_screen(x, y, dungeon))),
                       key=lambda p: sum(p))
        commands = []
        liquids = self._liquid_surfaces(dungeon, elevations, void_frames)
        outline_free = {
            (x + dx, y + dy, -dx, -dy)
            for (x, y), (kind, _, _, covered) in liquids.items() if void_surfaces[kind].get('hide_cliff_outline')
            for dx, dy, edge, _ in self.LIQUID_EDGES if all(index in covered for index in edge)
        }
        building_anchors = {building.anchor_tile for building in dungeon.buildings}
        for building in dungeon.buildings:
            image, rect, aligned = self._building_pose(dungeon, building)
            if rect.colliderect(self.screen.get_rect()):
                ox, oy = building.origin
                width, height = building.size
                if self.contact_shadows.enabled:
                    grid = self._building_grids.get(building.sprite)
                    if grid is None and aligned:
                        source = self._building_images[building.sprite][0]
                        grid = next((entry for entry in self.config['building_grid']
                                     if source.get_size() == tuple(entry['canvas'])), None)
                    ground_height = dungeon.floor_height(*building.anchor_tile)
                    for dx, dy, shadow in self.contact_shadows.patches(building, grid, aligned):
                        x, y = ox + dx, oy + dy
                        if (not dungeon.in_bounds(x, y) or terrain[y][x] != Tile.FLOOR
                                or stairs[y][x] is not None or elevations[y][x] / 2 != ground_height):
                            continue
                        sx, sy = self.map_to_screen(x, y, dungeon, ground_height)
                        if visible.collidepoint(sx, sy):
                            commands.append((x + y + 0.01, 'contact_shadow',
                                             (shadow, (sx - self.tile_width // 2, sy - self.tile_height // 2),
                                              sx, sy, ground_height)))
                depth = ox + oy + width + height - 1 if aligned else sum(building.anchor_tile)
                commands.append((depth - 0.25, "building", (image, rect, building)))
        for obj in dungeon.map_objects:
            image, rect = self._object_pose(dungeon, obj)
            if rect.colliderect(self.screen.get_rect()):
                # 建物・地形より常に手前へ描き、手前のキャラクターの画素を戻す。
                commands.append((float("inf"), "building", (image, rect, obj)))
        if self.map_shadows.enabled and not self.config['surface_debug']['enabled']:
            for building in dungeon.buildings:
                if building.sprite not in self._building_grids:
                    try:
                        self._building_grids[building.sprite] = load_building_grid(BUILDING_ROOT / building.sprite)
                    except (OSError, ValueError):
                        self._building_grids[building.sprite] = None
            for x, y, shadow in self.map_shadows.patches(dungeon, self._building_grids,
                                                          self.config['wall_cap_width_tiles']):
                z = elevations[y][x] / 2
                sx, sy = self.map_to_screen(x, y, dungeon, z)
                if visible.collidepoint(sx, sy):
                    commands.append((x + y + 0.02, 'map_shadow',
                                     (shadow, (sx - self.tile_width // 2, sy - self.tile_height // 2), sx, sy, z)))
        # 階段の絵は左上マスが探索範囲外でも、画像が画面に掛かれば1回だけ描く。
        for y, row in enumerate(level_stairs):
            for x, level_stair in enumerate(row):
                if level_stair is None or level_stair.origin != (x, y) or terrain[y][x] != Tile.FLOOR:
                    continue
                cx, cy = self.map_to_screen(x, y, dungeon, elevations[y][x] / 2)
                if self._level_stair_rect(cx, cy, level_stair).colliderect(self.screen.get_rect()):
                    commands.append((self._level_stair_depth(level_stair), "level_stair", (cx, cy, level_stair)))
        for x, y in cells:
            z = elevations[y][x] / 2
            cx, cy = self.map_to_screen(x, y, dungeon, z)
            overlay = dungeon.surface_overlays.get((x, y))
            if terrain[y][x] == Tile.FLOOR:
                if stairs[y][x] is not None:
                    commands.append((x + y, "stairs", (x, y, stairs[y][x], dungeon)))
                    continue
                edges = self._cliff_edges(terrain, elevations, stairs, x, y, outline_free)
                texture = floor_textures.get((x, y))
                kind, index = ("fixed_floor", texture) if texture is not None else (floor_kinds[y][x], TextureCell(x, y))
                if (side_texture := elevation_textures.get((x, y))) is not None:
                    riser_texture = (("fixed_elevation", side_texture),)
                else:
                    riser_texture = ((kind, index),) if texture is not None or self.config['textures'][kind] else ()
                brightness = dungeon.floor_brightness_by_elevation.get(elevations[y][x], 1)
                commands.append((x+y, "floor", (cx,cy,z>0,(x+y)%2,z,edges,kind,index,brightness)))
                if overlay is not None:
                    commands.append((x + y, "surface_overlay", (cx, cy, overlay)))
                if (x, y) in portals and (x, y) not in building_anchors:
                    commands.append((x + y, "portal", (cx, cy)))
                self._queue_risers(commands, dungeon, stairs, x, y, cx, cy, z, riser_texture)
                for name, top, bottom in self._support_faces(terrain, elevations, support_depths, x, y):
                    sx, sy = self.map_to_screen(x, y, dungeon, top)
                    commands.append((x + y + 0.5, "riser", (sx, sy, name,
                                     round((top - bottom) * self.tile_height), *riser_texture)))
            elif terrain[y][x] == Tile.WALL:
                pygame.draw.polygon(self.screen, self.colors["wall_ground"], self._diamond(cx, cy))
            else:
                reference = dungeon.void_styles.get((x, y))
                style, flip = split_texture_ref(reference) if reference is not None else (None, None)
                color = void_surfaces[style]['color'] if style in void_surfaces else dungeon.void_color
                frame = void_frames.get(style) if style in void_surfaces else reference
                if color is not None or frame is not None:
                    commands.append((x + y, 'void_surface', (cx, cy, color, frame, flip)))
                if overlay is not None:
                    commands.append((x + y, "surface_overlay", (cx, cy, overlay)))
                if frame is not None:
                    side_frame = f'{flip}:{frame}' if flip and style in void_surfaces else frame
                    self._queue_risers(commands, dungeon, stairs, x, y, cx, cy, z,
                                       (("fixed_void", side_frame),))
        if liquids and not self.config['surface_debug']['enabled']:
            self._queue_liquid_drops(dungeon, liquids, cells, commands)
        for x, y in cells:
            z = elevations[y][x] / 2
            cx, cy = self.map_to_screen(x, y, dungeon, z)
            for name, dx, dy in self.wall_faces(terrain, x, y):
                wx, wy = self.map_to_screen(x, y, dungeon)
                heights = wall_profiles[x, y, name]
                texture_support = dungeon.level_wall_tops and stairs[y][x] is None and heights[0] > z
                commands.append((x + y + (dx + dy) / 2, "wall",
                                 (wx, wy, name, dx, dy, heights, wall_ends[x,y,name],
                                  heights, wall_cap_ends[x,y,name],
                                  wall_textures.get((x + dx, y + dy),
                                      boundary_texture if (not dungeon.in_bounds(x + dx, y + dy)
                                      or terrain[y + dy][x + dx] == Tile.VOID)
                                      and boundary_texture is not None else TextureCell(x, y)),
                                  self._wall_raised_end_cache[x,y,name], texture_support)))
            for vertex,first,second in self.wall_corners(terrain,x,y):
                # 各面の共有頂点の標高。階段の斜面でも同じ端点を使う。
                indices = {"north":(0,1),"west":(3,0),"south":(3,2),"east":(2,1)}
                elevation = wall_profiles[x,y,first][indices[first].index(vertex)]
                normal_depth = {"north":-1,"west":-1,"south":1,"east":1}
                depth = x+y+max(normal_depth[first],normal_depth[second])/2
                normals = {'north': (0, -1), 'west': (-1, 0), 'south': (0, 1), 'east': (1, 0)}
                neighbors = [(x + normals[name][0], y + normals[name][1]) for name in (first, second)]
                texture = next((wall_textures[p] for p in neighbors if p in wall_textures),
                               boundary_texture if boundary_texture is not None
                               and any(not dungeon.in_bounds(*p) or terrain[p[1]][p[0]] == Tile.VOID
                                       for p in neighbors) else x + y)
                commands.append((depth,"wall_corner",
                                 (*self.map_to_screen(x,y,dungeon),vertex,first,second,elevation,texture)))
            if items[y][x] is not None:
                commands.append((x + y, "item", (cx, cy, items[y][x])))
            actor = actors[y][x]
            if actor is not None:
                position = (x, y)
                if isinstance(actor, Player):
                    position = player_position or position
                    z = self.camera_height
                elif isinstance(actor, Npc) and (motion := self._npc_motion.get(actor.npc_id)) is not None:
                    position = motion.position(now_ms) or position
                    z = motion.height(now_ms)
                elif (enemy := enemies.get(actor)) is not None:
                    position = battle.enemy_draw_position(enemy)
                    z = dungeon.surface_height(*position)
                    attack_position = self._enemy_sprites.attack_position(position, enemy, battle_ms, battle.retreat_ms)
                    if attack_position is not None:
                        position = attack_position
                    progress = self._evade_effect.progress(battle_ms, enemy.last_evade_at,
                                                           peak_delay_ms=battle.evade_peak_delay_ms)
                    position = self._evade_effect.position(position, enemy.last_evade_direction, progress)
                    position = self._hit_flash.position(position, enemy.last_hit_direction, battle_ms,
                                                        enemy.last_hit_at)
                depth = sum(position)
                cell_x, cell_y = round(position[0]), round(position[1])
                standing = level_stairs[cell_y][cell_x] if dungeon.in_bounds(cell_x, cell_y) else None
                if standing is not None:  # 階段の上の人物は階段の絵より手前に描く
                    depth = self._level_stair_depth(standing) + 0.1
                commands.append((depth, "actor", (actor, *self.map_to_screen(*position, dungeon, z), z, position)))
        if battle is not None:
            for enemy in battle.enemies:
                if enemy.actor_id not in battle.defeated_positions:
                    continue
                position = battle.defeated_positions[enemy.actor_id]
                z = dungeon.surface_height(*position)
                cx, cy = self.map_to_screen(*position, dungeon, z)
                if not visible.collidepoint(cx, cy):
                    continue
                pose = self._enemy_sprites.defeat_pose((cx, cy), enemy, battle_ms)
                if pose is not None:
                    commands.append((sum(position), "defeated_enemy", (enemy.entity, cx, cy, z, pose)))
        if self.config["wall_corner_post"]["enabled"]:
            for x,y,z,depth,fade,left_corner in self._wall_join_posts(wall_profiles):
                cx,cy = self.map_to_screen(x,y,dungeon,z)
                if visible.collidepoint((cx,cy)):
                    neighboring = ((int(x - .5), int(y - .5)), (int(x + .5), int(y - .5)),
                                   (int(x - .5), int(y + .5)), (int(x + .5), int(y + .5)))
                    texture = next((wall_textures[p] for p in neighboring if p in wall_textures),
                                   boundary_texture if boundary_texture is not None
                                   and any(not dungeon.in_bounds(*p) or terrain[p[1]][p[0]] == Tile.VOID
                                           for p in neighboring) else int(x + y))
                    commands.append((depth,"wall_join_post",(cx,cy,z,fade,left_corner,texture)))
        player_snapshot = None
        actor_building_snapshots = []
        player_floor_snapshot = None
        animation = self.move_animation
        valid_step = animation.matches_terrain(dungeon)
        step_face = animation.half_step_face(stairs, now_ms) if valid_step else None
        step_center = None
        if step_face is not None:
            step_cell, _ = step_face
            step_center = self.map_to_screen(*step_cell, dungeon, dungeon.floor_height(*step_cell))
        floor_snapshots = {}
        pillar_style = {'pillar_texture': dungeon.pillar_texture} if dungeon.pillar_texture is not None else {}
        for _, kind, args in sorted(commands, key=self._command_order):
            if kind == "wall":
                self._draw_wall_face(*args)
            elif kind == "wall_corner":
                self._draw_wall_corner(*args, **pillar_style)
            elif kind == "wall_join_post":
                self._draw_wall_join_post(*args, **pillar_style)
            elif kind == "floor":
                self._draw_floor(*args, show_grid=dungeon.show_floor_grid)
                for snapshot in floor_snapshots.get(args[4], ()):
                    self._restore_actor_over_floor(snapshot, *args[:2], cliff_edges=args[5],
                                                   show_grid=dungeon.show_floor_grid)
            elif kind in ('contact_shadow', 'map_shadow'):
                shadow, position, cx, cy, height = args
                self.screen.blit(shadow, position)
                for snapshot in floor_snapshots.get(height, ()):
                    self._restore_actor_over_floor(snapshot, cx, cy, show_grid=dungeon.show_floor_grid)
            elif kind == 'void_surface':
                cx, cy, color, frame, flip = args
                corners = self._diamond(cx, cy)
                if color is not None:
                    pygame.draw.polygon(self.screen, color, corners)
                if frame is not None:
                    self.textures.draw(self.screen, 'fixed_void', frame, corners, flip=flip)
            elif kind == "surface_overlay":
                self._draw_surface_overlay(*args)
            elif kind == "liquid_drop":
                self._draw_liquid_drop(*args)
            elif kind == "riser":
                self._draw_riser(*args)
                if (player_floor_snapshot is not None and step_face is not None
                        and args[:2] == step_center and args[2] == step_face[1]):
                    self._restore_actor_over_riser(player_floor_snapshot, *args[:4])
            elif kind == "stairs":
                self._draw_stair_block(*args)
            elif kind == "level_stair":
                self._draw_level_stair(*args)
            elif kind == "item":
                cx, cy, item = args
                name = item.name
                if item.weapon is not None:
                    weapon = item.weapon
                    key = ('weapon', weapon['id'])
                    if key not in self._item_images:
                        image = OneHandedSwordAction._load_equipment_image(weapon).copy()
                        skill = weapon['skill']
                        if skill is not None:
                            start = min(image.get_width(), weapon['grip'][0] + 1)
                            image.subsurface((start, 0, image.get_width() - start, image.get_height())).fill(
                                (*skill['color'], 255), special_flags=pygame.BLEND_RGB_MULT)
                        target = tuple(max(1, round(value * self._zoom)) for value in self.config['item_size'])
                        size = image.get_rect().fit(pygame.Rect((0, 0), target)).size
                        self._item_images[key] = pygame.transform.smoothscale(image, size)
                    image = self._item_images[key]
                    self.screen.blit(image, image.get_rect(midbottom=(cx, cy)))
                    continue
                photo = self._item_definitions.get(name, {}).get('photo')
                if photo:
                    if name not in self._item_images:
                        path = Path(__file__).resolve().parent.parent / photo
                        image = load_texture_sprite(path, first_frame_only=True)[0]
                        size = tuple(max(1, round(value * self._zoom)) for value in self.config['item_size'])
                        self._item_images[name] = pygame.transform.scale(image, size)
                    image = self._item_images[name]
                    self.screen.blit(image, image.get_rect(midbottom=(cx, cy)))
                else:
                    pygame.draw.polygon(self.screen, self.colors["item"],
                                        [(cx + dx, cy + dy) for dx, dy in self.config["item_points"]])
            elif kind == "defeated_enemy":
                actor, cx, cy, z, pose = args
                self._draw_actor(actor, cx, cy, pose=pose)
                floor_snapshots.setdefault(z, []).append(
                    self._marker_visibility_snapshot(cx, cy, include_shadow=True, pose=pose))
            elif kind == "portal":
                self._draw_village_portal(*args)
            elif kind == "building":
                image, rect, obstacle = args
                foreground = [snapshot for position, snapshot in actor_building_snapshots
                              if rect.colliderect(snapshot[0]) and self._actor_in_front_of_obstacle(obstacle, position)]
                self._draw_building(image, rect, foreground)
            else:
                actor, cx, cy, z, position = args
                if isinstance(actor, Player):
                    pose = self._battle_player_pose(battle, cx, cy, now_ms, magic=magic) if armed else None
                    if battle is not None:
                        progress = self._evade_effect.progress(battle.visual_time_ms, battle.last_evade_at,
                                                               peak_delay_ms=battle.evade_peak_delay_ms)
                        image, image_rect = pose if pose is not None else (None, None)
                        if image is None and self.player_sprites is not None:
                            sprites = self.player_sprites
                            image, image_rect = sprites.images[sprites.direction], sprites.rect(cx, cy)
                        dx, dy = battle.last_evade_direction
                        direction = ((dx - dy) * self.tile_width, (dx + dy) * self.tile_height)
                        if self._evade_effect.uses_sprite:
                            self._evade_effect.draw(self.screen, (cx, cy), progress, sprite=image,
                                                    sprite_rect=image_rect, direction=direction)
                    self._draw_actor(actor, cx, cy, pose=pose)
                    if battle is not None:
                        if not self._evade_effect.uses_sprite:
                            self._evade_effect.draw(self.screen, (cx, cy), progress, direction=direction)
                        if battle.guarding:
                            fx, fy = battle.player.direction
                            self._evade_effect.draw_guard(self.screen, (cx, cy),
                                                          ((fx - fy) * self.tile_width, (fx + fy) * self.tile_height),
                                                          now_ms)
                    player_snapshot = self._player_visibility_snapshot(cx, cy, pose=pose)
                    floor_pose = pose
                    if floor_pose is None and self.player_sprites is not None:
                        sprites = self.player_sprites
                        floor_pose = sprites.images[sprites.direction], sprites.rect(cx, cy)
                    snapshot = self._marker_visibility_snapshot(cx, cy, pose=floor_pose)
                    if snapshot is not None:
                        actor_building_snapshots.append((position, snapshot))
                    player_floor_snapshot = self._marker_visibility_snapshot(cx, cy, include_shadow=True, pose=floor_pose)
                    heights = {z, *(animation.floor_restore_heights(stairs, now_ms) if valid_step else ())}
                    for height in heights:
                        floor_snapshots.setdefault(height, []).append(player_floor_snapshot)
                    if battle is not None:
                        self._hit_flash.draw_sparks(self.screen, (cx, cy), battle_ms, battle.player.last_hit_at)
                    continue
                pose = None
                if (enemy := enemies.get(actor)) is not None:
                    phase = battle.phase(enemy)
                    pose = self._enemy_sprites.battle_pose((cx, cy), enemy, battle_ms)
                    evade_progress = self._evade_effect.progress(battle_ms, enemy.last_evade_at,
                                                                 peak_delay_ms=battle.evade_peak_delay_ms)
                    dx, dy = enemy.last_evade_direction
                    direction = ((dx - dy) * self.tile_width, (dx + dy) * self.tile_height)
                    if self._evade_effect.uses_sprite:
                        self._evade_effect.draw(self.screen, (cx, cy), evade_progress, sprite=pose[0],
                                                sprite_rect=pose[1], direction=direction)
                    self._draw_actor(actor, cx, cy, pose=pose)
                    self._hit_flash.draw_sparks(self.screen, (cx, cy), battle_ms, enemy.last_hit_at)
                    if not self._evade_effect.uses_sprite:
                        self._evade_effect.draw(self.screen, (cx, cy), evade_progress, direction=direction)
                    label = f'{enemy.hp}/{enemy.max_hp}'
                    if evade_progress is not None:
                        label += ' Evade'
                    elif phase >= 0:
                        label += f' {PHASE_KEYS[phase].title()}'
                    text = self._actor_font.render(label, True, self.colors['hud'])
                    image, rect = pose
                    self.screen.blit(text, text.get_rect(midbottom=(cx, rect.top + image.get_bounding_rect().top)))
                else:
                    if isinstance(actor, Enemy):
                        pose = self._enemy_sprites.pose((cx, cy), (1, 0), -1, battle_ms, None,
                                                      enemy_id=actor.enemy_id)
                    elif isinstance(actor, Npc) and (sprites := self._npc_sprites.get(actor.npc_id)) is not None:
                        motion = self._npc_motion.get(actor.npc_id)
                        sprites.update(now_ms, motion is not None and motion.is_active(now_ms))
                        pose = sprites.images[sprites.direction], sprites.rect(cx, cy)
                    self._draw_actor(actor, cx, cy, pose=pose)
                    if isinstance(actor, Npc):
                        snapshot = self._marker_visibility_snapshot(cx, cy, pose=pose)
                        if snapshot is not None:
                            actor_building_snapshots.append((position, snapshot))
                floor_snapshots.setdefault(z, []).append(
                    self._marker_visibility_snapshot(cx, cy, include_shadow=True, pose=pose))
        self._draw_occluded_player(player_snapshot)
        if light is not None:
            self._darkness.draw(self.screen, self.map_to_screen(*self.camera, dungeon, self.camera_height), light)
        if not show_hud:
            return
        if battle is not None:
            player_health = battle.player.hp, battle.player.max_hp
        health_offset = self._draw_player_health(*player_health) if player_health is not None else 0
        keys = self.operate_settings
        key_name = pygame.key.name
        lines = [
            f"Player (x, y): {dungeon.player_position}  Height: {self.camera_height:.2f}",
            f"Move: {key_name(keys.move_up)}, {key_name(keys.move_down)}, "
            f"{key_name(keys.move_left)}, {key_name(keys.move_right)} / "
            f"Quit: {key_name(keys.quit)} / Hold: repeat"
            + (f" / Menu: {menu_key}" if menu_key is not None else ''),
            f"Gold: {player_gold}" if player_gold is not None else "Gold: Item",
            "Up: y-1    Down: y+1    Left: x-1    Right: x+1",
        ]
        if self.config["surface_debug"]["enabled"]:
            lines.append(self.config["surface_debug"]["legend"])
        if portals:
            lines.append("Step onto a doorway or glowing stone to change areas")
        if battle is not None:
            phase = battle.phase(battle.player)
            status = ('Defeated' if battle.player.hp <= 0 else 'Area clear' if battle.finished
                      else PHASE_KEYS[phase].title() if phase >= 0 else 'Ready')
            attack_hint = f'{battle_key}: Attack   ' if battle_key is not None else ''
            if step_keys:
                attack_hint += f'{"/".join(step_keys)}: Guard / Dodge on fast blink   '
                lines.append('Hold Shift + arrow: Turn / Double-tap: Step')
            lines.append(f'{status}   '
                         f'{attack_hint}Counters: {battle.counter_count}')
        for index, line in enumerate(lines):
            font = self.font if index == 0 else self.small_font
            self.screen.blit(font.render(line, True, self.colors["hud"]),
                             (self.config["hud"]["x"], self.config["hud"]["y"] + health_offset +
                              index * self.config["hud"]["line_spacing"]))


class WeaponAction(Protocol):
    """戦闘描画が武器ごとの動作に求めるインターフェース。"""

    @property
    def plant_fraction(self) -> float: ...

    @property
    def swing_variants(self) -> list[dict]: ...

    def draw(self, target: pygame.Surface, position: ScreenPoint, direction: str,
             phase: int, progress: float, opacity: int, *, weak: bool, lowered_sink: int | None,
             strike_duration_ms: float = 0, swing_variant: dict | None = None, show_slash: bool = True,
             evade_tilt: float = 0) -> None: ...

    def draw_walk(self, target: pygame.Surface, origin: ScreenPoint, direction: str, frame_index: int,
                  body: pygame.Surface) -> None: ...


class SwingPatternSelector:
    """振りを一巡させてから次の巡に進む、描画専用の選択器。"""

    def __init__(self, names, mode, rng=None):
        self.names = tuple(names)
        if not self.names or mode not in ('shuffle', 'sequence'):
            raise ValueError('振りパターンと選択方式 shuffle / sequence を指定してください')
        self.mode = mode
        self.rng = rng if rng is not None else Random()
        self._remaining = []
        self._last = None
        self._action = None
        self._action_index = None

    def next_index(self):
        if not self._remaining:
            self._remaining = list(range(len(self.names)))
            if self.mode == 'shuffle':
                self.rng.shuffle(self._remaining)
                if len(self._remaining) > 1 and self._remaining[0] == self._last:
                    self._remaining[0], self._remaining[1] = self._remaining[1], self._remaining[0]
        index = self._remaining.pop(0)
        self._last = index
        return index

    def select_for(self, action):
        if action is not self._action:
            self._action = action
            self._action_index = self.next_index()
        return self._action_index


def weapon_blade_scale(weapon) -> float:
    """装備の描画長さ倍率を検証する。装備なしの従来表示は等倍。"""
    if not isinstance(weapon, dict):
        return 1.0
    scale = weapon['blade_length_scale']
    if type(scale) not in (int, float) or not isfinite(scale) or scale <= 0:
        raise ValueError('blade_length_scaleは有限の正の数値にしてください')
    return scale


# 画面に出す大きさで体を組み立てるとき、ズーム倍率に合わせて拡大するピクセル単位の設定キー。
PIXEL_SETTING_KEYS = frozenset({
    'blade_length_pixels', 'position_offset', 'ready_lean_pixels', 'step_lean_pixels', 'radius_pixels',
    'width_pixels', 'length_pixels', 'crouch_pixels', 'crouch_offset_pixels', 'waist_sink_pixels',
    'guard_waist_sink_pixels', 'stagger_waist_sink_pixels',
})


def scale_pixels(value, factor, key=None):
    """設定中のピクセル単位の値（PIXEL_SETTING_KEYS）だけをfactor倍にした写しを返す。角度・時間・キャンバス座標は変えない。"""
    def scaled(number):
        result = round(number * factor)
        return 1 if number > 0 and result < 1 else result

    if isinstance(value, dict):
        return {name: scale_pixels(item, factor, name) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        if key in PIXEL_SETTING_KEYS and all(type(item) in (int, float) for item in value):
            return [scaled(item) for item in value]
        return [scale_pixels(item, factor) for item in value]
    if key in PIXEL_SETTING_KEYS and type(value) in (int, float):
        return scaled(value)
    return value


class OneHandedSwordAction:
    """片手剣の構え・振り・残心を、体と腕のパーツから描く。"""

    def __init__(self, config: RenderConfig, parts: RenderConfig, canvas: ScreenPoint,
                 size: ScreenPoint, anchor: ScreenPoint, waist_y: int, lowered_sinks: set[int],
                 *, attack_motion: RenderConfig, walk_offsets: RenderConfig, pixel_scale: float = 1) -> None:
        self.config = config
        self._pixel_scale = pixel_scale  # 体を画面に出す大きさで組み立てるときの、基準の大きさに対する倍率
        variants = config['swing_variants']
        if (not isinstance(variants, list) or not variants
                or any(not isinstance(variant, dict) or not isinstance(variant.get('name'), str)
                       or any(not isinstance(variant.get(key), list) or len(variant[key]) != 3
                              or any(type(angle) is not int or not -180 <= angle <= 180 for angle in variant[key])
                              for key in ('sword_offsets_degrees', 'arm_offsets_degrees'))
                       or any(not isinstance(variant.get(key), dict)
                              or set(variant[key]) != set(parts['direction_map'])
                              or any(mode not in ('auto', 'clockwise', 'counterclockwise')
                                     for mode in variant[key].values())
                              for key in ('sword_rotation', 'arm_rotation'))
                       or variant.get('motion') not in ('rotate', 'fixed')
                       or variant.get('effect') not in ('slash', 'thrust', 'glow')
                       for variant in variants)):
            raise ValueError('swing_variantsは名前・3つの補正角・剣と腕の回転方向を指定してください')
        self.swing_variants = variants
        self.swing_selection = config['swing_selection']
        if self.swing_selection not in ('shuffle', 'sequence'):
            raise ValueError('swing_selectionはshuffleまたはsequenceを指定してください')
        self.plant_fraction: float = config['plant_at']
        self._swing_end: float = config['swing_end_at']
        if not 0 < self.plant_fraction < self._swing_end <= 1:
            raise ValueError('剣の振り始めと振り終わりの割合が不正です')

        self._canvas, self._size, self._anchor = canvas, size, anchor
        self._waist_y = waist_y
        self._body_tilt = attack_motion['strike']['tilt_degrees']
        upright = (1, 0, 0)
        ready = (1, config['ready_lean_pixels'], attack_motion['prepare']['crouch_pixels'])
        charge_sink = attack_motion['charge']['crouch_pixels']
        recovery_sink = attack_motion['recovery']['crouch_pixels']
        charge = (1, config['ready_lean_pixels'], charge_sink)
        strike = (config['step_frame'], config['step_lean_pixels'], 0)
        self._poses = (upright, ready, charge, strike, (config['step_frame'], 0, recovery_sink))
        self._lowered_poses = tuple((1, 0, depth) for depth in lowered_sinks)
        directional = config['direction_tuning']
        self._direction_tuning = {
            direction: directional.get(direction, config) for direction in parts['direction_map']
        }
        if any(tuning['sword_layer'] not in ('auto', 'top', 'bottom', 'under_arm')
               for tuning in self._direction_tuning.values()):
            raise ValueError('sword_layerはauto・top・bottom・under_armのいずれかを指定してください')
        self._manual_arm_behind_body: dict[str, bool] = {}
        weapon = config.get('equipment_weapon', 'legacy')
        scale = weapon_blade_scale(weapon)
        self._blade_lengths = {direction: max(1, round(tuning['blade_length_pixels'] * scale))
                               for direction, tuning in self._direction_tuning.items()}
        lengths = set(self._blade_lengths.values())
        self._weapon_equipped = weapon is not None
        self._sword_images = {length: (self._make_sword(config, length) if weapon in ('legacy', None)
                                      else self._load_weapon_image(weapon, length)) for length in lengths}
        shield = config.get('equipment_shield')
        self._shield_image = None
        if shield is not None:
            self._shield_image = self._load_equipment_image(shield)
            if pixel_scale != 1:  # 盾は基準の大きさで描かれた絵なので、体と同じ倍率で拡大する
                self._shield_image = pygame.transform.scale(self._shield_image, tuple(
                    max(1, round(v * pixel_scale)) for v in self._shield_image.get_size()))
                shield = {**shield, 'grip': [round(v * pixel_scale) for v in shield['grip']]}
            anchors = shield['hand_anchors']
            if (not isinstance(anchors, dict) or set(anchors) != set(parts['direction_map'])
                    or any(not isinstance(point, list) or len(point) != 2
                           or any(type(value) is not int for value in point) for point in anchors.values())):
                raise ValueError('盾のhand_anchorsは全方向の座標を指定してください')
            self._shield_anchors = {direction: self._attachment_point(point)
                                    for direction, point in anchors.items()}
            views = shield['perspective']
            if not isinstance(views, dict) or set(views) != set(parts['direction_map']):
                raise ValueError('盾のperspectiveは全方向を指定してください')
            self._shield_views = {direction: self._make_shield_view(self._shield_image, shield['grip'], view)
                                  for direction, view in views.items()}
        slash = config['slash_effect']
        self._slash_effect = SlashEffect(slash) if slash['enabled'] else None
        thrust = config['thrust_effect']
        self._thrust_effect = ThrustEffect(thrust) if thrust['enabled'] else None
        glow = config['tip_glow']
        self._tip_glow = TipGlowEffect(glow) if glow['enabled'] else None
        self._walk_grips = self._load_walk_grips(parts, walk_offsets)
        self._walk_shield_offsets = {}
        for direction, default_source in parts['direction_map'].items():
            source = parts['walk_flip_sources'].get(direction, default_source)
            self._walk_shield_offsets[direction] = [
                self._attachment_point((0, walk_offsets.get(folder, {}).get(number, 0))).y
                for folder, number in (frame.rsplit('/', 1) for frame in parts['frames']['walk'][source])
            ]
        radius = (max(size) + max(image.get_width() for image in self._sword_images.values())
                  + max(config['thrust_effect']['length_pixels'], config['thrust_effect']['width_pixels'],
                        config['tip_glow']['radius_pixels'] * 2))
        self._tilt_surface = pygame.Surface((2 * radius, 2 * radius), pygame.SRCALPHA)
        self._bodies, self._arms = self._load_poses(parts)
        self._walk_arms = self._load_walk_arms(parts, walk_offsets)

    def _load_walk_arms(self, parts: RenderConfig, offsets: RenderConfig) -> dict[str, list[pygame.Surface]]:
        """sword_layerがunder_armの向きだけ、歩行コマの武器を持つ腕を単独の画像にする（剣の上へ重ねる）。"""
        arms = {}
        for direction, default_source in parts['direction_map'].items():
            if (self._direction_tuning[direction]['sword_layer'] != 'under_arm'
                    or self._manual_arm_behind_body.get(direction, False)):
                continue  # 腕が体の後ろにある向きは、剣を体の後ろへ置く（bottomと同じ）
            flipped = direction in parts['walk_flip_sources']
            source = parts['walk_flip_sources'].get(direction, default_source)
            arm_part = self._manual_arm_part(direction, flipped)
            if arm_part is None:
                arm_part = self.config['arm_part_overrides'].get(direction, self.config['arm_part'])
            frames = []
            for frame in parts['frames']['walk'][source]:
                image = PlayerSprites._compose_layered_frame(parts, frame, self._canvas, draw_order=(arm_part,),
                                                             walk_offsets=offsets)
                image = pygame.transform.scale(image, self._size)
                frames.append(pygame.transform.flip(image, True, False) if flipped else image)
            arms[direction] = frames
        return arms

    def _load_walk_grips(self, parts: RenderConfig, offsets: RenderConfig
                         ) -> dict[str, list[tuple[pygame.Vector2, float]]]:
        """歩行コマの手元を上下動・左右反転込みで表示座標に換算する。"""
        walk = self.config['walk']
        flip_sources = parts['walk_flip_sources']
        grips = {}
        for direction, default_source in parts['direction_map'].items():
            flipped = direction in flip_sources
            source = flip_sources.get(direction, default_source)
            angle = self._direction_tuning[direction]['walk']['angle_degrees']
            grips[direction] = []
            for frame in parts['frames']['walk'][source]:
                folder, number = frame.rsplit('/', 1)
                mirror_angle = flipped != (folder in walk['mirror_angle_folders'])
                blade_angle = 180 - angle if mirror_angle else angle
                x, y = walk['hand_anchors'][folder][number]
                manual_part = self._manual_arm_part(direction, flipped)
                if manual_part is not None:
                    x, y = self.config['manual_hand_anchors'][folder][manual_part]['hand']
                y += offsets.get(folder, {}).get(number, 0)
                point = self._attachment_point((x, y))
                if flipped:
                    point.x = self._size[0] - 1 - point.x
                grips[direction].append((point, blade_angle))
        return grips

    def draw_walk(self, target: pygame.Surface, origin: ScreenPoint, direction: str, frame_index: int,
                  body: pygame.Surface) -> None:
        grip, angle = self._walk_grips[direction][frame_index]
        grip = pygame.Vector2(origin) + grip
        shield_offset = self._walk_shield_offsets[direction][frame_index]
        shield_on_top = direction in self.config['shield_top_directions']
        if not shield_on_top:
            self._draw_shield(target, origin, direction, 255, sink=shield_offset)
        layer = self._direction_tuning[direction]['sword_layer']
        under_arm = layer == 'under_arm' and direction in self._walk_arms
        if layer == 'bottom' or (layer == 'under_arm' and not under_arm):
            self._draw_sword(target, grip, direction, angle, 255)
            target.blit(body, origin)
        elif under_arm:  # 体 → 剣 → 腕（手）の順。手が柄に重なって握って見える
            target.blit(body, origin)
            self._draw_sword(target, grip, direction, angle, 255)
            target.blit(self._walk_arms[direction][frame_index], origin)
        else:
            target.blit(body, origin)
            self._draw_sword(target, grip, direction, angle, 255)
        if shield_on_top:
            self._draw_shield(target, origin, direction, 255, sink=shield_offset)

    def _manual_arm_part(self, direction: str, flipped: bool) -> str | None:
        """画面から見た持ち手を、反転前の素材の腕へ変換する。"""
        hand = self._direction_tuning[direction]['weapon_hand']
        if hand == 'auto':
            return None
        if hand not in ('left', 'right'):
            raise ValueError('weapon_handはauto・left・rightのいずれかを指定してください')
        return 'left_arm' if (hand == 'left') != flipped else 'right_arm'

    def draw(self, target: pygame.Surface, position: ScreenPoint, direction: str,
             phase: int, progress: float, opacity: int, *, weak: bool, lowered_sink: int | None,
             strike_duration_ms: float = 0, swing_variant: dict | None = None, show_slash: bool = True,
             magic_pose: dict | None = None, magic_glow_elapsed: float | None = None,
             evade_tilt: float = 0) -> None:
        pose_phase = phase
        swing_progress = progress
        if phase == 2:
            if progress < self.plant_fraction:
                pose_phase = -1
            swing_progress = max(0, min(1, (progress - self.plant_fraction)
                                        / (self._swing_end - self.plant_fraction)))
        if lowered_sink is not None:
            frame, lean, sink = (1, 0, lowered_sink)
        else:
            frame, lean, sink = self._poses[pose_phase + 1]
        pose = direction, frame, lean, sink, False
        image = self._bodies[pose]

        tilt = self._body_tilt.get(direction, 0) if phase in (2, 3) and lowered_sink is None else 0
        tilt += evade_tilt
        if magic_pose is not None:
            tilt += magic_pose['tilt_offset_degrees']
        destination = self._tilt_surface if tilt else target
        foot_x, foot_y = position
        if tilt:
            destination.fill((0, 0, 0, 0))
            foot_x, foot_y = destination.get_rect().center
        ax, ay = self._anchor
        origin = foot_x - ax, foot_y - ay
        if opacity != 255:
            image = image.copy()
            image.set_alpha(opacity)
        sword_behind_body = self._manual_arm_behind_body.get(direction, direction in self.config['arm_behind_body'])
        arm_behind_body = sword_behind_body
        arm, shoulder, grip, angle = self._weapon_pose(origin, pose, phase, swing_progress, opacity, weak=weak,
                                                        swing_variant=swing_variant)
        if magic_pose is not None:
            sign = -1 if direction in self.config['left_facing'] else 1
            arm_offset = sign * magic_pose['arm_offset_degrees']
            if arm is not None and arm_offset:
                arm = pygame.transform.rotate(arm, -arm_offset)
                grip = pygame.Vector2(shoulder) + (grip - pygame.Vector2(shoulder)).rotate(arm_offset)
            angle += sign * magic_pose['sword_offset_degrees']
            extra_sink = round(magic_pose['crouch_offset_pixels'] * self._pixel_scale)
            if extra_sink:
                image = WaistSinkEffect.apply(image, self._waist_y, self._anchor[1], extra_sink)
                shoulder = (shoulder[0], shoulder[1] + extra_sink)
                grip.y += extra_sink
                sink += extra_sink
        sword_layer = self._direction_tuning[direction]['sword_layer']
        shield_on_top = direction in self.config['shield_top_directions']
        if not shield_on_top:
            self._draw_shield(destination, origin, direction, opacity, sink=sink)
        if sword_layer == 'bottom':
            self._draw_sword(destination, grip, direction, angle, opacity)
        # under_arm: 体より前、腕（手）の画像より後ろ。手が柄に重なって握って見える。
        if sword_layer == 'under_arm' and arm_behind_body:
            self._draw_sword(destination, grip, direction, angle, opacity)
        if arm is not None and arm_behind_body:
            destination.blit(arm, arm.get_rect(center=shoulder))
        if sword_layer == 'auto' and sword_behind_body:
            self._draw_sword(destination, grip, direction, angle, opacity)
        padding = (image.get_width() - self._size[0]) // 2
        destination.blit(image, (origin[0] - padding, origin[1]))
        if sword_layer == 'under_arm' and not arm_behind_body:
            self._draw_sword(destination, grip, direction, angle, opacity)
        if arm is not None and not arm_behind_body:
            destination.blit(arm, arm.get_rect(center=shoulder))
        if sword_layer == 'top' or (sword_layer == 'auto' and not sword_behind_body):
            self._draw_sword(destination, grip, direction, angle, opacity)
        if shield_on_top:
            self._draw_shield(destination, origin, direction, opacity, sink=sink)
        effect_type = swing_variant['effect'] if swing_variant is not None else 'slash'
        glow_elapsed = magic_glow_elapsed
        if glow_elapsed is None and show_slash and effect_type == 'glow' and phase == 2 and strike_duration_ms > 0:
            glow_elapsed = progress * strike_duration_ms
        if self._tip_glow is not None and self._weapon_equipped and glow_elapsed is not None and phase in (2, 3):
            unit = pygame.Vector2(cos(radians(angle)), sin(radians(angle)))
            tip = grip + pygame.Vector2(self._direction_tuning[direction]['position_offset']) + unit * self._blade_lengths[direction]
            self._tip_glow.draw(destination, tip, glow_elapsed)
        if (show_slash and effect_type == 'thrust' and self._thrust_effect is not None
                and self._weapon_equipped and phase == 2 and strike_duration_ms > 0):
            tuning = self._direction_tuning[direction]
            unit = pygame.Vector2(cos(radians(angle)), sin(radians(angle)))
            tip = grip + pygame.Vector2(tuning['position_offset']) + unit * self._blade_lengths[direction]
            self._thrust_effect.draw(destination, tip, angle, progress * strike_duration_ms)
        if (show_slash and effect_type == 'slash' and self._slash_effect is not None
                and phase == 2 and strike_duration_ms > 0):
            elapsed = (progress - self.plant_fraction) * strike_duration_ms
            swing_ms = (self._swing_end - self.plant_fraction) * strike_duration_ms
            end = min(swing_ms, elapsed)
            start = max(0, elapsed - self._slash_effect.config['duration_ms'])
            if end > start:
                offsets = self._direction_tuning[direction]['position_offset']
                poses = []
                for index in range(13):
                    sample = (start + (end - start) * index / 12) / swing_ms
                    _, _, point, blade_angle = self._weapon_pose(origin, pose, phase, sample, opacity,
                                                                 weak=weak, swing_variant=swing_variant,
                                                                 geometry_only=True)
                    poses.append((point + pygame.Vector2(offsets), blade_angle))
                fade = min(1.0, (swing_ms + self._slash_effect.config['duration_ms'] - elapsed)
                           / self._slash_effect.config['duration_ms'])
                self._slash_effect.draw(destination, poses, fade=fade)
        if tilt:
            tilted = pygame.transform.rotate(destination, -tilt)
            target.blit(tilted, tilted.get_rect(center=position))

    def _load_poses(self, parts: RenderConfig) -> tuple[dict[PoseKey, pygame.Surface], dict[PoseKey, WeaponArm]]:
        """構えと踏み込みの歩行コマを胴体と武器を持つ腕に分ける。"""
        config = self.config
        bodies: dict[PoseKey, pygame.Surface] = {}
        arms: dict[PoseKey, WeaponArm] = {}

        @cache
        def compose(frame: str, layers: tuple[str, ...], flipped: bool,
                    arm_rotation: tuple[str, ScreenPoint, float] | None = None,
                    leg_frame: str | None = None, leg_offset_y: int = 0) -> pygame.Surface:
            image = PlayerSprites._compose_layered_frame(
                parts, frame, self._canvas, draw_order=layers, arm_rotation=arm_rotation,
                leg_frame=leg_frame, leg_offset_y=leg_offset_y,
            )
            image = pygame.transform.scale(image, self._size)
            return pygame.transform.flip(image, True, False) if flipped else image

        radius = max(self._size)

        for direction, source in parts['direction_map'].items():
            flipped = direction in parts['walk_flip_sources']
            source = parts['walk_flip_sources'].get(direction, source)
            arm_part = config['arm_part_overrides'].get(direction, config['arm_part'])
            facing = direction if direction in config['shoulder_anchors'] else source
            shoulder = self._attachment_point(config['shoulder_anchors'][facing])
            hand = self._attachment_point(config['hand_anchors'][facing])
            free_arm = config['free_arm_rotation'].get(direction)
            manual_part = self._manual_arm_part(direction, flipped)
            if manual_part is not None:
                arm_part = manual_part
                folder = parts['frames']['walk'][source][0].split('/')[0]
                anchors = config['manual_hand_anchors'][folder][arm_part]
                shoulder = self._attachment_point(anchors['shoulder'])
                hand = self._attachment_point(anchors['hand'])
                if flipped:
                    shoulder.x = self._size[0] - 1 - shoulder.x
                    hand.x = self._size[0] - 1 - hand.x
                order = parts['draw_order_by_folder'][folder]
                self._manual_arm_behind_body[direction] = order.index(arm_part) < order.index('body')
            for number, lean, sink in dict.fromkeys((*self._poses, *self._lowered_poses)):
                walk_frames = parts['frames']['walk'][source]
                folder = walk_frames[0].rsplit('/', 1)[0]
                frame = walk_frames[number - 1] if number <= len(walk_frames) else f'{folder}/{number:02}'
                draw_order = parts['draw_order_by_folder'].get(folder, parts['draw_order'])
                body_order = tuple(part for part in draw_order if part != arm_part)
                rotation = None
                if lean and free_arm is not None:
                    rotation = (free_arm['part'], tuple(free_arm['shoulder']), free_arm['degrees'])
                legs = config['attack_leg_frames'].get(direction) if number == config['step_frame'] else None
                body = compose(frame, body_order, flipped, rotation,
                               legs['frame'] if legs else None, legs['offset_y'] if legs else 0)
                arm = None
                if arm_part is not None:
                    arm_number = config['arm_frame_overrides'].get(direction, number)
                    if arm_number > len(walk_frames):
                        arm_number = 2
                    arm_frame = walk_frames[arm_number - 1]
                    arm_image = compose(arm_frame, (arm_part,), flipped)
                    if manual_part is not None and not arm_image.get_bounding_rect():
                        arm_image = compose(parts['frames']['walk'][source][0], (arm_part,), flipped)
                    arm = pygame.Surface((2 * radius, 2 * radius), pygame.SRCALPHA)
                    arm.blit(arm_image, (radius - shoulder.x, radius - shoulder.y))
                body_shoulder = shoulder
                if lean and direction not in config['body_lean_excluded_directions']:
                    body, body_shoulder = self._lean_body(body, shoulder, direction, lean)
                if sink:
                    body = WaistSinkEffect.apply(body, self._waist_y, self._anchor[1], sink)
                    body_shoulder = body_shoulder + (0, sink)
                bodies[direction, number, lean, sink, False] = body
                arms[direction, number, lean, sink, False] = (arm, body_shoulder, hand - shoulder)
        return bodies, arms

    def _lean_body(self, body: pygame.Surface, shoulder: pygame.Vector2, direction: str,
                             distance: int) -> tuple[pygame.Surface, pygame.Vector2]:
        """腰より上を前方にずらし、肩にも同じずれを適用する。"""
        config = self.config
        width, height = body.get_size()
        pivot = self._waist_y
        if direction in config['left_facing']:
            distance = -distance
        padding = abs(distance)
        leaned = pygame.Surface((width + 2 * padding, height), pygame.SRCALPHA)
        leaned.blit(body, (padding, pivot), (0, pivot, width, height - pivot))
        for row in range(pivot):
            offset = round(distance * (pivot - row) / pivot)
            leaned.blit(body, (padding + offset, row), (0, row, width, 1))
        shoulder_offset = round(distance * max(0, pivot - shoulder.y) / pivot)
        return leaned, shoulder + (shoulder_offset, 0)

    def _attachment_point(self, point: ScreenPoint) -> pygame.Vector2:
        return pygame.Vector2(tuple(round(anchor * target / source) for anchor, target, source in
                                    zip(point, self._size, self._canvas)))

    @staticmethod
    def _load_equipment_image(item):
        path = Path(__file__).resolve().parents[1] / item['image']
        if not path.is_file():
            raise ValueError(f'装備画像が見つかりません: {path}')
        image = pygame.image.load(str(path))
        grip = item['grip']
        if (not isinstance(grip, list) or len(grip) != 2 or any(type(v) is not int for v in grip)
                or not 0 <= grip[0] < image.get_width() or not 0 <= grip[1] < image.get_height()):
            raise ValueError(f'装備画像の持ち手が不正です: {path}')
        return image

    @classmethod
    def _load_weapon_image(cls, item, length):
        image = cls._load_equipment_image(item)
        skill = item.get('skill')
        if skill is not None:
            # 持ち手より先だけを着色し、透明度と刃の明暗を保つ。
            image = image.copy()
            start = min(image.get_width(), item['grip'][0] + 1)
            blade = image.subsurface((start, 0, image.get_width() - start, image.get_height()))
            blade.fill((*skill['color'], 255), special_flags=pygame.BLEND_RGB_MULT)
        source_length = item['image_blade_length']
        if type(source_length) is not int or source_length <= 0:
            raise ValueError('image_blade_lengthは正の整数にしてください')
        scale = length / source_length
        size = tuple(max(1, round(v * scale)) for v in image.get_size())
        # 高解像度で描いた画像は、縮小時に平均して滑らかにする。拡大はドットのまま。
        image = pygame.transform.smoothscale(image, size) if scale < 1 else pygame.transform.scale(image, size)
        grip = tuple(round(v * scale) for v in item['grip'])
        radius = max(grip[0], grip[1], size[0] - grip[0], size[1] - grip[1]) + 1
        result = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
        result.blit(image, (radius - grip[0], radius - grip[1]))
        return result

    # 盾perspectiveの許容範囲: 0 < width_scale <= 1、|shear| <= 1（1pxの高さあたり最大1pxの横ずれ）。
    SHIELD_MAX_ABS_SHEAR = 1.0

    @staticmethod
    def _make_shield_view(image, grip, view):
        """盾の遠近変換後に持ち手を軸として回転し、持ち手座標とともに返す。"""
        scale, shear, mirror = view['width_scale'], view['shear'], view['mirror']
        rotation = view['rotation_degrees']
        limit = OneHandedSwordAction.SHIELD_MAX_ABS_SHEAR
        if (not isinstance(scale, (int, float)) or isinstance(scale, bool)
                or not isfinite(scale) or not 0 < scale <= 1
                or not isinstance(shear, (int, float)) or isinstance(shear, bool)
                or not isfinite(shear) or not -limit <= shear <= limit
                or type(mirror) is not bool
                or not isinstance(rotation, (int, float)) or isinstance(rotation, bool)
                or not isfinite(rotation) or not -180 <= rotation <= 180):
            raise ValueError(f'盾のperspectiveはwidth_scale(有限・0より大きく1以下)・'
                             f'shear(有限・絶対値{limit}以下)・mirror(真偽値)・'
                             'rotation_degrees(有限・-180〜180)を指定してください')
        width, height = image.get_size()
        new_width = max(1, round(width * scale))
        scaled = pygame.transform.scale(image, (new_width, height))
        grip_x = min(new_width - 1, round(grip[0] * scale))
        grip_y = grip[1]
        shifts = [round(shear * (row - grip_y)) for row in range(height)]
        left = -min(0, min(shifts))
        result = pygame.Surface((new_width + left + max(0, max(shifts)), height), pygame.SRCALPHA)
        for row, shift in enumerate(shifts):
            result.blit(scaled, (left + shift, row), (0, row, new_width, 1))
        grip_x += left
        if mirror:
            result = pygame.transform.flip(result, True, False)
            grip_x = result.get_width() - 1 - grip_x
        if rotation:
            radius = ceil(hypot(max(grip_x, result.get_width() - 1 - grip_x),
                                max(grip_y, result.get_height() - 1 - grip_y))) + 1
            centered = pygame.Surface((radius * 2 + 1, radius * 2 + 1), pygame.SRCALPHA)
            centered.blit(result, (radius - grip_x, radius - grip_y))
            result = pygame.transform.rotate(centered, -rotation)
            grip_x, grip_y = result.get_width() // 2, result.get_height() // 2
        return result, (grip_x, grip_y)

    def _draw_shield(self, target, origin, direction, opacity, *, sink=0):
        if self._shield_image is None:
            return
        image, grip = self._shield_views[direction]
        anchor = self._shield_anchors[direction]
        point = (round(origin[0] + anchor.x), round(origin[1] + anchor.y + sink))
        if opacity != 255:
            image = image.copy()
            image.set_alpha(opacity)
        target.blit(image, (point[0] - grip[0], point[1] - grip[1]))

    @staticmethod
    def _make_sword(config: RenderConfig, length: int) -> pygame.Surface:
        """手元を画像の中心に置いた近接武器の試作用画像を作る。"""
        center = length + 6
        image = pygame.Surface((center * 2, center * 2), pygame.SRCALPHA)
        x = y = center
        blade = [(x + 4, y - 2), (x + length - 3, y - 2),
                 (x + length, y), (x + length - 3, y + 2), (x + 4, y + 2)]
        pygame.draw.polygon(image, config['blade_color'], blade)
        pygame.draw.lines(image, config['edge_color'], False, blade[:3])
        pygame.draw.line(image, config['handle_color'], (x - 4, y), (x + 3, y), 3)
        pygame.draw.line(image, config['guard_color'], (x + 3, y - 3), (x + 3, y + 3), 2)
        return image

    def _weapon_pose(self, origin: ScreenPoint, pose: PoseKey, phase: int, progress: float,
                     opacity: int, *, weak: bool, swing_variant: dict | None = None, geometry_only: bool = False
                     ) -> tuple[pygame.Surface | None, ScreenPoint, pygame.Vector2, float]:
        """腕を肩の周りに回し、描画位置と回転後の剣の手元を返す。"""
        direction = pose[0]
        angle, arm_angle = self._weapon_angles(self.config, direction, phase, progress, weak=weak,
                                               swing_variant=swing_variant)
        arm, shoulder, grip = self._arms[pose]
        shoulder = pygame.Vector2(origin) + shoulder
        if arm is not None:
            if not geometry_only:
                arm = pygame.transform.rotate(arm, -arm_angle)
                arm.set_alpha(opacity)
            grip = grip.rotate(arm_angle)
        return arm, (round(shoulder.x), round(shoulder.y)), shoulder + grip, angle

    @staticmethod
    def _weapon_angles(config: RenderConfig, direction: str, phase: int, progress: float, *, weak: bool,
                       swing_variant: dict | None = None) -> tuple[float, float]:
        """腕と剣の画面上の角度を、プレビューと本編で共通計算する。"""
        tuning = config['direction_tuning'].get(direction, config)
        use_weak_pose = weak or phase == 2
        attack = tuning['weak_swing'] if use_weak_pose else tuning
        resting, raised, lowered = tuning['angles_degrees']
        arm_resting, arm_raised, arm_lowered = tuning['arm_angles_degrees']
        if use_weak_pose:
            raised, lowered = attack['angles_degrees']
            arm_raised, arm_lowered = attack['arm_angles_degrees']
        angle = resting
        arm_angle = arm_resting
        if phase in (0, 1):
            angle = attack['charge_angle_degrees'] if phase == 1 else raised
            arm_angle = arm_raised
        elif phase == 2:
            angle = attack['strike_angle_degrees']
            arm_angle = arm_raised
            if config['animate_swing']:
                angle = OneHandedSwordAction._swing_angle(raised, attack['strike_angle_degrees'], lowered, progress)
                arm_angle += (arm_lowered - arm_raised) * progress
        elif phase == 3:
            angle = lowered
            arm_angle = arm_lowered
        reach_angle = config['forward_arm_angles_degrees'].get(direction)
        if phase >= 0 and reach_angle is not None:
            arm_angle += (reach_angle - arm_angle) * config['forward_arm_blend']
        if phase == 1:
            arm_angle += attack['charge_arm_offset_degrees']
        if direction in config['left_facing']:
            angle = 180 - angle
            arm_angle = -arm_angle
        if phase in (2, 3):
            drawn_angles = attack['drawn_arm_angles_degrees']
            arm_angle = (OneHandedSwordAction._swing_angle(*drawn_angles, progress)
                         if phase == 2 and config['animate_swing'] else drawn_angles[phase - 1])
        if phase == 2 and config['animate_swing'] and swing_variant is not None:
            # 基準角と補正角を別々に補間すると、合計が設定した姿勢とは逆回りになる。
            # まず3姿勢それぞれの実角度を求め、その角度同士を補間する。
            sign = -1 if direction in config['left_facing'] else 1
            sword_stages = []
            arm_stages = []
            for stage in range(3):
                base_sword = OneHandedSwordAction._swing_angle(raised, attack['strike_angle_degrees'], lowered,
                                                              stage / 2)
                base_arm = OneHandedSwordAction._swing_angle(*attack['drawn_arm_angles_degrees'], stage / 2)
                if sign == -1:
                    base_sword = 180 - base_sword
                sword_stages.append(base_sword + sign * swing_variant['sword_offsets_degrees'][stage])
                arm_stages.append(base_arm + sign * swing_variant['arm_offsets_degrees'][stage])
            if swing_variant['motion'] == 'fixed':
                return sword_stages[0], arm_stages[0]
            angle = OneHandedSwordAction._swing_angle(*sword_stages, progress,
                                                     rotation=swing_variant['sword_rotation'][direction])
            arm_angle = OneHandedSwordAction._swing_angle(*arm_stages, progress,
                                                         rotation=swing_variant['arm_rotation'][direction])
        return angle, arm_angle

    @staticmethod
    def _swing_angle(charge: float, strike: float, recovery: float, progress: float, *,
                     rotation: str = 'auto') -> float:
        """3姿勢を順番に通り、指定した画面上の回転方向で補間する。"""
        start, end, fraction = ((charge, strike, progress * 2) if progress < 0.5
                                else (strike, recovery, progress * 2 - 1))
        if rotation == 'clockwise':
            delta = (end - start) % 360
        elif rotation == 'counterclockwise':
            delta = -((start - end) % 360)
        elif rotation == 'auto':
            delta = (end - start + 180) % 360 - 180
        else:
            raise ValueError('回転方向はauto・clockwise・counterclockwiseから選んでください')
        return start + delta * fraction

    def _draw_sword(self, target: pygame.Surface, grip: pygame.Vector2, direction: str,
                    angle: float, opacity: int) -> None:
        if not self._weapon_equipped:
            return
        offset = self._direction_tuning[direction]['position_offset']
        pivot = tuple(round(v + delta) for v, delta in zip(grip, offset))
        length = self._blade_lengths[direction]
        sword = pygame.transform.rotate(self._sword_images[length], -angle)
        sword.set_alpha(opacity)
        target.blit(sword, sword.get_rect(center=pivot))

class BattlePlayerSprite:
    """戦闘デモとダンジョンで同じ主人公の戦闘ポーズを描く。"""

    def __init__(self, settings, player, parts, sword, hit_flash, evade_effect, *, swing_selector=None, zoom=1):
        """zoomが1でなければ、体・武器・盾を画面に出す大きさで直接組み立てる（引き伸ばさない）。"""
        self.config = settings['battle']
        self._attack_tap_ms = load_settings('operate.yml')['battle']['attack_tap_ms']
        self._swing_random = Random()  # 描画専用。戦闘の乱数列を変更しない。
        self._swing_variant = None
        self._swing_selector = None
        self._hit_flash = hit_flash
        self._evade_effect = evade_effect
        sprite = settings['player_sprite']
        combat_sprite = self.config['player_sprite']
        units = gcd(*sprite['display_size'])
        scaled_units = max(1, round(units * zoom))
        self.pixel_scale = scaled_units / units  # 実際の体の拡大率（表示サイズは整数に丸めるため、zoomと少し違う）
        if self.pixel_scale != 1:
            sprite = {**sprite, 'display_size': [length // units * scaled_units for length in sprite['display_size']]}
            sword = scale_pixels(sword, self.pixel_scale)
            player = {**player, 'attack': scale_pixels(player['attack'], self.pixel_scale)}
        self._player_walk = PlayerSprites(
            sprite, parts, self.config['player'], settings['player_occlusion']['alpha'],
            player=player, mode='battle',
        )
        canvas = tuple(parts['canvas'])
        size = self._player_walk.images[self._player_walk.direction].get_size()
        self.anchor = self._player_walk.anchor
        max_length = max((sword['blade_length_pixels'], *(
            tuning['blade_length_pixels'] for tuning in sword['direction_tuning'].values()
        )))
        max_length = max(1, round(max_length * max(weapon_blade_scale(sword.get('equipment_weapon')),
                                                   weapon_blade_scale(sword.get('equipment_staff')))))
        radius = (max(size) + max_length * 3
                  + max(sword['thrust_effect']['length_pixels'], sword['thrust_effect']['width_pixels'],
                        sword['tip_glow']['radius_pixels'] * 2))
        self.surface = pygame.Surface((2 * radius, 2 * radius), pygame.SRCALPHA)
        scaled_sink = lambda pixels: scale_pixels(pixels, self.pixel_scale, "waist_sink_pixels")
        self._evade_sink = scaled_sink(self.config['evade_effect']['waist_sink_pixels'])
        self._guard_sink = scaled_sink(self.config['evade_effect']['guard_waist_sink_pixels'])
        self._hit_sink = scaled_sink(self._hit_flash.waist_sink_pixels)
        self._stagger_sink = scaled_sink(self._hit_flash.stagger_waist_sink_pixels)
        lowered_sinks = {self._evade_sink, self._guard_sink, self._hit_sink, self._stagger_sink}
        waist_y = round(sword['lean_waist_y'] * size[1] / canvas[1])
        self.weapon_action: WeaponAction | None = None
        self._magic_action = None
        self._magic_weapon_action = None
        if sword['enabled']:
            weapon = sword.get('equipment_weapon')
            weapon_type_id = None
            if isinstance(weapon, dict):
                weapon_type_id = weapon['weapon_type']
                actions = load_settings('weapon_actions.yml')[weapon_type_id]
                self._magic_action = actions['magic']
                attack = actions['attack']
                sword = {**sword, 'swing_variants': attack['swing_variants'],
                         'swing_selection': attack['swing_selection']}
            self.weapon_action = OneHandedSwordAction(
                sword, parts, canvas, size, self.anchor, waist_y, lowered_sinks,
                attack_motion=player['attack'], walk_offsets=player['walk']['breathing']['offsets_y'],
                pixel_scale=self.pixel_scale,
            )
            names = tuple(variant['name'] for variant in self.weapon_action.swing_variants)
            mode = self.weapon_action.swing_selection
            self._swing_selector = (swing_selector if swing_selector is not None
                                    and swing_selector.names == names and swing_selector.mode == mode
                                    and getattr(swing_selector, 'weapon_type_id', None) == weapon_type_id
                                    else SwingPatternSelector(names, mode, self._swing_random))
            self._swing_selector.weapon_type_id = weapon_type_id
            staff = sword.get('equipment_staff')
            if staff is not None:
                staff_actions = load_settings('weapon_actions.yml')[staff['weapon_type']]
                self._magic_action = staff_actions['magic']
                magic_sword = {**sword, 'equipment_weapon': staff,
                               'swing_variants': staff_actions['attack']['swing_variants'],
                               'swing_selection': staff_actions['attack']['swing_selection']}
            else:
                self._magic_action = None
                magic_sword = {**sword, 'equipment_weapon': None}
            self._magic_weapon_action = OneHandedSwordAction(
                magic_sword, parts, canvas, size, self.anchor, waist_y, lowered_sinks,
                attack_motion=player['attack'], walk_offsets=player['walk']['breathing']['offsets_y'],
                pixel_scale=self.pixel_scale,
            )
        else:
            pose_names = combat_sprite['phase_frames']
            poses = {
                name: pygame.transform.scale(PlayerSprites._compose_layered_frame(parts, name, canvas), size)
                for name in {name for frames in pose_names.values() for name in frames}
            }
            self._player_phase_frames = {
                direction: tuple(poses[name] for name in frames)
                for direction, frames in pose_names.items()
            }
            for direction, source in combat_sprite['flip_sources'].items():
                originals = self._player_phase_frames[source]
                mirrored = {image: pygame.transform.flip(image, True, False) for image in dict.fromkeys(originals)}
                self._player_phase_frames[direction] = tuple(mirrored[image] for image in originals)
            self._player_lowered_frames = {
                (direction, sink): WaistSinkEffect.apply(frames[0], waist_y, self.anchor[1], sink)
                for direction, frames in self._player_phase_frames.items()
                for sink in lowered_sinks
            }

    @staticmethod
    def visual_action(battle: BattleSession, actor: BattleActor) -> tuple[BattleAction | None, Direction]:
        """通常の所作と、即時カウンターの描画専用所作を選ぶ。"""
        if actor.hp <= 0:
            return None, actor.direction
        if actor is battle.player and actor.action is None and battle.counter_motion is not None:
            action, direction = battle.counter_motion
            if action.phase_at(battle.visual_time_ms) >= 0:
                return action, direction
        return actor.action, actor.direction

    def draw(self, destination: pygame.Surface, position: ScreenPoint, battle: BattleSession | None,
             *, moving: bool = False, walk_time_ms: float | None = None,
             facing: Direction | None = None, magic=None) -> None:
        """短押し判定中と弱攻撃の予備姿勢を隠し、長押しの溜めだけ点滅する。"""
        player = battle.player if battle is not None else None
        now_ms = battle.visual_time_ms if battle is not None else 0
        action, direction = self.visual_action(battle, player) if battle is not None else (None, None)
        if action is not None and action.phase_at(now_ms) < 0:
            action = None
        hit = player is not None and self._hit_flash.is_active(now_ms, player.last_hit_at)
        staggered = battle is not None and battle.player_staggered
        if magic is None and battle is not None:
            magic = getattr(battle.world, 'magic', None)
        magic_phase = magic.phase if magic is not None and magic.busy and not hit and not staggered else None
        phase = (action.phase_at(now_ms) if action is not None and not action.interrupted
                 and not hit and not staggered else -1)
        if action is not None and phase == 3 and action.spec is player.attacks['weak']:
            # 通常攻撃は斬撃の1アクションだけを見せ、残心の判定は維持する。
            phase = -1
        if action is not None and phase in (0, 1):
            weak = action.spec is player.attacks['weak']
            deciding_tap = (action.cycle == battle.held_attack_cycle
                            and now_ms - action.started_ms < self._attack_tap_ms)
            if weak or deciding_tap:
                phase = -1
        if action is not None and phase == 2 and self.weapon_action is not None:
            index = self._swing_selector.select_for(action)
            self._swing_variant = self.weapon_action.swing_variants[index]
        if magic_phase is not None:
            phase = {'prepare': 0, 'charge': 1, 'attack': 2, 'recovery': 3}[magic_phase]
        lowered_sink = self._hit_sink if hit else None
        evade_progress = None
        if staggered:
            lowered_sink = self._stagger_sink
        elif battle is not None and not hit and phase < 0:
            evade_progress = self._evade_effect.progress(now_ms, battle.last_evade_at,
                                                         peak_delay_ms=battle.evade_peak_delay_ms)
            if evade_progress is not None:
                lowered_sink = self._evade_sink
            elif battle.guarding and magic_phase is None:
                lowered_sink = self._guard_sink
        elif battle is not None and battle.guarding and not hit and magic_phase is None:
            lowered_sink = self._guard_sink
        walk = self._player_walk
        if walk_time_ms is not None and action is None:
            direction = facing
        if magic_phase is not None:
            direction = magic.cast_direction
        if direction is not None:
            walk.face_move(direction)
        evade_tilt = 0.0
        if evade_progress is not None:
            peak = self._evade_effect.config['retreat_peak']
            amount = (evade_progress / peak if evade_progress < peak
                      else (1 - evade_progress) / (1 - peak))
            evade_tilt = self.config['evade_effect']['tilt_degrees'][walk.direction] * amount
        moving = action is None and moving and magic_phase is None
        walk.update(now_ms if walk_time_ms is None else walk_time_ms, moving)
        if moving and lowered_sink is None:
            rect = walk.rect(*position)
            body = walk.images[walk.direction]
            if self.weapon_action is not None:
                self.weapon_action.draw_walk(destination, rect.topleft, walk.direction, walk.frame_index, body)
            else:
                destination.blit(body, rect)
            return

        opacity = 255
        if phase == 1 and action is not None:
            blink = self.config['player_sprite']['charge_blink']
            started = action.started_ms + action.spec.phases_ms[0]
            if int((now_ms - started) // blink['interval_ms']) % 2:
                opacity = blink['dim_alpha']
        weapon_action = self._magic_weapon_action if magic_phase is not None else self.weapon_action
        if weapon_action is not None:
            progress = 0.0
            strike_duration = 0
            if phase == 2 and action is not None:
                strike_duration = action.spec.phases_ms[2]
                progress = max(0, min(1, (now_ms - action.active_at) / strike_duration))
            weak = action is not None and action.spec is player.attacks['weak']
            variant = self._swing_variant if action is not None else None
            if magic_phase is not None:
                variant = {**weapon_action.swing_variants[0], 'motion': 'fixed',
                           'sword_offsets_degrees': [0, 0, 0], 'arm_offsets_degrees': [0, 0, 0]}
                progress = weapon_action.plant_fraction if phase == 2 else 0
            magic_options = ({'magic_pose': self._magic_action['poses'][magic_phase]}
                             if magic_phase is not None and self._magic_action is not None else {})
            if (magic_phase in ('attack', 'recovery') and self._magic_action is not None
                    and self._magic_action['tip_glow_enabled']):
                magic_options['magic_glow_elapsed'] = getattr(magic, 'cast_effect_elapsed_ms', None)
            weapon_action.draw(destination, position, walk.direction, phase, progress, opacity,
                                     weak=weak, lowered_sink=lowered_sink, strike_duration_ms=strike_duration,
                                     swing_variant=variant, show_slash=magic_phase is None,
                                     evade_tilt=evade_tilt, **magic_options)
            return

        if lowered_sink is not None:
            image = self._player_lowered_frames.get(
                (walk.direction, lowered_sink), self._player_lowered_frames['SE', lowered_sink]
            )
        else:
            poses = self._player_phase_frames.get(walk.direction, self._player_phase_frames['SE'])
            image = poses[max(0, phase)]
        if opacity != 255:
            image = image.copy()
            image.set_alpha(opacity)
        if evade_tilt:
            radius = max(image.get_size()) * 2
            canvas = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
            canvas.blit(image, (radius - walk.anchor[0], radius - walk.anchor[1]))
            rotated = pygame.transform.rotate(canvas, -evade_tilt)
            destination.blit(rotated, rotated.get_rect(center=position))
        else:
            destination.blit(image, walk.rect(*position))

@trace_class(info_methods=('__init__', 'draw'))
class BattleRenderer:
    """固定戦闘マップをクォータービューで描く。論理位置は変更しない。"""

    def __init__(self, screen: pygame.Surface, player_state=None) -> None:
        self.screen = screen
        settings = load_settings('renderer.yml')
        player = load_settings('player.yml')
        self._zoom = load_settings('setting.yml')['dungeon']['zoom']
        if type(self._zoom) not in (int, float) or not isfinite(self._zoom) or self._zoom <= 0:
            raise ValueError('dungeon.zoomは有限の正の数値にしてください')
        self.config = {**settings['battle'],
                       'tile_width': 2 * max(1, round(settings['tile_width'] * self._zoom / 2)),
                       'tile_height': 2 * max(1, round(settings['tile_height'] * self._zoom / 2))}
        self._attack_step = AttackStepAction(self.config['attack_step_tiles'])
        self._evade_effect = EvadeEffect(self.config['evade_effect'])
        self._hit_flash = HitFlashEffect(self.config['hit_flash'])
        self._enemy_sprites = EnemySprites(settings['enemy_sprite'], self._hit_flash, self._attack_step, self._zoom)
        from game.save import SaveData
        savedata = SaveData() if player_state is None else None
        equipment = (savedata.load_equipment() or player['initial_equipment']) if savedata is not None else {
            'weapon': player_state.weapon_id, 'shield': player_state.shield_id, 'staff': player_state.staff_id}
        weapon_id = equipment['weapon']
        weapon_instances = savedata.load_generated_weapons() if savedata is not None else player_state.weapon_instances
        weapon = (weapon_instances[weapon_id]
                  if weapon_id in weapon_instances
                  else load_settings('weapons.yml')[weapon_id] if weapon_id is not None else None)
        self.set_equipment(
            weapon,
            load_settings('shields.yml')[equipment['shield']] if equipment['shield'] is not None else None,
            load_settings('weapons.yml')[equipment['staff']] if equipment.get('staff') is not None else None,
        )
        self._screen_x = (self.config['tile_width'] / 2, -self.config['tile_width'] / 2)
        self._screen_y = (self.config['tile_height'] / 2, self.config['tile_height'] / 2)
        self.font = pygame.font.Font(self.config['font_path'], self.config['font_size'])
        self.small_font = pygame.font.Font(self.config['font_path'], self.config['small_font_size'])
        self._session = None
        self._animations = {}
        self._serials = {}

    def set_equipment(self, weapon: RenderConfig | None, shield: RenderConfig | None,
                      staff: RenderConfig | None = None) -> None:
        """戦闘試遊の装備定義を画面に反映する。セーブデータは変更しない。"""
        settings = load_settings('renderer.yml')
        player = load_settings('player.yml')
        parts, sword = battle_sprite_assets(settings)
        sword = {**sword, 'equipment_weapon': weapon, 'equipment_shield': shield, 'equipment_staff': staff}
        selector = getattr(getattr(self, '_player_sprite', None), '_swing_selector', None)
        self._player_sprite = BattlePlayerSprite(settings, player, parts, sword, self._hit_flash,
                                                 self._evade_effect, swing_selector=selector)
        self._weapon_action = self._player_sprite.weapon_action

    def _depth(self, position: DrawPosition) -> float:
        x, y = position
        return x * self._screen_y[0] + y * self._screen_y[1]

    def map_to_screen(self, position: DrawPosition) -> ScreenPoint:
        x, y = position
        ox, oy = self.config['origin']
        return round(ox + x * self._screen_x[0] + y * self._screen_x[1]), round(oy + self._depth(position))

    def _tile_corners(self, position: DrawPosition, raised: int = 0) -> list[ScreenPoint]:
        x, y = position
        corners = (self.map_to_screen((x + dx, y + dy))
                   for dx, dy in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5)))
        return [(px, py - raised) for px, py in corners]

    def _text(self, message: str, position: ScreenPoint, color: Color | None = None, small: bool = False) -> None:
        font = self.small_font if small else self.font
        self.screen.blit(font.render(message, True, self.config['text'] if color is None else color), position)

    def _actor_position(self, battle: BattleSession, actor: BattleActor) -> DrawPosition:
        position = (self._player_move_position(battle, actor) if actor is battle.player
                    else battle.enemy_draw_position(actor))
        if actor is not battle.player and actor.hp <= 0:
            return position
        action, direction = BattlePlayerSprite.visual_action(battle, actor)
        weapon = self._weapon_action if actor is battle.player else None
        plant_fraction = weapon.plant_fraction if weapon is not None else 1
        attack_position = None if actor is battle.player else self._enemy_sprites.attack_position(
            position, actor, battle.visual_time_ms, battle.retreat_ms)
        if attack_position is None:
            attack_position = self._attack_step.position(position, direction, action, battle.visual_time_ms,
                                                         plant_fraction=plant_fraction)
        position = attack_position
        if actor is battle.player and actor.hp > 0 and battle.evades_in_place:
            progress = self._evade_effect.progress(battle.visual_time_ms, battle.last_evade_at,
                                                   peak_delay_ms=battle.evade_peak_delay_ms)
            position = self._evade_effect.position(position, battle.last_evade_direction, progress)
        elif actor is not battle.player and actor.hp > 0:
            progress = self._evade_effect.progress(battle.visual_time_ms, actor.last_evade_at,
                                                   peak_delay_ms=battle.evade_peak_delay_ms)
            position = self._evade_effect.position(position, actor.last_evade_direction, progress)
        return self._hit_flash.position(position, actor.last_hit_direction,
                                        battle.visual_time_ms, actor.last_hit_at)

    def _player_move_position(self, battle: BattleSession, actor: BattleActor) -> DrawPosition:
        number = actor.actor_id
        if number not in self._animations:
            self._animations[number] = MoveAnimation(battle.motion['duration_ms'])
            self._serials[number] = 0
        animation = self._animations[number]
        if self._serials[number] != actor.move_serial:
            start = animation.position(actor.move_at) or actor.move_from
            start = battle.backstep_origin() or start
            animation.duration_ms = actor.move_duration
            animation.start(start, battle.position(actor), actor.move_at)
            self._serials[number] = actor.move_serial
        return animation.position(battle.visual_time_ms) or battle.position(actor)

    def _draw_actor(self, battle: BattleSession, actor: BattleActor, target: BattleActor | None,
                    *, position: DrawPosition | None = None) -> None:
        c = self.config
        cx, cy = self.map_to_screen(self._actor_position(battle, actor) if position is None else position)
        if actor is not battle.player and actor.hp <= 0:
            pose = self._enemy_sprites.defeat_pose((cx, cy), actor, battle.visual_time_ms)
            if pose is not None:
                self.screen.blit(*pose)
            return
        phase = battle.reaction_phase(actor) if actor is not battle.player else -1
        alive = actor.hp > 0
        color = c['player'] if actor is battle.player else c['enemy']
        color = color if alive else c['dead']
        radius = c['actor_radius']
        # 足元がマス中心。頭と体だけを少し上へ描く。
        pygame.draw.ellipse(self.screen, c['background'], (cx - radius, cy - radius // 2, radius * 2, radius))
        show_sprite = actor is battle.player and alive
        phase_color = c['phase_colors'][phase] if phase >= 0 else color
        evade_at = battle.last_evade_at if actor is battle.player else actor.last_evade_at
        progress = self._evade_effect.progress(battle.visual_time_ms, evade_at,
                                               peak_delay_ms=battle.evade_peak_delay_ms) if alive else None
        if show_sprite:
            image = self._player_sprite.surface
            image.fill((0, 0, 0, 0))
            self._draw_player_sprite(battle, image.get_rect().center, target=image)
            if self._hit_flash.is_flashing(battle.visual_time_ms, actor.last_hit_at):
                image = self._hit_flash.tint(image)
            if self._zoom != 1:
                image = pygame.transform.scale(image, tuple(max(1, round(v * self._zoom)) for v in image.get_size()))
            rect = image.get_rect(center=(cx, cy))
        elif alive:
            image, rect = self._enemy_sprites.battle_pose((cx, cy), actor, battle.visual_time_ms)
        if alive:
            dx, dy = battle.last_evade_direction if actor is battle.player else actor.last_evade_direction
            direction = (dx * self._screen_x[0] + dy * self._screen_x[1],
                         dx * self._screen_y[0] + dy * self._screen_y[1])
            if self._evade_effect.uses_sprite:
                self._evade_effect.draw(self.screen, (cx, cy), progress, sprite=image,
                                        sprite_rect=rect, direction=direction)
            self.screen.blit(image, rect)
            if not self._evade_effect.uses_sprite:
                self._evade_effect.draw(self.screen, (cx, cy), progress, direction=direction)
            if show_sprite and battle.guarding:
                fx, fy = battle.player.direction
                self._evade_effect.draw_guard(self.screen, (cx, cy),
                                              (fx * self._screen_x[0] + fy * self._screen_x[1],
                                               fx * self._screen_y[0] + fy * self._screen_y[1]),
                                              battle.visual_time_ms)
        else:
            body_color = self._hit_flash.color_at(color, battle.visual_time_ms, actor.last_hit_at)
            hit = self._hit_flash.is_active(battle.visual_time_ms, actor.last_hit_at)
            self._draw_battle_marker((cx, cy), actor.direction, body_color, phase_color, hit)
        self._hit_flash.draw_sparks(self.screen, (cx, cy), battle.visual_time_ms, actor.last_hit_at)
        if target is actor and alive:
            pygame.draw.lines(self.screen, c['target'], True, self._tile_corners(battle.position(actor)), 2)
        state = self._state_label(battle, actor, phase)
        label = ('P ' if actor is battle.player else f'{actor.actor_id} ') + state
        badge = self.small_font.render(label, True, phase_color)
        label_offset = self._player_sprite.anchor[1] + badge.get_height() if show_sprite else radius * 3
        if alive and not show_sprite:
            label_offset = cy - rect.top - image.get_bounding_rect().top + badge.get_height()
        self.screen.blit(badge, (cx - badge.get_width() // 2, cy - label_offset))

    def _draw_battle_marker(self, position: ScreenPoint, direction: Direction, body_color: Color,
                            phase_color: Color, hit: bool) -> None:
        radius = self.config['actor_radius']
        x, y = position
        target = self.screen
        center = x, y - radius
        if hit:
            target = pygame.Surface((4 * radius, 4 * radius), pygame.SRCALPHA)
            center = (2 * radius, 2 * radius)
        dx, dy = direction
        vx = dx * self._screen_x[0] + dy * self._screen_x[1]
        vy = self._depth(direction)
        scale = radius / hypot(vx, vy)
        forward = (round(center[0] + vx * scale), round(center[1] + vy * scale))
        pygame.draw.circle(target, body_color, center, radius)
        pygame.draw.line(target, self.config['text'], center, forward, 2)
        pygame.draw.circle(target, phase_color, center, radius + 2, self.config['phase_outline'])
        if hit:
            lowered = WaistSinkEffect.apply(target, 2 * radius, 3 * radius, self._hit_flash.waist_sink_pixels)
            self.screen.blit(lowered, (x - 2 * radius, y - 3 * radius))

    def _draw_player_sprite(self, battle: BattleSession, position: ScreenPoint,
                            *, target: pygame.Surface | None = None) -> None:
        moving = self._animations[battle.player.actor_id].is_active(battle.visual_time_ms)
        if target is not None:
            self._player_sprite.draw(target, position, battle, moving=moving)
            return
        image = self._player_sprite.surface
        image.fill((0, 0, 0, 0))
        self._player_sprite.draw(image, image.get_rect().center, battle, moving=moving)
        if self._zoom != 1:
            image = pygame.transform.scale(image, tuple(max(1, round(v * self._zoom)) for v in image.get_size()))
        self.screen.blit(image, image.get_rect(center=position))

    def _state_label(self, battle: BattleSession, actor: BattleActor, phase: int) -> str:
        if actor.hp <= 0:
            return '撃破'
        if actor is not battle.player and self._evade_effect.progress(
                battle.visual_time_ms, actor.last_evade_at, peak_delay_ms=battle.evade_peak_delay_ms) is not None:
            return '回避'
        if actor.action and actor.action.reaction == 'retaliate' and battle.phase(actor) < 2:
            return '回避'
        if phase >= 0:
            return REACTION_NAMES[phase]
        if actor is battle.player and actor.action is None:
            action, _ = BattlePlayerSprite.visual_action(battle, actor)
            if action is not None:
                return 'カウンター' if action.phase_at(battle.visual_time_ms) == 2 else '残心'
        if actor.action:
            if actor.action.interrupted:
                return '中断'
            if actor is battle.player:
                attack_phase = battle.phase(actor)
                if attack_phase == 3:
                    return '残心'
                if actor.action.spec is actor.attacks['charged']:
                    return '溜め中' if attack_phase < 2 else '強攻撃'
                return '弱攻撃'
            return '攻撃' if battle.phase(actor) == 2 else '残心'
        return '待機'

    def _draw_hud(self, battle: BattleSession, controls: BattleReactionOperate, target: BattleActor | None,
                  speed: float) -> None:
        c = self.config
        x, y = c['hud_origin']
        self._text(f'{battle.scene_title}   回避 {battle.evade_count} / カウンター {battle.counter_count}'
                   f'   速度 ×{speed:g}', (x, y))
        tx, ty, tw, th = c['timeline']
        for row, actor in enumerate(battle.actors):
            ay = y + (row + 1) * c['hud_row_height']
            phase = battle.phase(actor) if actor is not battle.player else -1
            current = actor.action.spec if actor.action else actor.attacks[next(iter(actor.attacks))]
            label = 'P 主人公' if actor is battle.player else f'{actor.actor_id} {actor.name}'
            if not battle.training:
                label += f' HP {actor.hp}/{actor.max_hp}'
            label += f' {self._state_label(battle, actor, phase)}'
            if actor.action and actor.action.reaction is not None and phase >= 0:
                if actor.action.reaction == 'evade':
                    label += ' [回避中]'
            color = c['target'] if actor is target else c['player'] if actor is battle.player else c['enemy']
            self._text(label, (x, ay), color, small=True)
            action = actor.action
            now_ms = battle.time_ms
            if actor is battle.player:
                action, _ = BattlePlayerSprite.visual_action(battle, actor)
                now_ms = battle.visual_time_ms
                phase = action.phase_at(now_ms) if action is not None else -1
                if action is not None:
                    current = action.spec
            elapsed = now_ms - action.started_ms if action is not None else -1
            durations = current.phases_ms
            for index, (name, duration) in enumerate(zip(REACTION_NAMES, durations)):
                rect = pygame.Rect(tx + index * tw, ty + row * c['hud_row_height'], tw - 4, th)
                active = phase == index
                pcolor = c['phase_colors'][index]
                pygame.draw.rect(self.screen, pcolor if active else c['grid'], rect, 0 if active else 1)
                self._text(f'{name} {duration / 1000:.2f}s', (rect.x + 3, rect.y + 2),
                           c['background'] if active else pcolor, small=True)
                if active:
                    width = round(rect.width * max(0, min(1, elapsed / duration)))
                    pygame.draw.rect(self.screen, c['text'], (rect.x, rect.bottom - 3, width, 3))
                elapsed -= duration
        if battle.time_ms - battle.message_at <= c['feedback_ms'] or battle.finished:
            self._text(battle.message, c['feedback_origin'], c['target'])
        keyname = pygame.key.name
        if battle.finished:
            result = '敗北' if battle.player.hp <= 0 else '勝利！'
            self._text(f'{result}  {keyname(controls.restart_key)}で再挑戦', (325, 475), c['target'])
        x, y = c['controls_origin']
        reaction = keyname(controls.reaction_key)
        self._text(f'矢印：移動   {reaction}：短押しで弱・長押しで強   Shift：防御・命中前にドッジ', (x, y), small=True)
        prepare_evade = battle.enemy_reactions['prepare_evade_percent']
        recovery_evade = battle.enemy_reactions['recovery_evade_percent']
        self._text(f'構え：回避{prepare_evade}%・反撃{100 - prepare_evade}%　溜め：攻撃を中断・ダメージ軽減',
                   (x, y + 16), small=True)
        self._text(f'攻撃の命中前にSpace：カウンター　残心：回避{recovery_evade}%・反撃{100 - recovery_evade}%',
                   (x, y + 32), small=True)
        speed_keys = f'{keyname(controls.slower_key)}/{keyname(controls.faster_key)}'
        self._text(f'{speed_keys}：減速/加速   {keyname(controls.restart_key)}：やり直し   '
                   f'{keyname(controls.movement.settings.quit)}：終了', (x, y + 48),
                   small=True)

    def draw(self, battle: BattleSession, controls: BattleReactionOperate, *, speed: float = 1.0) -> None:
        c = self.config
        if self._session is not battle:
            self._session = battle
            self._animations.clear()
            self._serials.clear()
            self._player_sprite._player_walk.update(battle.time_ms, False)
        self.screen.fill(c['background'])
        target = None
        highlights = {}
        for actor in battle.actors:
            phase = battle.reaction_phase(actor) if actor is not battle.player else -1
            if actor.hp > 0 and phase >= 0:
                for position in battle.attack_cells(actor):
                    highlights[position] = c['phase_colors'][phase]
        terrain = battle.world.terrain
        for x, y in sorted(((x, y) for y in range(battle.world.height) for x in range(battle.world.width)), key=self._depth):
            points = self._tile_corners((x, y))
            if terrain[y][x] == Tile.WALL:
                raised = self._tile_corners((x, y), c['wall_height'])
                visible_edges = ((3, 2), (2, 1)) if self._screen_y[0] > 0 else ((3, 2),)
                for first, second in visible_edges:
                    pygame.draw.polygon(self.screen, c['wall_side'],
                                        [raised[first], raised[second], points[second], points[first]])
                pygame.draw.polygon(self.screen, c['wall_top'], raised)
            else:
                color = highlights.get((x, y), c['floor_colors'][(x + y) % 2])
                pygame.draw.polygon(self.screen, color, points)
                pygame.draw.polygon(self.screen, c['grid'], points, 1)
        positions = [(actor, self._actor_position(battle, actor)) for actor in battle.actors]
        for actor, position in sorted(positions, key=lambda item: self._depth(item[1])):
            self._draw_actor(battle, actor, target, position=position)
        self._draw_hud(battle, controls, target, speed)
