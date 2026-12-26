from unittest.mock import patch, Mock
import wx
from modules_src.superagora.superagora_mod.direct_messages import DirectMessagesDialog


def test_inbox_refresh_preserves_selection_and_draft():
    app = wx.App.Get() or wx.App(False)
    with patch.object(DirectMessagesDialog, '_load_threads'):
        dialog = DirectMessagesDialog(None, {}, lambda: 'token', Mock())
    try:
        dialog.threads = [{'threadId': 'a', 'nickname': 'Anna', 'unread': False},
                          {'threadId': 'b', 'nickname': 'Béla', 'unread': False}]
        dialog.list.Set(['Anna', 'Béla'])
        dialog.list.SetSelection(1)
        dialog.draft.ChangeValue('félkész üzenet')
        dialog._update_inbox({'page': [{'threadId': 'b', 'nickname': 'Béla', 'unread': True},
                                       {'threadId': 'a', 'nickname': 'Anna', 'unread': False}],
                              'continueCursor': None, 'isDone': True})
        assert dialog.threads[dialog.list.GetSelection()]['threadId'] == 'b'
        assert dialog.draft.GetValue() == 'félkész üzenet'
        assert 'olvasatlan' in dialog.list.GetString(dialog.list.GetSelection())
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()


def test_first_history_is_silent_but_new_incoming_message_sounds():
    app = wx.App.Get() or wx.App(False)
    sound = Mock()
    with patch.object(DirectMessagesDialog, '_load_threads'):
        dialog = DirectMessagesDialog(None, {}, lambda: 'token', sound)
    msg = {'id': '1', 'nickname': 'Béla', 'body': 'szia', 'mine': False, 'sentAt': '2026-11-18T00:00:00Z'}
    page = {'page': [msg]}
    try:
        dialog._apply_polled_history({'canSend': True}, page)
        sound.assert_not_called()
        new = {**msg, 'id': '2', 'body': 'második'}
        dialog._apply_polled_history({'canSend': True}, {'page': [new, msg]})
        sound.assert_called_once_with(True)
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()


def test_empty_history_is_disabled_and_explained_before_open():
    app = wx.App.Get() or wx.App(False)
    with patch.object(DirectMessagesDialog, '_load_threads'):
        dialog = DirectMessagesDialog(None, {}, lambda: 'token', Mock())
    try:
        assert not dialog.history.IsEnabled()
        assert not dialog.draft.IsEnabled()
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()


def test_message_list_contains_full_multiline_text_and_sender():
    msg = {'nickname': 'Béla', 'body': 'első sor\nmásodik sor',
           'mine': False, 'sentAt': '2026-11-18T00:00:00Z'}
    label = DirectMessagesDialog._message_label(msg)
    assert 'Béla' in label and 'első sor második sor' in label


def test_quiet_poll_does_not_disable_focused_action_controls():
    app = wx.App.Get() or wx.App(False)
    with patch.object(DirectMessagesDialog, '_load_threads'):
        dialog = DirectMessagesDialog(None, {}, lambda: 'token', Mock())
    try:
        dialog.threads = [{'threadId': 'a', 'nickname': 'Anna'}]
        dialog.list.Set(['Anna'])
        dialog.list.SetSelection(0)
        dialog.busy = dialog.quiet_busy = True
        dialog._controls()
        assert dialog.open.IsEnabled()
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()
