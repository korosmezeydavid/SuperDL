"""Accessible editor for the current user's optional Agora profile."""
import threading
import wx
from . import client


OPTIONS = {
    'build': ('Alkat', [('slim', 'Vékony'), ('average', 'Átlagos'), ('athletic', 'Sportos'),
                        ('curvy', 'Formás'), ('stocky', 'Zömök'), ('broad', 'Széles')]),
    'hairColor': ('Hajszín', [('black', 'Fekete'), ('darkBrown', 'Sötétbarna'), ('lightBrown', 'Világosbarna'),
                              ('blond', 'Szőke'), ('red', 'Vörös'), ('gray', 'Ősz'), ('white', 'Fehér'),
                              ('multicolor', 'Többszínű'), ('dyed', 'Festett')]),
    'hairLength': ('Hajhossz', [('bald', 'Kopasz'), ('shaved', 'Borotvált'), ('veryShort', 'Nagyon rövid'),
                                ('ear', 'Fülig ér'), ('chin', 'Állig ér'), ('shoulder', 'Vállig ér'),
                                ('midBack', 'Hát közepéig ér'), ('waist', 'Derékig ér'), ('longer', 'Hosszabb')]),
    'hairTexture': ('Hajszerkezet', [('straight', 'Egyenes'), ('wavy', 'Hullámos'),
                                     ('curly', 'Göndör'), ('coily', 'Erősen göndör')]),
}


class OwnProfileDialog(wx.Dialog):
    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Super Agora – profilom', size=(640, 680))
        self.cfg, self.get_token = cfg, get_token
        self.busy, self.closed, self.loaded = False, False, False
        self.original = {}
        panel = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
        panel.SetScrollRate(0, 12)
        box = wx.BoxSizer(wx.VERTICAL)
        self.status = wx.StaticText(panel, label='Profil betöltése…')
        box.Add(self.status, 0, wx.ALL, 8)
        self.nickname = wx.StaticText(panel, label='Becenév: betöltés…')
        box.Add(self.nickname, 0, wx.ALL, 8)
        box.Add(wx.StaticText(panel, label='Bemutatkozás (legfeljebb 1000 karakter):'), 0, wx.ALL, 6)
        self.about = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
        self.about.SetName('Bemutatkozás')
        box.Add(self.about, 1, wx.EXPAND | wx.ALL, 6)
        box.Add(wx.StaticText(panel, label='Magasság:'), 0, wx.ALL, 6)
        self.height = wx.Choice(panel, choices=['Nincs megadva'] + [f'{n} centiméter' for n in range(100, 251)])
        self.height.SetName('Magasság')
        self.height.SetSelection(0)
        box.Add(self.height, 0, wx.EXPAND | wx.ALL, 6)
        self.choices, self.values_by_key = {}, {}
        for key, (label, options) in OPTIONS.items():
            box.Add(wx.StaticText(panel, label=label + ':'), 0, wx.ALL, 6)
            choice = wx.Choice(panel, choices=['Nincs megadva'] + [text for _, text in options])
            choice.SetName(label)
            choice.SetSelection(0)
            self.choices[key] = choice
            self.values_by_key[key] = [None] + [value for value, _ in options]
            box.Add(choice, 0, wx.EXPAND | wx.ALL, 6)
        self.share = wx.CheckBox(panel, label='A bemutatkozásom és külső jellemzőim megosztása az Agora tagjaival')
        box.Add(self.share, 0, wx.ALL, 8)
        self.save = wx.Button(panel, label='Profil mentése')
        self.save.Bind(wx.EVT_BUTTON, self._save)
        box.Add(self.save, 0, wx.ALL, 8)
        close = wx.Button(panel, wx.ID_CLOSE, 'Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        box.Add(close, 0, wx.ALL, 8)
        panel.SetSizer(box)
        panel.FitInside()
        self.Bind(wx.EVT_CLOSE, self._close)
        self._enable(False)
        self._load()

    def _enable(self, enabled):
        for control in [self.about, self.height, self.share, self.save, *self.choices.values()]:
            control.Enable(enabled)

    def _run(self, action, done):
        if self.busy or self.closed:
            return
        token = self.get_token()
        if not token:
            self.status.SetLabel('A belépés megszűnt. Lépj be újra.')
            return
        self.busy = True
        self._enable(False)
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
                    self.status.SetLabel('A művelet nem sikerült. A módosítások megmaradtak; ellenőrizd a kapcsolatot.')
                else:
                    done(result)
                self._enable(self.loaded)
            wx.CallAfter(finish)
        threading.Thread(target=worker, daemon=True).start()

    def _load(self):
        def done(profile):
            self.original = profile
            self.nickname.SetLabel('Becenév: ' + profile['nickname'])
            self.about.ChangeValue(profile.get('about') or '')
            height = profile.get('heightCm')
            if isinstance(height, int) and not isinstance(height, bool) and 100 <= height <= 250:
                self.height.SetSelection(height - 99)
            for key, choice in self.choices.items():
                value = profile.get(key)
                values = self.values_by_key[key]
                if value is not None and value not in values:
                    values.append(value)
                    choice.Append('Korábban beállított érték: ' + str(value))
                choice.SetSelection(values.index(value) if value in values else 0)
            self.share.SetValue(profile.get('shareProfile') is True)
            self.loaded = True
            self.status.SetLabel('Profil betöltve. A mezők kitöltése önkéntes.')
            wx.CallAfter(self.about.SetFocus)
        self._run(lambda token: client.own_profile(self.cfg, token), done)

    def _current(self):
        height = self.height.GetSelection()
        result = {'about': self.about.GetValue() or None,
                  'heightCm': height + 99 if height > 0 else None,
                  'shareProfile': self.share.GetValue()}
        for key, choice in self.choices.items():
            index = choice.GetSelection()
            result[key] = self.values_by_key[key][index] if index >= 0 else None
        return result

    def _changes(self):
        current = self._current()
        return {key: value for key, value in current.items()
                if value != (bool(self.original.get(key, False)) if key == 'shareProfile' else self.original.get(key))}

    def _save(self, event):
        if not self.loaded or self.busy:
            return
        changes = self._changes()
        if len(self.about.GetValue()) > 1000:
            self.status.SetLabel('A bemutatkozás legfeljebb 1000 karakter lehet.')
            self.about.SetFocus()
            return
        if not changes:
            self.status.SetLabel('Nincs mentendő módosítás.')
            return
        self.status.SetLabel('Profil mentése…')
        def done(result):
            for key, value in changes.items():
                self.original[key] = value
            self.status.SetLabel('Profil mentve.')
            wx.CallAfter(self.save.SetFocus)
        self._run(lambda token: client.save_own_profile(self.cfg, token, changes), done)

    def _close(self, event):
        if self.busy:
            self.status.SetLabel('Várd meg a folyamatban lévő műveletet.')
            return
        if self.loaded and self._changes():
            if wx.MessageBox('Bezárod a profilt a nem mentett módosítások nélkül?', 'Nem mentett profil',
                             wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES:
                return
        self.closed = True
        self.EndModal(wx.ID_CLOSE)
