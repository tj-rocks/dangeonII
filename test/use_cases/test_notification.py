"""アイテムの取得通知を表示し、操作待ちなしで消す。"""

from game.system.configuration import load_settings
from game.system.ui.notification import Notification


def test_item_notifications_expire_without_input(screen):
    settings = load_settings('notification.yml')
    item = load_settings('items.yml')['heal_portion']
    notification = Notification(settings)
    notification.notify(f'{item["name"]} ×1', 100, photo=item['photo'])
    notification.notify('ゴールド ×1', 600)
    notification.draw(screen, 600)
    assert len(notification.entries) == 2
    assert item['photo'] in notification.images
    notification.draw(screen, 100 + settings['duration_ms'])
    assert [entry[0] for entry in notification.entries] == ['ゴールド ×1']
    notification.draw(screen, 600 + settings['duration_ms'])
    assert not notification.entries
