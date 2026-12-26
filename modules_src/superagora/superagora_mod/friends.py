"""Friend list and incoming requests for the Windows client."""
import wx
from . import client
from .kozos import AgoraDialog, Allapot, allit, lista_tolt


class FriendsDialog(AgoraDialog):
    SUGO = ('Ismerősök, kérelmek és letiltott tagok. A felső választóban döntöd el, melyik lista látszik.\n\n'
            'Enter egy ismerősön: privát beszélgetés.\n'
            'Enter egy kérelmen, vagy Shift+F10 bárhol: a választható műveletek.')
    STATES = ('friend', 'incoming', 'outgoing', 'blocked')

    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Agora – ismerősök', size=(600, 560))
        self.cfg, self.get_token = cfg, get_token
        self.items, self.cursor, self.is_done = [], None, True
        panel = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
        panel.SetScrollRate(0, 12)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(wx.StaticText(panel, label='Melyik lista:'), 0, wx.ALL, 6)
        self.kind = wx.Choice(panel, choices=['Ismerősök', 'Beérkezett kérelmek', 'Elküldött kérelmek', 'Letiltottak'])
        self.kind.SetName('Ismerőslista típusa')
        self.kind.SetSelection(0)
        self.kind.Bind(wx.EVT_CHOICE, self._change)
        box.Add(self.kind, 0, wx.EXPAND | wx.ALL, 6)
        self.status = Allapot(panel, label='Betöltés…')
        box.Add(self.status, 0, wx.ALL, 6)
        box.Add(wx.StaticText(panel, label='Ismerősök és kérelmek:'), 0, wx.LEFT, 6)
        self.list = wx.ListBox(panel)
        self.list.SetName('Ismerősök és kérelmek')
        self.list.Bind(wx.EVT_LISTBOX, self._select)
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 6)
        box.Add(wx.StaticText(panel, label='Kérelem személyes üzenete:'), 0, wx.LEFT, 6)
        self.detail = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.detail.SetName('A kérelem személyes üzenete')
        box.Add(self.detail, 1, wx.EXPAND | wx.ALL, 6)
        self.more = wx.Button(panel, label='&Továbbiak betöltése')
        self.more.Bind(wx.EVT_BUTTON, self._more)
        box.Add(self.more, 0, wx.ALL, 6)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.accept = wx.Button(panel, label='Kérelem &elfogadása')
        self.accept.Bind(wx.EVT_BUTTON, lambda event: self._respond(True))
        row.Add(self.accept, 0, wx.RIGHT, 6)
        self.reject = wx.Button(panel, label='Kérelem el&utasítása')
        self.reject.Bind(wx.EVT_BUTTON, lambda event: self._respond(False))
        row.Add(self.reject)
        box.Add(row, 0, wx.ALL, 6)
        self.message = wx.Button(panel, label='&Privát üzenet az ismerősnek')
        self.message.Bind(wx.EVT_BUTTON, self._message)
        box.Add(self.message, 0, wx.ALL, 6)
        self.cancel = wx.Button(panel, label='Elküldött kérelem &visszavonása')
        self.cancel.Bind(wx.EVT_BUTTON, lambda e: self._friend_action('cancelRequest', 'Visszavonod az ismerőskérést?'))
        box.Add(self.cancel, 0, wx.ALL, 6)
        self.remove = wx.Button(panel, label='&Ismerős eltávolítása')
        self.remove.Bind(wx.EVT_BUTTON, lambda e: self._friend_action('removeFriend', 'Eltávolítod az ismerőst?'))
        box.Add(self.remove, 0, wx.ALL, 6)
        self.block = wx.Button(panel, label='Tag &letiltása')
        self.block.Bind(wx.EVT_BUTTON, lambda e: self._friend_action('blockMember', 'Letiltod a tagot? A kapcsolat és a függő kérés megszűnik.'))
        box.Add(self.block, 0, wx.ALL, 6)
        self.unblock = wx.Button(panel, label='Tiltás &feloldása')
        self.unblock.Bind(wx.EVT_BUTTON, lambda e: self._friend_action('unblockMember', 'Feloldod a tiltást? Az ismerősség nem áll helyre automatikusan.'))
        box.Add(self.unblock, 0, wx.ALL, 6)
        self.label = wx.Button(panel, label='Saját kapcsolati &címke beállítása')
        self.label.Bind(wx.EVT_BUTTON, self._set_label)
        box.Add(self.label, 0, wx.ALL, 6)
        close = wx.Button(panel, wx.ID_CLOSE, '&Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda event: self.Close())
        box.Add(close, 0, wx.ALL, 6)
        panel.SetSizer(box)
        panel.FitInside()
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self._enter(self.list))
        self._menut_kap(self.list)
        self._controls()
        self.kind.SetFocus()
        self._load(False)

    def _controls(self):
        van = self.list.GetSelection() != wx.NOT_FOUND
        fajta = self.kind.GetSelection()
        for gomb, be in ((self.more, not self.is_done), (self.accept, van and fajta == 1),
                         (self.reject, van and fajta == 1), (self.message, van and fajta == 0),
                         (self.cancel, van and fajta == 2), (self.remove, van and fajta == 0),
                         (self.block, van and fajta != 3), (self.unblock, van and fajta == 3),
                         (self.label, van and fajta == 0)):
            allit(gomb, be, self.list)

    def _enter(self, vezerlo):
        if self.kind.GetSelection() == 0:
            self._message(None)
        else:
            self._menu_mutat(self.list)
        return True

    def _vissza(self, vezerlo):
        if vezerlo is not None and vezerlo == self.detail:
            self.list.SetFocus()
            return True
        return False

    def _frissit(self):
        self._load(False)

    def _menu_tetelek(self, lista):
        if self._selected() is None:
            return []
        # Ugyanazok a műveletek, mint a gombokon; csak az, ami itt használható.
        gombok = (self.message, self.accept, self.reject, self.cancel, self.label,
                  self.remove, self.block, self.unblock)
        def nyom(gomb):
            esemeny = wx.CommandEvent(wx.wxEVT_BUTTON, gomb.GetId())
            esemeny.SetEventObject(gomb)
            gomb.GetEventHandler().ProcessEvent(esemeny)
        return [(gomb.GetLabelText(), lambda g=gomb: nyom(g), True)
                for gomb in gombok if gomb.IsThisEnabled()]

    def _change(self, event):
        self.items, self.cursor, self.is_done = [], None, True
        self.list.Clear()
        self.detail.ChangeValue('')
        self._load(False)

    def _more(self, event):
        self._load(True)

    def _load(self, append):
        state = self.STATES[self.kind.GetSelection()]
        cursor = self.cursor if append else None
        self.status.SetLabel('Lista betöltése…')
        hely = max(0, self.list.GetSelection())
        def done(page):
            self.items = (self.items if append else []) + page['page']
            self.cursor = page.get('continueCursor')
            self.is_done = page.get('isDone', True)
            lista_tolt(self.list, [self._item_label(item) for item in self.items], hely)
            self.detail.ChangeValue('')
            self._select(None)
            self.status.SetLabel(f'{len(self.items)} bejegyzés.' if self.items else 'Ez a lista üres.')
        self._run(lambda token: client.blocked_members(self.cfg, token, cursor) if state == 'blocked'
                  else client.friend_list(self.cfg, token, state, cursor), done, reading=True)

    @staticmethod
    def _item_label(item):
        labels = {'friend': 'Barát', 'family': 'Család', 'buddy': 'Haver', 'pal': 'Cimbora', 'drinkingBuddy': 'Szesztestvér'}
        nickname = str(item.get('nickname') or 'Nem elérhető tag')
        label = item.get('labelCustom') or labels.get(item.get('labelPreset'), '')
        return f'{nickname} – {label}' if label else nickname

    def _select(self, event):
        index = self.list.GetSelection()
        if 0 <= index < len(self.items):
            note = self.items[index].get('note')
            self.detail.ChangeValue(note or 'Ehhez a kéréshez nem tartozik személyes üzenet.')
        self._controls()

    def _respond(self, accept):
        index = self.list.GetSelection()
        if self.kind.GetSelection() != 1 or not 0 <= index < len(self.items):
            return
        profile_id = self.items[index].get('profileId')
        if not isinstance(profile_id, str):
            self.status.SetLabel('A kijelölt tag nem érhető el.')
            return
        self.status.SetLabel('Kérelem feldolgozása…')
        def done(result):
            self.status.SetLabel('Kérelem elfogadva.' if accept else 'Kérelem elutasítva.')
            wx.CallAfter(self._load, False)
        self._run(lambda token: client.respond_friend(self.cfg, token, profile_id, accept), done)

    def _message(self, event):
        index = self.list.GetSelection()
        if self.busy or self.kind.GetSelection() != 0 or not 0 <= index < len(self.items):
            return
        profile_id = self.items[index].get('profileId')
        if not isinstance(profile_id, str):
            self.status.SetLabel('A kijelölt tag nem érhető el.')
            return
        from .direct_messages import DirectMessagesDialog
        parent = self.GetParent()
        dialog = DirectMessagesDialog(self, self.cfg, self.get_token, parent._play_sound, profile_id)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.list.SetFocus()

    def _selected(self):
        index = self.list.GetSelection()
        return self.items[index] if 0 <= index < len(self.items) else None

    def _friend_action(self, action, question):
        item = self._selected()
        if self.busy or not item or not isinstance(item.get('profileId'), str):
            self.status.SetLabel('Válassz ki egy elérhető tagot.')
            return
        name, profile_id = item.get('nickname') or 'a kiválasztott tag', item['profileId']
        if wx.MessageBox(f'{question}\n\n{name}', 'Megerősítés', wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES:
            return
        self.status.SetLabel('Művelet folyamatban…')
        def done(result):
            self.status.SetLabel('Kész: ' + name + '.')
            wx.CallAfter(self._load, False)
        self._run(lambda token: client.friend_action(self.cfg, token, profile_id, action), done)

    def _set_label(self, event):
        item = self._selected()
        if self.busy or self.kind.GetSelection() != 0 or not item or not isinstance(item.get('profileId'), str):
            self.status.SetLabel('Válassz ki egy ismerőst.')
            return
        labels = ['Címke törlése', 'Barát', 'Család', 'Haver', 'Cimbora', 'Szesztestvér', 'Egyéni címke']
        presets = [None, 'friend', 'family', 'buddy', 'pal', 'drinkingBuddy', None]
        chooser = wx.SingleChoiceDialog(self, 'A címkét csak te látod.', 'Kapcsolati címke', labels)
        accepted = chooser.ShowModal() == wx.ID_OK
        index = chooser.GetSelection()
        chooser.Destroy()
        if not accepted or not 0 <= index < len(labels):
            return
        custom = None
        if index == len(labels) - 1:
            entry = wx.TextEntryDialog(self, 'Írd be az egyéni címkét (1–40 karakter):', 'Egyéni címke')
            accepted = entry.ShowModal() == wx.ID_OK
            custom = entry.GetValue().strip()
            entry.Destroy()
            if not accepted:
                return
            if not 1 <= len(custom) <= 40:
                self.status.SetLabel('Az egyéni címke 1–40 karakter legyen.')
                return
        def done(result):
            self.status.SetLabel('A saját címke mentve.')
            wx.CallAfter(self._load, False)
        self._run(lambda token: client.friend_label(self.cfg, token, item['profileId'], presets[index], custom), done)
