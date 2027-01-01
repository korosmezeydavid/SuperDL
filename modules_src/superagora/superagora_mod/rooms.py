"""Browse and use accessible Agora rooms via the existing room APIs."""
import wx
from . import client
from .kozos import AgoraDialog, Allapot, FOGLALT, allit, lista_tolt
from .direct_messages import DirectMessagesDialog


class CreateRoomDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title='Új Agora szoba', size=(500, 420),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(wx.StaticText(self, label='Szoba neve (2–60 karakter):'), 0, wx.ALL, 6)
        self.name = wx.TextCtrl(self)
        self.name.SetName('Szoba neve')
        box.Add(self.name, 0, wx.EXPAND | wx.ALL, 6)
        box.Add(wx.StaticText(self, label='Szoba leírása (legfeljebb 300 karakter):'), 0, wx.ALL, 6)
        self.description = wx.TextCtrl(self, style=wx.TE_MULTILINE)
        self.description.SetName('Szoba leírása')
        box.Add(self.description, 1, wx.EXPAND | wx.ALL, 6)
        box.Add(wx.StaticText(self, label='Láthatóság; később nem módosítható:'), 0, wx.ALL, 6)
        self.visibility = wx.Choice(self, choices=['Nyilvános', 'Privát, meghívásos'])
        self.visibility.SetName('Szoba láthatósága')
        self.visibility.SetSelection(0)
        box.Add(self.visibility, 0, wx.EXPAND | wx.ALL, 6)
        self.status = Allapot(self, label='')
        box.Add(self.status, 0, wx.EXPAND | wx.ALL, 6)
        buttons = wx.StdDialogButtonSizer()
        ok = wx.Button(self, wx.ID_OK, '&Mentés')
        ok.Bind(wx.EVT_BUTTON, self._ment)
        buttons.AddButton(ok)
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, 'Mé&gse'))
        buttons.Realize()
        box.Add(buttons, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizer(box)
        self.name.SetFocus()

    def _ment(self, event):
        # Hibás adatnál nyitva marad, hogy a beírt szöveg ne vesszen el.
        if not 2 <= len(self.name.GetValue().strip()) <= 60:
            self.status.SetLabel('A szoba neve 2–60 karakter legyen.')
            self.name.SetFocus()
        elif len(self.description.GetValue()) > 300:
            self.status.SetLabel('A leírás legfeljebb 300 karakter lehet.')
            self.description.SetFocus()
        else:
            event.Skip()

    def values(self):
        return self.name.GetValue(), self.description.GetValue(), self.visibility.GetSelection() == 1


class RoomInvitesDialog(AgoraDialog):
    HIBA = 'A művelet nem sikerült. Ellenőrizd a kapcsolatot és a jogosultságot.'
    SUGO = 'Szobákba szóló meghívásaid. Enter vagy Shift+F10: elfogadás vagy elutasítás.'

    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Agora – szobameghívások', size=(560, 420))
        self.cfg, self.get_token = cfg, get_token
        self.items, self.cursor, self.done = [], None, True
        panel = wx.Panel(self)
        box = wx.BoxSizer(wx.VERTICAL)
        self.status = Allapot(panel, label='Meghívások betöltése…')
        box.Add(self.status, 0, wx.ALL, 6)
        box.Add(wx.StaticText(panel, label='Beérkezett szobameghívások:'), 0, wx.LEFT, 6)
        self.list = wx.ListBox(panel)
        self.list.SetName('Beérkezett szobameghívások')
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 6)
        self.more = wx.Button(panel, label='&További meghívások')
        self.more.Bind(wx.EVT_BUTTON, lambda e: self._load(True))
        box.Add(self.more, 0, wx.ALL, 6)
        self.accept = wx.Button(panel, label='Meghívás &elfogadása')
        self.accept.Bind(wx.EVT_BUTTON, lambda e: self._respond(True))
        box.Add(self.accept, 0, wx.ALL, 6)
        self.reject = wx.Button(panel, label='Meghívás el&utasítása')
        self.reject.Bind(wx.EVT_BUTTON, lambda e: self._respond(False))
        box.Add(self.reject, 0, wx.ALL, 6)
        close = wx.Button(panel, wx.ID_CLOSE, '&Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        box.Add(close, 0, wx.ALL, 6)
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self._menut_kap(self.list)
        self.muveletek = (self.accept, self.reject)
        self.list.SetFocus()
        self._controls()
        self._load(False)

    def _controls(self):
        allit(self.more, not self.done, self.list)
        for gomb in self.muveletek:
            allit(gomb, self.items, self.list)

    def _frissit(self):
        self._load(False)

    def _enter(self, vezerlo):
        self._menu_mutat(self.list)
        return True

    def _menu_tetelek(self, lista):
        return [('Meghívás elfogadása', lambda: self._respond(True), self.items),
                ('Meghívás elutasítása', lambda: self._respond(False), self.items)]

    def _load(self, append):
        cursor = self.cursor if append else None
        def done(page):
            self.items = (self.items if append else []) + page['page']
            self.cursor, self.done = page['continueCursor'], page['isDone']
            lista_tolt(self.list, [f"{item.get('title', 'Szoba')} – meghívó: {item.get('ownerNickname', 'ismeretlen')}"
                                   for item in self.items], self.list.GetSelection())
            self.status.SetLabel(f'{len(self.items)} meghívás.' if self.items else 'Nincs függő meghívásod.')
        self._run(lambda token: client.room_invites(self.cfg, token, cursor), done, reading=True)

    def _respond(self, accept):
        index = self.list.GetSelection()
        if not 0 <= index < len(self.items):
            self.status.SetLabel('Válassz ki egy meghívást.')
            return
        room_key = self.items[index].get('roomKey')
        if not isinstance(room_key, str):
            self.status.SetLabel('A meghívás nem érhető el.')
            return
        def done(result):
            self.status.SetLabel('Meghívás elfogadva.' if accept else 'Meghívás elutasítva.')
            wx.CallAfter(self._load, False)
        self._run(lambda token: client.respond_room_invite(self.cfg, token, room_key, accept), done)


class RoomPeopleDialog(AgoraDialog):
    """Paginated selection, invitation, and owner management."""
    HIBA = 'Nem sikerült a művelet. Ellenőrizd a kapcsolatot és a jogosultságot.'
    SUGO = 'A szoba tagjai vagy meghívottjai. Enter vagy Shift+F10: a kijelölt személyhez tartozó művelet.'

    def __init__(self, parent, cfg, get_token, room_key, mode):
        super().__init__(parent, title='Szoba – tagok és meghívások', size=(600, 450))
        self.cfg, self.get_token, self.room_key, self.mode = cfg, get_token, room_key, mode
        self.items, self.cursor, self.done = [], None, True
        panel = wx.Panel(self)
        box = wx.BoxSizer(wx.VERTICAL)
        self.status = Allapot(panel, label='Lista betöltése…')
        box.Add(self.status, 0, wx.ALL, 6)
        nev = {'friends': 'Meghívható ismerősök', 'members': 'Szoba tagjai',
               'invites': 'Függő szobameghívások'}[mode]
        box.Add(wx.StaticText(panel, label=nev + ':'), 0, wx.LEFT, 6)
        self.list = wx.ListBox(panel)
        self.list.SetName(nev)
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 6)
        self.more = wx.Button(panel, label='&Továbbiak betöltése')
        self.more.Bind(wx.EVT_BUTTON, lambda e: self._load(True))
        box.Add(self.more, 0, wx.ALL, 6)
        captions = {'friends': 'Kijelölt ismerős meghívása', 'members': 'Kijelölt tag eltávolítása',
                    'invites': 'Kijelölt meghívás visszavonása'}
        self.action = wx.Button(panel, label=captions[mode])
        self.action.Bind(wx.EVT_BUTTON, self._action)
        box.Add(self.action, 0, wx.ALL, 6)
        close = wx.Button(panel, wx.ID_CLOSE, '&Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        box.Add(close, 0, wx.ALL, 6)
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self._menut_kap(self.list)
        self.muveletek = (self.action,)
        self.list.SetFocus()
        self._controls()
        self._load(False)

    def _controls(self):
        allit(self.more, not self.done, self.list)
        for gomb in self.muveletek:
            allit(gomb, self.items, self.list)

    def _frissit(self):
        self._load(False)

    def _enter(self, vezerlo):
        self._menu_mutat(self.list)
        return True

    def _menu_tetelek(self, lista):
        return [(self.action.GetLabelText(), lambda: self._action(None), self.items)]

    def _load(self, append):
        cursor = self.cursor if append else None
        def action(token):
            return (client.friend_list(self.cfg, token, 'friend', cursor) if self.mode == 'friends'
                    else client.room_people(self.cfg, token, self.room_key, self.mode == 'invites', cursor))
        def done(page):
            entries = [item for item in page['page'] if isinstance(item.get('profileId'), str)]
            if self.mode == 'friends':
                entries = [item for item in entries if item.get('available', True)]
            self.items = (self.items if append else []) + entries
            self.cursor, self.done = page['continueCursor'], page['isDone']
            lista_tolt(self.list, [str(item.get('nickname') or 'Nem elérhető tag') + (' – tulajdonos' if item.get('isOwner') else '')
                                   for item in self.items], self.list.GetSelection())
            self.status.SetLabel((f'{len(self.items)} bejegyzés.' if self.items else 'A lista üres.') + ('' if self.done else ' További oldal elérhető.'))
        self._run(action, done, reading=True)

    def _action(self, event):
        index = self.list.GetSelection()
        if not 0 <= index < len(self.items):
            self.status.SetLabel('Válassz ki egy tagot.')
            return
        item = self.items[index]
        if self.mode == 'members' and item.get('isOwner'):
            self.status.SetLabel('A szoba tulajdonosa nem távolítható el.')
            return
        name = item.get('nickname') or 'a kiválasztott tag'
        question = {'friends': 'Meghívod', 'members': 'Eltávolítod', 'invites': 'Visszavonod a meghívását ennek a tagnak:'}[self.mode]
        if wx.MessageBox(f'{question} {name}?', 'Megerősítés', wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES:
            return
        def action(token):
            if self.mode == 'friends':
                return client.invite_to_room(self.cfg, token, self.room_key, item['profileId'])
            return client.room_person_action(self.cfg, token, self.room_key, item['profileId'], self.mode == 'invites')
        def done(result):
            self.status.SetLabel({'friends': 'Meghívás elküldve: ', 'members': 'Eltávolítva: ',
                                  'invites': 'Meghívás visszavonva: '}[self.mode] + name)
            if self.mode != 'friends':
                wx.CallAfter(self._load, False)
        self._run(action, done)


class RoomsDialog(DirectMessagesDialog):
    SUGO = ('Nyilvános és privát szobák.\n\n'
            'Enter a szobán: belépés. Shift+F10 a szobán: szerkesztés, meghívás, tagok, kilépés.\n'
            'Enter egy üzeneten: a teljes szöveg külön ablakban.\n'
            'Az üzenetmezőben Enter: küldés, Shift+Enter: új sor.\n'
            'Ctrl+L: a legutolsó üzenet. Ctrl+M: az üzenetmező.\n'
            'Escape a szobából: vissza a szobák listájára. Onnan Escape: bezárás.')

    kategoria = 'szoba'
    uj_szoba_piszkozat = None
    most_letrejott = None

    def __init__(self, parent, cfg, get_token, play_sound):
        super().__init__(parent, cfg, get_token, play_sound)
        self.room_edit_drafts = {}
        self.SetTitle('Super Agora – szobák')
        self.list.SetName('Elérhető Agora szobák')
        self.list_label.SetLabel('Szobák:')
        self.history.SetName('Szoba üzenetei')
        self.draft.SetName('Szobába küldendő üzenet')
        self.open.SetLabel('Szoba megnyitása')
        self.more.SetLabel('&További nyilvános szobák')
        self.send.SetLabel('Üzenet &küldése')
        self.read.Hide()
        panel = self.list.GetParent()
        box = panel.GetSizer()
        self.szoba_muveletek = [('Ú&j szoba létrehozása', self._create_room),
                                ('Kijelölt saját szoba &szerkesztése', self._edit_room),
                                ('Szobameg&hívások', self._invitations),
                                ('&Ismerős meghívása a saját privát szobába', self._invite_friend),
                                ('Saját szoba ta&gjainak kezelése', lambda e: self._manage_people('members')),
                                ('&Függő meghívások kezelése', lambda e: self._manage_people('invites')),
                                ('Kilépés a ki&választott szobából', self._leave_room)]
        for caption, callback in self.szoba_muveletek:
            button = wx.Button(panel, label=caption)
            button.Bind(wx.EVT_BUTTON, callback)
            box.Insert(box.GetItemCount() - 1, button, 0, wx.ALL, 5)
        # A gombok később születtek: a Tab-sorrendben is a Bezárás elé valók.
        self.close_button.MoveAfterInTabOrder(button)
        panel.Layout()
        panel.FitInside()
        self.Layout()

    def _controls(self):
        super()._controls()
        self.read.Disable()

    def _menu_tetelek(self, lista):
        tetelek = super()._menu_tetelek(lista)
        if lista == self.list:
            tetelek += [(felirat.replace('&', ''), lambda m=muvelet: m(None), True)
                        for felirat, muvelet in self.szoba_muveletek]
        return tetelek

    @staticmethod
    def _sor(item):
        jelzok = [szo for szo, igaz in (('saját', item.get('isOwner')), ('privát', item.get('visibility') == 'private')) if igaz]
        return item['nickname'] + (' – ' + ', '.join(jelzok) if jelzok else '')

    @staticmethod
    def _convert(room):
        return {'threadId': room['key'], 'nickname': room['title'], 'unread': False,
                'isOwner': room.get('isOwner', False), 'visibility': room.get('visibility'),
                'description': room.get('description', ''), 'ownerNickname': room.get('ownerNickname', '')}

    def _edit_room(self, event):
        index = self.list.GetSelection()
        if self.busy:
            self.status.SetLabel(FOGLALT)
            return
        if not 0 <= index < len(self.threads):
            self.status.SetLabel('Válassz ki egy saját szobát.')
            return
        room = self.threads[index]
        if not room.get('isOwner'):
            self.status.SetLabel('Csak a saját szobádat szerkesztheted.')
            return
        dialog = CreateRoomDialog(self)
        dialog.SetTitle('Saját szoba szerkesztése')
        draft = self.room_edit_drafts.get(room['threadId'])
        dialog.name.ChangeValue(draft[0] if draft else room['nickname'])
        dialog.description.ChangeValue(draft[1] if draft else room.get('description') or '')
        dialog.visibility.SetSelection(1 if room.get('visibility') == 'private' else 0)
        dialog.visibility.Disable()
        accepted = dialog.ShowModal() == wx.ID_OK
        values = dialog.values() if accepted else None
        dialog.Destroy()
        if not values:
            return
        title, description, _ = values
        self.room_edit_drafts[room['threadId']] = (title, description)
        if not 2 <= len(title.strip()) <= 60 or len(description) > 300:
            self.status.SetLabel('A név 2–60, a leírás legfeljebb 300 karakter lehet.')
            return
        def done(result):
            self.room_edit_drafts.pop(room['threadId'], None)
            self.status.SetLabel('A szoba módosítása feldolgozva.')
            wx.CallAfter(self._load_threads, False)
        self._run(lambda token: client.update_room(self.cfg, token, room['threadId'], title, description), done)

    def _create_room(self, event):
        if self.busy:
            self.status.SetLabel(FOGLALT)
            return
        dialog = CreateRoomDialog(self)
        if self.uj_szoba_piszkozat:       # az elutasított vagy elakadt kísérlet adatai
            nev, leiras, rejtett = self.uj_szoba_piszkozat
            dialog.name.ChangeValue(nev)
            dialog.description.ChangeValue(leiras)
            dialog.visibility.SetSelection(1 if rejtett else 0)
        accepted = dialog.ShowModal() == wx.ID_OK
        values = dialog.values() if accepted else None
        dialog.Destroy()
        if not values:
            return
        title, description, private = values
        if not 2 <= len(title.strip()) <= 60 or len(description) > 300:
            self.status.SetLabel('A név 2–60, a leírás legfeljebb 300 karakter lehet.')
            return
        self.uj_szoba_piszkozat = values
        self.status.SetLabel('Szoba létrehozása…')
        def done(result):
            self.uj_szoba_piszkozat = None
            self.most_letrejott = title.strip()
            self.status.SetLabel('A szoba létrejött: ' + title.strip() + '. Enterrel lépsz be.')
            wx.CallAfter(self._load_threads, False)
        self._run(lambda token: client.create_room(self.cfg, token, title, description, private), done)

    def _invitations(self, event):
        if self.busy:
            self.status.SetLabel(FOGLALT)
            return
        dialog = RoomInvitesDialog(self, self.cfg, self.get_token)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self._load_threads(False)

    def _invite_friend(self, event):
        self._manage_people('friends')

    def _manage_people(self, mode):
        if self.busy:
            self.status.SetLabel(FOGLALT)
            return
        index = self.list.GetSelection()
        if not 0 <= index < len(self.threads):
            self.status.SetLabel('Válassz ki egy saját szobát.')
            return
        room = self.threads[index]
        if not room.get('isOwner'):
            self.status.SetLabel('Válassz ki egy saját szobát.')
            return
        if mode != 'members' and room.get('visibility') != 'private':
            self.status.SetLabel('Meghívni csak saját privát szobába lehet. A nyilvánosba bárki beléphet.')
            return
        dialog = RoomPeopleDialog(self, self.cfg, self.get_token, room['threadId'], mode)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.list.SetFocus()

    def _leave_room(self, event):
        index = self.list.GetSelection()
        if self.busy:
            self.status.SetLabel(FOGLALT)
            return
        if not 0 <= index < len(self.threads):
            self.status.SetLabel('Válassz ki egy szobát.')
            return
        room = self.threads[index]
        if room.get('isOwner') or room.get('visibility') != 'private':
            self.status.SetLabel('Csak olyan privát szobából léphetsz ki, amelynek tagja vagy, de nem vagy a tulajdonosa.')
            return
        if wx.MessageBox('Kilépsz ebből a szobából: ' + room['nickname'] + '?', 'Kilépés',
                         wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES:
            return
        def done(result):
            if self.thread_id == room['threadId']:
                self.messages = []
                self.history.Clear()
                self.draft.ChangeValue('')
                self.drafts.pop(self.thread_id, None)
                self.thread_id = None
                self.can_send = False
            self.threads = []
            self.status.SetLabel('Kiléptél a szobából.')
            wx.CallAfter(self._load_threads, False)
        self._run(lambda token: client.leave_room(self.cfg, token, room['threadId']), done)

    def _load_threads(self, append):
        cursor = self.cursor if append else None
        def action(token):
            public = client.public_rooms(self.cfg, token, cursor)
            common = [] if append else client.rooms(self.cfg, token) + client.my_rooms(self.cfg, token)
            return common, public
        def done(result):
            common, public = result
            all_rooms = common + [room for room in public['page'] if room.get('available', True)]
            converted = []
            seen = set()
            for room in all_rooms:
                if isinstance(room, dict) and isinstance(room.get('key'), str) and isinstance(room.get('title'), str) and room['key'] not in seen:
                    seen.add(room['key'])
                    converted.append(self._convert(room))
            index = self.list.GetSelection()
            selected = self.threads[index]['threadId'] if 0 <= index < len(self.threads) else None
            if not append:
                # Explicit refresh must not retain revoked/private rooms from an old page.
                self.threads = []
                if not converted:
                    self.list.Clear()
            self._update_inbox({'page': converted, 'isDone': public['isDone'],
                                'continueCursor': public['continueCursor']}, append)
            if not append and selected is not None:
                index = next((i for i, item in enumerate(self.threads) if item['threadId'] == selected), -1)
                if index >= 0:
                    self.list.SetSelection(index)
            uj, self.most_letrejott = self.most_letrejott, None
            index = next((i for i, item in enumerate(self.threads)
                          if uj and item.get('isOwner') and item['nickname'] == uj), -1)
            if index >= 0:                # az új szobán állj, onnan egy Enter a belépés
                self.list.SetSelection(index)
                self.list.SetFocus()
                self.status.csendben(f'{len(self.threads)} elérhető szoba.')
            else:
                self.status.SetLabel(f'{len(self.threads)} elérhető szoba.')
        self._run(action, done)

    def _load_history(self, older=False, quiet=False):
        if not self.thread_id:
            return
        room_key, cursor = self.thread_id, self.history_cursor if older else None
        def done(page):
            if self.thread_id != room_key:
                return
            first = not self.history_initialized
            incoming = page['page']
            old = {m['id'] for m in self.messages}
            if self.history_initialized and not older:
                self._jelez_ujakat(incoming)
            if older:
                self.messages.extend(m for m in incoming if m['id'] not in old)
            else:
                self.messages = self._merge_latest(page)
            if older:
                self.history_cursor, self.history_done = page['continueCursor'], page['isDone']
            display = list(reversed(self.messages))
            focus = wx.Window.FindFocus()
            labels = [self._message_label(m) for m in display]
            if list(self.history.GetStrings()) != labels:
                self.history.Set(labels)
            index = next((i for i, m in enumerate(display) if m['id'] == self._selected_id), len(display) - 1)
            if index >= 0:
                self.history.SetSelection(index)
                self._select_message(None)
            self.can_send = True
            self.history_initialized = True
            if first:
                self.status.SetLabel('Szoba megnyitva.' if self.messages else 'A szobában még nincs üzenet.')
            elif older:
                self.status.SetLabel(f'{len(self.messages)} üzenet betöltve.')
            self._controls()
            if first:
                (self.history if self.messages else self.draft).SetFocus()
            elif focus and wx.Window.FindFocus() != focus:
                focus.SetFocus()
        self._run(lambda token: client.room_history(self.cfg, token, room_key, cursor), done, quiet)

    def _send(self, event):
        if not self._ready_to_send():
            return
        text, room_key = self.draft.GetValue(), self.thread_id
        if not 1 <= len(text.strip()) <= 2000:
            self.status.SetLabel('Az üzenet 1–2000 karakter legyen.')
            return
        def done(_):
            if self.thread_id == room_key and self.draft.GetValue() == text:
                self.draft.ChangeValue('')
            self.play_sound(False)
            self.status.SetLabel('Üzenet elküldve.')
            wx.CallAfter(self._load_history, False)
        self._run(lambda token: client.room_send(self.cfg, token, room_key, text), done)

    def _timer(self, event):
        if self.busy or self.quiet_busy:
            self.timer.StartOnce(5000)
            return
        room_key = self.thread_id
        if not room_key:
            self.timer.StartOnce(5000)
            return
        def action(token):
            try:
                return client.room_history(self.cfg, token, room_key), None
            except client.AgoraAtmeneti:
                return None, 'network'
            except client.AgoraError:
                return None, 'access'
            except Exception:
                return None, 'network'
        def done(result):
            if room_key != self.thread_id:
                return
            page, error = result
            if error == 'network':
                self._poll_failed('A kapcsolat megszakadt. A piszkozat megmaradt, a frissítést újrapróbálom.')
                return False
            if error:
                # Server errors may include revoked access: hide previous content, but preserve the user's draft.
                self.drafts[room_key] = self.draft.GetValue()
                self.messages = []
                self.history.Clear()
                self.draft.ChangeValue('')
                self.thread_id = None
                self.can_send = False
                self.status.SetLabel('A szoba nem érhető el. A piszkozat megmaradt; próbáld újra megnyitni.')
                self.list.SetFocus()
                return
            self._apply_polled_history({'canSend': True}, page)
        self._run(action, done, True)
