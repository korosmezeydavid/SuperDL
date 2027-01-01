"""Read and dismiss Agora gesture notifications."""
import wx
from . import client
from .kozos import AgoraDialog, Allapot, allit, ido, lista_tolt


class NotificationsDialog(AgoraDialog):
    SUGO = ('A kapott pacsik és puszik listája.\n\n'
            'Enter vagy Shift+F10: olvasottnak jelölés vagy eltávolítás.\n'
            'Delete: a kijelölt értesítés eltávolítása.')

    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Super Agora – értesítések', size=(620, 480))
        self.cfg, self.get_token = cfg, get_token
        self.items, self.cursor, self.done = [], None, True
        panel = wx.Panel(self)
        box = wx.BoxSizer(wx.VERTICAL)
        self.status = Allapot(panel, label='Értesítések betöltése…')
        box.Add(self.status, 0, wx.ALL, 8)
        box.Add(wx.StaticText(panel, label='Pacsi és puszi értesítések:'), 0, wx.LEFT, 8)
        self.list = wx.ListBox(panel)
        self.list.SetName('Pacsi és puszi értesítések')
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)
        self.more = wx.Button(panel, label='&További értesítések')
        self.more.Bind(wx.EVT_BUTTON, lambda e: self._load(True))
        box.Add(self.more, 0, wx.ALL, 8)
        self.mark = wx.Button(panel, label='&Olvasottnak jelölés')
        self.mark.Bind(wx.EVT_BUTTON, lambda e: self._action(False))
        box.Add(self.mark, 0, wx.ALL, 8)
        self.mark_all = wx.Button(panel, label='Ö&sszes olvasottnak jelölése')
        self.mark_all.Bind(wx.EVT_BUTTON, lambda e: self._mind_olvasott())
        box.Add(self.mark_all, 0, wx.ALL, 8)
        self.dismiss = wx.Button(panel, label='Értesítés &eltávolítása')
        self.dismiss.Bind(wx.EVT_BUTTON, lambda e: self._action(True))
        box.Add(self.dismiss, 0, wx.ALL, 8)
        close = wx.Button(panel, wx.ID_CLOSE, '&Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        box.Add(close, 0, wx.ALL, 8)
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self._menut_kap(self.list)
        self.list.SetFocus()
        self._controls()
        self._load(False)

    def _controls(self):
        allit(self.more, not self.done, self.list)
        allit(self.mark, self.items, self.list)
        allit(self.mark_all, any(not item.get('read') for item in self.items), self.list)
        allit(self.dismiss, self.items, self.list)

    def _key(self, event):
        if event.GetKeyCode() == wx.WXK_DELETE and self.list.HasFocus():
            self._action(True)
        else:
            super()._key(event)

    def _enter(self, vezerlo):
        self._menu_mutat(self.list)
        return True

    def _frissit(self):
        self._load(False)

    def _menu_tetelek(self, lista):
        van = 0 <= self.list.GetSelection() < len(self.items)
        return [('Olvasottnak jelölés', lambda: self._action(False), van),
                ('Összes olvasottnak jelölése', self._mind_olvasott, self.mark_all.IsThisEnabled()),
                ('Eltávolítás', lambda: self._action(True), van)]

    def _load(self, append):
        cursor = self.cursor if append else None
        def done(page):
            previous = self.list.GetSelection()
            self.items = (self.items if append else []) + page['page']
            self.cursor, self.done = page['continueCursor'], page['isDone']
            def label(item):
                person = item.get('senderNickname') or 'Nem elérhető tag'
                gesture = 'pacsit dobott' if item.get('kind') == 'highFive' else 'puszit küldött'
                return f"{person} {gesture} – {ido(item.get('at', ''))}{' – olvasott' if item.get('read') else ' – olvasatlan'}"
            lista_tolt(self.list, [label(item) for item in self.items], previous)
            self.status.SetLabel(f'{len(self.items)} értesítés.' if self.items else 'Nincs értesítésed.')
        self._run(lambda token: client.gestures(self.cfg, token, cursor), done, reading=True)

    def _mind_olvasott(self):
        def done(result):
            self.status.SetLabel('Minden értesítés olvasott.')
            wx.CallAfter(self._load, False)
        self._run(lambda token: client.gestures_mark_all(self.cfg, token), done)

    def _action(self, dismiss):
        index = self.list.GetSelection()
        if not 0 <= index < len(self.items):
            self.status.SetLabel('Válassz ki egy értesítést.')
            return
        gesture_id = self.items[index].get('id')
        if not isinstance(gesture_id, str):
            self.status.SetLabel('Az értesítés nem érhető el.')
            return
        def done(result):
            self.status.SetLabel('Eltávolítva.' if dismiss else 'Olvasottnak jelölve.')
            wx.CallAfter(self._load, False)
        self._run(lambda token: client.gesture_action(self.cfg, token, gesture_id, dismiss), done)
