"""A Super Agora ablakainak közös kezelési mintája.

Ugyanaz a rend, mint a SuperDL többi ablakában: Enter megnyit, Escape visszalép
vagy bezár, F1 súgó, F5 frissítés, Shift+F10 helyi menü, Ctrl+C másolás. Minden
állapotüzenet el is hangzik, és művelet közben egyetlen gomb sem tűnik el a
fókusz alól.
"""
import datetime
import threading

import wx

FOGLALT = 'Művelet folyamatban. Próbáld újra egy pillanat múlva.'
ENTER = (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)
HONAPOK = ('január', 'február', 'március', 'április', 'május', 'június', 'július',
           'augusztus', 'szeptember', 'október', 'november', 'december')
KOZOS_SUGO = ('\n\nMINDEN ABLAKBAN\n'
              'Fel és le nyíl: lépkedés a listában.\n'
              'Enter: a kijelölt sor megnyitása.\n'
              'Shift+F10 vagy a menü billentyű: a kijelölt sor műveletei.\n'
              'Ctrl+C: a kijelölt sor másolása.\n'
              'F5: frissítés. F1: súgó.\n'
              'Escape: vissza a listára, onnan bezárás.')


def ido(ertek, most=None):
    """A szerver időpontja emberi, helyi idő szerinti alakban."""
    try:
        if not isinstance(ertek, str) or len(ertek) < 16:
            return str(ertek)
        mikor = datetime.datetime.fromisoformat(ertek.replace('Z', '+00:00'))
        if mikor.tzinfo is None:
            mikor = mikor.replace(tzinfo=datetime.timezone.utc)
        mikor = mikor.astimezone(most.tzinfo if most else None)
    except (ValueError, OSError, OverflowError):
        return str(ertek)
    most = most or datetime.datetime.now().astimezone()
    ora = f'{mikor.hour}:{mikor.minute:02d}'
    napok = (most.date() - mikor.date()).days
    if napok == 0:
        return 'ma ' + ora
    if napok == 1:
        return 'tegnap ' + ora
    nap = f'{HONAPOK[mikor.month - 1]} {mikor.day}., {ora}'
    return nap if mikor.year == most.year else f'{mikor.year}. {nap}'


# ---- beszéd ---------------------------------------------------------------

def aktiv(ablak, csak_sajat=False):
    """Ebben az ablakban (vagy a belőle nyílt ablakban) dolgozik-e a felhasználó?"""
    fent = wx.GetActiveWindow()
    sajat = wx.GetTopLevelParent(ablak)
    if csak_sajat:
        return bool(fent) and wx.GetTopLevelParent(fent) == sajat
    while fent:
        if wx.GetTopLevelParent(fent) == sajat:
            return True
        fent = fent.GetParent()
    return False


def _kimond(core, szoveg):
    try:
        hang = getattr(core, 'voice', None)
        if hang:
            # A SuperDL előbb a futó képernyőolvasónak adja, csak aztán a saját hangjának.
            hang.speak(szoveg)
        else:
            from superdl import screenreader
            screenreader.speak(szoveg)
    except Exception:
        pass


def mond(ablak, szoveg, mindig=False):
    if not (szoveg or '').strip() or not (mindig or aktiv(ablak)):
        return
    szulo, core = ablak, None
    while szulo is not None and core is None:
        core = getattr(szulo, 'core', None)
        szulo = szulo.GetParent()
    # A képernyőolvasó a fókuszváltáskor elhallgattatná: kevéssel utána szólunk.
    wx.CallLater(150, _kimond, core, szoveg)


def uj_uzenetek(ablak, uzenetek):
    """A nyitott beszélgetésbe most érkezett üzenetek felolvasása, időrendben."""
    idegen = [m for m in uzenetek if not m.get('mine')]
    if not idegen or not aktiv(ablak, csak_sajat=True):
        return
    from . import settings
    if not settings.load()['read_messages']:
        return
    if len(idegen) > 3:
        mond(ablak, f'{len(idegen)} új üzenet. Az utolsó:')
        idegen = idegen[-1:]
    for m in idegen:
        mond(ablak, f"{m['nickname']}: {m['body']}")


class Allapot(wx.StaticText):
    """Állapotsor: amit kiír, azt ki is mondja. A folyamatjelző (…) néma."""
    def SetLabel(self, szoveg):
        self.csendben(szoveg)
        if not szoveg.endswith('…'):
            mond(self, szoveg)

    def csendben(self, szoveg):
        super().SetLabel(wx.Control.EscapeMnemonics(szoveg))


class AllapotMezo(wx.TextCtrl):
    """Ugyanez csak olvasható szövegmezőként, hogy Tabbal vissza is olvasható legyen."""
    def ChangeValue(self, szoveg):
        self.csendben(szoveg)
        if not szoveg.endswith('…'):
            mond(self, szoveg)

    def csendben(self, szoveg):
        super().ChangeValue(szoveg)


# ---- vezérlők -------------------------------------------------------------

def allit(vezerlo, be, cel=None):
    """Engedélyezés úgy, hogy a kikapcsolt vezérlőről a fókusz előbb a célra lép."""
    be = bool(be)
    if vezerlo.IsThisEnabled() == be:
        return
    if not be and cel is not None and wx.Window.FindFocus() == vezerlo:
        cel.SetFocus()
    vezerlo.Enable(be)


def lista_tolt(lista, sorok, index=0):
    """A lista feltöltése; a kijelölés a megadott sor közelében marad."""
    if list(lista.GetStrings()) != sorok:
        lista.Set(sorok)
    if sorok:
        lista.SetSelection(max(0, min(index, len(sorok) - 1)))


def masol(ablak, szoveg):
    siker = False
    if szoveg and wx.TheClipboard.Open():
        try:
            siker = wx.TheClipboard.SetData(wx.TextDataObject(szoveg))
        finally:
            wx.TheClipboard.Close()
    mond(ablak, 'Másolva.' if siker else 'Nem sikerült a másolás.')


def sugo(ablak, cim, szoveg):
    szoveg = szoveg.strip() + KOZOS_SUGO
    try:
        from superdl.helpdialog import show_help
        show_help(ablak, cim, szoveg)
    except Exception:
        wx.MessageBox(szoveg, cim, wx.OK | wx.ICON_INFORMATION, ablak)


def helyi_menu(ablak, lista, tetelek, event=None):
    """tetelek: (felirat, művelet, engedélyezett) hármasok."""
    if not tetelek:
        return
    menu = wx.Menu()
    for felirat, muvelet, lehet in tetelek:
        tetel = menu.Append(wx.ID_ANY, felirat)
        tetel.Enable(bool(lehet))
        menu.Bind(wx.EVT_MENU, lambda e, m=muvelet: wx.CallAfter(m), tetel)
    hely = event.GetPosition() if event is not None else wx.DefaultPosition
    hely = wx.Point(10, 10) if hely == wx.DefaultPosition else lista.ScreenToClient(hely)
    lista.PopupMenu(menu, hely)
    menu.Destroy()


def nyitott_valaszto(vezerlo):
    """Le van-e nyitva a legördülő lista? Ilyenkor az Escape és az Enter az övé."""
    if not isinstance(vezerlo, wx.Choice):
        return False
    try:
        import ctypes
        return bool(ctypes.windll.user32.SendMessageW(
            ctypes.c_void_p(vezerlo.GetHandle()), 0x0157, 0, 0))   # CB_GETDROPPEDSTATE
    except Exception:
        return False


class SzovegAblak(wx.Dialog):
    """Egy üzenet teljes szövege, sorról sorra olvashatóan."""
    def __init__(self, parent, cim, szoveg):
        super().__init__(parent, title=cim, size=(560, 380),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(wx.StaticText(self, label='Teljes szöveg:'), 0, wx.ALL, 6)
        self.szoveg = wx.TextCtrl(self, value=szoveg, style=wx.TE_MULTILINE | wx.TE_READONLY)
        box.Add(self.szoveg, 1, wx.EXPAND | wx.ALL, 6)
        box.Add(wx.Button(self, wx.ID_CANCEL, 'Bezárás'), 0, wx.ALL, 6)
        self.SetSizer(box)
        self.SetEscapeId(wx.ID_CANCEL)
        self.szoveg.SetInsertionPoint(0)
        self.szoveg.SetFocus()


class AgoraDialog(wx.Dialog):
    """Közös alap: egy művelet egyszerre, érthető visszajelzés, egységes billentyűk."""
    HIBA = 'A művelet nem sikerült. Ellenőrizd a kapcsolatot és a belépést.'
    SUGO = ''
    closed = busy = False
    _olvas = False
    _sorszam = 0
    gyors_iro = None      # ebben a mezőben az Enter küld

    def _announce(self, message):
        self.status.SetLabel(message)

    def _controls(self):
        pass

    def _run(self, action, done, reading=False):
        """Olvasást egy újabb olvasás leválthat; írást soha nem írunk felül."""
        if self.closed:
            return
        if self.busy and not (reading and self._olvas):
            self.status.SetLabel(FOGLALT)
            return
        token = self.get_token()
        if not token:
            self.status.SetLabel('A belépés nem elérhető. Próbáld újra egy perc múlva, vagy lépj be újra.')
            return
        self._sorszam += 1
        sorszam = self._sorszam
        self.busy, self._olvas = True, reading

        def worker():
            try:
                result, error = action(token), False
            except Exception as exc:
                result, error = None, getattr(exc, 'indok', None) or self.HIBA

            def finish():
                if self.closed or sorszam != self._sorszam:
                    return
                self.busy = False
                if error:
                    self.status.SetLabel(error)
                else:
                    done(result)
                self._controls()
            wx.CallAfter(finish)
        threading.Thread(target=worker, daemon=True).start()

    def _close(self, event):
        self.closed = True
        self.EndModal(wx.ID_CLOSE)

    # ---- billentyűk; a leszármazott ezeket tölti ki ----
    def _enter(self, vezerlo):
        """Enter egy listán. Igaz, ha volt mit tenni."""
        return False

    def _vissza(self, vezerlo):
        """Escape: visszalépés az ablakon belül. Hamis esetén az ablak bezár."""
        return False

    def _frissit(self):
        pass

    def _menu_tetelek(self, lista):
        return []

    def _menu_mutat(self, lista, event=None):
        helyi_menu(self, lista, self._menu_tetelek(lista), event)

    def _menut_kap(self, *listak):
        for lista in listak:
            lista.Bind(wx.EVT_CONTEXT_MENU, lambda e, l=lista: self._menu_mutat(l, e))

    def _masolando(self, lista):
        return lista.GetStringSelection()

    def _key(self, event):
        kod, hol = event.GetKeyCode(), wx.Window.FindFocus()
        if nyitott_valaszto(hol):
            event.Skip()
        elif kod == wx.WXK_ESCAPE:
            if not self._vissza(hol):
                self.Close()
        elif kod == wx.WXK_F1:
            sugo(self, self.GetTitle(), self.SUGO)
        elif kod == wx.WXK_F5:
            self._frissit()
        elif kod in ENTER and hol is not None and hol == self.gyors_iro:
            if event.ShiftDown():
                hol.WriteText('\n')
            else:
                self._send(None)
        elif kod in ENTER and isinstance(hol, wx.ListBox):
            if not self._enter(hol):
                event.Skip()
        elif kod == ord('C') and event.ControlDown() and isinstance(hol, wx.ListBox):
            masol(self, self._masolando(hol))
        else:
            event.Skip()
