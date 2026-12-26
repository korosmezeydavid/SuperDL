from unittest.mock import Mock, patch
import pytest
import wx
from modules_src.superagora.superagora_mod import client
from modules_src.superagora.superagora_mod.rooms import RoomsDialog


def test_room_history_uses_room_and_pagination():
    page = {'page': [], 'isDone': False, 'continueCursor': 'next'}
    with patch.object(client, 'call', return_value=page) as call:
        assert client.room_history({}, 'token', 'room1', 'old') == page
    assert call.call_args.args[3] == {'roomKey': 'room1', 'paginationOpts': {'numItems': 50, 'cursor': 'old'}}


def test_room_send_rejects_empty_and_does_not_retry():
    with patch.object(client, 'call') as call:
        with pytest.raises(client.AgoraError):
            client.room_send({}, 'token', 'room1', '  ')
        call.assert_not_called()
        client.room_send({}, 'token', 'room1', 'Helló')
        call.assert_called_once()
        assert call.call_args.kwargs['mutation'] is True


def test_room_dialog_has_readable_room_navigation():
    app = wx.App.Get() or wx.App(False)
    with patch.object(RoomsDialog, '_load_threads'):
        dialog = RoomsDialog(None, {}, lambda: 'token', Mock())
    try:
        assert dialog.list.GetName() == 'Elérhető Agora szobák'
        assert dialog.open.GetLabel() == 'Szoba megnyitása'
        assert not dialog.read.IsShown()
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()


def test_create_room_validates_and_selects_private_visibility():
    with patch.object(client, 'call') as call:
        with pytest.raises(client.AgoraError):
            client.create_room({}, 'token', 'x', '', True)
        call.assert_not_called()
        client.create_room({}, 'token', ' Saját szoba ', 'leírás', True)
    assert call.call_args.args[3] == {'title': 'Saját szoba', 'description': 'leírás', 'visibility': 'private'}
    assert call.call_args.kwargs['mutation'] is True


def test_room_invite_decision_and_sender_use_explicit_targets():
    with patch.object(client, 'call') as call:
        client.respond_room_invite({}, 'token', 'room', False)
        assert call.call_args.args[3] == {'roomKey': 'room', 'accept': False}
        client.invite_to_room({}, 'token', 'room', 'person')
        assert call.call_args.args[3] == {'roomKey': 'room', 'profileId': 'person'}
        assert call.call_args.kwargs['mutation'] is True


def test_room_member_management_uses_correct_endpoint():
    with patch.object(client, 'call') as call:
        client.room_person_action({}, 'token', 'room', 'person', cancel_invite=True)
        assert call.call_args.args[2:] == ('agora/userRooms:cancelInvite', {'roomKey': 'room', 'profileId': 'person'})
        client.room_person_action({}, 'token', 'room', 'person')
        assert call.call_args.args[2:] == ('agora/userRooms:removeMember', {'roomKey': 'room', 'profileId': 'person'})


def test_temporary_network_failure_does_not_destroy_room_draft():
    app = wx.App.Get() or wx.App(False)
    with patch.object(RoomsDialog, '_load_threads'):
        dialog = RoomsDialog(None, {}, lambda: 'token', Mock())
    try:
        dialog.thread_id = 'room'
        dialog.can_send = True
        dialog.draft.ChangeValue('megőrzendő piszkozat')
        with patch.object(client, 'room_history', side_effect=OSError('offline')), \
             patch.object(dialog, '_run', side_effect=lambda action, done, quiet=False: done(action('token'))):
            dialog._timer(None)
        assert dialog.thread_id == 'room'
        assert dialog.draft.GetValue() == 'megőrzendő piszkozat'
        assert 'megmaradt' in dialog.status.GetLabel()
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()


def test_update_room_validates_and_preserves_visibility():
    with patch.object(client, 'call') as call:
        with pytest.raises(client.AgoraError):
            client.update_room({}, 'token', 'r1', 'x', 'leírás')
        call.assert_not_called()
        client.update_room({}, 'token', 'r1', ' Új név ', 'leírás')
    assert call.call_args.args[2:] == ('agora/userRooms:updateOwnRoom',
                                      {'roomKey': 'r1', 'title': 'Új név', 'description': 'leírás'})
    assert call.call_args.kwargs['mutation'] is True


def test_room_conversion_keeps_owner_and_description_for_editing():
    room = {'key': 'r1', 'title': 'Szoba', 'description': 'Leírás',
            'visibility': 'private', 'isOwner': True}
    result = RoomsDialog._convert(room)
    assert result['isOwner'] is True and result['description'] == 'Leírás'
    assert result['visibility'] == 'private'
