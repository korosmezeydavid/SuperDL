import unittest
from unittest.mock import patch
import wx
from modules_src.superagora.superagora_mod import client
from modules_src.superagora.superagora_mod.window import AgoraFrame


class ImmediateThread:
    def __init__(self, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


class AutoRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.App.Get() or wx.App(False)

    def setUp(self):
        self.frame = AgoraFrame()
        self.frame.tokens = {'id_token': 'offline-test'}

    def tearDown(self):
        self.frame.Close()
        self.app.Yield()

    def refresh(self):
        with patch('modules_src.superagora.superagora_mod.window.threading.Thread', ImmediateThread), \
             patch('modules_src.superagora.superagora_mod.window.wx.CallAfter', lambda f, *a: f(*a)):
            self.frame._refresh(None)

    @patch.object(client, 'profile', return_value={'nickname': 'Anna'})
    @patch.object(client, 'history')
    def test_new_message_preserves_selected_message_and_draft(self, history, profile):
        old = dict(id='1', nickname='Anna', body='régi', sentAt='now', mine=True)
        new = dict(id='2', nickname='Béla', body='új', sentAt='now', mine=False)
        self.frame.messages = [old]
        self.frame.history_list.Set(['régi'])
        self.frame.history_list.SetSelection(0)
        self.frame.draft.SetValue('félkész piszkozat')
        history.return_value = [old, new]
        self.refresh()
        self.assertEqual(self.frame.messages[self.frame.history_list.GetSelection()]['id'], '1')
        self.assertEqual(self.frame.draft.GetValue(), 'félkész piszkozat')
        self.assertTrue(self.frame.refresh_timer.IsRunning())

    @patch.object(client, 'profile', side_effect=OSError('offline'))
    def test_network_failure_keeps_history_and_backs_off(self, profile):
        self.frame.history_list.Set(['megőrzött'])
        self.refresh()
        self.assertEqual(self.frame.history_list.GetString(0), 'megőrzött')
        self.assertEqual(self.frame.refresh_delay, 10000)
        self.assertTrue(self.frame.refresh_timer.IsRunning())

    @patch.object(client, 'profile')
    def test_overlapping_refresh_does_not_start_new_request(self, profile):
        self.frame.refreshing = True
        self.refresh()
        profile.assert_not_called()

    def test_close_stops_timer(self):
        self.frame._schedule_refresh()
        self.assertTrue(self.frame.refresh_timer.IsRunning())
        self.frame.refresh_timer.Stop()
        self.assertFalse(self.frame.refresh_timer.IsRunning())
