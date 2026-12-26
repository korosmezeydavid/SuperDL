from unittest.mock import patch, Mock
import wx
from superdl import store
from modules_src.superagora.superagora_mod import settings
from modules_src.superagora.superagora_mod.window import AgoraFrame


def test_sound_preferences_are_separate_and_persist(tmp_path):
    with patch.object(store, 'CONFIG_DIR', tmp_path):
        assert settings.load() == {'message_sounds': False, 'notification_sounds': False, 'read_messages': True}
        settings.save({'message_sounds': True, 'notification_sounds': False, 'read_messages': True})
        assert settings.load() == {'message_sounds': True, 'notification_sounds': False, 'read_messages': True}
        content = (tmp_path / 'superagora-settings.json').read_text(encoding='utf-8')
        assert 'token' not in content and 'nickname' not in content


def test_sound_controls_and_test_buttons_respect_preference(tmp_path):
    app = wx.App.Get() or wx.App(False)
    with patch.object(store, 'CONFIG_DIR', tmp_path):
        frame = AgoraFrame()
        try:
            frame._play_sound = Mock()
            frame._play_notification_sound = Mock()
            frame._test_sound(False)
            frame._play_sound.assert_not_called()
            assert 'ki vannak kapcsolva' in frame.status.GetValue()
            frame.sound_enabled.SetValue(True)
            frame.other_sounds.SetValue(True)
            frame._save_sound_settings(None)
            frame._test_sound(False)
            frame._test_sound(True)
            frame._play_sound.assert_called_once_with(incoming=True)
            frame._play_notification_sound.assert_called_once()
            assert settings.load() == {'message_sounds': True, 'notification_sounds': True, 'read_messages': True}
        finally:
            frame.Close()
            app.Yield()
