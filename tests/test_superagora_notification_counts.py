from unittest.mock import Mock, patch
import wx
from modules_src.superagora.superagora_mod import client
from modules_src.superagora.superagora_mod.window import AgoraFrame


def test_partial_count_failure_preserves_other_sources():
    def fake(cfg, token, path, args=None, mutation=False):
        if path == 'agora/dm:unreadCount':
            raise OSError('offline')
        return 2
    with patch.object(client, 'call', side_effect=fake):
        assert client.notification_counts({}, 'token') == {'friends': 2, 'rooms': 2, 'gestures': 2}


def test_first_counts_are_silent_and_next_increase_notifies_once():
    app = wx.App.Get() or wx.App(False)
    frame = AgoraFrame()
    frame._play_sound = Mock()
    frame._play_notification_sound = Mock()
    try:
        frame._update_notification_counts({'friends': 2, 'messages': 1})
        frame._play_sound.assert_not_called()
        assert '2 olvasatlan' in frame.friends_button.GetLabel()
        frame._update_notification_counts({'friends': 3, 'messages': 2})
        frame._play_sound.assert_called_once_with(incoming=True)
        assert 'ismerőskérés' in frame.status.GetValue()
        frame._update_notification_counts({'friends': 0, 'messages': 0})
        assert 'olvasatlan' not in frame.friends_button.GetLabel()
        frame._play_sound.assert_called_once()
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


def test_open_private_dialog_handles_message_sound_without_double_alert():
    app = wx.App.Get() or wx.App(False)
    frame = AgoraFrame()
    frame._play_sound = Mock()
    frame._play_notification_sound = Mock()
    try:
        frame.active_dm_dialogs = 1
        frame._update_notification_counts({'messages': 0, 'friends': 0})
        frame._update_notification_counts({'messages': 1})
        frame._play_sound.assert_not_called()
        assert 'privát beszélgetés' in frame.status.GetValue()
        frame._update_notification_counts({'friends': 1})
        frame._play_sound.assert_not_called()
        frame._play_notification_sound.assert_called_once()
    finally:
        frame.Close()
        app.Yield()
