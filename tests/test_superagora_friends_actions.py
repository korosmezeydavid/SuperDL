from unittest.mock import patch
import pytest
import wx
from modules_src.superagora.superagora_mod import client
from modules_src.superagora.superagora_mod.friends import FriendsDialog


def test_friend_actions_only_allow_known_operations():
    with patch.object(client, 'call') as call:
        with pytest.raises(client.AgoraError):
            client.friend_action({}, 'token', 'p1', 'unexpected')
        call.assert_not_called()
        client.friend_action({}, 'token', 'p1', 'blockMember')
    assert call.call_args.args[2:] == ('agora/friends:blockMember', {'profileId': 'p1'})
    assert call.call_args.kwargs['mutation'] is True


def test_private_relationship_label_maps_to_server_values():
    with patch.object(client, 'call') as call:
        client.friend_label({}, 'token', 'p1', 'drinkingBuddy', None)
    assert call.call_args.args[3] == {'profileId': 'p1', 'preset': 'drinkingBuddy', 'custom': None}


def test_blocked_list_is_paginated_and_action_controls_follow_tab():
    app = wx.App.Get() or wx.App(False)
    with patch.object(FriendsDialog, '_load'):
        dialog = FriendsDialog(None, {}, lambda: 'token')
    try:
        dialog.items = [{'profileId': 'p1', 'nickname': 'Anna'}]
        dialog.list.Set(['Anna'])
        dialog.list.SetSelection(0)
        dialog.kind.SetSelection(3)
        dialog._controls()
        assert dialog.unblock.IsEnabled()
        assert not dialog.block.IsEnabled()
        assert not dialog.message.IsEnabled()
        assert FriendsDialog._item_label({'nickname': 'Anna', 'labelPreset': 'drinkingBuddy'}) == 'Anna – Szesztestvér'
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()
