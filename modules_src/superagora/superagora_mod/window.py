"""Native Agora pilot: browser login, explicit history refresh and text send."""
import threading
import time
import wx
from . import APP_TITLE
from .session import SavedSession

CFG = {
    'issuer': 'https://01kxyter05ad0abchy5dvwy1a7.hercules-auth.com',
    'client_id': 'NXqGWcMtliDDZOXcVlHWTfVhSPCEgqjX',
    'convex_url': 'https://next-loris-117.convex.cloud',
}


class AgoraFrame(wx.Frame):
    def __init__(self, parent=None, core=None):
        super().__init__(parent, title=APP_TITLE, size=(760, 700))
        self.core = core
        self.cancel = threading.Event()
        self.tokens = {}
        self.discovery = {}
        self.claims = {}
        self._renewing_sub = None
        self._held_draft = None
        self.saved_session = SavedSession()
        self.remember_session = False
        self.history_loaded = False
        self.closed = False
        self.busy = False
        self.messages = []
        self.current_nickname = ''
        self.pending_nickname = ''
        self.refreshing = False
        self.refresh_delay = 5000
        self.session_generation = 0
        self.refresh_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._auto_refresh, self.refresh_timer)
        self.notification_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._poll_notifications, self.notification_timer)
        self.notification_pending = False
        self.notification_counts = {}
        self.notification_delay = 10000
        self.active_dm_dialogs = 0
        panel = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
        panel.SetScrollRate(0, 12)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(panel, label=APP_TITLE), 0, wx.ALL, 12)
        self.status = wx.TextCtrl(panel, value='Nincs bejelentkezve. A belépés a rendszerböngészőben történik.',
                                  style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.status.SetName('Agora állapota')
        layout.Add(self.status, 0, wx.EXPAND | wx.ALL, 8)
        self.refresh_button = wx.Button(panel, label='Előzmények &frissítése')
        self.refresh_button.Bind(wx.EVT_BUTTON, self._refresh)
        layout.Add(self.refresh_button, 0, wx.ALL, 8)
        self.members_button = wx.Button(panel, label='&Tagok böngészése')
        self.members_button.Bind(wx.EVT_BUTTON, self._open_members)
        self.members_button.Disable()
        layout.Add(self.members_button, 0, wx.ALL, 8)
        self.nickname_button = wx.Button(panel, label='Becenév beállítása vagy módosítása')
        self.nickname_button.Bind(wx.EVT_BUTTON, self._edit_nickname)
        self.nickname_button.Disable()
        layout.Add(self.nickname_button, 0, wx.ALL, 8)
        self.profile_button = wx.Button(panel, label='Saját profil szerkesztése')
        self.profile_button.Bind(wx.EVT_BUTTON, self._open_profile)
        self.profile_button.Disable()
        layout.Add(self.profile_button, 0, wx.ALL, 8)
        self.friends_button = wx.Button(panel, label='&Ismerősök és kérelmek')
        self.friends_button.Bind(wx.EVT_BUTTON, self._open_friends)
        self.friends_button.Disable()
        layout.Add(self.friends_button, 0, wx.ALL, 8)
        self.dm_button = wx.Button(panel, label='Privát &üzenetek')
        self.dm_button.Bind(wx.EVT_BUTTON, self._open_dm)
        self.dm_button.Disable()
        layout.Add(self.dm_button, 0, wx.ALL, 8)
        self.notifications_button = wx.Button(panel, label='&Értesítések')
        self.notifications_button.Bind(wx.EVT_BUTTON, self._open_notifications)
        self.notifications_button.Disable()
        layout.Add(self.notifications_button, 0, wx.ALL, 8)
        self.notification_summary_button = wx.Button(panel, label='Értesítések összefoglalása')
        self.notification_summary_button.Bind(wx.EVT_BUTTON, self._show_notification_summary)
        self.notification_summary_button.Disable()
        layout.Add(self.notification_summary_button, 0, wx.ALL, 8)
        self.rooms_button = wx.Button(panel, label='Szobák böngészése')
        self.rooms_button.Bind(wx.EVT_BUTTON, self._open_rooms)
        self.rooms_button.Disable()
        layout.Add(self.rooms_button, 0, wx.ALL, 8)
        self.forum_button = wx.Button(panel, label='Szöveges &fórum')
        self.forum_button.Bind(wx.EVT_BUTTON, self._open_forum)
        self.forum_button.Disable()
        layout.Add(self.forum_button, 0, wx.ALL, 8)
        self.blog_button = wx.Button(panel, label='Saját blogom')
        self.blog_button.Bind(wx.EVT_BUTTON, self._open_blog)
        self.blog_button.Disable()
        layout.Add(self.blog_button, 0, wx.ALL, 8)
        layout.Add(wx.StaticText(panel, label='Üzenetelőzmény – legutóbbi 50:'), 0, wx.LEFT, 8)
        self.history_list = wx.ListBox(panel)
        self.history_list.SetName('Közös beszélgetés üzenetei')
        self.history_list.Bind(wx.EVT_LISTBOX, self._select_message)
        layout.Add(self.history_list, 1, wx.EXPAND | wx.ALL, 8)
        self.sender_profile_button = wx.Button(panel, label='Kijelölt üzenet küldőjének adatlapja')
        self.sender_profile_button.Bind(wx.EVT_BUTTON, self._open_sender_profile)
        self.sender_profile_button.Disable()
        layout.Add(self.sender_profile_button, 0, wx.ALL, 8)
        layout.Add(wx.StaticText(panel, label='Kijelölt üzenet teljes szövege:'), 0, wx.LEFT, 8)
        self.detail = wx.TextCtrl(panel, value='Az előzmények bejelentkezés után jelennek meg.',
                                  style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.detail.SetName('Kijelölt üzenet teljes szövege')
        layout.Add(self.detail, 1, wx.EXPAND | wx.ALL, 8)
        layout.Add(wx.StaticText(panel, label='Üzenet (Ctrl+Enter: küldés, Enter: új sor):'), 0, wx.LEFT, 8)
        self.draft = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
        self.draft.SetName('Elküldendő üzenet')
        layout.Add(self.draft, 1, wx.EXPAND | wx.ALL, 8)
        self.send_button = wx.Button(panel, label='Üzenet &küldése')
        self.send_button.Bind(wx.EVT_BUTTON, self._send)
        layout.Add(self.send_button, 0, wx.ALL, 8)
        self.sound_enabled = wx.CheckBox(panel, label='Üzenethangok')
        layout.Add(self.sound_enabled, 0, wx.ALL, 8)
        self.other_sounds = wx.CheckBox(panel, label='Ismerőskérések, meghívások és gesztusok hangjai')
        layout.Add(self.other_sounds, 0, wx.ALL, 8)
        from . import settings
        sound_settings = settings.load()
        self.sound_enabled.SetValue(sound_settings['message_sounds'])
        self.other_sounds.SetValue(sound_settings['notification_sounds'])
        self.sound_enabled.Bind(wx.EVT_CHECKBOX, self._save_sound_settings)
        self.other_sounds.Bind(wx.EVT_CHECKBOX, self._save_sound_settings)
        self.sound_test = wx.Button(panel, label='Üzenethang kipróbálása')
        self.sound_test.Bind(wx.EVT_BUTTON, lambda event: self._test_sound(False))
        layout.Add(self.sound_test, 0, wx.ALL, 8)
        self.notification_sound_test = wx.Button(panel, label='Értesítéshang kipróbálása')
        self.notification_sound_test.Bind(wx.EVT_BUTTON, lambda event: self._test_sound(True))
        layout.Add(self.notification_sound_test, 0, wx.ALL, 8)
        self.remember = wx.CheckBox(panel, label='Belépés megjegyzése ezen a Windows-fiókon')
        layout.Add(self.remember, 0, wx.ALL, 8)
        self.resume_button = wx.Button(panel, label='Folytatás mentett belépéssel')
        self.resume_button.Bind(wx.EVT_BUTTON, self._resume)
        self.resume_button.Enable(self.saved_session.path.is_file())
        layout.Add(self.resume_button, 0, wx.ALL, 8)
        self.refresh_button.Disable()
        self.send_button.Disable()
        self.login_button = wx.Button(panel, label='&Bejelentkezés böngészővel')
        self.logout_button = wx.Button(panel, label='&Kijelentkezés')
        self.logout_button.Disable()
        self.login_button.Bind(wx.EVT_BUTTON, self._login)
        self.logout_button.Bind(wx.EVT_BUTTON, self._logout)
        layout.Add(self.login_button, 0, wx.ALL, 8)
        layout.Add(self.logout_button, 0, wx.ALL, 8)
        panel.SetSizer(layout)
        panel.FitInside()
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self.login_button.SetFocus()

    def _key(self, event):
        if event.GetKeyCode() == wx.WXK_RETURN and event.ControlDown() and wx.Window.FindFocus() == self.draft:
            self._send(None)
        elif event.GetKeyCode() == wx.WXK_ESCAPE:
            self.Close()
        else:
            event.Skip()

    def _worker(self, action, done):
        self.busy = True
        self.login_button.Disable()
        self.logout_button.Disable()
        self.refresh_button.Disable()
        self.send_button.Disable()
        self.resume_button.Disable()
        self.remember.Disable()
        def run():
            try:
                value, error = action(), None
            except Exception as exc:
                # Never expose raw auth/network exceptions: they can contain tokens or URLs.
                from .client import AgoraError
                from .auth import AuthError
                value, error = None, (str(exc) if isinstance(exc, (AgoraError, AuthError)) else
                    'A művelet nem sikerült. Ellenőrizd a kapcsolatot és a belépést. Kétes küldést ne ismételj automatikusan.')
            def finish():
                if self.closed:
                    return
                self.busy = False
                done(value, error)
                self.login_button.Enable(not bool(self.tokens))
                self.logout_button.Enable(bool(self.tokens))
                self.refresh_button.Enable(bool(self.tokens))
                self.send_button.Enable(bool(self.tokens))
                self.members_button.Enable(bool(self.tokens))
                self.nickname_button.Enable(bool(self.tokens))
                self.profile_button.Enable(bool(self.tokens))
                self.friends_button.Enable(bool(self.tokens))
                self.dm_button.Enable(bool(self.tokens))
                self.notifications_button.Enable(bool(self.tokens))
                self.notification_summary_button.Enable(bool(self.tokens))
                self.rooms_button.Enable(bool(self.tokens))
                self.forum_button.Enable(bool(self.tokens))
                self.blog_button.Enable(bool(self.tokens))
                self.sender_profile_button.Enable(bool(self.tokens) and bool(self.messages))
                self.resume_button.Enable(not self.tokens and self.saved_session.path.is_file())
                self.remember.Enable(not self.tokens)
            wx.CallAfter(finish)
        threading.Thread(target=run, daemon=True).start()

    def _open_members(self, event):
        if not self.tokens or self.busy:
            return
        from .members import MembersDialog
        dialog = MembersDialog(self, CFG, lambda: self.tokens.get('id_token'))
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.members_button.SetFocus()

    def _open_profile(self, event):
        if not self.tokens or self.busy:
            return
        from .own_profile import OwnProfileDialog
        dialog = OwnProfileDialog(self, CFG, lambda: self.tokens.get('id_token'))
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.profile_button.SetFocus()

    def _edit_nickname(self, event):
        if self.closed or self.busy or not self.tokens:
            return
        if self._renew_if_due():
            return
        dialog = wx.TextEntryDialog(self, 'Add meg az Agora-becenevedet (2–30 karakter):',
                                    'Becenév', self.pending_nickname or self.current_nickname)
        accepted = dialog.ShowModal() == wx.ID_OK
        nickname = dialog.GetValue().strip()
        dialog.Destroy()
        if not accepted:
            self.nickname_button.SetFocus()
            return
        self.pending_nickname = nickname
        if not 2 <= len(nickname) <= 30 or any(ord(char) < 32 or ord(char) == 127 for char in nickname):
            self.status.ChangeValue('A becenév 2–30 karakter legyen, sortörés és vezérlőkarakter nélkül. A beírt név megmaradt.')
            self.nickname_button.SetFocus()
            return
        self.status.ChangeValue('Becenév mentése…')
        token = self.tokens['id_token']
        def action():
            from . import client
            return client.save_nickname(CFG, token, nickname)
        def done(value, error):
            if error:
                self.status.ChangeValue('A becenév mentése nem sikerült. A megadott név megmaradt; ellenőrizd a kapcsolatot.')
            else:
                self.current_nickname = value['nickname']
                self.pending_nickname = ''
                self.status.ChangeValue('A becenév mentve: ' + self.current_nickname)
                wx.CallAfter(self._refresh, None)
            self.nickname_button.SetFocus()
        self._worker(action, done)

    def _open_friends(self, event):
        if not self.tokens or self.busy:
            return
        from .friends import FriendsDialog
        dialog = FriendsDialog(self, CFG, lambda: self.tokens.get('id_token'))
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.friends_button.SetFocus()

    def _open_dm(self, event, profile_id=None):
        if not self.tokens or self.busy:
            return
        from .direct_messages import DirectMessagesDialog
        dialog = DirectMessagesDialog(self, CFG, lambda: self.tokens.get('id_token'),
                                      self._play_sound, profile_id)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.dm_button.SetFocus()

    def _open_notifications(self, event):
        if not self.tokens or self.busy:
            return
        from .notifications import NotificationsDialog
        dialog = NotificationsDialog(self, CFG, lambda: self.tokens.get('id_token'))
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.notifications_button.SetFocus()

    def _open_blog(self, event):
        if not self.tokens or self.busy:
            return
        from .blog import BlogDialog
        with BlogDialog(self, CFG, lambda: self.tokens.get('id_token')) as dialog:
            dialog.ShowModal()
        if not self.closed:
            self.blog_button.SetFocus()

    def _open_forum(self, event):
        if not self.tokens or self.busy:
            return
        from .forum import ForumDialog
        with ForumDialog(self, CFG, lambda: self.tokens.get('id_token')) as dialog:
            dialog.ShowModal()
        if not self.closed:
            self.forum_button.SetFocus()

    def _open_rooms(self, event):
        if not self.tokens or self.busy:
            return
        from .rooms import RoomsDialog
        dialog = RoomsDialog(self, CFG, lambda: self.tokens.get('id_token'), self._play_sound)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.rooms_button.SetFocus()

    def _login(self, event):
        if self.busy:
            return
        self.remember_session = self.remember.GetValue()
        self.status.ChangeValue('Belépés folyamatban. Fejezd be a rendszerböngészőben. Escape: megszakítás és bezárás.')
        def action():
            from . import auth
            discovery = auth.discover(CFG)
            tokens, nonce = auth.login(CFG, discovery, self.cancel)
            claims = auth.verify_id_token(CFG, discovery, tokens['id_token'], nonce)
            status, payload = auth.call_whoami(CFG, tokens['id_token'])
            if status != 200 or payload.get('status') != 'success':
                raise RuntimeError('API authentication failed')
            return tokens, discovery, claims
        self._worker(action, self._accept_session)

    def _accept_session(self, value, error):
        renewing, self._renewing_sub = self._renewing_sub, None
        if error:
            if renewing:
                self._held_draft = (renewing, self.draft.GetValue())
                self._clear_account_view()
            self.saved_session.release()
            self.status.ChangeValue(error)
            return
        self.tokens, self.discovery, self.claims = value
        if self._held_draft:
            owner, draft = self._held_draft
            self._held_draft = None
            if self.claims.get('sub') == owner and not self.draft.GetValue():
                self.draft.ChangeValue(draft)
        self.draft.Enable()
        self.session_generation += 1
        message = 'Bejelentkezve. Az előzmények automatikusan frissülnek.'
        if self.remember_session:
            try:
                self.saved_session.save(self.tokens['refresh_token'], self.claims['sub'])
            except Exception:
                self.remember_session = False
                self.saved_session.release()
                message += ' A titkosított mentés nem sikerült, ez a belépés csak az ablak bezárásáig él.'
        self.status.ChangeValue(message)
        wx.CallAfter(self._refresh, None)
        self.notification_counts = {}
        self.notification_delay = 10000
        self.notification_timer.StartOnce(1)

    def _resume(self, event):
        if self.busy or self.tokens:
            return
        try:
            saved = self.saved_session.take()
        except Exception:
            self.saved_session.release()
            self.status.ChangeValue('A mentett belépés nem olvasható, vagy egy másik Super Agora ablak használja.')
            return
        if not saved:
            self.saved_session.release()
            self.resume_button.Disable()
            return
        self.remember_session = True
        self.status.ChangeValue('Mentett belépés megújítása…')
        def action():
            from . import auth
            return auth.renew(CFG, auth.discover(CFG), saved['refresh_token'], saved['sub'])
        self._worker(action, self._accept_session)

    def _renew_if_due(self):
        if not self.claims or self.claims['exp'] > time.time() + 60:
            return False
        token, discovery, subject = self.tokens.get('refresh_token'), self.discovery, self.claims['sub']
        self._renewing_sub = subject
        try:
            if self.remember_session:
                self.saved_session.clear()
        except OSError:
            token = None
        self.tokens = {}
        self.claims = {}
        self.refresh_timer.Stop()
        self.status.ChangeValue('Munkamenet megújítása…')
        def action():
            from . import auth
            if not token:
                raise RuntimeError('No refresh token')
            return auth.renew(CFG, discovery, token, subject)
        self._worker(action, self._accept_session)
        return True

    def _play_sound(self, incoming):
        if not self.sound_enabled.GetValue():
            return
        def play():
            try:
                import winsound
                for pitch in ((520, 392) if incoming else (660, 880)):
                    winsound.Beep(pitch, 80)
            except (ImportError, RuntimeError):
                pass
        threading.Thread(target=play, daemon=True).start()

    def _play_notification_sound(self):
        if not self.other_sounds.GetValue():
            return
        def play():
            try:
                import winsound
                for pitch in (740, 620, 740):
                    winsound.Beep(pitch, 75)
            except (ImportError, RuntimeError):
                pass
        threading.Thread(target=play, daemon=True).start()

    def _save_sound_settings(self, event):
        from . import settings
        try:
            settings.save({'message_sounds': self.sound_enabled.GetValue(),
                           'notification_sounds': self.other_sounds.GetValue()})
        except OSError:
            self.status.ChangeValue('A hangbeállítás mentése nem sikerült; ebben az ablakban használható marad.')

    def _test_sound(self, notification):
        if notification:
            if not self.other_sounds.GetValue():
                self.status.ChangeValue('Az egyéb értesítések hangja ki van kapcsolva.')
                return
            self._play_notification_sound()
        else:
            if not self.sound_enabled.GetValue():
                self.status.ChangeValue('Az üzenethangok ki vannak kapcsolva.')
                return
            self._play_sound(incoming=True)

    def _poll_notifications(self, event):
        if self.closed or not self.tokens:
            return
        if self.notification_pending or self.busy:
            self.notification_timer.StartOnce(self.notification_delay)
            return
        self.notification_pending = True
        generation, token = self.session_generation, self.tokens['id_token']
        def worker():
            from . import client
            try:
                counts = client.notification_counts(CFG, token)
            except Exception:
                counts = {}
            def finish():
                if self.closed:
                    return
                self.notification_pending = False
                if generation != self.session_generation or not self.tokens:
                    return
                if counts:
                    self.notification_delay = 10000
                    self._update_notification_counts(counts)
                else:
                    self.notification_delay = min(self.notification_delay * 2, 60000)
                self.notification_timer.StartOnce(self.notification_delay)
            wx.CallAfter(finish)
        threading.Thread(target=worker, daemon=True).start()

    def _update_notification_counts(self, counts):
        controls = {
            'friends': (self.friends_button, '&Ismerősök és kérelmek'),
            'rooms': (self.rooms_button, 'Szobák böngészése'),
            'messages': (self.dm_button, 'Privát &üzenetek'),
            'gestures': (self.notifications_button, '&Értesítések'),
        }
        changed, sound_sources = [], []
        descriptions = {'friends': 'új ismerőskérés', 'rooms': 'új szobameghívás',
                        'messages': 'olvasatlan privát beszélgetés', 'gestures': 'új pacsi vagy puszi'}
        for name, count in counts.items():
            if name not in controls or not isinstance(count, int) or isinstance(count, bool) or count < 0:
                continue
            button, base = controls[name]
            label = f'{base} – {count if count < 100 else "99+"} olvasatlan' if count else base
            if button.GetLabel() != label:
                button.SetLabel(label)
            if name in self.notification_counts and count > self.notification_counts[name]:
                changed.append(descriptions[name])
                if name != 'messages' or not self.active_dm_dialogs:
                    sound_sources.append(name)
            self.notification_counts[name] = count
        if changed:
            self.status.ChangeValue('Új értesítés: ' + ', '.join(changed) + '.')
            if 'messages' in sound_sources:
                self._play_sound(incoming=True)
            if any(name != 'messages' for name in sound_sources):
                self._play_notification_sound()

    def _show_notification_summary(self, event):
        if not self.tokens:
            return
        labels = [('friends', 'Beérkezett ismerőskérés'), ('rooms', 'Szobameghívás'),
                  ('messages', 'Olvasatlan privát beszélgetés'), ('gestures', 'Olvasatlan pacsi vagy puszi')]
        lines = [f"{label}: {self.notification_counts[key] if key in self.notification_counts else 'még nem sikerült lekérdezni'}"
                 for key, label in labels]
        dialog = wx.MessageDialog(self, '\n'.join(lines), 'Agora értesítések', wx.OK | wx.ICON_INFORMATION)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.notification_summary_button.SetFocus()

    def _select_message(self, event):
        index = self.history_list.GetSelection()
        if 0 <= index < len(self.messages):
            m = self.messages[index]
            self.detail.ChangeValue(f"{m['nickname']} – {m['sentAt']}\n{m['body']}")

    def _open_sender_profile(self, event):
        index = self.history_list.GetSelection()
        if self.busy or not self.tokens or not 0 <= index < len(self.messages):
            self.status.ChangeValue('Válassz ki egy üzenetet.')
            return
        message = self.messages[index]
        if message.get('mine'):
            self.status.ChangeValue('Ez a saját üzeneted. A saját profil a főablakból szerkeszthető.')
            return
        profile_id = message.get('authorProfileId')
        if not isinstance(profile_id, str):
            self.status.ChangeValue('Ehhez az üzenethez az adatlap nem érhető el.')
            return
        from .profile_view import MemberProfileDialog
        dialog = MemberProfileDialog(self, CFG, lambda: self.tokens.get('id_token'), profile_id, self._play_sound)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.history_list.SetFocus()

    def _auto_refresh(self, event):
        self._refresh(None)

    def _schedule_refresh(self):
        if not self.closed and self.tokens:
            self.refresh_timer.StartOnce(self.refresh_delay)

    def _refresh(self, event):
        if self.closed or self.refreshing or not self.tokens:
            return
        if self.busy:
            self._schedule_refresh()
            return
        if self._renew_if_due():
            return
        self.refresh_timer.Stop()
        self.refreshing = True
        generation = self.session_generation
        token = self.tokens['id_token']
        def action():
            from . import client
            own = client.profile(CFG, token)
            if own is None:
                raise client.AgoraError('Először állíts be becenevet a Becenév beállítása vagy módosítása gombbal.')
            return own, client.history(CFG, token)
        def done(value, error):
            self.refreshing = False
            if self.closed or generation != self.session_generation or not self.tokens:
                self._schedule_refresh()
                return
            if error:
                self.refresh_delay = min(self.refresh_delay * 2, 60000)
                self.status.ChangeValue(error + ' Automatikus frissítés újrapróbálása később.')
                self._schedule_refresh()
                return
            self.refresh_delay = 5000
            own, messages = value
            self.current_nickname = own['nickname']
            seen = {m['id'] for m in self.messages}
            if self.history_loaded and any(not m['mine'] and m['id'] not in seen for m in messages):
                self._play_sound(incoming=True)
            self.history_loaded = True
            status = f"Becenév: {own['nickname']}. {len(messages)} üzenet. Automatikus frissítés: 5 másodperc."
            if self.status.GetValue() != status:
                self.status.ChangeValue(status)
            if not messages and not self.messages:
                self.detail.ChangeValue('Még nincs üzenet.')
            if messages == self.messages:
                self._schedule_refresh()
                return
            focus = wx.Window.FindFocus()
            detail_position = self.detail.GetInsertionPoint()
            index = self.history_list.GetSelection()
            selected = self.messages[index]['id'] if 0 <= index < len(self.messages) else None
            self.messages = messages
            self.sender_profile_button.Enable(bool(messages))
            self.history_list.Set([f"{m['nickname']}{' (Te)' if m['mine'] else ''}: {m['body'].replace(chr(10), ' ')}" for m in messages])
            selection = next((i for i, m in enumerate(messages) if m['id'] == selected),
                             0 if selected and messages else len(messages) - 1)
            if selection >= 0:
                self.history_list.SetSelection(selection)
                self._select_message(None)
            else:
                self.detail.ChangeValue('Még nincs üzenet.')
            if focus == self.detail:
                self.detail.SetInsertionPoint(min(detail_position, self.detail.GetLastPosition()))
            # ListBox.Set may alter native focus on some wx versions.
            if focus and wx.Window.FindFocus() != focus:
                focus.SetFocus()
            self._schedule_refresh()
        def run():
            try:
                value, error = action(), None
            except Exception as exc:
                from .client import AgoraError
                value, error = None, (str(exc) if isinstance(exc, AgoraError)
                    else 'Az előzmények nem frissültek. Ellenőrizd a kapcsolatot és a belépést.')
            def finish():
                if not self.closed:
                    done(value, error)
            wx.CallAfter(finish)
        threading.Thread(target=run, daemon=True).start()

    def _send(self, event):
        if self.busy or not self.tokens:
            return
        if self.refreshing:
            # Sending can proceed alongside a read, but token rotation waits for the read to finish.
            if self.claims and self.claims['exp'] <= time.time() + 60:
                self.status.ChangeValue('Megújításra várunk. A piszkozat megmaradt.')
                return
        elif self._renew_if_due():
            return
        text, token = self.draft.GetValue(), self.tokens['id_token']
        if not text.strip() or len(text.strip()) > 2000:
            self.status.ChangeValue('Az üzenet 1–2000 karakter legyen.')
            return
        def action():
            from . import client
            client.send(CFG, token, text)
        def done(value, error):
            if error:
                self.status.ChangeValue(error + ' A piszkozat megmaradt.')
            else:
                if self.draft.GetValue() == text:
                    self.draft.ChangeValue('')
                self.status.ChangeValue('Üzenet elküldve.')
                self._play_sound(incoming=False)
                wx.CallAfter(self._refresh, None)
            self.draft.SetFocus()
        self._worker(action, done)

    def _clear_account_view(self):
        self.session_generation += 1
        self.refresh_timer.Stop()
        self.notification_timer.Stop()
        self._update_notification_counts({'friends': 0, 'rooms': 0, 'messages': 0, 'gestures': 0})
        self.notification_counts = {}
        self.tokens, self.discovery = {}, {}
        self.claims = {}
        self.history_loaded = False
        self.messages = []
        self.current_nickname = ''
        self.pending_nickname = ''
        self.history_list.Clear()
        self.detail.ChangeValue('Az előzmények bejelentkezés után jelennek meg.')
        self.draft.ChangeValue('')
        self.draft.Disable()

    def _logout(self, event):
        if self.busy:
            return
        if self.draft.GetValue() and wx.MessageBox(
                'Kijelentkezéskor az el nem küldött üzenet elvész. Kijelentkezel?',
                'Super Agora', wx.YES_NO | wx.NO_DEFAULT, self) != wx.YES:
            return
        if self.remember_session:
            try:
                self.saved_session.clear()
            except OSError:
                self.status.ChangeValue('A mentett belépés törlése nem sikerült. Próbáld újra a kijelentkezést.')
                return
        tokens, discovery = self.tokens, self.discovery
        self._held_draft = None
        self._clear_account_view()
        self.saved_session.release()
        self.status.ChangeValue('Helyi munkamenet törölve. Kijelentkezés ellenőrzése…')
        def action():
            from . import auth
            refresh = tokens.get('refresh_token')
            endpoint = discovery.get('revocation_endpoint')
            if refresh:
                if not endpoint:
                    raise RuntimeError('No revocation endpoint')
                status, _ = auth.http_json(endpoint, {'client_id': CFG['client_id'],
                    'token': refresh, 'token_type_hint': 'refresh_token'})
                if status != 200:
                    raise RuntimeError('Revocation failed')
            tokens.clear()
        def done(value, error):
            self.status.ChangeValue('Helyben kijelentkezve. ' + (
                'A szerveroldali visszavonás nem igazolt.' if error else
                'A megújítás visszavonva. A már kiadott azonosító a lejáratáig érvényes maradhat.'))
            self.login_button.SetFocus()
        self._worker(action, done)

    def _close(self, event):
        self.closed = True
        self.session_generation += 1
        self.refresh_timer.Stop()
        self.notification_timer.Stop()
        self.cancel.set()
        self.tokens.clear()
        self.discovery.clear()
        self.saved_session.release()
        self.Destroy()
