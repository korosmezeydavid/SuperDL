from unittest.mock import patch
import pytest
import wx
from modules_src.superagora.superagora_mod import client
from modules_src.superagora.superagora_mod.window import AgoraFrame


def test_nickname_validation_and_server_contract():
    with patch.object(client, 'call', return_value={'nickname': 'Dávid'}) as call:
        with pytest.raises(client.AgoraError):
            client.save_nickname({}, 'token', 'x')
        call.assert_not_called()
        assert client.save_nickname({}, 'token', ' Dávid ') == {'nickname': 'Dávid'}
        assert call.call_args.args[2:] == ('agora/accounts:saveNickname', {'nickname': 'Dávid'})
        assert call.call_args.kwargs['mutation'] is True


def test_first_time_member_gets_actionable_message():
    app = wx.App.Get() or wx.App(False)
    frame = AgoraFrame()
    frame.tokens = {'id_token': 'test'}
    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            self.target()
    try:
        with patch.object(client, 'profile', return_value=None), \
             patch('modules_src.superagora.superagora_mod.window.threading.Thread', ImmediateThread), \
             patch('modules_src.superagora.superagora_mod.window.wx.CallAfter', lambda f, *a: f(*a)):
            frame._refresh(None)
        assert 'Becenév beállítása' in frame.status.GetValue()
    finally:
        frame.Close()
        app.Yield()
