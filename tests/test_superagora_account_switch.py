from unittest.mock import patch, Mock

import pytest
import wx

from modules_src.superagora.superagora_mod.window import AgoraFrame


@pytest.fixture
def frame():
    app = wx.App.Get() or wx.App(False)
    w = AgoraFrame()
    w.saved_session = Mock()
    w.remember_session = True
    w.tokens = {'id_token': 'test'}
    w.claims = {'sub': 'first', 'exp': 1}
    w.history_loaded = True
    w.messages = [{'id': 'old'}]
    w.history_list.Set(['old'])
    w.detail.ChangeValue('old')
    w.draft.ChangeValue('draft')
    w._worker = Mock()
    try:
        yield w
    finally:
        w.Close()
        app.Yield()


def test_logout_clears_draft(frame):
    with patch.object(wx, 'MessageBox', return_value=wx.YES):
        frame._logout(None)
    assert not frame.draft.GetValue() and not frame.history_list.GetCount()


def test_cancel_logout_preserves_draft(frame):
    with patch.object(wx, 'MessageBox', return_value=wx.NO):
        frame._logout(None)
    assert frame.tokens and frame.draft.GetValue() == 'draft'
    frame.saved_session.clear.assert_not_called()


def test_failed_logout_keeps_session(frame):
    frame.saved_session.clear.side_effect = OSError()
    frame.notification_timer.StartOnce(10000)
    with patch.object(wx, 'MessageBox', return_value=wx.YES):
        frame._logout(None)
    assert frame.claims.get('sub') == 'first'
    assert frame.notification_timer.IsRunning() and frame.tokens


def test_expired_session_hides_history_and_restores_only_same_account(frame):
    frame._renew_if_due()
    frame._accept_session(None, 'offline')
    assert not frame.messages and not frame.history_list.GetCount()
    assert not frame.draft.GetValue() and frame.detail.GetValue() != 'old'
    with patch.object(wx, 'CallAfter'):
        frame._accept_session(({'id_token': 'test', 'refresh_token': 'new'}, {}, {'sub': 'first'}), None)
    assert frame.draft.GetValue() == 'draft'


def test_other_account_cannot_read_or_undo_previous_draft(frame):
    frame._renew_if_due()
    frame._accept_session(None, 'offline')
    with patch.object(wx, 'CallAfter'):
        frame._accept_session(({'id_token': 'other', 'refresh_token': 'new'}, {}, {'sub': 'second'}), None)
    assert not frame.draft.GetValue() and not frame.draft.CanUndo()
    assert frame._held_draft is None and not frame.messages
