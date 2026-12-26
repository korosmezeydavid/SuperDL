import threading

import wx


class RequestDialog(wx.Dialog):
    def _announce(self, message):
        self.status.SetLabel(message)
        wx.Accessible.NotifyEvent(wx.ACC_EVENT_OBJECT_NAMECHANGE, self.status, wx.OBJID_CLIENT, 0)

    def _run(self, action, done, error, *, reading=False):
        if self.busy:
            self._announce('Művelet folyamatban. Próbáld újra később.')
            return
        token = self.get_token()
        if not token:
            self._clear_view()
            self._controls()
            self._announce('A belépés nem elérhető. Próbáld újra később.')
            return
        self.busy = True
        self._controls()

        def finish(result):
            if not self:
                return
            self.busy = False
            if self.get_token() != token:
                self._clear_view()
                self._announce('A munkamenet megváltozott. Frissíts, mielőtt újra küldenél.')
            elif result is None:
                if reading:
                    self._clear_view()
                self._announce(error)
            else:
                done(result)
            self._controls()

        def worker():
            try:
                result = action(token)
            except Exception:
                result = None
            wx.CallAfter(finish, result)

        threading.Thread(target=worker, daemon=True).start()
