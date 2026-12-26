from unittest.mock import patch
import pytest
from modules_src.superagora.superagora_mod import client


def test_open_requires_server_thread_id():
    with patch.object(client, 'call', return_value={'threadId': 't1'}) as call:
        assert client.dm_open({}, 'token', 'p1') == 't1'
    assert call.call_args.args[2:] == ('agora/dm:openConversation', {'profileId': 'p1'})
    assert call.call_args.kwargs['mutation'] is True


def test_history_preserves_server_pagination():
    page = {'page': [], 'isDone': False, 'continueCursor': 'next'}
    with patch.object(client, 'call', return_value=page) as call:
        assert client.dm_history({}, 'token', 't1', 'old') == page
    assert call.call_args.args[3] == {'threadId': 't1', 'paginationOpts': {'numItems': 50, 'cursor': 'old'}}


def test_send_rejects_empty_before_network_and_sends_once():
    with patch.object(client, 'call') as call:
        with pytest.raises(client.AgoraError):
            client.dm_send({}, 'token', 't1', '  ')
        call.assert_not_called()
        client.dm_send({}, 'token', 't1', 'Szia!')
        call.assert_called_once()
    assert call.call_args.kwargs['mutation'] is True


def test_read_receipt_uses_explicit_thread_and_time():
    with patch.object(client, 'call') as call:
        client.dm_mark_read({}, 'token', 't1', '2026-11-18T00:00:00Z')
    assert call.call_args.args[3] == {'threadId': 't1', 'upTo': '2026-11-18T00:00:00Z'}


def test_gesture_requires_supported_kind_and_only_one_mutation():
    with patch.object(client, 'call') as call:
        with pytest.raises(client.AgoraError):
            client.gesture_send({}, 'token', 'p1', 'unknown')
        call.assert_not_called()
        client.gesture_send({}, 'token', 'p1', 'kiss')
        call.assert_called_once()
        assert call.call_args.args[3] == {'profileId': 'p1', 'kind': 'kiss'}
        assert call.call_args.kwargs['mutation'] is True


def test_gesture_notification_actions_are_explicit():
    with patch.object(client, 'call') as call:
        client.gesture_action({}, 'token', 'g1', dismiss=True)
        assert call.call_args.args[2:] == ('agora/gestures:dismissGesture', {'gestureId': 'g1'})
        client.gesture_action({}, 'token', 'g1')
        assert call.call_args.args[2:] == ('agora/gestures:markGestureRead', {'gestureId': 'g1'})
