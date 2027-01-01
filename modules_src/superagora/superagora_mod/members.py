"""Accessible, read-only member directory for the Windows Agora client."""
import wx
from . import client
from .figyelo import KAPCSOLAT
from .kozos import AgoraDialog, Allapot, allit, lista_tolt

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


class MembersDialog(AgoraDialog):
    HIBA = 'Nem sikerült a művelet. Ellenőrizd a kapcsolatot és a belépést.'
    SUGO = ('Az Agora tagjai. Írj be egy becenevet és nyomj Entert, vagy böngészd az összes tagot.\n\n'
            'Enter a listán: a tag adatlapja. Escape az adatlapról: vissza a listára.\n'
            'Shift+F10: ismerősnek jelölés, pacsi, puszi.')

    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Agora – tagok', size=(620, 620))
        self.cfg, self.get_token = cfg, get_token
        self.items, self.cursor, self.finished = [], None, True
        self.keresett = False
        self.kapcsolatok = None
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
        self.status = Allapot(panel, label='Taglista betöltése…')
        box.Add(self.status, 0, wx.ALL, 8)
        box.Add(wx.StaticText(panel, label='Agora tagok:'), 0, wx.LEFT, 8)
        self.list = wx.ListBox(panel)
        self.list.SetName('Agora tagok')
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, self._profile)
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)
        self.more = wx.Button(panel, label='To&vábbi tagok betöltése')
        self.more.Bind(wx.EVT_BUTTON, self._more)
        box.Add(self.more, 0, wx.ALL, 8)
        self.open = wx.Button(panel, label='&Adatlap megnyitása')
        self.open.Bind(wx.EVT_BUTTON, self._profile)
        box.Add(self.open, 0, wx.ALL, 8)
        box.Add(wx.StaticText(panel, label='Kiválasztott tag adatlapja:'), 0, wx.LEFT, 8)
        self.detail = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.detail.SetName('Kiválasztott tag adatlapja')
        box.Add(self.detail, 1, wx.EXPAND | wx.ALL, 8)
        self.request = wx.Button(panel, label='Ismerősnek &jelölés')
        self.request.Bind(wx.EVT_BUTTON, self._request)
        box.Add(self.request, 0, wx.ALL, 8)
        self.gestures = []
        for caption, kind in [('Pa&csi küldése', 'highFive'), ('P&uszi küldése', 'kiss')]:
            button = wx.Button(panel, label=caption)
            button.Bind(wx.EVT_BUTTON, lambda event, k=kind: self._gesture(k))
            box.Add(button, 0, wx.ALL, 5)
            self.gestures.append(button)
        close = wx.Button(panel, wx.ID_CLOSE, '&Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda event: self.Close())
        box.Add(close, 0, wx.ALL, 8)
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self._menut_kap(self.list)
        self.search.SetFocus()
        self._controls()
        self._load(False)

    def _controls(self):
        allit(self.open, self.items, self.list)
        allit(self.more, not self.finished, self.list)
        for gomb in (self.request, *self.gestures):
            allit(gomb, self.items, self.list)

    def _enter(self, vezerlo):
        self._profile(None)
        return True

    def _vissza(self, vezerlo):
        if vezerlo is not None and vezerlo == self.detail:
            self.list.SetFocus()
            return True
        return False

    def _frissit(self):
        self._load(False)

    def _allapot(self, item):
        """Ismeretlen (le nem kérdezett) állapotnál None: olyat nem állítunk."""
        if item['nickname'] == getattr(self.GetParent(), 'current_nickname', None):
            return 'mine'
        if self.kapcsolatok is None:
            return None
        return self.kapcsolatok.get(item['profileId'], {}).get('allapot', 'none')

    def _sor(self, item):
        allapot = self._allapot(item)
        return item['nickname'] + (' – ' + KAPCSOLAT[allapot] if allapot else '')

    def _menu_tetelek(self, lista):
        index = self.list.GetSelection()
        van = 0 <= index < len(self.items)
        jelolheto = van and self._allapot(self.items[index]) in (None, 'none')
        return [('Adatlap megnyitása', lambda: self._profile(None), van),
                ('Ismerősnek jelölés…', lambda: self._request(None), jelolheto),
                ('Pacsi küldése', lambda: self._gesture('highFive'), van),
                ('Puszi küldése', lambda: self._gesture('kiss'), van)]

    def _search(self, event):
        self.keresett = True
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
            page = ({'page': client.search_members(self.cfg, token, term), 'isDone': True, 'continueCursor': None}
                    if term else client.list_members(self.cfg, token, cursor))
            try:
                return page, client.relations(self.cfg, token, blocked=True)
            except Exception:
                return page, None       # a taglista kapcsolatok nélkül is használható
        def done(result):
            page, self.kapcsolatok = result
            self.items = (self.items if append else []) + page['page']
            self.cursor, self.finished = page['continueCursor'], page['isDone']
            lista_tolt(self.list, [self._sor(item) for item in self.items],
                       self.list.GetSelection() if append else 0)
            if self.keresett and self.items:
                self.list.SetFocus()      # keresés után rögtön a találatokon
            self.keresett = False
            self.status.SetLabel('Nincs találat.' if not self.items else f"{len(self.items)} tag betöltve." + (' Továbbiak tölthetők be.' if not self.finished else ''))
        self._run(action, done, reading=True)

    def _profile(self, event):
        index = self.list.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self.items):
            self.status.SetLabel('Válassz ki egy tagot.')
            return
        item = self.items[index]
        self.status.SetLabel('Adatlap betöltése…')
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
            self.status.csendben('Adatlap betöltve.')
            self.detail.SetFocus()
        self._run(lambda token: client.member_profile(self.cfg, token, item['profileId']), done, reading=True)

    def _request(self, event):
        index = self.list.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self.items):
            self.status.SetLabel('Válassz ki egy tagot.')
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
            if self.kapcsolatok is not None and self._allapot(item) == 'none':
                self.kapcsolatok[item['profileId']] = {'allapot': 'outgoing', 'nev': item['nickname']}
                lista_tolt(self.list, [self._sor(x) for x in self.items], index)
            self.status.SetLabel('Ismerőskérés elküldve: ' + item['nickname'] + '.')
        self._run(lambda token: client.friend_request(self.cfg, token, item['profileId'], note), done)

    def _gesture(self, kind):
        index = self.list.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self.items):
            self.status.SetLabel('Válassz ki egy tagot.')
            return
        item = self.items[index]
        caption = 'Pacsi' if kind == 'highFive' else 'Puszi'
        self.status.SetLabel(caption + ' küldése…')
        self._run(lambda token: client.gesture_send(self.cfg, token, item['profileId'], kind),
                  lambda result: self.status.SetLabel(caption + ' elküldve: ' + item['nickname']))
