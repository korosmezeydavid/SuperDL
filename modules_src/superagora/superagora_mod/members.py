"""Accessible, read-only member directory for the Windows Agora client."""
import threading
import wx
from . import client

VALUES = {
    'slim': 'vékony', 'average': 'átlagos', 'athletic': 'sportos',
    'curvy': 'formás', 'stocky': 'zömök', 'broad': 'széles',
    'black': 'fekete', 'darkBrown': 'sötétbarna', 'lightBrown': 'világosbarna',
    'blond': 'szőke', 'red': 'vörös', 'gray': 'ősz', 'white': 'fehér',
    'multicolor': 'többszínű', 'dyed': 'festett', 'bald': 'kopasz',
    'shaved': 'borotvált', 'veryShort': 'nagyon rövid', 'ear': 'fülig érő',
    'chin': 'állig érő', 'shoulder': 'vállig érő', 'midBack': 'hát közepéig érő',
    'waist': 'derékig érő', 'longer': 'hosszabb', 'straight': 'egyenes',
    'wavy': 'hullámos', 'curly': 'göndör', 'coily': 'erősen göndör',
}


class MembersDialog(wx.Dialog):
    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Agora – tagok', size=(620, 620))
        self.cfg, self.get_token = cfg, get_token
        self.items, self.cursor, self.finished = [], None, False
        self.closed, self.busy, self.generation = False, False, 0
        panel = wx.Panel(self)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(wx.StaticText(panel, label='Keresés becenévre; üresen az összes tag böngészhető:'), 0, wx.ALL, 8)
        self.search = wx.TextCtrl(panel, style=wx.TE_PROCESS_ENTER)
        self.search.SetName('Keresés becenévre')
        self.search.Bind(wx.EVT_TEXT_ENTER, self._search)
        box.Add(self.search, 0, wx.EXPAND | wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.search_button = wx.Button(panel, label='&Keresés')
        self.search_button.Bind(wx.EVT_BUTTON, self._search)
        row.Add(self.search_button, 0, wx.RIGHT, 8)
        self.all_button = wx.Button(panel, label='Összes &tag')
        self.all_button.Bind(wx.EVT_BUTTON, self._browse)
        row.Add(self.all_button)
        box.Add(row, 0, wx.ALL, 8)
        self.status = wx.StaticText(panel, label='Taglista betöltése…')
        box.Add(self.status, 0, wx.ALL, 8)
        self.list = wx.ListBox(panel)
        self.list.SetName('Agora tagok')
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, self._profile)
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)
        self.more = wx.Button(panel, label='További tagok betöltése')
        self.more.Bind(wx.EVT_BUTTON, self._more)
        box.Add(self.more, 0, wx.ALL, 8)
        self.open = wx.Button(panel, label='&Profil megnyitása')
        self.open.Bind(wx.EVT_BUTTON, self._profile)
        box.Add(self.open, 0, wx.ALL, 8)
        self.detail = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.detail.SetName('Kiválasztott tag profilja')
        box.Add(self.detail, 1, wx.EXPAND | wx.ALL, 8)
        self.request = wx.Button(panel, label='Ismerősnek &jelölés')
        self.request.Bind(wx.EVT_BUTTON, self._request)
        box.Add(self.request, 0, wx.ALL, 8)
        for caption, kind in [('Pacsi küldése', 'highFive'), ('Puszi küldése', 'kiss')]:
            button = wx.Button(panel, label=caption)
            button.Bind(wx.EVT_BUTTON, lambda event, k=kind: self._gesture(k))
            box.Add(button, 0, wx.ALL, 5)
        close = wx.Button(panel, wx.ID_CLOSE, 'Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda event: self.Close())
        box.Add(close, 0, wx.ALL, 8)
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.search.SetFocus()
        self._load(False)

    def _close(self, event):
        self.closed = True
        self.generation += 1
        self.EndModal(wx.ID_CLOSE)

    def _run(self, action, done):
        if self.busy:
            return
        token = self.get_token()
        if not token:
            self.status.SetLabel('A belépés megszűnt. Lépj be újra.')
            return
        self.busy = True
        self.search_button.Disable()
        self.all_button.Disable()
        self.more.Disable()
        self.open.Disable()
        generation = self.generation
        def run():
            try:
                result, error = action(token), None
            except Exception:
                result, error = None, 'Nem sikerült a lekérés. Ellenőrizd a kapcsolatot és a belépést.'
            def finish():
                if self.closed or generation != self.generation:
                    return
                self.busy = False
                self.search_button.Enable()
                self.all_button.Enable()
                self.open.Enable(bool(self.items))
                self.more.Enable(not self.finished)
                if error:
                    self.status.SetLabel(error)
                else:
                    done(result)
            wx.CallAfter(finish)
        threading.Thread(target=run, daemon=True).start()

    def _search(self, event):
        self.items, self.cursor, self.finished = [], None, False
        self._load(False)

    def _browse(self, event):
        self.search.ChangeValue('')
        self._search(event)

    def _more(self, event):
        self._load(True)

    def _load(self, append):
        term, cursor = self.search.GetValue().strip(), self.cursor if append else None
        self.status.SetLabel('Tagok betöltése…')
        def action(token):
            if term:
                return {'page': client.search_members(self.cfg, token, term), 'isDone': True, 'continueCursor': None}
            return client.list_members(self.cfg, token, cursor)
        def done(page):
            self.items = (self.items if append else []) + page['page']
            self.cursor, self.finished = page['continueCursor'], page['isDone']
            self.list.Set([item['nickname'] for item in self.items])
            if self.items and self.list.GetSelection() == wx.NOT_FOUND:
                self.list.SetSelection(0)
            self.open.Enable(bool(self.items))
            self.more.Enable(not self.finished)
            self.status.SetLabel(f"{len(self.items)} tag betöltve." + (' Továbbiak tölthetők be.' if not self.finished else ''))
        self._run(action, done)

    def _profile(self, event):
        index = self.list.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self.items):
            self.status.SetLabel('Válassz ki egy tagot.')
            return
        item = self.items[index]
        self.status.SetLabel('Profil betöltése…')
        def done(profile):
            if not isinstance(profile, dict) or profile.get('status') != 'ok':
                self.detail.ChangeValue('A profil nem érhető el.')
            else:
                names = {'nickname': 'Becenév', 'about': 'Bemutatkozás', 'heightCm': 'Magasság cm',
                         'build': 'Alkat', 'hairColor': 'Hajszín', 'hairLength': 'Hajhossz', 'hairTexture': 'Hajforma'}
                lines = [f"{label}: {VALUES.get(profile[key], profile[key]) if isinstance(profile[key], str) else profile[key]}"
                         for key, label in names.items() if profile.get(key) not in (None, '')]
                if len(lines) <= 1:
                    lines.append('A tag nem osztott meg további adatokat.')
                self.detail.ChangeValue('\n'.join(lines))
            self.status.SetLabel('Profil betöltve.')
            self.detail.SetFocus()
        self._run(lambda token: client.member_profile(self.cfg, token, item['profileId']), done)

    def _request(self, event):
        index = self.list.GetSelection()
        if self.busy or index == wx.NOT_FOUND or index >= len(self.items):
            self.status.SetLabel('Válassz ki egy tagot, és várd meg a folyamatban lévő műveletet.')
            return
        item = self.items[index]
        dialog = wx.TextEntryDialog(self, 'Írj személyes üzenetet a kéréshez (1–300 karakter):',
                                    'Ismerősnek jelölés: ' + item['nickname'])
        accepted = dialog.ShowModal() == wx.ID_OK
        note = dialog.GetValue().strip()
        dialog.Destroy()
        if not accepted:
            return
        if not 1 <= len(note) <= 300:
            self.status.SetLabel('A személyes üzenet 1–300 karakter legyen; a kérés nem lett elküldve.')
            return
        self.status.SetLabel('Kérés küldése…')
        def done(result):
            self.status.SetLabel('A kérés feldolgozva. Az állapotot az ismerőslistában ellenőrizheted.')
            self.request.SetFocus()
        self._run(lambda token: client.friend_request(self.cfg, token, item['profileId'], note), done)

    def _gesture(self, kind):
        index = self.list.GetSelection()
        if self.busy or index == wx.NOT_FOUND or index >= len(self.items):
            self.status.SetLabel('Válassz ki egy tagot, és várd meg a folyamatban lévő műveletet.')
            return
        item = self.items[index]
        caption = 'Pacsi' if kind == 'highFive' else 'Puszi'
        self.status.SetLabel(caption + ' küldése…')
        self._run(lambda token: client.gesture_send(self.cfg, token, item['profileId'], kind),
                  lambda result: self.status.SetLabel(caption + ' elküldve: ' + item['nickname']))
