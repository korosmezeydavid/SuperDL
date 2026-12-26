from unittest.mock import Mock, patch
import urllib.error
import pytest
from modules_src.superagora.superagora_mod import auth


class ImmediateThread:
    def __init__(self, target, **kwargs):
        self.target = target
    def start(self):
        self.target()


def test_browser_launch_failure_releases_listener_and_reports_safe_message():
    server = Mock()
    with patch.object(auth, 'CallbackServer', return_value=server), \
         patch.object(auth.threading, 'Thread', ImmediateThread), \
         patch.object(auth.webbrowser, 'open', return_value=False):
        with pytest.raises(auth.AuthError) as error:
            auth.login({'client_id': 'test'}, {'authorization_endpoint': 'https://example.invalid'})
    server.shutdown.assert_called_once()
    server.server_close.assert_called_once()
    assert 'böngészőt' in str(error.value)
    assert 'https://' not in str(error.value)


def test_callback_port_in_use_has_actionable_message():
    with patch.object(auth, 'CallbackServer', side_effect=OSError('private data')):
        with pytest.raises(auth.AuthError) as error:
            auth.login({'client_id': 'test'}, {})
    assert 'másik Super Agora' in str(error.value)
    assert 'private data' not in str(error.value)


def test_unreachable_discovery_has_actionable_safe_message():
    with patch.object(auth, 'http_json', side_effect=urllib.error.URLError('secret network detail')):
        with pytest.raises(auth.AuthError) as error:
            auth.discover({'issuer': 'https://example.invalid'})
    assert 'internetkapcsolatot' in str(error.value)
    assert 'secret' not in str(error.value)
