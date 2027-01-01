from unittest.mock import patch
import wx
from modules_src.superagora.superagora_mod import client, window
from modules_src.superagora.superagora_mod.window import AgoraFrame


def test_partial_count_failure_preserves_other_sources():
    def fake(cfg, token, path, args=None, mutation=False):
        if path == 'agora/dm:unreadCount':
            raise OSError('offline')
        return 2
    with patch.object(client, 'call', side_effect=fake):
        assert client.notification_counts({}, 'token') == {'friends': 2, 'rooms': 2, 'gestures': 2}


def conversation(key, name, at):
    return {'threadId': key, 'nickname': name, 'unread': True, 'lastAt': at}


def test_first_counts_are_silent_then_every_event_names_its_sender():
    app = wx.App.Get() or wx.App(False)
    frame = AgoraFrame()
    try:
        with patch.object(window, 'jelez') as jelez:
            old = conversation('t', 'Anna', '1')
            request = {'profileId': 'g', 'nickname': 'Géza', 'note': 'Szia!'}
            frame._update_notification_counts(
                {'friends': 1, 'messages': 1, 'gestures': 0, 'rooms': 0},
                {'friends': [request], 'messages': [old]})
            jelez.assert_not_called()
            assert '1 olvasatlan' in frame.friends_button.GetLabel()
            # The same conversation gets another message: the counter alone would miss it.
            frame._update_notification_counts(
                {'friends': 2, 'messages': 1, 'gestures': 1, 'rooms': 1},
                {'friends': [request, {'profileId': 'b', 'nickname': 'Barbi'}],
                 'messages': [conversation('t', 'Anna', '2')],
                 'gestures': [{'id': 'x', 'senderNickname': 'Laci', 'kind': 'kiss'}],
                 'rooms': [{'roomKey': 'r', 'title': 'Kocsma', 'ownerNickname': 'Karcsi'}]})
            assert [c.args[1:] for c in jelez.call_args_list] == [
                ('ismeros', 'Barbi ismerősnek jelölt.'), ('privat', 'Anna privát üzenetet írt.'),
                ('gesztus', 'Laci puszit küldött.'), ('meghivas', 'Karcsi meghívott ebbe a szobába: Kocsma.')]
            jelez.reset_mock()
            frame._update_notification_counts({'friends': 3})      # the list did not load
            assert jelez.call_args.args[1:] == ('ismeros', 'Új ismerőskérés érkezett.')
            frame._update_notification_counts({'friends': 0, 'messages': 0})
            assert 'olvasatlan' not in frame.friends_button.GetLabel()
            jelez.assert_called_once()
    finally:
        frame.Close()
        app.Yield()


def test_closed_window_does_not_start_notification_poll():
    app = wx.App.Get() or wx.App(False)
    frame = AgoraFrame()
    try:
        frame.closed = True
        frame.tokens = {'id_token': 'test'}
        frame._poll_notifications(None)
        assert not frame.notification_pending
    finally:
        frame.closed = False
        frame.Close()
        app.Yield()


def test_open_private_dialog_announces_its_own_messages_only_once():
    app = wx.App.Get() or wx.App(False)
    frame = AgoraFrame()
    try:
        with patch.object(window, 'jelez') as jelez:
            frame._update_notification_counts({'messages': 0}, {'messages': []})
            frame.active_dm_dialogs = 1
            news = {'messages': [conversation('t', 'Anna', '1')]}
            frame._update_notification_counts({'messages': 1}, news)
            frame.active_dm_dialogs = 0
            frame._update_notification_counts({'messages': 1}, news)
            jelez.assert_not_called()
    finally:
        frame.Close()
        app.Yield()
