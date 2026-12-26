"""Read and dismiss Agora gesture notifications."""
import threading
import wx
from . import client


class NotificationsDialog(wx.Dialog):
    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Super Agora – értesítések', size=(620, 480))
        self.cfg, self.get_token = cfg, get_token
        self.closed, self.busy = False, False
        self.items, self.cursor, self.done = [], None, True
        panel = wx.Panel(self)
        box = wx.BoxSizer(wx.VERTICAL)
        self.status = wx.StaticText(panel, label='Értesítések betöltése…')
        box.Add(self.status, 0, wx.ALL, 8)
        self.list = wx.ListBox(panel)
        self.list.SetName('Pacsi és puszi értesítések')
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)
        self.more = wx.Button(panel, label='További értesítések')
        self.more.Bind(wx.EVT_BUTTON, lambda e: self._load(True))
        box.Add(self.more, 0, wx.ALL, 8)
        self.mark = wx.Button(panel, label='Olvasottnak jelölés')
        self.mark.Bind(wx.EVT_BUTTON, lambda e: self._action(False))
        box.Add(self.mark, 0, wx.ALL, 8)
        self.dismiss = wx.Button(panel, label='Értesítés bezárása')
        self.dismiss.Bind(wx.EVT_BUTTON, lambda e: self._action(True))
        box.Add(self.dismiss, 0, wx.ALL, 8)
        close = wx.Button(panel, wx.ID_CLOSE, 'Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        box.Add(close, 0, wx.ALL, 8)
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.list.SetFocus()
        self._load(False)

    def _close(self, event):
        self.closed = True
        self.EndModal(wx.ID_CLOSE)

    def _run(self, action, done):
        if self.busy or self.closed:
            return
        token = self.get_token()
        if not token:
            self.status.SetLabel('A belépés megszűnt. Lépj be újra.')
            return
        self.busy = True
        self.more.Disable()
        self.mark.Disable()
        self.dismiss.Disable()
        def worker():
            try:
                result, error = action(token), False
            except Exception:
                result, error = None, True
            def finish():
                if self.closed:
                    return
                self.busy = False
                if error:
                    self.status.SetLabel('Nem sikerült a művelet. Ellenőrizd a kapcsolatot.')
                else:
                    done(result)
                self.more.Enable(not self.done)
                self.mark.Enable(bool(self.items))
                self.dismiss.Enable(bool(self.items))
            wx.CallAfter(finish)
        threading.Thread(target=worker, daemon=True).start()

    def _load(self, append):
        cursor = self.cursor if append else None
        def done(page):
            previous = self.list.GetSelection()
            self.items = (self.items if append else []) + page['page']
            self.cursor, self.done = page['continueCursor'], page['isDone']
            def label(item):
                person = item.get('senderNickname') or 'Nem elérhető tag'
                gesture = 'pacsit dobott' if item.get('kind') == 'highFive' else 'puszit küldött'
                return f"{person} {gesture} – {item.get('at', '')}{'' if item.get('read') else ' – olvasatlan'}"
            self.list.Set([label(item) for item in self.items])
            if self.items:
                self.list.SetSelection(max(0, min(previous, len(self.items) - 1)))
            self.status.SetLabel(f'{len(self.items)} értesítés.')
        self._run(lambda token: client.gestures(self.cfg, token, cursor), done)

    def _action(self, dismiss):
        index = self.list.GetSelection()
        if not 0 <= index < len(self.items):
            self.status.SetLabel('Válassz ki egy értesítést.')
            return
        gesture_id = self.items[index].get('id')
        if not isinstance(gesture_id, str):
            self.status.SetLabel('Az értesítés nem érhető el.')
            return
        self._run(lambda token: client.gesture_action(self.cfg, token, gesture_id, dismiss),
                  lambda result: wx.CallAfter(self._load, False))
