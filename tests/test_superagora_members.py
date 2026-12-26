from unittest.mock import patch
import pytest
from modules_src.superagora.superagora_mod import client


def test_browse_accepts_empty_intermediate_page_and_preserves_cursor():
    page = {'page': [], 'isDone': False, 'continueCursor': 'next'}
    with patch.object(client, 'call', return_value=page) as call:
        assert client.list_members({}, 'token', 'old') == page
    assert call.call_args.args[3] == {'cursor': 'old', 'numItems': 50}


def test_invalid_member_entry_is_rejected():
    with patch.object(client, 'call', return_value=[{'nickname': 'Valaki'}]):
        with pytest.raises(client.AgoraError):
            client.search_members({}, 'token', 'Valaki')


def test_profile_request_uses_selected_member_id():
    with patch.object(client, 'call', return_value={'status': 'ok'}) as call:
        client.member_profile({}, 'token', 'member-id')
    assert call.call_args.args[2:] == ('agora/profile:getMemberProfile', {'profileId': 'member-id'})


def test_friend_request_requires_personal_note_and_uses_new_endpoint():
    with patch.object(client, 'call') as call:
        with pytest.raises(client.AgoraError):
            client.friend_request({}, 'token', 'member-id', '  ')
        call.assert_not_called()
        client.friend_request({}, 'token', 'member-id', ' Szia! ')
    assert call.call_args.args[2:] == ('agora/friends:sendRequestWithNote',
                                      {'profileId': 'member-id', 'note': 'Szia!'})
    assert call.call_args.kwargs['mutation'] is True


def test_incoming_response_sends_explicit_decision():
    with patch.object(client, 'call') as call:
        client.respond_friend({}, 'token', 'member-id', False)
    assert call.call_args.args[2:] == ('agora/friends:respondToRequest',
                                      {'profileId': 'member-id', 'accept': False})
