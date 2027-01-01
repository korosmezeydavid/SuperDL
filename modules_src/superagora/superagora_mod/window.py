"""Native Agora pilot: browser login, explicit history refresh and text send."""
import threading
import time
import wx
from . import APP_TITLE
from . import esemenyek, figyelo, settings
from .esemenyek import hanguzenet, jelez
from .kozos import (AllapotMezo, ENTER, FOGLALT, SzovegAblak, allit, helyi_menu, ido, masol,
                    mond, sugo)
from .session import SavedSession
from .tisztitas import Elrejtett, TisztitasDialog, torlendok

CFG = {
    'issuer': 'https://01kxyter05ad0abchy5dvwy1a7.hercules-auth.com',
    'client_id': 'NXqGWcMtliDDZOXcVlHWTfVhSPCEgqjX',
    'convex_url': 'https://next-loris-117.convex.cloud',
}


SUGO = """A te közösséged egy ablakban.

HÁROM LAP VAN, Ctrl+Tab lépked köztük
1. Közös beszélgetés. Belépés után itt állsz. Bárhonnan: Ctrl+K.
2. Részek: beszélgetések, emberek és a saját dolgaid, csoportosítva.
3. Értesítések beállítása: fajtánként megmondod, mi szóljon. Bárhonnan: Ctrl+E.

KÖZÖS BESZÉLGETÉS
Ctrl+L: a legutolsó üzenet.
Ctrl+M: az üzenetmező. Enter küld, Shift+Enter új sort ír.
Ctrl+R: válasz a kijelölt üzenet írójának, a nevével kezdve.
Enter a listán: a teljes szöveg. Escape: vissza a listára.
Ctrl+Shift+Delete: az előzmény tisztítása, csak a te gépeden.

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
Ctrl+0: mi vár rám? Az olvasatlanok és a legutóbbi események.
Ugyanezek az Alt billentyűvel elérhető felső menüben is ott vannak.

ÉRTESÍTÉSEK
Ctrl+Shift+N: most ne szólj. Újra megnyomva megint szól.
Amit kikapcsolsz, azt is megtalálod a Ctrl+0 eseménylistájában.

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
        esemenyek.csend = False
        self._figyeles_kezdete()
        self.elrejtett = Elrejtett()
        self.nyers_uzenetek = []       # amit a szerver ad; a messages az, ami látszik
        self._volt_lathato = False
        self._tag_nezet = None
        self._nev_kor = 0
        self._frissites_hiba = False
        panel = self.panel = wx.Panel(self)
        layout = wx.BoxSizer(wx.VERTICAL)
        self.vendeg_resz, self.tag_resz = [], []
        hova = [panel, layout]          # az épp töltött lap és az elrendezése

        def add(vezerlo, resz=None, arany=0):
            hova[1].Add(vezerlo, arany, wx.EXPAND | wx.ALL if arany else wx.ALL, 6)
            if resz is not None:
                resz.append(vezerlo)
            return vezerlo

        def gomb(felirat, muvelet, resz):
            vezerlo = add(wx.Button(hova[0], label=felirat), resz)
            vezerlo.Bind(wx.EVT_BUTTON, muvelet)
            return vezerlo

        def lap(cim):
            ablak = wx.ScrolledWindow(self.lapok, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
            ablak.SetScrollRate(0, 12)
            hova[:] = ablak, wx.BoxSizer(wx.VERTICAL)
            ablak.SetSizer(hova[1])
            self.lapok.AddPage(ablak, cim)
            return ablak, hova[1]

        # A létrehozás sorrendje egyben a Tab-sorrend, és a felirat mindig
        # közvetlenül a vezérlője előtt születik (ebből lesz a felolvasott neve).
        add(wx.StaticText(panel, label='Super Agora állapota:'))
        self.status = AllapotMezo(panel, value='Nincs bejelentkezve. A belépés a rendszerböngészőben történik.',
                                  style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 50))
        layout.Add(self.status, 0, wx.EXPAND | wx.ALL, 6)
        self.status.SetName('Agora állapota')

        # Belépés előtt csak ez látszik.
        self.login_button = gomb('&Bejelentkezés böngészővel', self._login, self.vendeg_resz)
        self.resume_button = gomb('&Folytatás mentett belépéssel', self._resume, self.vendeg_resz)
        self.remember = add(wx.CheckBox(panel, label='Belépés &megjegyzése ezen a Windows-fiókon'), self.vendeg_resz)
        self.remember.SetValue(self.saved_session.path.is_file())

        # Belépés után három lap.
        self.lapok = wx.Notebook(panel)
        layout.Add(self.lapok, 1, wx.EXPAND | wx.ALL, 6)
        self.tag_resz.append(self.lapok)

        beszelgetes, _ = lap('Közös beszélgetés')
        add(wx.StaticText(beszelgetes, label='Közös beszélgetés, legutóbbi 50 üzenet:'), self.tag_resz)
        self.history_list = add(wx.ListBox(beszelgetes, size=(-1, 140)), self.tag_resz, 2)
        self.history_list.SetName('Közös beszélgetés üzenetei')
        self.history_list.Bind(wx.EVT_LISTBOX, self._select_message)
        self.history_list.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self.detail.SetFocus())
        self.history_list.Bind(wx.EVT_CONTEXT_MENU, self._uzenet_menu)
        add(wx.StaticText(beszelgetes, label='Kijelölt üzenet teljes szövege:'), self.tag_resz)
        self.detail = add(wx.TextCtrl(beszelgetes, value='Az előzmények bejelentkezés után jelennek meg.',
                                      style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 70)), self.tag_resz, 1)
        self.detail.SetName('Kijelölt üzenet teljes szövege')
        add(wx.StaticText(beszelgetes, label='Üzenet (Enter: küldés, Shift+Enter: új sor):'), self.tag_resz)
        self.draft = add(wx.TextCtrl(beszelgetes, style=wx.TE_MULTILINE, size=(-1, 70)), self.tag_resz, 1)
        self.draft.SetName('Elküldendő üzenet')
        self.send_button = gomb('Üzenet &küldése', self._send, self.tag_resz)
        self.reply_button = gomb('&Válasz a kijelölt üzenetre', self._valasz, self.tag_resz)
        self.last_button = gomb('&Ugrás a legutolsó üzenetre', self._legutolso, self.tag_resz)
        self.sender_profile_button = gomb('Kijelölt üzenet küldőjének adatlapja', self._open_sender_profile, self.tag_resz)
        self.refresh_button = gomb('Előzmények f&rissítése', self._refresh, self.tag_resz)
        self.clear_button = gomb('Előzmény tis&ztítása…', self._tisztit, self.tag_resz)
        self.restore_button = gomb('Elrejtett üzenetek visszahozása', self._visszahoz, self.tag_resz)

        reszek, reszek_box = lap('Részek')

        def csoport(cim):
            # A képernyőolvasó a csoport nevét belépéskor bemondja.
            keret = wx.StaticBox(reszek, label=cim)
            sizer = wx.StaticBoxSizer(keret, wx.VERTICAL)
            reszek_box.Add(sizer, 0, wx.EXPAND | wx.ALL, 6)
            hova[:] = keret, sizer

        csoport('Beszélgetések')
        self.dm_button = gomb('Privát &üzenetek', self._open_dm, self.tag_resz)
        self.rooms_button = gomb('&Szobák', self._open_rooms, self.tag_resz)
        self.forum_button = gomb('Szöveges &fórum', self._open_forum, self.tag_resz)
        csoport('Emberek')
        self.friends_button = gomb('&Ismerősök és kérelmek', self._open_friends, self.tag_resz)
        self.members_button = gomb('&Tagok böngészése', self._open_members, self.tag_resz)
        self.notifications_button = gomb('&Értesítések', self._open_notifications, self.tag_resz)
        self.notification_summary_button = gomb('Mi vár rám? &Összefoglaló', self._show_notification_summary, self.tag_resz)
        csoport('Rólam')
        self.blog_button = gomb('Saját &blogom', self._open_blog, self.tag_resz)
        self.profile_button = gomb('Saját &profil szerkesztése', self._open_profile, self.tag_resz)
        self.nickname_button = gomb('Be&cenév beállítása vagy módosítása', self._edit_nickname, self.tag_resz)
        self.logout_button = gomb('Kije&lentkezés', self._logout, self.tag_resz)

        beallitas, _ = lap('Értesítések beállítása')
        adatok = settings.load()
        self.modok = {}
        for kulcs, (felirat, _) in settings.KATEGORIAK.items():
            add(wx.StaticText(beallitas, label=felirat + ':'), self.tag_resz)
            valaszto = add(wx.Choice(beallitas, choices=list(settings.MODOK)), self.tag_resz)
            valaszto.SetName(felirat)
            valaszto.SetSelection(adatok['ertesitesek'][kulcs])
            valaszto.Bind(wx.EVT_CHOICE, lambda event, k=kulcs: self._save_notification_settings(k))
            self.modok[kulcs] = valaszto
        self.hatterben = add(wx.CheckBox(beallitas, label='Beszéljen akkor is, ha másik ablakban dolgozom'), self.tag_resz)
        self.hatterben.SetValue(adatok['hatterben'])
        self.hatterben.Bind(wx.EVT_CHECKBOX, lambda event: self._save_notification_settings())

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
        pont(menu, '&Legutolsó üzenet\tCtrl+L', self._legutolso, tag)
        pont(menu, 'Üzenet&mező\tCtrl+M', self._irjunk, tag)
        pont(menu, '&Válasz a kijelölt üzenetre\tCtrl+R', self._valasz, tag)
        menu.AppendSeparator()
        pont(menu, 'Előzmény &tisztítása…\tCtrl+Shift+Delete', self._tisztit, tag)
        pont(menu, '&Elrejtett üzenetek visszahozása', self._visszahoz, tag)
        sav.Append(menu, 'Beszél&getés')
        menu = wx.Menu()
        pont(menu, '&Közös beszélgetés\tCtrl+K', lambda e: self._lapra(0, self.history_list), tag)
        for i, (felirat, muvelet) in enumerate((
                ('Privát &üzenetek', self._open_dm), ('&Szobák', self._open_rooms),
                ('Szöveges &fórum', self._open_forum), ('&Ismerősök és kérelmek', self._open_friends),
                ('&Tagok', self._open_members), ('&Értesítések', self._open_notifications),
                ('Saját &blogom', self._open_blog), ('Saját &profil', self._open_profile),
                ('Be&cenév', self._edit_nickname)), 1):
            pont(menu, f'{felirat}\tCtrl+{i}', muvelet, tag)
        pont(menu, 'Mi vár rám? Értesítések &összefoglalása\tCtrl+0', self._show_notification_summary, tag)
        sav.Append(menu, 'Ugr&ás')
        menu = wx.Menu()
        pont(menu, '&Beállítás fajtánként\tCtrl+E', lambda e: self._lapra(2, self.modok['belepes']), tag)
        self.csend_pont = menu.AppendCheckItem(wx.ID_ANY, '&Most ne szólj\tCtrl+Shift+N')
        self.Bind(wx.EVT_MENU, self._csend, self.csend_pont)
        tag.append(self.csend_pont)
        sav.Append(menu, 'Ért&esítések')
        menu = wx.Menu()
        pont(menu, '&Súgó\tF1', lambda e: sugo(self, 'Super Agora', SUGO))
        sav.Append(menu, 'Súg&ó')
        self.SetMenuBar(sav)

    def _megjelent(self, event):
        event.Skip()
        if event.IsShown() and not self._volt_lathato:
            self._volt_lathato = True
            # Aki megjegyeztette a belépését, annak ne kelljen külön gombot nyomnia.
            if self.saved_session.path.is_file():
                wx.CallAfter(self._resume, None)

    def _lapra(self, sorszam, vezerlo):
        self.lapok.ChangeSelection(sorszam)
        vezerlo.SetFocus()

    def _legutolso(self, event=None):
        """Nyilazás nélkül a beszélgetés végére, bármelyik lapról."""
        itt_all = self.history_list.HasFocus()
        self.lapok.ChangeSelection(0)
        utolso = len(self.messages) - 1
        if utolso < 0:
            self.history_list.SetFocus()
            self.status.ChangeValue('A közös beszélgetésben most nincs látható üzenet.')
            return
        itt_all = itt_all and self.history_list.GetSelection() == utolso
        self.history_list.SetSelection(utolso)
        self._select_message(None)
        self.history_list.SetFocus()
        if itt_all:                # a képernyőolvasó ilyenkor magától nem szólna
            mond(self, self.history_list.GetString(utolso))

    def _irjunk(self, event=None):
        self._lapra(0, self.draft)

    def _valasz(self, event=None):
        """A szerver nem tárolja, mire válasz egy üzenet, ezért a név jelöli."""
        index = self.history_list.GetSelection()
        uzenet = self.messages[index] if 0 <= index < len(self.messages) else None
        if uzenet is None or uzenet['mine']:
            uzenet = next((m for m in reversed(self.messages) if not m['mine']), None)
        if uzenet is None:
            self.status.ChangeValue('Nincs kinek válaszolni.')
            return
        kezdet = f"@{uzenet['nickname']} "
        if not self.draft.GetValue().startswith(kezdet):
            self.draft.ChangeValue(kezdet + self.draft.GetValue())
        self._lapra(0, self.draft)
        self.draft.SetInsertionPointEnd()
        mond(self, 'Válasz neki: ' + uzenet['nickname'])

    def _csend(self, event):
        esemenyek.csend = self.csend_pont.IsChecked()
        self.status.ChangeValue('Csend. Az értesítések nem szólnak, de a Ctrl+0 listájában ott lesznek.'
                                if esemenyek.csend else 'Az értesítések újra szólnak.')

    def _tisztit(self, event=None):
        if not self.messages:
            self.status.ChangeValue('Nincs mit tisztítani.')
            return
        dialog = TisztitasDialog(self, self.messages)
        try:
            igen, hang_marad = dialog.ShowModal() == wx.ID_OK, dialog.hang_marad.GetValue()
        finally:
            dialog.Destroy()
        if igen:
            el = torlendok(self.messages, hang_marad)
            # Ami a szerver 50 üzenetéből már kiesett, azt fölösleges tovább őrizni.
            megvan = {m['id'] for m in self.nyers_uzenetek} & self.elrejtett.azonositok
            self._elrejtes(megvan | {m['id'] for m in el}, f'Kész, {len(el)} üzenet eltűnt innen.')
        self._lapra(0, self.history_list)

    def _visszahoz(self, event=None):
        if not self.elrejtett.azonositok:
            self.status.ChangeValue('Nincs elrejtett üzenet.')
            return
        self._elrejtes(set(), 'Az elrejtett üzenetek újra látszanak.')

    def _elrejtes(self, azonositok, kesz):
        try:
            self.elrejtett.ment(azonositok)
        except OSError:
            self.status.ChangeValue('A művelet nem sikerült, mert a beállítás nem menthető.')
            return
        self._mutat(self.elrejtett.latszik(self.nyers_uzenetek))
        self.status.ChangeValue(kesz)

    def _uzenet_menu(self, event):
        index = self.history_list.GetSelection()
        van = 0 <= index < len(self.messages)
        helyi_menu(self, self.history_list, [
            ('Teljes szöveg', self.detail.SetFocus, van),
            ('Válasz', self._valasz, van),
            ('Üzenet másolása', self._masol, van),
            ('Küldő adatlapja', lambda: self._open_sender_profile(None), van and not self.messages[index].get('mine')),
            ('Előzmény tisztítása…', self._tisztit, self.messages),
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
                if bent:
                    self._lapra(0, self.history_list)
                else:
                    self.login_button.SetFocus()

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
            if cel == self.history_list:
                self.lapok.ChangeSelection(0)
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
        honnan = wx.Window.FindFocus() or self.nickname_button
        dialog = wx.TextEntryDialog(self, 'Add meg az Agora-becenevedet (2–30 karakter):',
                                    'Becenév', self.pending_nickname or self.current_nickname)
        accepted = dialog.ShowModal() == wx.ID_OK
        nickname = dialog.GetValue().strip()
        dialog.Destroy()
        if not accepted:
            honnan.SetFocus()
            return
        self.pending_nickname = nickname
        if not 2 <= len(nickname) <= 30 or any(ord(char) < 32 or ord(char) == 127 for char in nickname):
            self.status.ChangeValue('A becenév 2–30 karakter legyen, sortörés és vezérlőkarakter nélkül. A beírt név megmaradt.')
            honnan.SetFocus()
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
            honnan.SetFocus()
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
        self._ablak(lambda token: RoomsDialog(self, CFG, token, lambda be: self._play_sound(be, 'szoba')))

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
        self.elrejtett.betolt(self.claims.get('sub'))
        if renewing:
            self.status.csendben(message)      # óránkénti megújítás: nem zavarunk vele
        else:
            self.status.csendben(message)
            self.notification_counts = {}
            self._figyeles_kezdete()
            self._controls()
            if self.IsShown():
                self.Raise()
                self.RequestUserAttention()
            jelez(self, 'belepes', message, mindig=self.IsShown())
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

    def _play_sound(self, incoming, kategoria='privat'):
        if esemenyek.mod(kategoria) & settings.HANG:
            esemenyek.hang(kategoria if incoming else 'elkuldve')

    def _save_notification_settings(self, kulcs=None):
        adatok = {'ertesitesek': {k: max(0, v.GetSelection()) for k, v in self.modok.items()},
                  'hatterben': self.hatterben.GetValue()}
        try:
            settings.save(adatok)
        except OSError:
            self.status.ChangeValue('A beállítás mentése nem sikerült.')
            return
        if kulcs and adatok['ertesitesek'][kulcs] & settings.HANG:
            esemenyek.hang(kulcs)      # rögtön halld, milyen lesz

    def _poll_notifications(self, event):
        if self.closed or not self.tokens:
            return
        if self.notification_pending or self.busy:
            self.notification_timer.StartOnce(self.notification_delay)
            return
        self.notification_pending = True
        generation, token = self.session_generation, self.tokens['id_token']
        before = dict(self.notification_counts)
        kapcsolatok_is = self._kapcsolat_kor % 6 == 0 and (esemenyek.mod('ismeros') or esemenyek.mod('profil'))
        self._kapcsolat_kor += 1
        bemutatkozo = self._kovetkezo_ismeros() if kapcsolatok_is and esemenyek.mod('profil') else None
        def worker():
            from . import client
            try:
                counts = client.notification_counts(CFG, token)
            except Exception:
                counts = {}
            reszletek = client.notification_details(CFG, token, before, counts) if counts else {}
            kapcsolatok = profil = None
            if counts and kapcsolatok_is:
                try:
                    kapcsolatok = client.relations(CFG, token)
                    if bemutatkozo:
                        profil = client.member_profile(CFG, token, bemutatkozo)
                except Exception:
                    pass               # ez ráér, egy perc múlva újra
            def finish():
                if self.closed:
                    return
                self.notification_pending = False
                if generation != self.session_generation or not self.tokens:
                    return
                if counts:
                    self.notification_delay = 10000
                    self._update_notification_counts(counts, reszletek)
                    self._kapcsolat_valtozas(kapcsolatok, bemutatkozo, profil)
                else:
                    self.notification_delay = min(self.notification_delay * 2, 60000)
                self.notification_timer.StartOnce(self.notification_delay)
            wx.CallAfter(finish)
        threading.Thread(target=worker, daemon=True).start()

    def _figyeles_kezdete(self):
        """Új belépés: semmit nem ismerünk, az első lekérdezés ezért néma."""
        self._ismert = {'friends': set(), 'rooms': set(), 'gestures': set(), 'messages': set()}
        self._kapcsolatok, self._bemutatkozasok = None, {}
        self._kapcsolat_kor = 0
        esemenyek.NAPLO.clear()

    def _update_notification_counts(self, counts, reszletek=None):
        reszletek = reszletek or {}
        controls = {
            'friends': (self.friends_button, '&Ismerősök és kérelmek'),
            'rooms': (self.rooms_button, '&Szobák'),
            'messages': (self.dm_button, 'Privát &üzenetek'),
            'gestures': (self.notifications_button, '&Értesítések'),
        }
        hirek = []
        for name, count in counts.items():
            if name not in controls or not isinstance(count, int) or isinstance(count, bool) or count < 0:
                continue
            button, base = controls[name]
            label = f'{base} – {count if count < 100 else "99+"} olvasatlan' if count else base
            if button.GetLabel() != label:
                button.SetLabel(label)
            elobb = self.notification_counts.get(name)
            self.notification_counts[name] = count
            hirek += self._hirek(name, elobb, count, reszletek.get(name))
        if hirek:
            self.status.csendben('Új értesítés: ' + ' '.join(szoveg for _, szoveg in hirek))
        for kategoria, szoveg in hirek:
            jelez(self, kategoria, szoveg)

    def _hirek(self, name, elobb, count, tetelek):
        """(kategória, mondat) párok. Név nélküli mondat csak akkor, ha a lista nem jött meg."""
        nott = elobb is not None and count > elobb
        ismert = self._ismert[name]
        if name == 'messages' and tetelek is not None:
            olvasatlan = [dict(t, jel=f"{t.get('threadId')} {t.get('lastAt')}") for t in tetelek if t.get('unread')]
            ujak = figyelo.ujdonsagok(olvasatlan, ismert, 'jel', 50)
            if elobb is None or self.active_dm_dialogs:
                return []              # a nyitott privát ablak maga mondja el
            return [('privat', f"{t.get('nickname') or 'Nem elérhető tag'} privát üzenetet írt.") for t in ujak]
        kulcs = {'friends': 'profileId', 'rooms': 'roomKey', 'gestures': 'id'}.get(name)
        ujak = figyelo.ujdonsagok(tetelek or [], ismert, kulcs, count - (elobb or 0)) if kulcs else []
        if not nott or (name == 'messages' and self.active_dm_dialogs):
            return []
        if name == 'friends' and ujak:
            return [('ismeros', f"{t.get('nickname') or 'Valaki'} ismerősnek jelölt."
                     + (f" Üzenete: {t['note']}" if t.get('note') else '')) for t in ujak]
        if name == 'rooms' and ujak:
            return [('meghivas', f"{t.get('ownerNickname') or 'Valaki'} meghívott ebbe a szobába: {t.get('title', '')}.")
                    for t in ujak]
        if name == 'gestures' and ujak:
            return [('gesztus', f"{t.get('senderNickname') or 'Valaki'} "
                     + ('pacsit dobott.' if t.get('kind') == 'highFive' else 'puszit küldött.')) for t in ujak]
        return [{'friends': ('ismeros', 'Új ismerőskérés érkezett.'), 'rooms': ('meghivas', 'Új szobameghívás érkezett.'),
                 'messages': ('privat', 'Új olvasatlan privát beszélgetés.'),
                 'gestures': ('gesztus', 'Új pacsi vagy puszi érkezett.')}[name]]

    def _kovetkezo_ismeros(self):
        """Percenként egyetlen ismerős bemutatkozását nézzük meg, körbe-körbe."""
        ismerosok = sorted(p for p, adat in (self._kapcsolatok or {}).items() if adat['allapot'] == 'friend')
        return ismerosok[(self._kapcsolat_kor // 6) % len(ismerosok)] if ismerosok else None

    def _kapcsolat_valtozas(self, kapcsolatok, profil_id, profil):
        hirek = []
        if kapcsolatok is not None:
            if self._kapcsolatok is not None:
                hirek += figyelo.kapcsolat_esemenyek(self._kapcsolatok, kapcsolatok)
            self._kapcsolatok = kapcsolatok
        if isinstance(profil, dict) and profil.get('status') == 'ok':
            uj = profil.get('about') or ''
            if self._bemutatkozasok.get(profil_id, uj) != uj:
                hirek.append(('profil', f"{profil.get('nickname') or 'Egy ismerősöd'} átírta a bemutatkozását."))
            self._bemutatkozasok[profil_id] = uj
        for kategoria, szoveg in hirek:
            self.status.csendben(szoveg)
            jelez(self, kategoria, szoveg)

    def _show_notification_summary(self, event):
        if not self.tokens:
            self._hasznalhato()
            return
        honnan = wx.Window.FindFocus()
        labels = [('friends', 'Beérkezett ismerőskérés'), ('rooms', 'Szobameghívás'),
                  ('messages', 'Olvasatlan privát beszélgetés'), ('gestures', 'Olvasatlan pacsi vagy puszi')]
        lines = [f"{label}: {self.notification_counts[key] if key in self.notification_counts else 'még nem sikerült lekérdezni'}"
                 for key, label in labels]
        szoveg = '\n'.join(lines) + '\n\nLegutóbbi események:\n' + esemenyek.naplo_szoveg()
        with SzovegAblak(self, 'Mi vár rám?', szoveg) as dialog:
            dialog.ShowModal()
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
        # A saját név ritkán változik: percenként elég megkérdezni, nem 5 másodpercenként.
        self._nev_kor = 0 if kezzel or not self.history_loaded else (self._nev_kor + 1) % 12
        sajat = {'nickname': self.current_nickname} if self._nev_kor and self.current_nickname else None
        def action():
            from . import client
            own = client.profile(CFG, token) if sajat is None else sajat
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
            own, nyers = value
            self.current_nickname = own['nickname']
            seen = {m['id'] for m in self.nyers_uzenetek}
            ujak = [m for m in nyers if not m['mine'] and m['id'] not in seen] if self.history_loaded else []
            self.nyers_uzenetek = nyers
            messages = self.elrejtett.latszik(nyers)
            self._kozos_ujak(ujak)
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
            self._mutat(messages)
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

    def _kozos_ujak(self, ujak):
        nekem = [m for m in ujak if figyelo.megszolit(m['body'], self.current_nickname)]
        for m in nekem:
            jelez(self, 'valasz', 'Neked szól. ' + esemenyek.uzenet_szoveg(m))
        esemenyek.uj_uzenetek(self, [m for m in ujak if m not in nekem], 'kozos')

    def _mutat(self, messages):
        """A lista cseréje; a kijelölés, a fókusz és az olvasási hely megmarad."""
        focus = wx.Window.FindFocus()
        detail_position = self.detail.GetInsertionPoint()
        index = self.history_list.GetSelection()
        selected = self.messages[index]['id'] if 0 <= index < len(self.messages) else None
        self.messages = messages
        allit(self.sender_profile_button, messages, self.history_list)
        self.history_list.Set([f"{m['nickname']}{' (Te)' if m['mine'] else ''}: {'hangüzenet' if hanguzenet(m) else ' '.join(m['body'].splitlines())} – {ido(m['sentAt'])}" for m in messages])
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
                self._play_sound(False, 'kozos')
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
        self.messages, self.nyers_uzenetek = [], []
        self.elrejtett.betolt(None)
        self._figyeles_kezdete()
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
            if error:
                self.status.ChangeValue('Kijelentkeztél. A szerver ezt most nem igazolta vissza.')
            else:
                self.status.csendben('Kijelentkeztél.')
                jelez(self, 'belepes', 'Kijelentkeztél.')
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
