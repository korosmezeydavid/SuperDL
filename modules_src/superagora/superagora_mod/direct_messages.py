"""Private conversations using the existing participant-only Agora API."""
import threading
import wx
from . import client


class DirectMessagesDialog(wx.Dialog):
    def __init__(self, parent, cfg, get_token, play_sound, profile_id=None):
        super().__init__(parent, title='Super Agora – privát üzenetek', size=(760, 680))
        self.cfg, self.get_token, self.play_sound = cfg, get_token, play_sound
        self.closed = self.busy = False
        self.notification_owner = None
        if type(self) is DirectMessagesDialog:
            owner = parent
            while owner is not None and not hasattr(owner, 'active_dm_dialogs'):
                owner = owner.GetParent()
            if owner is not None:
                self.notification_owner = owner
                owner.active_dm_dialogs += 1
        self.quiet_busy = False
        self.poll_warning = None
        self.threads, self.messages, self.drafts = [], [], {}
        self.inbox_initialized = False
        self.history_initialized = False
        self.thread_id, self.cursor, self.done = None, None, True
        self.other_profile_id = None
        self.history_cursor, self.history_done = None, True
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._timer, self.timer)
        panel = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
        panel.SetScrollRate(0, 12)
        box = wx.BoxSizer(wx.VERTICAL)
        self.status = wx.StaticText(panel, label='Beszélgetések betöltése…')
        box.Add(self.status, 0, wx.ALL, 5)
        self.list_label = wx.StaticText(panel, label='Beszélgetések:')
        box.Add(self.list_label, 0, wx.LEFT, 5)
        self.list = wx.ListBox(panel)
        self.list.SetName('Privát beszélgetések')
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, self._select_thread)
        self.list.Bind(wx.EVT_LISTBOX, lambda event: self._controls())
        box.Add(self.list, 1, wx.EXPAND | wx.ALL, 5)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.open = wx.Button(panel, label='Beszélgetés megnyitása')
        self.open.Bind(wx.EVT_BUTTON, self._select_thread)
        row.Add(self.open, 0, wx.RIGHT, 5)
        self.more = wx.Button(panel, label='További beszélgetések')
        self.more.Bind(wx.EVT_BUTTON, lambda e: self._load_threads(True))
        row.Add(self.more)
        box.Add(row, 0, wx.ALL, 5)
        box.Add(wx.StaticText(panel, label='Üzenetek:'), 0, wx.LEFT, 5)
        self.history = wx.ListBox(panel)
        self.history.SetName('Privát beszélgetés előzményei')
        self.history.Bind(wx.EVT_LISTBOX, self._select_message)
        box.Add(self.history, 1, wx.EXPAND | wx.ALL, 5)
        self.profile = wx.Button(panel, label='Üzenet küldőjének adatlapja')
        self.profile.Bind(wx.EVT_BUTTON, self._show_profile)
        box.Add(self.profile, 0, wx.ALL, 5)
        row2 = wx.BoxSizer(wx.HORIZONTAL)
        self.older = wx.Button(panel, label='Régebbi üzenetek')
        self.older.Bind(wx.EVT_BUTTON, lambda e: self._load_history(True))
        row2.Add(self.older, 0, wx.RIGHT, 5)
        self.read = wx.Button(panel, label='Betöltött üzenetek olvasottnak jelölése')
        self.read.Bind(wx.EVT_BUTTON, self._mark_read)
        row2.Add(self.read)
        box.Add(row2, 0, wx.ALL, 5)
        box.Add(wx.StaticText(panel, label='Üzenet (Ctrl+Enter: küldés):'), 0, wx.LEFT, 5)
        self.draft = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
        self.draft.SetName('Privát üzenet szövege')
        box.Add(self.draft, 1, wx.EXPAND | wx.ALL, 5)
        self.send = wx.Button(panel, label='Privát üzenet küldése')
        self.send.Bind(wx.EVT_BUTTON, self._send)
        box.Add(self.send, 0, wx.ALL, 5)
        close = wx.Button(panel, wx.ID_CLOSE, 'Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        box.Add(close, 0, wx.ALL, 5)
        panel.SetSizer(box)
        panel.FitInside()
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self.list.SetFocus()
        self._controls()
        if profile_id:
            self._run(lambda token: client.dm_open(cfg, token, profile_id), self._opened)
        else:
            self._load_threads(False)

    def _controls(self):
        active = self.thread_id is not None
        available = not self.busy or self.quiet_busy
        self.history.Enable(active and bool(self.messages))
        self.profile.Enable(available and active and bool(self.messages))
        self.draft.Enable(active and getattr(self, 'can_send', False))
        self.open.Enable(available and self.list.GetSelection() != wx.NOT_FOUND)
        self.more.Enable(available and not self.done)
        self.older.Enable(available and active and not self.history_done)
        self.read.Enable(available and active and bool(self.messages))
        self.send.Enable(available and active and getattr(self, 'can_send', False))

    def _key(self, event):
        if event.GetKeyCode() == wx.WXK_RETURN and event.ControlDown() and wx.Window.FindFocus() == self.draft:
            self._send(None)
        elif event.GetKeyCode() == wx.WXK_RETURN and wx.Window.FindFocus() == self.list:
            self._select_thread(None)
        elif event.GetKeyCode() == wx.WXK_RETURN and wx.Window.FindFocus() == self.history:
            self._show_profile(None)
        else:
            event.Skip()

    def _close(self, event):
        self.closed = True
        self.timer.Stop()
        if self.notification_owner is not None:
            self.notification_owner.active_dm_dialogs = max(0, self.notification_owner.active_dm_dialogs - 1)
            self.notification_owner = None
        self.EndModal(wx.ID_CLOSE)

    def _announce(self, message):
        self.status.SetLabel(message)
        wx.Accessible.NotifyEvent(wx.ACC_EVENT_OBJECT_NAMECHANGE, self.status, wx.OBJID_CLIENT, 0)

    def _poll_failed(self, message):
        if self.poll_warning != message:
            self._announce(message)
        self.poll_warning = message

    def _run(self, action, done, quiet=False):
        if self.busy or self.closed:
            if self.busy and not quiet:
                self.status.SetLabel('Frissítés folyamatban. Próbáld újra egy pillanat múlva.')
            return
        token = self.get_token()
        if not token:
            self._poll_failed('A belépésre várok. Ha a kapcsolat nem áll helyre, lépj be újra.')
            self.timer.StartOnce(5000)
            return
        self.busy = True
        self.quiet_busy = quiet
        self._controls()
        def worker():
            try:
                result, error = action(token), None
            except Exception:
                result, error = None, 'A művelet nem sikerült. Ellenőrizd a kapcsolatot; a piszkozat megmaradt.'
            def finish():
                if self.closed:
                    return
                self.busy = False
                self.quiet_busy = False
                if error:
                    if quiet:
                        self._poll_failed('A frissítés nem sikerült. Újrapróbálom. A piszkozat megmaradt.')
                    else:
                        self.status.SetLabel(error)
                elif done(result) is not False:
                    if self.poll_warning and self.status.GetLabel() == self.poll_warning:
                        self._announce('A kapcsolat helyreállt.')
                    self.poll_warning = None
                self._controls()
                self.timer.StartOnce(5000)
            wx.CallAfter(finish)
        threading.Thread(target=worker, daemon=True).start()

    def _load_threads(self, append):
        cursor = self.cursor if append else None
        def done(page):
            self._update_inbox(page, append)
            self.status.SetLabel(f'{len(self.threads)} beszélgetés.')
        self._run(lambda token: client.dm_list(self.cfg, token, cursor), done)

    def _update_inbox(self, page, append=False):
        index = self.list.GetSelection()
        selected = self.threads[index].get('threadId') if 0 <= index < len(self.threads) else None
        focus = wx.Window.FindFocus()
        first_page = page['page']
        old_ids = {item.get('threadId') for item in first_page}
        if append:
            known = {item.get('threadId') for item in self.threads}
            updated = self.threads + [item for item in first_page if item.get('threadId') not in known]
            self.cursor, self.done = page['continueCursor'], page['isDone']
        else:
            # Keep previously loaded older pages while updating the latest page.
            updated = first_page + [item for item in self.threads if item.get('threadId') not in old_ids]
            if len(self.threads) <= 50:
                self.cursor, self.done = page['continueCursor'], page['isDone']
        if updated != self.threads:
            self.threads = updated
            self.list.Set([f"{x.get('nickname', '')}{' – olvasatlan' if x.get('unread') else ''}" for x in updated])
            new_index = next((i for i, x in enumerate(updated) if x.get('threadId') == selected), 0 if updated else -1)
            if new_index >= 0:
                self.list.SetSelection(new_index)
            if focus and wx.Window.FindFocus() != focus:
                focus.SetFocus()
        self.inbox_initialized = True

    def _select_thread(self, event):
        if self.busy:
            self.status.SetLabel('Frissítés folyamatban. Próbáld újra egy pillanat múlva.')
            return
        index = self.list.GetSelection()
        if not 0 <= index < len(self.threads):
            self.status.SetLabel('Válassz ki egy beszélgetést.')
            return
        self._opened(self.threads[index]['threadId'])

    def _opened(self, thread_id):
        if self.thread_id:
            self.drafts[self.thread_id] = self.draft.GetValue()
        self.thread_id = thread_id
        self.draft.ChangeValue(self.drafts.get(thread_id, ''))
        self.messages, self.history_cursor, self.history_done = [], None, True
        self.history_initialized = False
        self.other_profile_id = None
        self._selected_id = None
        self.can_send = False
        self.history.Clear()
        self.status.SetLabel('A beszélgetés üzeneteinek betöltése folyamatban.')
        self._load_history(False)

    def _load_history(self, older=False, quiet=False):
        if not self.thread_id:
            return
        thread_id, cursor = self.thread_id, self.history_cursor if older else None
        def action(token):
            return client.dm_info(self.cfg, token, thread_id), client.dm_history(self.cfg, token, thread_id, cursor)
        def done(result):
            info, page = result
            if thread_id != self.thread_id:
                return
            first_open = not self.history_initialized
            self.other_profile_id = info.get('profileId')
            incoming = page['page']
            old_ids = {m['id'] for m in self.messages}
            if quiet and self.history_initialized and any(not m['mine'] and m['id'] not in old_ids for m in incoming):
                self.play_sound(True)
            if older:
                self.messages.extend(m for m in incoming if m['id'] not in old_ids)
                self.history_cursor, self.history_done = page['continueCursor'], page['isDone']
            else:
                self.messages = self._merge_latest(page)
            selected_id = getattr(self, '_selected_id', None)
            display = list(reversed(self.messages))
            labels = [self._message_label(m) for m in display]
            focus = wx.Window.FindFocus()
            if list(self.history.GetStrings()) != labels:
                self.history.Set(labels)
            index = next((i for i, m in enumerate(display) if m['id'] == selected_id), len(display)-1)
            if index >= 0:
                self.history.SetSelection(index)
                self._select_message(None)
            elif not self.messages:
                self.status.SetLabel('Ebben a beszélgetésben még nincs üzenet.')
            if focus and wx.Window.FindFocus() != focus and not first_open:
                focus.SetFocus()
            self.can_send = bool(info.get('canSend'))
            self.history_initialized = True
            if not quiet:
                self.status.SetLabel('Beszélgetés: ' + str(info.get('nickname', '')) + ('' if self.messages else '. Még nincs üzenet.') + ('' if self.can_send else '. Jelenleg nem lehet írni.'))
                if first_open and not older:
                    self._controls()
                    (self.history if self.messages else self.draft if self.can_send else self.list).SetFocus()
        self._run(action, done, quiet)

    def _select_message(self, event):
        display = list(reversed(self.messages))
        index = self.history.GetSelection()
        if 0 <= index < len(display):
            message = display[index]
            self._selected_id = message['id']

    def _show_profile(self, event):
        if self.busy:
            self.status.SetLabel('Frissítés folyamatban. Próbáld újra egy pillanat múlva.')
            return
        display = list(reversed(self.messages))
        index = self.history.GetSelection()
        if not 0 <= index < len(display):
            self.status.SetLabel('Válassz ki egy üzenetet.')
            return
        message = display[index]
        if message.get('mine'):
            self.status.SetLabel('Ez a saját üzeneted. A saját profil a főablakból szerkeszthető.')
            return
        profile_id = message.get('authorProfileId') or self.other_profile_id
        if not isinstance(profile_id, str):
            self.status.SetLabel('Ehhez az üzenethez az adatlap nem érhető el.')
            return
        from .profile_view import MemberProfileDialog
        dialog = MemberProfileDialog(self, self.cfg, self.get_token, profile_id, self.play_sound)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.history.SetFocus()

    @staticmethod
    def _message_label(message):
        body = ' '.join(message['body'].splitlines())
        return f"{message['nickname']}{' (Te)' if message['mine'] else ''} – {message['sentAt']}: {body}"

    def _mark_read(self, event):
        incoming = [m['sentAt'] for m in self.messages if not m['mine']]
        if not incoming:
            self.status.SetLabel('Nincs bejövő üzenet a megjelenített előzményben.')
            return
        thread_id = self.thread_id
        self._run(lambda token: client.dm_mark_read(self.cfg, token, thread_id, max(incoming)),
                  lambda _: self.status.SetLabel('A betöltött üzenetek olvasottnak jelölve.'))

    def _ready_to_send(self):
        if self.busy:
            self._announce('Az üzenet nem ment el. Művelet folyamatban, próbáld újra később.')
            return False
        return bool(self.thread_id and self.can_send)

    def _send(self, event):
        if not self._ready_to_send():
            return
        text, thread_id = self.draft.GetValue(), self.thread_id
        if not text.strip() or len(text.strip()) > 2000:
            self.status.SetLabel('Az üzenet 1–2000 karakter legyen.')
            return
        def done(_):
            if self.thread_id == thread_id and self.draft.GetValue() == text:
                self.draft.ChangeValue('')
            self.play_sound(False)
            self.status.SetLabel('Üzenet elküldve.')
            wx.CallAfter(self._load_history, False)
        self._run(lambda token: client.dm_send(self.cfg, token, thread_id, text), done)

    def _timer(self, event):
        if self.busy:
            self.timer.StartOnce(5000)
            return
        thread_id = self.thread_id
        def action(token):
            inbox = client.dm_list(self.cfg, token)
            history = (client.dm_info(self.cfg, token, thread_id),
                       client.dm_history(self.cfg, token, thread_id)) if thread_id else None
            return inbox, history
        def done(result):
            inbox, history = result
            previous = {item.get('threadId'): item for item in self.threads}
            if self.inbox_initialized:
                new_elsewhere = any(
                    item.get('unread') and item.get('threadId') != thread_id and
                    (item.get('threadId') not in previous or
                     not previous[item.get('threadId')].get('unread') or
                     item.get('lastAt') != previous[item.get('threadId')].get('lastAt'))
                    for item in inbox['page'])
                if new_elsewhere:
                    self.play_sound(True)
                    self.status.SetLabel('Új privát üzenet érkezett egy másik beszélgetésben.')
            self._update_inbox(inbox)
            if history and thread_id == self.thread_id:
                self._apply_polled_history(*history)
        self._run(action, done, True)

    def _merge_latest(self, page):
        # Newest first. Replace the covered range, keeping only older loaded pages.
        incoming = page['page']
        if not page.get('isDone'):
            ids = {m['id'] for m in incoming}
            for index in range(len(self.messages) - 1, -1, -1):
                if self.messages[index]['id'] in ids:
                    if index + 1 < len(self.messages):
                        return incoming + self.messages[index + 1:]
                    break
        # Complete snapshot or no reliable overlap. Resume pagination here.
        self.history_done = page.get('isDone', True)
        self.history_cursor = page.get('continueCursor')
        return list(incoming)

    def _apply_polled_history(self, info, page):
        incoming = page['page']
        old_ids = {m['id'] for m in self.messages}
        if self.history_initialized and any(not m['mine'] and m['id'] not in old_ids for m in incoming):
            self.play_sound(True)
        combined = self._merge_latest(page)
        if combined != self.messages:
            focus = wx.Window.FindFocus()
            self.messages = combined
            display = list(reversed(combined))
            self.history.Set([self._message_label(m) for m in display])
            index = next((i for i, m in enumerate(display) if m['id'] == getattr(self, '_selected_id', None)), len(display)-1)
            if index >= 0:
                self.history.SetSelection(index)
                self._select_message(None)
            else:
                self._selected_id = None
            if focus and wx.Window.FindFocus() != focus:
                focus.SetFocus()
        self.can_send = bool(info.get('canSend'))
        self.other_profile_id = info.get('profileId', self.other_profile_id)
        self.history_initialized = True
