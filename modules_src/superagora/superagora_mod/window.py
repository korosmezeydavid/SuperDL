"""Native Agora pilot: browser login, explicit history refresh and text send."""
import threading
import time
import wx
from . import APP_TITLE
from .kozos import (AllapotMezo, ENTER, FOGLALT, allit, helyi_menu, ido, masol, mond, sugo,
                    uj_uzenetek)
from .session import SavedSession

CFG = {
    'issuer': 'https://01kxyter05ad0abchy5dvwy1a7.hercules-auth.com',
    'client_id': 'NXqGWcMtliDDZOXcVlHWTfVhSPCEgqjX',
    'convex_url': 'https://next-loris-117.convex.cloud',
}


SUGO = """A te közösséged egy ablakban.

FŐABLAK
Belépés után a közös beszélgetés listáján állsz.
Enter: a kijelölt üzenet teljes szövege. Escape: vissza a listára.
Tabbal tovább jön az üzenetmező: Enter küld, Shift+Enter új sort ír.
Az új üzenetek maguktól megjönnek, és el is hangzanak. Ezt lejjebb, az „Új üzenetek felolvasása” jelölőnégyzetben kapcsolhatod.

UGRÁS A RÉSZEKRE
Ctrl+1: privát üzenetek
Ctrl+2: szobák
Ctrl+3: fórum
Ctrl+4: ismerősök és kérelmek
Ctrl+5: tagok
Ctrl+6: értesítések
Ctrl+7: saját blogom
Ctrl+8: saját profil
Ctrl+9: becenév
Ctrl+0: mi vár rám? Az olvasatlanok összefoglalása.
Ugyanezek az Alt billentyűvel elérhető felső menüben is ott vannak.

BELÉPÉS
Ha bejelölöd a „Belépés megjegyzése” négyzetet, legközelebb magától beléptet."""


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
        self._volt_lathato = False
        self._tag_nezet = None
        self._frissites_hiba = False
        panel = self.panel = wx.ScrolledWindow(self, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
        panel.SetScrollRate(0, 12)
        layout = wx.BoxSizer(wx.VERTICAL)
        self.vendeg_resz, self.tag_resz = [], []

        def add(vezerlo, resz=None, arany=0):
            layout.Add(vezerlo, arany, wx.EXPAND | wx.ALL if arany else wx.ALL, 8)
            if resz is not None:
                resz.append(vezerlo)
            return vezerlo

        def gomb(felirat, muvelet, resz):
            vezerlo = add(wx.Button(panel, label=felirat), resz)
            vezerlo.Bind(wx.EVT_BUTTON, muvelet)
            return vezerlo

        # A létrehozás sorrendje egyben a Tab-sorrend, és a felirat mindig
        # közvetlenül a vezérlője előtt születik (ebből lesz a felolvasott neve).
        add(wx.StaticText(panel, label='Super Agora állapota:'))
        self.status = add(AllapotMezo(panel, value='Nincs bejelentkezve. A belépés a rendszerböngészőben történik.',
                                      style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 50)))
        self.status.SetName('Agora állapota')

        # Belépés előtt csak ez látszik.
        self.login_button = gomb('&Bejelentkezés böngészővel', self._login, self.vendeg_resz)
        self.resume_button = gomb('&Folytatás mentett belépéssel', self._resume, self.vendeg_resz)
        self.remember = add(wx.CheckBox(panel, label='Belépés &megjegyzése ezen a Windows-fiókon'), self.vendeg_resz)
        self.remember.SetValue(self.saved_session.path.is_file())

        # Belépés után: elöl a közös beszélgetés, utána a többi rész.
        add(wx.StaticText(panel, label='Közös beszélgetés, legutóbbi 50 üzenet:'), self.tag_resz)
        self.history_list = add(wx.ListBox(panel, size=(-1, 140)), self.tag_resz, 2)
        self.history_list.SetName('Közös beszélgetés üzenetei')
        self.history_list.Bind(wx.EVT_LISTBOX, self._select_message)
        self.history_list.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.detail.SetFocus())
        self.history_list.Bind(wx.EVT_CONTEXT_MENU, self._uzenet_menu)
        add(wx.StaticText(panel, label='Kijelölt üzenet teljes szövege:'), self.tag_resz)
        self.detail = add(wx.TextCtrl(panel, value='Az előzmények bejelentkezés után jelennek meg.',
                                      style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 70)), self.tag_resz, 1)
        self.detail.SetName('Kijelölt üzenet teljes szövege')
        add(wx.StaticText(panel, label='Üzenet (Enter: küldés, Shift+Enter: új sor):'), self.tag_resz)
        self.draft = add(wx.TextCtrl(panel, style=wx.TE_MULTILINE, size=(-1, 70)), self.tag_resz, 1)
        self.draft.SetName('Elküldendő üzenet')
        self.send_button = gomb('Üzenet &küldése', self._send, self.tag_resz)
        self.sender_profile_button = gomb('Kijelölt üzenet küldőjének adatlapja', self._open_sender_profile, self.tag_resz)

        self.dm_button = gomb('Privát &üzenetek', self._open_dm, self.tag_resz)
        self.rooms_button = gomb('&Szobák', self._open_rooms, self.tag_resz)
        self.forum_button = gomb('Szöveges &fórum', self._open_forum, self.tag_resz)
        self.friends_button = gomb('&Ismerősök és kérelmek', self._open_friends, self.tag_resz)
        self.members_button = gomb('&Tagok böngészése', self._open_members, self.tag_resz)
        self.notifications_button = gomb('&Értesítések', self._open_notifications, self.tag_resz)
        self.blog_button = gomb('Saját &blogom', self._open_blog, self.tag_resz)
        self.profile_button = gomb('Saját &profil szerkesztése', self._open_profile, self.tag_resz)
        self.nickname_button = gomb('Be&cenév beállítása vagy módosítása', self._edit_nickname, self.tag_resz)
        self.notification_summary_button = gomb('Értesítések &összefoglalása', self._show_notification_summary, self.tag_resz)
        self.refresh_button = gomb('Előzmények f&rissítése', self._refresh, self.tag_resz)

        from . import settings
        sound_settings = settings.load()
        self.read_messages = add(wx.CheckBox(panel, label='Új üzenetek felolvasása'), self.tag_resz)
        self.sound_enabled = add(wx.CheckBox(panel, label='Üzenethangok'), self.tag_resz)
        self.other_sounds = add(wx.CheckBox(panel, label='Ismerőskérések, meghívások és gesztusok hangjai'), self.tag_resz)
        for negyzet, kulcs in ((self.read_messages, 'read_messages'), (self.sound_enabled, 'message_sounds'),
                               (self.other_sounds, 'notification_sounds')):
            negyzet.SetValue(sound_settings[kulcs])
            negyzet.Bind(wx.EVT_CHECKBOX, self._save_sound_settings)
        self.sound_test = gomb('Üzenethang kipróbálása', lambda event: self._test_sound(False), self.tag_resz)
        self.notification_sound_test = gomb('Értesítéshang kipróbálása', lambda event: self._test_sound(True), self.tag_resz)
        self.logout_button = gomb('Kije&lentkezés', self._logout, self.tag_resz)
        panel.SetSizer(layout)
        self._menusor()
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self.Bind(wx.EVT_SHOW, self._megjelent)
        self._controls()
        self.login_button.SetFocus()

    def _menusor(self):
        """Minden művelet a felső menüből is elérhető, gyorsbillentyűvel."""
        sav = wx.MenuBar()
        self.tag_menupontok, self.vendeg_menupontok = [], []

        def pont(menu, felirat, muvelet, csoport=None):
            tetel = menu.Append(wx.ID_ANY, felirat)
            self.Bind(wx.EVT_MENU, muvelet, tetel)
            if csoport is not None:
                csoport.append(tetel)

        tag, vendeg = self.tag_menupontok, self.vendeg_menupontok
        menu = wx.Menu()
        pont(menu, '&Frissítés\tF5', self._refresh, tag)
        pont(menu, '&Bejelentkezés böngészővel', self._login, vendeg)
        pont(menu, '&Kijelentkezés', self._logout, tag)
        pont(menu, 'Be&zárás (Escape)', lambda e: self.Close())
        sav.Append(menu, '&Agora')
        menu = wx.Menu()
        for i, (felirat, muvelet) in enumerate((
                ('Privát &üzenetek', self._open_dm), ('&Szobák', self._open_rooms),
                ('Szöveges &fórum', self._open_forum), ('&Ismerősök és kérelmek', self._open_friends),
                ('&Tagok', self._open_members), ('&Értesítések', self._open_notifications),
                ('Saját &blogom', self._open_blog), ('Saját &profil', self._open_profile),
                ('Be&cenév', self._edit_nickname)), 1):
            pont(menu, f'{felirat}\tCtrl+{i}', muvelet, tag)
        pont(menu, 'Mi vár rám? Értesítések &összefoglalása\tCtrl+0', self._show_notification_summary, tag)
        sav.Append(menu, 'U&grás')
        menu = wx.Menu()
        pont(menu, '&Súgó\tF1', lambda e: sugo(self, 'Super Agora', SUGO))
        sav.Append(menu, 'Sú&gó')
        self.SetMenuBar(sav)

    def _megjelent(self, event):
        event.Skip()
        if event.IsShown() and not self._volt_lathato:
            self._volt_lathato = True
            # Aki megjegyeztette a belépését, annak ne kelljen külön gombot nyomnia.
            if self.saved_session.path.is_file():
                wx.CallAfter(self._resume, None)

    def _uzenet_menu(self, event):
        index = self.history_list.GetSelection()
        van = 0 <= index < len(self.messages)
        helyi_menu(self, self.history_list, [
            ('Teljes szöveg', self.detail.SetFocus, van),
            ('Üzenet másolása', self._masol, van),
            ('Küldő adatlapja', lambda: self._open_sender_profile(None), van and not self.messages[index].get('mine')),
        ], event)

    def _masol(self):
        index = self.history_list.GetSelection()
        masol(self, self.messages[index]['body'] if 0 <= index < len(self.messages) else '')

    def _key(self, event):
        kod, hol = event.GetKeyCode(), wx.Window.FindFocus()
        if kod in ENTER and hol == self.draft:
            if event.ShiftDown():
                self.draft.WriteText('\n')
            else:
                self._send(None)
        elif kod in ENTER and hol == self.history_list:
            self.detail.SetFocus()
        elif kod == ord('C') and event.ControlDown() and hol == self.history_list:
            self._masol()
        elif kod == wx.WXK_ESCAPE and hol == self.detail:
            self.history_list.SetFocus()
        elif kod == wx.WXK_ESCAPE:
            self.Close()
        else:
            event.Skip()

    def _controls(self):
        """A gombok a belépés állapotát követik, a futó műveletét nem: így a
        fókusz sosem marad kikapcsolt vagy eltűnt vezérlőn."""
        bent = bool(self.tokens) or self._renewing_sub is not None
        if bent != self._tag_nezet:
            for vezerlo in self.tag_resz:
                vezerlo.Show(bent)
            for vezerlo in self.vendeg_resz:
                vezerlo.Show(not bent)
            self.panel.Layout()
            self.panel.FitInside()
        for vezerlo in self.tag_resz:
            if vezerlo not in (self.draft, self.sender_profile_button):
                vezerlo.Enable(bent)
        for tetel in self.tag_menupontok:
            tetel.Enable(bent)
        for tetel in self.vendeg_menupontok:
            tetel.Enable(not bent)
        self.login_button.Enable(not bent)
        self.remember.Enable(not bent)
        self.resume_button.Enable(bool(not bent and self.saved_session.path.is_file()))
        allit(self.sender_profile_button, bent and self.messages, self.history_list)
        if bent != self._tag_nezet:
            self._tag_nezet = bent
            if self.IsThisEnabled():       # nyitott párbeszédablak alól nem lopunk fókuszt
                (self.history_list if bent else self.login_button).SetFocus()

    def _worker(self, action, done, munkamenet=False):
        self.busy = True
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
                    if munkamenet:
                        self._mentes_zaras_utan(value)
                    return
                self.busy = False
                done(value, error)
                self._controls()
            wx.CallAfter(finish)
        threading.Thread(target=run, daemon=True).start()

    def _mentes_zaras_utan(self, value):
        """Belépés-megújítás közben bezárt ablak: az új belépő jegyet még eltesszük,
        különben legközelebb újra a böngészőben kellene bejelentkezni."""
        if self.remember_session and isinstance(value, tuple):
            tokens, _, claims = value
            try:
                self.saved_session.save(tokens['refresh_token'], claims['sub'])
            except Exception:
                pass
        self.saved_session.release()

    def _hasznalhato(self):
        if self.closed:
            return False
        if self._renewing_sub is not None:
            self.status.ChangeValue('A belépés megújítása tart, próbáld újra egy pillanat múlva.')
        elif not self.tokens:
            self.status.ChangeValue('Előbb jelentkezz be.')
        elif self.busy:
            self.status.ChangeValue(FOGLALT)
        else:
            return True
        return False

    def _ablak(self, keszit):
        """Egy rész megnyitása; bezárás után a fókusz oda tér vissza, ahonnan indult."""
        if not self._hasznalhato():
            return
        honnan = wx.Window.FindFocus()
        dialog = keszit(lambda: self.tokens.get('id_token'))
        try:
            dialog.ShowModal()
        finally:
            dialog.Destroy()
        if not self.closed:
            cel = honnan if honnan and honnan.IsShownOnScreen() and honnan.IsEnabled() else self.history_list
            cel.SetFocus()

    def _open_members(self, event):
        from .members import MembersDialog
        self._ablak(lambda token: MembersDialog(self, CFG, token))

    def _open_profile(self, event):
        from .own_profile import OwnProfileDialog
        self._ablak(lambda token: OwnProfileDialog(self, CFG, token))

    def _edit_nickname(self, event):
        if not self._hasznalhato() or self._renew_if_due():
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
        from .friends import FriendsDialog
        self._ablak(lambda token: FriendsDialog(self, CFG, token))

    def _open_dm(self, event, profile_id=None):
        from .direct_messages import DirectMessagesDialog
        self._ablak(lambda token: DirectMessagesDialog(self, CFG, token, self._play_sound, profile_id))

    def _open_notifications(self, event):
        from .notifications import NotificationsDialog
        self._ablak(lambda token: NotificationsDialog(self, CFG, token))

    def _open_blog(self, event):
        from .blog import BlogDialog
        self._ablak(lambda token: BlogDialog(self, CFG, token))

    def _open_forum(self, event):
        from .forum import ForumDialog
        self._ablak(lambda token: ForumDialog(self, CFG, token))

    def _open_rooms(self, event):
        from .rooms import RoomsDialog
        self._ablak(lambda token: RoomsDialog(self, CFG, token, self._play_sound))

    def _login(self, event):
        if self.busy:
            self.status.ChangeValue('A belépés már folyamatban van.')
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
        self._worker(action, self._accept_session, munkamenet=True)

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
        message = 'Bejelentkezve.'
        if self.remember_session:
            try:
                self.saved_session.save(self.tokens['refresh_token'], self.claims['sub'])
            except Exception:
                self.remember_session = False
                self.saved_session.release()
                message += ' A titkosított mentés nem sikerült, ez a belépés csak az ablak bezárásáig él.'
        self._frissites_hiba = False
        if renewing:
            self.status.csendben(message)      # óránkénti megújítás: nem zavarunk vele
        else:
            self.status.csendben(message)
            self.notification_counts = {}
            self._controls()
            if self.IsShown():
                self.Raise()
                self.RequestUserAttention()
                mond(self, message, mindig=True)
        wx.CallAfter(self._refresh, None)
        self.notification_delay = 10000
        self.notification_timer.StartOnce(1)

    def _resume(self, event):
        if self.closed or self.busy or self.tokens:
            return
        self.remember_session = True
        self.status.ChangeValue('Mentett belépés folytatása…')
        def action():
            from . import auth
            # Előbb a kapcsolat: net nélkül a mentett belépéshez hozzá sem nyúlunk.
            discovery = auth.discover(CFG)
            try:
                saved = self.saved_session.take()
            except Exception as exc:
                raise auth.AuthError('A mentett belépés nem olvasható, vagy egy másik Super Agora ablak használja.') from exc
            if not saved:
                raise auth.AuthError('Nincs mentett belépés. Jelentkezz be böngészővel.')
            return auth.renew(CFG, discovery, saved['refresh_token'], saved['sub'])
        self._worker(action, self._accept_session, munkamenet=True)

    def _renew_if_due(self):
        if not self.claims or self.claims['exp'] > time.time() + 60:
            return False
        tokens, claims = self.tokens, self.claims
        token, subject = tokens.get('refresh_token'), claims['sub']
        self._renewing_sub = subject
        self.tokens, self.claims = {}, {}
        self.refresh_timer.Stop()
        self.status.ChangeValue('Munkamenet megújítása…')
        def action():
            from . import auth
            try:
                discovery = auth.discover(CFG)
            except Exception:
                return None          # nincs kapcsolat; a belépő jegyet nem használtuk fel
            if self.remember_session:
                self.saved_session.clear()
            if not token:
                raise RuntimeError('No refresh token')
            return auth.renew(CFG, discovery, token, subject)
        def done(value, error):
            if error or value is not None:
                self._accept_session(value, error)
                return
            # Átmeneti hálózathiány miatt ne kelljen újra bejelentkezni.
            self._renewing_sub = None
            self.tokens, self.claims = tokens, claims
            self._frissites_uzenet('Nincs kapcsolat a szerverrel. A belépésed megmaradt, magától újrapróbálom.')
            self.refresh_delay = min(self.refresh_delay * 2, 60000)
            self._schedule_refresh()
            self.notification_timer.StartOnce(self.notification_delay)
        self._worker(action, done, munkamenet=True)
        return True

    def _frissites_uzenet(self, szoveg):
        """Ismétlődő háttérhiba: csak az elsőt mondjuk ki."""
        if self._frissites_hiba:
            self.status.csendben(szoveg)
        else:
            self.status.ChangeValue(szoveg)
        self._frissites_hiba = True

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
                           'notification_sounds': self.other_sounds.GetValue(),
                           'read_messages': self.read_messages.GetValue()})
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
            'rooms': (self.rooms_button, '&Szobák'),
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
            # A nyitott privát ablak maga mondja el az új üzenetet; ne halljuk kétszer.
            (self.status.ChangeValue if sound_sources else self.status.csendben)(
                'Új értesítés: ' + ', '.join(changed) + '.')
            if 'messages' in sound_sources:
                self._play_sound(incoming=True)
            if any(name != 'messages' for name in sound_sources):
                self._play_notification_sound()

    def _show_notification_summary(self, event):
        if not self.tokens:
            self._hasznalhato()
            return
        honnan = wx.Window.FindFocus()
        labels = [('friends', 'Beérkezett ismerőskérés'), ('rooms', 'Szobameghívás'),
                  ('messages', 'Olvasatlan privát beszélgetés'), ('gestures', 'Olvasatlan pacsi vagy puszi')]
        lines = [f"{label}: {self.notification_counts[key] if key in self.notification_counts else 'még nem sikerült lekérdezni'}"
                 for key, label in labels]
        dialog = wx.MessageDialog(self, '\n'.join(lines), 'Agora értesítések', wx.OK | wx.ICON_INFORMATION)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed and honnan:
            honnan.SetFocus()

    def _select_message(self, event):
        index = self.history_list.GetSelection()
        if 0 <= index < len(self.messages):
            m = self.messages[index]
            self.detail.ChangeValue(f"{m['nickname']} – {ido(m['sentAt'])}\n{m['body']}")

    def _open_sender_profile(self, event):
        index = self.history_list.GetSelection()
        if not self._hasznalhato():
            return
        if not 0 <= index < len(self.messages):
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
        self._refresh(None, magatol=True)

    def _schedule_refresh(self):
        if not self.closed and self.tokens:
            self.refresh_timer.StartOnce(self.refresh_delay)

    def _refresh(self, event, magatol=False):
        kezzel = event is not None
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
                if kezzel:
                    self._frissites_hiba = False
                self._frissites_uzenet(error + ' Később magától újrapróbálom.')
                self._schedule_refresh()
                return
            self.refresh_delay = 5000
            own, messages = value
            self.current_nickname = own['nickname']
            seen = {m['id'] for m in self.messages}
            ujak = [m for m in messages if not m['mine'] and m['id'] not in seen] if self.history_loaded else []
            if ujak:
                self._play_sound(incoming=True)
                uj_uzenetek(self, ujak)
            # Csak akkor írjuk át, ha van miért: egy friss értesítés ne tűnjön el 5 másodperc múlva.
            if not self.history_loaded or self._frissites_hiba or kezzel:
                self.status.ChangeValue(('A kapcsolat helyreállt. ' if self._frissites_hiba else '') +
                                        f"Becenév: {own['nickname']}. {len(messages)} üzenet a közös beszélgetésben.")
            self._frissites_hiba = False
            self.history_loaded = True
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
            allit(self.sender_profile_button, messages, self.history_list)
            self.history_list.Set([f"{m['nickname']}{' (Te)' if m['mine'] else ''}: {' '.join(m['body'].splitlines())} – {ido(m['sentAt'])}" for m in messages])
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
        if not self._hasznalhato():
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
            self.status.ChangeValue('Az üzenet üres.' if not text.strip() else
                                    f'Az üzenet túl hosszú: {len(text.strip())} karakter, legfeljebb 2000 lehet.')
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
            self.status.ChangeValue(FOGLALT)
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
        self._controls()
        self.status.ChangeValue('Kijelentkezés…')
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
            self.status.ChangeValue('Kijelentkeztél.' + (
                ' A szerver ezt most nem igazolta vissza.' if error else ''))
        self._worker(action, done)

    def _close(self, event):
        if (event.CanVeto() and self.IsShown() and self.draft.GetValue().strip() and wx.MessageBox(
                'Van el nem küldött üzeneted, bezáráskor elvész. Bezárod a Super Agorát?', 'Super Agora',
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES):
            return
        self.closed = True
        self.session_generation += 1
        self.refresh_timer.Stop()
        self.notification_timer.Stop()
        self.cancel.set()
        self.tokens.clear()
        self.discovery.clear()
        self.saved_session.release()
        self.Destroy()
