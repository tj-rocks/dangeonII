"""宿泊の料金・回復・セーブと暗転の確認。"""

from game.save import SaveData
from game.system.configuration import load_settings
from game.system.gameplay.npc import NpcEvent
from game.system.gameplay.player_state import PlayerState
from game.system.ui.transition import FadeTransition


def test_inn_stay_pays_heals_saves_and_restores(tmp_path):
    save = SaveData(tmp_path / 'savedata.yml')
    save.path.write_text('dungeon: true\nother: preserved\n', encoding='utf-8')
    player = PlayerState.create()
    player.hp = 20
    player.gold = 100
    choice = load_settings('npcs.yml')['npcs']['innkeeper']['choices'][0]

    outcome = NpcEvent(player).execute(choice)
    assert outcome.stayed and (player.hp, player.gold) == (player.max_hp, 50)
    save.save_player_state(player, 'village', (22, 25))

    saved = save.load_player_state()
    restored = PlayerState.create()
    restored.hp, restored.gold = saved['hp'], saved['gold']
    assert (restored.hp, restored.gold) == (restored.max_hp, 50)
    assert (saved['map'], saved['position']) == ('village', [22, 25])
    assert save.load()['other'] == 'preserved'


def test_inn_insufficient_funds_or_refusal_do_not_charge():
    player = PlayerState.create()
    player.hp, player.gold = 20, 49
    yes, no = load_settings('npcs.yml')['npcs']['innkeeper']['choices']
    events = NpcEvent(player)
    assert not events.execute(yes).stayed
    assert not events.execute(no).stayed
    assert (player.hp, player.gold) == (20, 49)


def test_inn_fade_timing(screen):
    transition = FadeTransition(load_settings('npcs.yml')['inn_transition'])
    transition.start(100)
    for elapsed, expected in ((0, 255), (500, 127), (1000, 0),
                              (2500, 0), (4000, 0), (4500, 127)):
        screen.fill('white')
        transition.draw(screen, 100 + elapsed)
        assert abs(screen.get_at((0, 0)).r - expected) <= 1
        assert not transition.update(100 + elapsed)
    assert transition.update(5100)
    assert not transition.active
