from unittest.mock import Mock, patch
import wx
from modules_src.superagora.superagora_mod import client
from modules_src.superagora.superagora_mod.profile_view import MemberProfileDialog
from modules_src.superagora.superagora_mod.direct_messages import DirectMessagesDialog


def test_friend_relation_rejects_malformed_response():
    with patch.object(client, 'call', return_value={'status': 'wrong'}):
        try:
            client.friend_relation({}, 'token', 'p1')
        except client.AgoraError:
            pass
        else:
            raise AssertionError('Unexpected relation accepted')


def test_profile_actions_follow_relationship_and_block():
    app = wx.App.Get() or wx.App(False)
    with patch.object(MemberProfileDialog, '_load'):
        dialog = MemberProfileDialog(None, {}, lambda: 'token', 'p1', Mock())
    try:
        dialog.relation = {'status': 'ok', 'relation': 'none', 'blockedByMe': False}
        dialog._controls()
        assert dialog.request.IsEnabled() and dialog.high_five.IsEnabled() and not dialog.dm.IsEnabled()
        dialog.relation['relation'] = 'friend'
        dialog._controls()
        assert dialog.dm.IsEnabled() and not dialog.request.IsEnabled()
        dialog.relation['blockedByMe'] = True
        dialog._controls()
        assert not dialog.dm.IsEnabled() and not dialog.kiss.IsEnabled()
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()


def test_own_message_does_not_open_another_profile():
    app = wx.App.Get() or wx.App(False)
    with patch.object(DirectMessagesDialog, '_load_threads'):
        dialog = DirectMessagesDialog(None, {}, lambda: 'token', Mock())
    try:
        dialog.messages = [{'id': 'm1', 'mine': True, 'nickname': 'Én', 'body': 'Szia', 'sentAt': 'now'}]
        dialog.history.Set(['Én: Szia'])
        dialog.history.SetSelection(0)
        dialog._show_profile(None)
        assert 'saját üzeneted' in dialog.status.GetLabel()
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()
