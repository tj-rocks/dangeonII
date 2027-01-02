from types import SimpleNamespace
from random import Random
import pygame

from game.main import _collect_items
from game.save.save_logic import SaveData
from game.system.configuration import load_settings
from game.system.gameplay.dungeon.journey import DungeonJourney
from game.system.gameplay.items import ItemEvent
from game.system.gameplay.player_state import PlayerState
from game.system.gameplay.weapon_generation import generate_weapon
from game.system.gameplay.dungeon import Dungeon, Item, Player
from game.system.renderer import DungeonRenderer


def test_generated_floor_weapon_can_be_collected_saved_and_equipped(tmp_path):
    journey = DungeonJourney('tutorial_dungeon', {5: 'tutorial_gateway'}, 'Player', 7)
    floor = journey.floor(1)
    weapons = [(x, y, item) for y, row in enumerate(floor.dungeon.items)
               for x, item in enumerate(row) if item is not None and item.weapon is not None]
    assert len(weapons) == 1
    x, y, item = weapons[0]
    assert item.weapon['rank'] == journey.weapon_rank(1)
    assert floor.dungeon.stair_blocks[y][x] is None
    assert floor.dungeon.level_stairs[y][x] is None
    assert (x, y) in floor.dungeon.reachable_from(journey.arrival_position(1, 'descend'))
    player = PlayerState.create()
    events = ItemEvent(player, load_settings('items.yml'))
    notifications = SimpleNamespace(notify=lambda *args, **kwargs: None)
    music = SimpleNamespace(sound=lambda *args: None)
    save = SaveData(tmp_path / 'save.yml')
    result = SimpleNamespace(item=item, additional_items=(), item_positions=((x, y),))
    _collect_items(floor.dungeon, result, events, notifications, music, 0, None, save)
    weapon_id = item.weapon['id']
    assert player.weapon_instances[weapon_id] == item.weapon
    assert save.load_generated_weapons()[weapon_id] == item.weapon
    restored = PlayerState.create()
    restored.add_generated_weapon(save.load_generated_weapons()[weapon_id])
    restored.set_owned_equipment(save.load_owned_equipment())
    restored.equip('weapon', weapon_id)
    assert restored.weapon_id == weapon_id


def test_equipment_counts_towards_consumable_capacity():
    player = PlayerState.create()
    events = ItemEvent(player, load_settings('items.yml'))
    player.add_generated_weapon(generate_weapon('F', 'thief', 'sword', Random(3)))
    player.inventory['heal_portion'] = events.capacity - 1
    assert not events.acquire('magic_recovery')[0]


def test_generated_weapon_draws_its_own_colored_sprite():
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    dungeon = Dungeon(5, 5)
    dungeon.place(Player('Player'), 2, 2)
    weapon = generate_weapon('B', 'warrior', 'sword', Random(7))
    dungeon.place(Item('generated_weapon', weapon=weapon), 2, 3)
    renderer = DungeonRenderer(screen)
    renderer.draw(dungeon, show_hud=False)
    assert ('weapon', weapon['id']) in renderer._item_images
