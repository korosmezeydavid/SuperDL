import threading

import wx

from .kozos import AgoraDialog, FOGLALT


class RequestDialog(AgoraDialog):
    def _run(self, action, done, error, *, reading=False):
        if self.busy:
            self._announce(FOGLALT)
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
                self._announce('A munkamenet megváltozott. Frissíts F5-tel, mielőtt újra küldenél.')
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

    def _vissza(self, vezerlo):
        # A teljes szövegről az Escape a listára visz, onnan zár.
        if vezerlo is not None and vezerlo == getattr(self, 'detail', None):
            self.items.SetFocus()
            return True
        return False

    def _frissit(self):
        self._load(False)
