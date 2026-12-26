from unittest.mock import patch
import wx
from modules_src.superagora.superagora_mod import client
from modules_src.superagora.superagora_mod.own_profile import OwnProfileDialog


class ImmediateThread:
    def __init__(self, target, **kwargs):
        self.target = target
    def start(self):
        self.target()


def test_profile_load_and_minimal_changes_keep_unedited_fields():
    app = wx.App.Get() or wx.App(False)
    profile = {'nickname': 'Anna', 'about': 'Szia', 'heightCm': 170,
               'build': 'athletic', 'shareProfile': False}
    with patch.object(client, 'own_profile', return_value=profile.copy()), \
         patch('modules_src.superagora.superagora_mod.own_profile.threading.Thread', ImmediateThread), \
         patch('modules_src.superagora.superagora_mod.own_profile.wx.CallAfter', lambda f, *a: f(*a)):
        dialog = OwnProfileDialog(None, {}, lambda: 'test-token')
    try:
        assert dialog.loaded and dialog.height.GetSelection() == 71
        assert dialog._changes() == {}
        dialog.about.ChangeValue('')
        dialog.share.SetValue(True)
        assert dialog._changes() == {'about': None, 'shareProfile': True}
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()


def test_save_only_allowed_changed_fields_as_one_mutation():
    with patch.object(client, 'call') as call:
        client.save_own_profile({}, 'token', {'heightCm': 170, 'shareProfile': False})
    assert call.call_args.args[2:] == ('agora/profile:saveOwnProfile', {'heightCm': 170, 'shareProfile': False})
    assert call.call_args.kwargs['mutation'] is True


def test_failed_profile_load_does_not_enable_saving():
    app = wx.App.Get() or wx.App(False)
    with patch.object(client, 'own_profile', side_effect=OSError('offline')), \
         patch('modules_src.superagora.superagora_mod.own_profile.threading.Thread', ImmediateThread), \
         patch('modules_src.superagora.superagora_mod.own_profile.wx.CallAfter', lambda f, *a: f(*a)):
        dialog = OwnProfileDialog(None, {}, lambda: 'test-token')
    try:
        assert not dialog.loaded and not dialog.save.IsEnabled()
    finally:
        dialog.closed = True
        dialog.Destroy()
        app.Yield()
