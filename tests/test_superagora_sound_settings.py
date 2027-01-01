import json
from unittest.mock import patch

import wx
from superdl import store
from modules_src.superagora.superagora_mod import esemenyek, settings
from modules_src.superagora.superagora_mod.window import AgoraFrame


def test_defaults_speak_without_sound_and_profile_changes_are_off(tmp_path):
    with patch.object(store, 'CONFIG_DIR', tmp_path):
        modok = settings.load()['ertesitesek']
        assert modok.pop('profil') == 0
        assert set(modok.values()) == {settings.BESZED}


def test_old_three_switches_are_carried_over(tmp_path):
    (tmp_path / 'superagora-settings.json').write_text(json.dumps(
        {'message_sounds': True, 'notification_sounds': False, 'read_messages': False}), encoding='utf-8')
    with patch.object(store, 'CONFIG_DIR', tmp_path):
        modok = settings.load()['ertesitesek']
        assert modok['privat'] == modok['kozos'] == settings.HANG
        assert modok['gesztus'] == settings.BESZED and modok['profil'] == 0


def test_each_category_is_saved_separately_and_previewed(tmp_path):
    app = wx.App.Get() or wx.App(False)
    with patch.object(store, 'CONFIG_DIR', tmp_path), patch.object(esemenyek, 'hang') as hang:
        frame = AgoraFrame()
        try:
            frame.modok['gesztus'].SetSelection(3)
            frame._save_notification_settings('gesztus')
            hang.assert_called_once_with('gesztus')
            frame.modok['ismeros'].SetSelection(0)
            frame._save_notification_settings('ismeros')
            hang.assert_called_once()
            modok = settings.load()['ertesitesek']
            assert (modok['gesztus'], modok['ismeros'], modok['privat']) == (3, 0, 1)
            content = (tmp_path / 'superagora-settings.json').read_text(encoding='utf-8')
            assert 'token' not in content and 'nickname' not in content
        finally:
            frame.Close()
            app.Yield()
