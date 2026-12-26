"""Offline tests: callback safety and native first-milestone window."""
import threading
import unittest
import urllib.error
import urllib.request
from modules_src.superagora.superagora_mod import auth


class CallbackTests(unittest.TestCase):
    def test_wrong_state_does_not_complete_login(self):
        server = auth.CallbackServer(('127.0.0.1', 0), auth.Handler)
        server.done = threading.Event()
        server.expected_state = 'expected'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}/callback'
        try:
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(base + '?code=fake&state=wrong')
            self.assertEqual(err.exception.code, 400)
            err.exception.close()
            self.assertFalse(server.done.is_set())
            with urllib.request.urlopen(base + '?code=fake&state=expected') as response:
                self.assertEqual(response.status, 200)
            self.assertTrue(server.done.wait(1))
        finally:
            server.shutdown()
            server.server_close()

    def test_cancel_does_not_wait_for_login_timeout(self):
        cancel = threading.Event()
        cancel.set()
        self.assertFalse(auth._wait_callback(threading.Event(), cancel))


class NativeWindowTests(unittest.TestCase):
    def test_initial_state_and_close(self):
        import wx
        from modules_src.superagora.superagora_mod.window import AgoraFrame
        app = wx.App.Get() or wx.App(False)
        frame = AgoraFrame()
        self.assertTrue(frame.login_button.IsEnabled())
        self.assertFalse(frame.logout_button.IsEnabled())
        self.assertEqual(frame.tokens, {})
        frame.Close()
        app.Yield()
        self.assertTrue(frame.cancel.is_set())


if __name__ == '__main__':
    unittest.main()
