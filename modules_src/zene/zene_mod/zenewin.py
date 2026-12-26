# -*- coding: utf-8 -*-
"""Zene – a lehető legegyszerűbb lejátszó. Egy lista, és szól.

Egy ablak, egy lista. Minden művelet elérhető BILLENTYŰVEL és a HELYI MENÜBŐL
is (Alkalmazások billentyű vagy Shift+F10) – aki nem tudja fejből a
gyorsbillentyűket, az is végignyilazhatja, mit tud a program.

ÚJ: KEDVENCEK (Ctrl+D jelöl, Ctrl+B átvált rájuk), KEVERÉS (Ctrl+K, és
megmarad a következő indításra), HANGKIMENET-VÁLASZTÁS (Ctrl+H). Ez három
állapot, amit észben kell tartani – ezért MINDHÁRMAT bemondja a „Hol
tartunk?" (Ctrl+I), és mindhárom pipával látszik a helyi menüben.

Címke-szerkesztést ez a modul továbbra sem tud, és nem is fog.
"""

import gc
import os
import random
import subprocess
import threading
import time
import unicodedata
from collections import deque

import wx

from . import konyvtar as KT
from . import hangszin as HSZ
from . import karaoke as KAR
from . import jelzes as JEL

ALVAS_PERCEK = (5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60)
TEKERES_MP = 5.0
ALVAS_HALKULAS_MP = 10.0       # ennyivel a vége előtt kezd elhalkulni


def keres_minta(szoveg: str) -> str:
    """Kisbetű, ékezet nélkül: a „gyoz" megtalálja a „Győzelem" sort is."""
    bontott = unicodedata.normalize("NFKD", szoveg or "")
    csupasz = "".join(c for c in bontott if not unicodedata.combining(c))
    return csupasz.casefold()


def szam_illeszik(szam, minta: str) -> bool:
    """A szám NEVE számít, a mappa neve nem."""
    if not minta:
        return True
    return minta in keres_minta(szam.cim)


HANGERO_LEPES = 0.1

SUGO = """ZENE – EGYSZERŰ LEJÁTSZÓ

MIRE VALÓ
Zenét játszik. Kijelölheted a kedvenceidet, keverve hallgathatsz, vagy saját
sorrendet állíthatsz össze a következő számokból.

INDULÁS
A „Zenemappa kiválasztása” gombbal (Ctrl+O) adj meg EGY mappát. Ami alatta
van – akárhány almappában, akármilyen mélyen –, az mind bekerül a listába. A
választásod megjegyződik, legközelebb magától betölt.

Ha inkább üres listával indulnál, a helyi menüben kapcsold ki: „Induláskor
az előző mappa betöltése". Ilyenkor a mappát nem felejti el: a helyi menüben
„Az előző mappa betöltése" egy mozdulattal visszahozza, és a Ctrl+O is ott
nyílik.

MINDEN MŰVELET ELÉRHETŐ A HELYI MENÜBŐL IS: Alkalmazások billentyű vagy
Shift+F10. Nem kell fejből tudni a gyorsbillentyűket.

LEJÁTSZÁS
  Fel, le nyíl ....... előző, következő szám (azonnal szól)
  Bal, jobb nyíl ..... tekerés a számon belül, 5 másodpercenként
  Szóköz ............. szünet, és újra szóköz: folytatás
  Ctrl+fel, Ctrl+le .. hangerő fel és le
  Ctrl+R ............. ismétlés be- és kikapcsolása
  Ctrl+E ............. a szám végén álljon meg / menjen a következőre
  Ctrl+K ............. keverés be- és kikapcsolása (megmarad legközelebbre)
  Ctrl+S ............. elalvás időzítő (5-től 60 percig)
  Ctrl+H ............. hangkimenet (fejhallgató, hangszóró) kiválasztása
  Ctrl+Shift+H ....... hangszín (basszus, magas, beszéd, meleg…)

KARAOKE
  Ctrl+Shift+K ....... az énekes eltüntetése, és ugyanezzel vissza
Egy mesterséges intelligencia leválasztja az énekest az éppen szóló számról.
A gépeden dolgozik, a zenéd nem megy fel sehová. Az első alkalommal egyszer le
kell tölteni. Három felfelé lépő hang jelzi, hogy elkezdte. Amíg készül, a zene
szól tovább; ha közben megnyomod, két rövid koppanás: még dolgozik. Négy
felfutó csengő hang: elkészült, és ugyanonnan vált át.
A kész karaokét megjegyzi, másodszorra azonnal szól. A legtöbb számnál szép az
eredmény, de nem mindegyiknél tökéletes. A leválasztó a Deezer Spleeter (MIT
licenc), a motor a sherpa-onnx (Apache 2.0 licenc).

TALÁLD KI!
  Ctrl+J ............. zenekvíz a kvízmappából, vagy a lejátszó listájából
A kvíz ablakában a Ctrl+O-val külön kvízmappát választhatsz, és azt megjegyzi:
a zenelejátszó mappája ettől nem változik. Amíg nem választasz, abból kérdez,
ami épp a lejátszó listájában van.
Megszólal pár másodperc egy számból, és rá kell jönnöd, mi az. Szóköz: a
megfejtés, még egy Szóköz: eltaláltam. Jobbra nyíl: a következő. Balra nyíl:
hosszabb részlet, eggyel kevesebb pontért. Egy kör tíz feladvány, egy találat
legfeljebb három pont. Az egy percnél rövidebb és a negyedóránál hosszabb felvételeket kihagyja. A headset gombjaival is játszható: lejátszás, következő,
előző. Ha legalább négy számból készült már karaoke, bekapcsolható a nehezített
játék: ott csak az énekes hangját hallod, zene nélkül.

HEADSET ÉS MÉDIABILLENTYŰK
A bluetooth fejhallgató vagy hangszóró saját gombjai is működnek: lejátszás,
szünet, következő és előző szám, akkor is, ha közben más ablakban vagy.
Bekapcsolt keverésnél a következő gomb is keverve lép.

KÖVETKEZŐ SZÁMOK
  Ctrl+L ............. a zenemappa böngészése lejátszásváltás nélkül
  Ctrl+Shift+L ....... egy névvel mentett válogatás megnyitása
A válogatóban a Szóköz hozzáadja vagy kiveszi a számot. A második listában
a bejelölés sorrendje látható, ott a Delete leveszi a kijelölt számot.
A „Lista mentése névvel” későbbre elteszi a válogatást. A „Lejátszási sor
alkalmazása” után az aktuális szám végén indul a sor, üres lejátszónál
azonnal. A sor végén a lejátszás megáll. A sor saját sorrendben játszik.
A keverés és ismétlés beállítása a zenemappa lejátszásához megmarad.
Mentett lista megnyitásakor a fő listában csak a válogatás számai látszanak.
A fel-le nyíl ezek között lép, a válogatás a mentett sorrendben halad és a
végén megáll. A „Kilépés a mentett listából” művelet (Ctrl+B) visszahozza
az előző nézetet. Új zenemappa választásával is visszatérhetsz a mappanézetbe.

KEDVENCEK
  Ctrl+D ............. az éppen kijelölt szám kedvenc lesz, vagy már nem az
  Ctrl+B ............. váltás a teljes lista és a kedvencek listája közt
A kedvencek a szám ÚTJÁT jegyzik meg, nem a helyét a listában: ha átrendezed
a zenédet, nem fognak más számra mutatni. Ha egy kedvenc fájl eltűnik, a
listában „hiányzik" jelzéssel látszik, nem tűnik el csendben. A kedvencek
listájában is működik minden: keverés, elalvás, keresés.

KEVERÉS
A Ctrl+K a SZÁM VÉGÉN következő számot teszi véletlenné. A fel-le nyíl
továbbra is a lista szerint lép – navigálni kiszámíthatóan lehessen. A
keverés végigmegy az egész listán, mielőtt bármit megismételne, és a
következő indításkor is bekapcsolva marad.

HANGKIMENET
A Ctrl+H egy listát nyit a gép hangkimeneteiről. Az első elem a rendszer
alapértelmezettje: ha ezt hagyod, a zene KÖVETI a rendszert – bluetooth
fejhallgató bekapcsolásakor magától átvált, és be is mondja. Ha konkrét
eszközt választasz, azon marad. Ha a választott eszköz eltűnik, nem némul el
a zene: visszaesik az alapértelmezettre, és megmondja.

HANGSZÍN
A Ctrl+Shift+H egy NYILAZHATÓ LISTÁT nyit megnevezett hangszínekkel, és egy
csúszkát arra, hogy mennyire erősen. Nincs tíz sáv és nincs decibel-szám: azt
választod, amit HALLANI akarsz.

  Eredeti hang ....... semmilyen szűrés
  Beszéd ............. hangoskönyvhöz: kevesebb dübörgés, érthetőbb beszéd
  Basszus ............ teltebb mély – kis hangszórón és fülhallgatón segít
  Magas .............. csengőbb, levegősebb felső – tompa felvételhez
  Meleg .............. lágyabb, kevésbé éles – hosszú hallgatáshoz
  Halk hallgatás ..... éjszakára: a halkat felhozza, a hangosat visszafogja

A lista nyilazása és a csúszka elengedése AZONNAL hallatszik, a zene ott
folytatódik, ahol tartott – így hallás alapján választhatsz. A csúszka ALJA
(nulla) mindig az eredeti hang, és a Mégse mindent visszaállít. A beállítás
megmarad a következő indításra is.

TÁJÉKOZÓDÁS EGY NAGY LISTÁBAN
  Ctrl+F ............. keresés: csak azok a számok maradnak, amelyek nevében benne van a beírt szó. A zene ettől nem indul el. A következő találat: F3, lejátszás nélkül.
  Ctrl+G ............. ugrás mappára – a mappák listájából választasz
  Ctrl+T ............. véletlen szám
  Ctrl+I ............. hol tartunk (szám, idő, kapcsolók, elalvás)

EGYÉB
  Ctrl+C ............. a szám neve és útja a vágólapra
  Ctrl+Shift+M ....... a szám mappájának megnyitása az Intézőben
  F5 ................. a lista újraolvasása
  Ctrl+O ............. másik zenemappa
  F1 ................. ez a súgó
  Escape ............. keresés után vissza az összes számra; ha nincs keresés, bezárás

ÁTTŰNÉS
A számok között három másodperces áttűnés van: az előző elhalkul, közben a
következő feljön. Ha a hangkártyád nem engedélyez két egyidejű hangfolyamot,
áttűnés nem lesz, de a következő szám akkor is elindul.

ELALVÁS
A Ctrl+S egy listát nyit 5-től 60 percig. A megadott idő vége előtt tíz
másodperccel a zene lassan elhalkul, nem hirtelen vág el.
"""


def _mondd(main, szoveg):
    """BEMONDÁS – a KÖTELEZŐ sorrendben: ELŐBB a képernyőolvasó, és CSAK utána
    a némítás-vizsgálat meg a beépített hang. Fordítva képernyőolvasó-módban
    néma maradna, mert a Core ilyenkor szándékosan némítja a saját hangját."""
    if not (szoveg or "").strip():
        return
    try:
        from superdl import screenreader
        if screenreader.speak(szoveg):
            return
    except Exception:
        pass
    sv = getattr(main, "selfvoice", None)
    if sv and not getattr(sv, "muted", False):
        try:
            sv.speak(szoveg, force=True)
        except Exception:
            pass


class _NevAccessible(wx.Accessible):
    """A vezérlő akadálymentességi NEVÉT közvetlenül adja meg."""

    def __init__(self, name: str):
        super().__init__()
        self._name = name

    def GetName(self, childId):
        return (wx.ACC_OK, self._name)



class SorDialog(wx.Dialog):
    """Kijelölés a lejátszó vezérlése nélkül."""

    def __init__(self, parent, szamok, sorban):
        super().__init__(parent, title="Következő számok kiválasztása", size=(800, 520))
        self._parent = parent
        self._szamok = list(szamok)
        self._sor = {os.path.normcase(s.ut): s for s in sorban}
        self._poziciok = {os.path.normcase(s.ut): i for i, s in enumerate(self._szamok)}
        panel = wx.Panel(self)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(panel, label=(
            "Nyilak: böngészés. Szóköz: hozzáadás vagy levétel. "
            "A számok a bejelölés sorrendjében következnek.")), 0, wx.ALL, 8)
        lists = wx.BoxSizer(wx.HORIZONTAL)
        library, queue = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.VERTICAL)
        library.Add(wx.StaticText(panel, label="&Számok a zenemappában:"), 0, wx.ALL, 5)
        self.lista = wx.ListBox(panel, name="Választható számok")
        library.Add(self.lista, 1, wx.EXPAND | wx.ALL, 5)
        queue.Add(wx.StaticText(panel, label="&Lejátszási sorrend (Delete: levétel):"),
                  0, wx.ALL, 5)
        self.sorlista = wx.ListBox(panel, name="Következő számok lejátszási sorrendben")
        queue.Add(self.sorlista, 1, wx.EXPAND | wx.ALL, 5)
        lists.Add(library, 1, wx.EXPAND)
        lists.Add(queue, 1, wx.EXPAND)
        layout.Add(lists, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.apply = wx.Button(panel, wx.ID_OK, "Lejátszási sor &alkalmazása")
        self.apply.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(wx.ID_OK))
        self.save = wx.Button(panel, label="Lista &mentése névvel…")
        self.save.Bind(wx.EVT_BUTTON, lambda event: parent._sor_ment(self.szamai(), self))
        cancel = wx.Button(panel, wx.ID_CANCEL, "Még&se")
        cancel.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(wx.ID_CANCEL))
        for button in (self.apply, self.save, cancel):
            buttons.Add(button, 0, wx.RIGHT, 6)
        layout.Add(buttons, 0, wx.ALL, 8)
        panel.SetSizer(layout)
        self.Bind(wx.EVT_CHAR_HOOK, self._billentyu)
        self.lista.Set([self._sor_felirat(s) for s in self._szamok])
        if self._szamok:
            self.lista.SetSelection(0)
        self._frissit()
        (self.lista if self._szamok else self.sorlista).SetFocus()

    def _sor_felirat(self, szam):
        return ("bejelölve, " if os.path.normcase(szam.ut) in self._sor else "") + szam.felirat()

    def _frissit(self):
        index = self.sorlista.GetSelection()
        self.sorlista.Set([f"{i}. {s.felirat()}" for i, s in enumerate(self._sor.values(), 1)])
        if self._sor:
            self.sorlista.SetSelection(max(0, min(index, len(self._sor) - 1)))
        self.apply.Enable(bool(self._sor))
        self.save.Enable(bool(self._sor))

    def _valt(self, szam):
        key = os.path.normcase(szam.ut)
        if key in self._sor:
            del self._sor[key]
            action = "Levetted a sorból"
        else:
            self._sor[key] = szam
            action = f"Hozzáadva, {len(self._sor)}. a sorban"
        i = self._poziciok.get(key)
        if i is not None:
            selected = self.lista.GetSelection()
            self.lista.SetString(i, self._sor_felirat(szam))
            if selected != wx.NOT_FOUND:
                self.lista.SetSelection(selected)
        self._frissit()
        _mondd(self._parent.main, f"{action}: {szam.felirat()}.")

    def _billentyu(self, event):
        focus = wx.Window.FindFocus()
        key = event.GetKeyCode()
        if focus is self.lista and key == wx.WXK_SPACE:
            i = self.lista.GetSelection()
            if i != wx.NOT_FOUND:
                self._valt(self._szamok[i])
        elif focus is self.sorlista and key == wx.WXK_DELETE:
            i = self.sorlista.GetSelection()
            if i != wx.NOT_FOUND:
                self._valt(self.szamai()[i])
        else:
            event.Skip()

    def szamai(self):
        return list(self._sor.values())


class ZeneFrame(wx.Frame):

    def __init__(self, main):
        super().__init__(main, title="SuperDL – Zene", size=(880, 620))
        self.main = main
        self._closing = False
        self._osszes = []            # a zenemappa minden száma
        self._szamok = []            # AMI A LISTÁBAN LÁTSZIK (nézet szerint)
        self._index = -1
        self._szolo_szam = None
        self._lejatszas_folyamatban = False
        self._sorban = None
        self._mentett_lista = None
        self._sor_szerkesztes = False
        self._sor_varakozo_vege = False
        self._ismetles = False
        self._tovabb = True          # a szám végén menjen a következőre
        self._alvas_vege = 0.0       # időbélyeg; 0 = nincs elalvás
        self._hangero = KT.hangero_betolt()     # megmarad a következő indításra
        self._keresett = ""
        self._nyitando = ""
        self._szuro = ""             # a lista szűrője; üres = minden szám
        self._lista_ne_inditson = False
        self._kedvencek = KT.kedvencek_betolt()      # utak, sorrendben
        self._kedvenc_kulcsok = {u.lower() for u in self._kedvencek}
        self._kedvenc_nezet = False
        self._keveres = KT.keveres_betolt()
        self._kimenet = KT.kimenet_betolt()
        self._hangszin, self._hangszin_eros = KT.hangszin_betolt()
        self._zsak = []              # a keverés „zsákja": még nem jött sorra
        self._megall = threading.Event()
        self._accessibles = []
        self._lejatszo = None
        self._karaoke_szol = False       # az éppen szóló szám ének nélkül megy
        self._karaoke_ido = 0.0          # mikor váltott át MAGÁTÓL
        self._jelzo = JEL.Jelzo()
        self._karaoke_munka = KAR.Munkas(
            lambda ut, e: wx.CallAfter(self._karaoke_kesz, ut, e),
            lambda sz: wx.CallAfter(self._karaoke_hiba, sz),
            lambda ut, p: wx.CallAfter(self._karaoke_halad, ut, p))
        self._kviz = None

        self._build()
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)

        from .mediagombok import MediaGombok
        self._media = MediaGombok(
            self.GetHandle(), lambda g: wx.CallAfter(self._media_gomb, g))

        self._ora = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_ora, self._ora)
        self._ora.Start(1000)

        gyoker = KT.gyoker_betolt()
        if gyoker and KT.indulaskor_betolt():
            self._beolvas(gyoker, csendes_kezdet=True)
        elif gyoker:
            # a mappát NEM felejtjük el: Ctrl+O ott nyílik, és a helyi
            # menüből egy mozdulattal visszatölthető
            self._allapot("Üres lista – az előző mappát nem töltöttem be "
                          "(így állítottad be). Zenemappa: Ctrl+O, vagy a "
                          "helyi menüben: Az előző mappa betöltése.")
        else:
            self._allapot("Válassz egy zenemappát: Ctrl+O. Minden művelet "
                          "elérhető a helyi menüből is, Shift+F10.")

    # ---- felépítés ----------------------------------------------------

    def _build(self):
        p = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)

        self.cimke = wx.StaticText(
            p, label="&Számok (fel-le nyíl: váltás és lejátszás; "
                     "helyi menü: Shift+F10):")
        v.Add(self.cimke, 0, wx.LEFT | wx.TOP, 8)

        self.lista = wx.ListBox(p, style=wx.LB_SINGLE)
        self._lista_accessible = self._nev(self.lista, "Számok listája")
        self.lista.Bind(wx.EVT_LISTBOX, lambda e: self._kijelolt_indul())
        self.lista.Bind(wx.EVT_CONTEXT_MENU, self._helyi_menu)
        v.Add(self.lista, 1, wx.EXPAND | wx.ALL, 8)

        sor = wx.BoxSizer(wx.HORIZONTAL)
        b = wx.Button(p, label="Zene&mappa kiválasztása…  (Ctrl+O)")
        b.Bind(wx.EVT_BUTTON, lambda e: self._mappat_valaszt())
        sor.Add(b, 0, wx.RIGHT, 6)
        queue = wx.Button(p, label="K&övetkező számok kiválasztása…")
        queue.Bind(wx.EVT_BUTTON, lambda e: self._sor_kivalaszt())
        sor.Add(queue, 0, wx.RIGHT, 6)
        saved = wx.Button(p, label="Me&ntett listák…")
        saved.Bind(wx.EVT_BUTTON, lambda e: self._sor_megnyit())
        sor.Add(saved, 0, wx.RIGHT, 6)
        bm = wx.Button(p, label="Mű&veletek…  (Shift+F10)")
        bm.Bind(wx.EVT_BUTTON, lambda e: self._helyi_menu(None))
        sor.Add(bm, 0, wx.RIGHT, 6)
        bs = wx.Button(p, label="&Súgó (F1)")
        bs.Bind(wx.EVT_BUTTON, lambda e: self._sugo())
        sor.Add(bs, 0)
        v.Add(sor, 0, wx.LEFT | wx.BOTTOM, 8)

        p.SetSizer(v)
        self.CreateStatusBar()
        self.lista.SetFocus()

    def _nev(self, ctrl, nev):
        ctrl.SetName(nev)
        try:
            acc = _NevAccessible(nev)
            ctrl.SetAccessible(acc)
            self._accessibles.append(acc)
            return acc
        except Exception:
            return None

    def _allapot(self, szoveg, mondja=True):
        if self._closing:
            return
        try:
            self.SetStatusText(szoveg)
        except Exception:
            pass
        if mondja:
            _mondd(self.main, szoveg)

    # ---- helyi menü ------------------------------------------------------

    def _helyi_menu(self, e=None):
        """Minden művelet egy helyen, végignyilazhatóan.

        A gyorsbillentyűket nem kell fejből tudni: itt minden ott van, és a
        menüsor a képernyőolvasónak a gyorsbillentyűt is bemondja."""
        m = self._menu_epit()
        self.PopupMenu(m)
        m.Destroy()

    def _menu_epit(self):
        """A helyi menü FELÉPÍTÉSE, megnyitás nélkül.

        Külön áll a megnyitástól, hogy a ténylegesen létrejövő menüt lehessen
        vizsgálni – az ütköző Alt-betűket forrásból nézni félrevezet, mert egy
        ELÁGAZÁS két felirata sosem kerül egyszerre a menübe."""
        m = wx.Menu()

        def tetel(cimke, fv, kapcsolo=None):
            if kapcsolo is None:
                i = m.Append(wx.ID_ANY, cimke)
            else:
                i = m.AppendCheckItem(wx.ID_ANY, cimke)
                i.Check(bool(kapcsolo))
            self.Bind(wx.EVT_MENU, lambda _e: fv(), i)
            return i

        szol = self._lejatszo is not None and self._lejatszo.szol()
        szunetel = szol and self._lejatszo.szunetel()
        tetel("Folytatás\tSzóköz" if szunetel else "Szünet\tSzóköz",
              self._szunet)
        tetel("Előző szám\tFel nyíl", lambda: self._lep(-1))
        tetel("Következő szám\tLe nyíl", lambda: self._lep(1))
        tetel("Következő számok kiválasztása…\tCtrl+L", self._sor_kivalaszt)
        tetel("Mentett lejátszási listák…\tCtrl+Shift+L", self._sor_megnyit)
        if self._mentett_lista is not None:
            tetel("Kilépés a mentett listából\tCtrl+B", self._mentett_lista_bezar)
        if self._sorban is not None:
            tetel("Lejátszási sor törlése", self._sor_torol)
        m.AppendSeparator()
        tetel("Vissza 5 másodpercet\tBal nyíl", lambda: self._teker(-TEKERES_MP))
        tetel("Előre 5 másodpercet\tJobb nyíl", lambda: self._teker(TEKERES_MP))
        tetel("Hangerő fel\tCtrl+Fel", lambda: self._hangero_allit(HANGERO_LEPES))
        tetel("Hangerő le\tCtrl+Le", lambda: self._hangero_allit(-HANGERO_LEPES))
        m.AppendSeparator()
        tetel("&Ismétlés\tCtrl+R", self._ismetles_valt, self._ismetles)
        tetel("Ke&verés\tCtrl+K", self._keveres_valt, self._keveres)
        tetel("A szám végén menjen tovább\tCtrl+E", self._tovabb_valt,
              self._tovabb)
        tetel("Induláskor az előző mappa betöltése",
              self._indulas_valt, KT.indulaskor_betolt())
        if not self._szamok and KT.gyoker_betolt():
            tetel("Az előző mappa betöltése",
                  lambda: self._beolvas(KT.gyoker_betolt()))
        tetel(("Elalvás… (most: %d perc van hátra)" % self._alvas_hatra_perc())
              if self._alvas_vege else "Elalvás…\tCtrl+S", self._alvas_parbeszed)
        m.AppendSeparator()
        i = self.lista.GetSelection()
        kedvenc_e = (0 <= i < len(self._szamok)
                     and self._kedvenc_e(self._szamok[i]))
        tetel("Levétel a ke&dvencek közül\tCtrl+D" if kedvenc_e
              else "Felvétel a ke&dvencek közé\tCtrl+D", self._kedvenc_valt)
        if self._mentett_lista is None:
            tetel("A teljes lista\tCtrl+B" if self._kedvenc_nezet
                  else "Csak a kedvencek (%d szám)\tCtrl+B" % len(self._kedvencek),
                  self._kedvenc_nezet_valt)
        m.AppendSeparator()
        tetel("&Hangkimenet…\tCtrl+H", self._kimenet_valaszt)
        tetel("Hangs&zín… (most: %s)\tCtrl+Shift+H"
              % HSZ.mondat(self._hangszin, self._hangszin_eros).rstrip("."),
              self._hangszin_parbeszed)
        tetel("Karaoke, az énekes nélkül\tCtrl+Shift+K", self._karaoke_valt,
              self._karaoke_szol)
        tetel("Találd ki! zenekvíz…\tCtrl+J", self._kviz_indul)
        m.AppendSeparator()
        tetel("&Keresés a számok közt…\tCtrl+F", self._keres)
        tetel("Következő találat\tF3", self._kovetkezo_talalat)
        tetel("Ugrás &mappára…\tCtrl+G", self._ugras_mappara)
        tetel("Véletlen szám\tCtrl+T", self._veletlen)
        tetel("Hol tartunk?\tCtrl+I", self._hol_tartunk)
        m.AppendSeparator()
        tetel("A szám neve és útja a vágólapra\tCtrl+C", self._vagolapra)
        tetel("A szám mappája az Intézőben\tCtrl+Shift+M", self._intezoben)
        tetel("A lista újraolvasása\tF5", self._ujraolvas)
        tetel("Másik zenemappa…\tCtrl+O", self._mappat_valaszt)
        m.AppendSeparator()
        tetel("Súgó\tF1", self._sugo)
        return m

    # ---- a zenetár betöltése -------------------------------------------

    def _mappa_kerdez(self, ablak, cim, kezdo):
        # A BEÉPÍTETT választó: a Windowsé idegen bővítményeket tölt be, és
        # azok viszik magukkal az egész programot (Dr. Kiss István naplója).
        mappa = ""
        try:
            from superdl import fajlvalaszto
            mappa = fajlvalaszto.valassz_mappat(
                ablak, cim, kezdo,
                mondd=lambda s: _mondd(self.main, s)) or ""
        except Exception:
            with wx.DirDialog(ablak, cim) as d:
                mappa = d.GetPath() if d.ShowModal() == wx.ID_OK else ""
        return mappa

    def _mappat_valaszt(self):
        mappa = self._mappa_kerdez(self, "Zenemappa kiválasztása",
                                   KT.gyoker_betolt())
        if mappa:
            if self._mentett_lista is not None:
                self._kedvenc_nezet = False
                self._mentett_lista_bezar()
            KT.gyoker_ment(mappa)
            self._beolvas(mappa)

    def _ujraolvas(self):
        if self._mentett_lista is not None:
            self._nezet_frissit()
            return
        gyoker = KT.gyoker_betolt()
        if gyoker:
            self._beolvas(gyoker)
        else:
            self._allapot("Előbb válassz zenemappát: Ctrl+O.")

    def _beolvas(self, gyoker, csendes_kezdet=False):
        if not csendes_kezdet:
            self._allapot("Zenék keresése…")
        self._megall.clear()

        def munka():
            szamok, mappak = KT.beolvas(gyoker, self._megall)
            wx.CallAfter(self._betoltve, szamok, mappak)

        threading.Thread(target=munka, daemon=True).start()

    def _betoltve(self, szamok, mappak):
        if self._closing:
            return
        self._osszes = szamok
        if self._mentett_lista is not None:
            return
        self._nezet_frissit(mondja=False)
        if self._kedvenc_nezet:
            self._allapot(f"{mappak} mappa, {len(szamok)} szám beolvasva. "
                          f"A kedvencek listája látszik: "
                          f"{len(self._szamok)} szám.")
        elif szamok:
            self._allapot(f"{mappak} mappa, {len(szamok)} szám. "
                          f"A lejátszáshoz nyilazz, vagy nyomj Entert.")
        else:
            self._allapot("Ebben a mappában nincs lejátszható zene.")
        keres = getattr(self, "_nyitando", "")
        if keres:
            cel = os.path.normcase(os.path.abspath(keres))
            for i, szam in enumerate(self._szamok):
                if os.path.normcase(os.path.abspath(szam.ut)) == cel:
                    self._index = i
                    self.lista.SetSelection(i)
                    self.lista.SetFocus()
                    break
            self._nyitando = ""

    def open_file(self, ut: str):
        """Fájltársításból: a szám mappája betöltődik, a szám kijelölve."""
        if not ut:
            return
        self._nyitando = os.path.abspath(ut)
        mappa = ut if os.path.isdir(ut) else os.path.dirname(self._nyitando)
        self._beolvas(mappa)

    # ---- nézet: minden szám, vagy csak a kedvencek ----------------------

    def _kedvenc_e(self, szam) -> bool:
        return str(szam.ut).lower() in self._kedvenc_kulcsok

    def _sor(self, szam) -> str:
        """A lista egy sora.

        ⚠️ A „kedvenc" jelzés a sor ELEJÉN áll, nem a végén: a képernyőolvasó
        nyilazáskor a sor elejét mondja először, tehát így azonnal hallatszik,
        a teljes cím kivárása nélkül. Csillag helyett SZÓ, mert a csillagot
        minden olvasó máshogy (vagy sehogy) mondja ki."""
        elo = "kedvenc, " if self._kedvenc_e(szam) else ""
        if not os.path.exists(szam.ut):
            elo += "hiányzik, "
        return elo + szam.felirat()

    def _nezet_frissit(self, mondja=True):
        """A listadoboz újratöltése a jelenlegi nézet szerint.

        A ÉPPEN SZÓLÓ számot megkeressük az új listában, és ha benne van, a
        kijelölés meg a belső index rá áll – nézetváltáskor ne kezdjen el
        más számra hivatkozni a „Hol tartunk?" meg a továbblépés."""
        szolo = (self._szolo_szam.ut if self._szolo_szam is not None else
                 self._szamok[self._index].ut if 0 <= self._index < len(self._szamok)
                 else "")
        if self._mentett_lista is not None:
            nev, szamok = self._mentett_lista
            self._szamok = list(szamok)
            listanev = f"Mentett lista: {nev}. {len(szamok)} szám."
        elif self._kedvenc_nezet:
            terkep = {s.ut.lower(): s for s in self._osszes}
            self._szamok = [terkep.get(u.lower()) or KT.szam_utbol(u)
                            for u in self._kedvencek]
            listanev = "Kedvenc számok listája"
        else:
            self._szamok = list(self._osszes)
            listanev = "Számok listája"
        if self._szuro:
            minta = keres_minta(self._szuro)
            self._szamok = [s for s in self._szamok if szam_illeszik(s, minta)]
            listanev = f"Keresés: {self._szuro}. {len(self._szamok)} szám."
        self.lista.SetName(listanev)
        if self._lista_accessible is not None:
            self._lista_accessible._name = listanev
        try:
            if self._szuro:
                cimke = (f"&Keresés: {self._szuro.replace('&', '&&')} "
                         f"({len(self._szamok)} szám, Escape: az összes szám):")
            elif self._mentett_lista is not None:
                cimke = (f"&Mentett lista: {nev.replace('&', '&&')} "
                         "(Ctrl+B: kilépés):")
            elif self._kedvenc_nezet:
                cimke = ("&Kedvencek (Ctrl+B: vissza a teljes listára; "
                         "helyi menü: Shift+F10):")
            else:
                cimke = ("&Számok (fel-le nyíl: váltás és lejátszás; "
                         "helyi menü: Shift+F10):")
            self.cimke.SetLabel(cimke)
        except Exception:
            pass
        self._zsak = []
        self._index = -1
        for i, s in enumerate(self._szamok):
            if szolo and s.ut.lower() == szolo.lower():
                self._index = i
                break
        self._lista_ne_inditson = True
        try:
            self.lista.Set([self._sor(s) for s in self._szamok])
            if self._szamok:
                self.lista.SetSelection(0 if self._szuro else max(0, self._index))
        finally:
            self._lista_ne_inditson = False
        if mondja:
            if self._szuro:
                if self._szamok:
                    self._allapot(
                        f"{len(self._szamok)} szám, aminek a nevében benne van: "
                        f"{self._szuro}. Még nem indul. A nyilakkal választhatsz. "
                        "Escape: az összes szám.")
                else:
                    self._allapot(
                        f"Nincs találat erre: {self._szuro}. "
                        "Escape visszaadja az összes számot.")
            elif self._mentett_lista is not None:
                self._allapot(listanev)
            elif not self._szamok:
                self._allapot("A kedvencek listája üres. Jelölj ki számokat "
                              "a Ctrl+D-vel." if self._kedvenc_nezet
                              else "Nincs betöltve zene.")
            else:
                self._allapot(
                    f"A kedvencek listája: {len(self._szamok)} szám."
                    if self._kedvenc_nezet
                    else f"A teljes lista: {len(self._szamok)} szám.")

    def _kedvenc_nezet_valt(self):
        if not self._kedvenc_nezet and not self._kedvencek:
            self._allapot("Még nincs egyetlen kedvenced sem. A Ctrl+D-vel "
                          "veheted fel az éppen kijelölt számot.")
            return
        self._kedvenc_nezet = not self._kedvenc_nezet
        self._nezet_frissit()
        self.lista.SetFocus()

    def _kedvenc_valt(self):
        """Az ÉPPEN KIJELÖLT szám felvétele a kedvencek közé, vagy levétele."""
        i = self.lista.GetSelection()
        if not (0 <= i < len(self._szamok)):
            self._allapot("Nincs kiválasztott szám.")
            return
        szam = self._szamok[i]
        kulcs = szam.ut.lower()
        if kulcs in self._kedvenc_kulcsok:
            self._kedvenc_kulcsok.discard(kulcs)
            self._kedvencek = [u for u in self._kedvencek
                               if u.lower() != kulcs]
            uzenet = f"Levéve a kedvencek közül: {szam.felirat()}."
        else:
            self._kedvenc_kulcsok.add(kulcs)
            self._kedvencek.append(szam.ut)
            uzenet = f"Kedvenc: {szam.felirat()}."
        KT.kedvencek_ment(self._kedvencek)
        if self._kedvenc_nezet and self._mentett_lista is None:
            # a levett szám kiesik a listából – a kijelölés maradjon a helyén
            self._nezet_frissit(mondja=False)
            self.lista.SetSelection(min(i, len(self._szamok) - 1)
                                    if self._szamok else wx.NOT_FOUND)
        else:
            self.lista.SetString(i, self._sor(szam))
            self.lista.SetSelection(i)
        self._allapot(uzenet)

    # ---- induló mappa ----------------------------------------------------

    def _indulas_valt(self):
        be = not KT.indulaskor_betolt()
        KT.indulaskor_betolt_ment(be)
        self._allapot(
            "Induláskor az előző zenemappa betöltődik." if be else
            "Induláskor üres lista – a zenemappát te választod ki. "
            "Az előzőt a helyi menüből egy mozdulattal visszatöltheted.")

    # ---- keverés ---------------------------------------------------------

    def _keveres_valt(self):
        self._keveres = not self._keveres
        self._zsak = []
        KT.keveres_ment(self._keveres)
        self._allapot(
            "Keverés bekapcsolva. A szám végén véletlen szám következik; a "
            "nyilak továbbra is a lista szerint lépnek."
            if self._keveres else "Keverés kikapcsolva.")

    def _zsakbol(self) -> int:
        """A következő szám keveréskor.

        ⚠️ Nem sima `random`: az végtelenszer ismételhetné ugyanazt, és
        hagyhatna ki számot egy egész estén át. A zsákból húzunk, és csak
        akkor töltjük újra, ha kiürült – így minden szám egyszer sorra kerül,
        mielőtt bármi megismétlődne."""
        n = len(self._szamok)
        if n <= 1:
            return 0 if n else -1
        if not self._zsak:
            self._zsak = [i for i in range(n) if i != self._index]
            random.shuffle(self._zsak)
        return self._zsak.pop()


    def _sor_kivalaszt(self):
        szamok = self._osszes or self._szamok
        if not szamok and not self._sorban:
            self._allapot("Előbb válassz zenemappát, vagy nyiss meg egy mentett listát.")
            return
        self._sor_szerkesztes = True
        self._sor_varakozo_vege = False
        try:
            with SorDialog(self, szamok, self._sorban or ()) as dialog:
                uj_sor = dialog.szamai() if dialog.ShowModal() == wx.ID_OK else None
        finally:
            self._sor_szerkesztes = False
        if uj_sor is not None:
            self._sor_alkalmaz(uj_sor)
        elif self._sor_varakozo_vege:
            self._szam_vege()

    def _sor_ment(self, szamok, parent):
        try:
            listak = KT.listak_betolt()
            with wx.TextEntryDialog(parent, "A válogatás neve:", "Lejátszási lista mentése") as dialog:
                if dialog.ShowModal() != wx.ID_OK:
                    return
                nev = dialog.GetValue().strip()
            if not nev:
                wx.MessageBox("Adj nevet a listának.", "Lejátszási lista",
                              wx.OK | wx.ICON_INFORMATION, parent)
                return
            regi = next((key for key in listak if key.casefold() == nev.casefold()), None)
            if regi is not None and wx.MessageBox(
                    f"Lecseréled a mentett listát? {regi}", "Lejátszási lista mentése",
                    wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, parent) != wx.YES:
                return
            listak[regi or nev] = [os.path.abspath(s.ut) for s in szamok]
            KT.listak_ment(listak)
        except (OSError, ValueError) as error:
            wx.MessageBox(f"A lista mentése nem sikerült. {error}", "Lejátszási lista",
                          wx.OK | wx.ICON_ERROR, parent)
            return
        self._allapot(f"Lista mentve: {regi or nev}, {len(szamok)} szám.")

    def _sor_megnyit(self):
        try:
            listak = KT.listak_betolt()
        except (OSError, ValueError) as error:
            wx.MessageBox(f"A mentett listák nem olvashatók. {error}", "Mentett listák",
                          wx.OK | wx.ICON_ERROR, self)
            return
        if not listak:
            self._allapot("Még nincs mentett lejátszási lista.")
            return
        nevek = sorted(listak, key=str.casefold)
        with wx.SingleChoiceDialog(self, "Melyik mentett lejátszási listát nyissuk meg?",
                                   "Mentett listák megnyitása", nevek) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            nev = dialog.GetStringSelection()
        self._sorban = None
        self._mentett_lista = (nev, [KT.szam_utbol(ut) for ut in listak[nev]])
        self._nezet_frissit(mondja=False)
        self._index = -1
        self.lista.SetFocus()
        self._mentett_lista_tovabb(elo=f"Mentett lista: {nev}. ", indulas=True)

    def _mentett_lista_bezar(self):
        self._mentett_lista = None
        self._nezet_frissit()
        self.lista.SetFocus()

    def _mentett_lista_tovabb(self, elo="", *, indulas=False):
        kezdet = self._index + 1
        for i in range(kezdet, len(self._szamok)):
            szam = self._szamok[i]
            if os.path.isfile(szam.ut):
                if i > kezdet:
                    elo += f"{i - kezdet} hiányzó fájl kihagyva. "
                self._lejatszik(szam, i, False, elo)
                return
        if indulas:
            if self._lejatszo is not None:
                self._lejatszo.leallit()
            self._lejatszas_folyamatban = False
            self._szolo_szam = None
            self._allapot(elo + "A listában nincs elérhető zenefájl.")
        else:
            if kezdet < len(self._szamok):
                elo += f"{len(self._szamok) - kezdet} hiányzó fájl kihagyva. "
            self._allapot(elo + "A mentett lista véget ért.")

    def _sor_alkalmaz(self, szamok):
        if self._mentett_lista is not None:
            self._mentett_lista_bezar()
        self._sorban = deque(szamok)
        if self._lejatszas_folyamatban:
            self._allapot(f"Lejátszási sor beállítva. {len(self._sorban)} szám várakozik.")
        else:
            self._sor_leptet()

    def _sor_torol(self):
        self._sorban = None
        self._allapot("A lejátszási sor törölve. Visszatérés a zenemappa lejátszásához.")

    def _sor_leptet(self):
        kihagyott = 0
        while self._sorban:
            szam = self._sorban.popleft()
            if not os.path.isfile(szam.ut):
                kihagyott += 1
                continue
            index = next((i for i, s in enumerate(self._szamok)
                          if os.path.normcase(s.ut) == os.path.normcase(szam.ut)), -1)
            elo = f"{kihagyott} hiányzó fájl kihagyva. " if kihagyott else ""
            self._lejatszik(szam, index, False, elo)
            return
        self._sorban = None
        elo = f"{kihagyott} hiányzó fájl kihagyva. " if kihagyott else ""
        self._allapot(elo + "A lejátszási sor véget ért.")

    # ---- lejátszás ------------------------------------------------------

    def _motor(self):
        if self._lejatszo is None:
            from .keverolejatszo import KeveroLejatszo
            self._lejatszo = KeveroLejatszo(
                on_vege=lambda: self._lejatszo_kesobb(self._szam_vege),
                on_attunes_ido=lambda: self._lejatszo_kesobb(self._attunes_ideje),
                on_hiba=lambda s: self._lejatszo_kesobb(self._hiba, s),
                on_kimenet=lambda r, u: wx.CallAfter(self._kimenet_valtott,
                                                     r, u))
            self._lejatszo.fo_hangero = self._hangero
            if self._kimenet:
                self._lejatszo.kimenet_allit(self._kimenet)
            # ⚠️ A HANGSZÍNT ITT KELL BEÁLLÍTANI, a lejátszó létrejöttekor:
            # ha csak a párbeszédben állítanánk, a program indítása utáni
            # ELSŐ szám még a szűretlen hangon szólna, és a felhasználó azt
            # hinné, a beállítása elveszett.
            if HSZ.szuro(self._hangszin, self._hangszin_eros):
                self._lejatszo.hangszin_allit(
                    HSZ.szuro(self._hangszin, self._hangszin_eros))
        return self._lejatszo

    def _lejatszo_kesobb(self, callback, *args):
        motor = self._lejatszo
        if motor is None:
            return
        generation = motor.nemzedek

        def run():
            if self._lejatszo is motor and motor.nemzedek == generation:
                callback(*args)

        wx.CallAfter(run)

    # ---- hangszín --------------------------------------------------------

    def _hangszin_alkalmaz(self, profil, erosseg, mentsd=True):
        """A hangszín beállítása a lejátszón (ha van), és megjegyzése.

        ⚠️ A lejátszót NEM hozzuk létre emiatt: aki még el sem indított
        semmit, attól egy hangszín-választás ne indítson hangmotort."""
        self._hangszin = profil
        self._hangszin_eros = int(erosseg)
        if mentsd:
            KT.hangszin_ment(self._hangszin, self._hangszin_eros)
        if self._lejatszo is not None:
            try:
                self._lejatszo.hangszin_allit(
                    HSZ.szuro(self._hangszin, self._hangszin_eros))
            except Exception:
                pass

    def _hangszin_parbeszed(self):
        """Ctrl+Shift+H – nyilazható hangszínlista és EGY csúszka.

        ⚠️ A forma Stolmár Barbival egyeztetve. A párbeszéd ÉLŐBEN állít:
        vakon a hangszínt csak hallás alapján lehet megválasztani."""
        from .hangszinwin import HangszinParbeszed
        kezdo = (self._hangszin, self._hangszin_eros)
        d = HangszinParbeszed(
            self, self._hangszin, self._hangszin_eros,
            alkalmaz=lambda pr, er: self._hangszin_alkalmaz(pr, er,
                                                            mentsd=False),
            mond=lambda sz: self._allapot(sz))
        try:
            rc = d.ShowModal()
            pr, er = (d.profil(), d.erosseg()) if rc == wx.ID_OK else kezdo
        finally:
            d.Destroy()
        self._hangszin_alkalmaz(pr, er)      # ez ment is
        self._allapot("Hangszín: " + HSZ.mondat(pr, er)
                      + ("" if self._lejatszo is not None and
                         self._lejatszo.szol()
                         else " A következő számtól hallik."))

    # ---- hangkimenet -----------------------------------------------------

    def _kimenet_valaszt(self):
        """Melyik eszközön szóljon a zene? (Stolmár Barbi kérése.)"""
        try:
            from superdl import audioengine as AE
            eszkozok = AE.eszkozok()
        except Exception as ex:
            self._allapot(f"A hangkimenetek nem kérdezhetők le. {ex}")
            return
        if len(eszkozok) <= 1:
            self._allapot("Ezen a gépen csak a rendszer alapértelmezett "
                          "kimenete érhető el.")
            return
        nevek = [n for _a, n in eszkozok]
        d = wx.SingleChoiceDialog(self, "Melyik hangkimeneten szóljon a zene?",
                                  "Hangkimenet", nevek)
        try:
            jelenlegi = [a for a, _n in eszkozok]
            if self._kimenet in jelenlegi:
                d.SetSelection(jelenlegi.index(self._kimenet))
            if d.ShowModal() != wx.ID_OK:
                return
            i = d.GetSelection()
        finally:
            d.Destroy()
        self._kimenet = eszkozok[i][0]
        KT.kimenet_ment(self._kimenet)
        if self._lejatszo is not None:
            self._lejatszo.kimenet_allit(self._kimenet)
        self._allapot(f"Hangkimenet: {nevek[i]}."
                      + ("" if self._kimenet else
                         " A zene mostantól követi a rendszert."))

    def _kimenet_valtott(self, regi, uj):
        """A LEJÁTSZÓ váltott magától (bluetooth füles, vagy eltűnt eszköz).

        ⚠️ Vakon a néma átváltás zavaró: ha a zene egyszer csak a másik fülön
        szól, tudni kell, miért."""
        if self._closing:
            return
        try:
            from superdl.audioengine import eszkoz_nev
        except Exception:
            eszkoz_nev = lambda x: x          # noqa: E731
        if uj:
            self._allapot(f"A zene átváltott erre: {eszkoz_nev(uj)}.")
        else:
            self._allapot(
                f"A választott hangkimenet ({eszkoz_nev(regi)}) most nem "
                f"érhető el, a zene a rendszer alapértelmezettjén szól.")

    def _kijelolt_indul(self):
        if self._lista_ne_inditson:
            return
        i = self.lista.GetSelection()
        if 0 <= i < len(self._szamok) and i != self._index:
            self._indit(i)

    def _indit(self, i, attunessel=False):
        if not (0 <= i < len(self._szamok)):
            return
        szam = self._szamok[i]
        if self._mentett_lista is not None and not os.path.isfile(szam.ut):
            self._allapot("Hiányzik a fájl: " + szam.felirat())
            return
        self._lejatszik(szam, i, attunessel)

    def _lejatszik(self, szam, index, attunessel, elo=""):
        # ugyanannak a számnak az ISMÉTLÉSE karaokéban marad, új szám nem
        elozo = self._szolo_szam
        kar = (KAR.kesz(szam.ut) if self._karaoke_szol and elozo is not None
               and elozo.ut == szam.ut else None)
        self._karaoke_szol = kar is not None
        ut = kar["kiseret"] if kar else szam.ut
        self._index = index
        self._szolo_szam = szam
        self._lejatszas_folyamatban = True
        if index >= 0 and self.lista.GetSelection() != index:
            self.lista.SetSelection(index)
        h = KT.hossz(szam.ut)
        m = self._motor()
        if attunessel:
            m.attunes_ra(ut, h)
        else:
            m.jatszik(ut, h)
        self._media.allapot(True, szam.felirat())
        self._allapot(elo + self._sor(szam))

    def _lep(self, irany):
        if not self._szamok:
            self._allapot("Nincs betöltve zene.")
            return
        if self._mentett_lista is not None:
            self._indit(self.lista.GetSelection() + irany)
            return
        alap = self._index if self._index >= 0 else self.lista.GetSelection()
        self._indit((max(0, alap) + irany) % len(self._szamok))

    def _kovetkezo_index(self):
        """A szám végén KÖVETKEZŐ szám. Keveréskor a zsákból, különben sorban.

        A fel-le nyíl NEM ezt használja: navigálni kiszámíthatóan kell
        lehessen, akkor is, ha a keverés be van kapcsolva."""
        if not self._szamok:
            return -1
        if self._keveres:
            return self._zsakbol()
        return (self._index + 1) % len(self._szamok)

    def _attunes_ideje(self):
        """Három másodperccel a vége előtt: jöhet a következő."""
        if (self._closing or self._sor_szerkesztes or self._sorban is not None
                or self._mentett_lista is not None
                or self._ismetles or not self._tovabb):
            return
        k = self._kovetkezo_index()
        if k >= 0:
            self._indit(k, attunessel=True)

    def _szam_vege(self):
        """A szám a végére ért ÁTTŰNÉS NÉLKÜL (nincs hossz, vagy nem ment)."""
        if self._closing:
            return
        self._lejatszas_folyamatban = False
        if self._sor_szerkesztes:
            self._sor_varakozo_vege = True
            return
        if self._sorban is not None:
            self._sor_leptet()
            return
        if self._mentett_lista is not None:
            self._mentett_lista_tovabb()
            return
        if self._ismetles:
            self._indit(self._index)
            return
        if not self._tovabb:
            self._allapot("A szám véget ért.")
            return
        k = self._kovetkezo_index()
        if k >= 0:
            self._indit(k)

    def _hiba(self, szoveg):
        if self._closing:
            return
        self._lejatszas_folyamatban = False
        folytatas = " A sor a Szóközzel folytatható." if self._sorban else ""
        self._allapot(f"Ez a szám nem játszható le. {szoveg}{folytatas}")

    # ---- billentyűk ------------------------------------------------------

    def _on_key(self, e):
        if self._sor_szerkesztes:
            e.Skip()
            return
        kod, ctrl, shift = e.GetKeyCode(), e.ControlDown(), e.ShiftDown()
        if ctrl and kod in (ord("L"), ord("l")):
            if shift:
                self._sor_megnyit()
            else:
                self._sor_kivalaszt()
            return
        if kod == wx.WXK_ESCAPE:
            if self._szuro:
                self._szuro = ""
                self._lista_ne_inditson = True
                self._nezet_frissit()
                self._lista_ne_inditson = False
                self.lista.SetFocus()
                return
            self.Close()
            return
        if kod == wx.WXK_F1:
            self._sugo()
            return
        if kod == wx.WXK_F3:
            self._kovetkezo_talalat()
            return
        if kod == wx.WXK_F5:
            self._ujraolvas()
            return
        if kod == wx.WXK_WINDOWS_MENU or (shift and kod == wx.WXK_F10):
            self._helyi_menu()
            return
        if ctrl and kod == wx.WXK_UP:
            self._hangero_allit(HANGERO_LEPES)
            return
        if ctrl and kod == wx.WXK_DOWN:
            self._hangero_allit(-HANGERO_LEPES)
            return
        if ctrl and shift and kod in (ord("M"), ord("m")):
            self._intezoben()
            return
        if ctrl and kod in (ord("O"), ord("o")):
            self._mappat_valaszt()
            return
        if ctrl and kod in (ord("R"), ord("r")):
            self._ismetles_valt()
            return
        if ctrl and kod in (ord("D"), ord("d")):
            self._kedvenc_valt()
            return
        if ctrl and kod in (ord("B"), ord("b")):
            if self._mentett_lista is not None:
                self._mentett_lista_bezar()
            else:
                self._kedvenc_nezet_valt()
            return
        # ⚠️ a Shiftes ág ELŐBB, különben a keverés elnyeli
        if ctrl and shift and kod in (ord("K"), ord("k")):
            self._karaoke_valt()
            return
        if ctrl and kod in (ord("J"), ord("j")):
            self._kviz_indul()
            return
        if ctrl and kod in (ord("K"), ord("k")):
            self._keveres_valt()
            return
        if ctrl and shift and kod in (ord("H"), ord("h")):
            self._hangszin_parbeszed()
            return
        if ctrl and kod in (ord("H"), ord("h")):
            self._kimenet_valaszt()
            return
        if ctrl and kod in (ord("E"), ord("e")):
            self._tovabb_valt()
            return
        if ctrl and kod in (ord("S"), ord("s")):
            self._alvas_parbeszed()
            return
        if ctrl and kod in (ord("I"), ord("i")):
            self._hol_tartunk()
            return
        if ctrl and kod in (ord("F"), ord("f")):
            self._keres()
            return
        if ctrl and kod in (ord("G"), ord("g")):
            self._ugras_mappara()
            return
        if ctrl and kod in (ord("T"), ord("t")):
            self._veletlen()
            return
        if ctrl and kod in (ord("C"), ord("c")):
            self._vagolapra()
            return
        if kod == wx.WXK_SPACE and not isinstance(wx.Window.FindFocus(), wx.Button):
            self._szunet()
            return
        if kod == wx.WXK_LEFT:
            self._teker(-TEKERES_MP)
            return
        if kod == wx.WXK_RIGHT:
            self._teker(TEKERES_MP)
            return
        e.Skip()

    # ---- műveletek -------------------------------------------------------

    def _szunet(self):
        if self._lejatszo is None or not self._lejatszo.szol():
            if self._sorban:
                self._sor_leptet()
                return
            i = self.lista.GetSelection()
            if 0 <= i < len(self._szamok):
                self._indit(i)
            return
        self._allapot("Szünet." if self._lejatszo.szunet_valt()
                      else "Folytatás.")
        self._media_frissit()

    # ---- headset és médiabillentyűk --------------------------------------

    def _tenyleg_szol(self) -> bool:
        return (self._lejatszo is not None and self._lejatszo.szol()
                and not self._lejatszo.szunetel())

    def _media_frissit(self):
        if self._kviz is not None:       # a címet nem áruljuk el a headsetnek
            self._media.allapot(True, "Találd ki!")
            return
        self._media.allapot(self._tenyleg_szol(),
                            self._szolo_szam.felirat()
                            if self._szolo_szam is not None else "")

    def _media_gomb(self, gomb):
        """Gombnyomás a headseten. Akkor is jön, ha más ablak van elöl."""
        if self._closing:
            return
        if self._kviz is not None:
            self._kviz.gomb(gomb)
            return
        szol = self._tenyleg_szol()
        if gomb in ("szunet", "stop"):
            if szol:
                self._szunet()
        elif gomb == "lejatszas":
            if not szol:
                self._szunet()
                if self._lejatszo is None and self._szamok:
                    self._indit(0)       # még semmi nem volt kijelölve
        elif self._sor_szerkesztes:
            return                       # válogatás közben nem váltunk számot
        elif gomb == "kovetkezo":
            if self._sorban:
                self._sor_leptet()
            elif self._keveres and self._mentett_lista is None:
                self._indit(self._kovetkezo_index())
            else:
                self._lep(1)
        elif gomb == "elozo":
            self._lep(-1)

    # ---- karaoke -----------------------------------------------------------

    def _karaoke_valt(self):
        """Ctrl+Shift+K: az énekes ki, és ugyanezzel vissza."""
        s = self._szolo_szam
        if s is None or self._lejatszo is None or not self._lejatszo.szol():
            self._allapot("Előbb indíts el egy számot, abból lesz karaoke.")
            return
        if self._karaoke_szol:
            # aki türelmetlenül nyomkodta, az ne kapcsolja ki rögtön azt,
            # ami épp most lett kész
            if time.monotonic() - self._karaoke_ido < 2.0:
                return
            if self._lejatszo.csere(s.ut):
                self._karaoke_szol = False
                self._allapot("Az énekes visszajött.")
            else:
                self._allapot("Áttűnés közben nem megy, próbáld újra.")
            return
        kesz = KAR.kesz(s.ut)
        if kesz:
            self._karaoke_be(kesz)
            return
        m = self._karaoke_munka
        if m.ut:
            mi = ("Még tart a letöltés" if m.letolt else
                  "Már készül" if m.ut == s.ut else
                  "Most egy másik számból készül karaoke")
            self._jelez("dolgozik")
            self._allapot(f"{mi}, {m.szazalek} százalék.")
            return
        if not KAR.telepitve():
            d = wx.MessageDialog(
                self, "A karaokéhoz egyszer le kell tölteni egy mesterséges "
                f"intelligenciát, körülbelül {KAR.letoltes_mega()} megabájt. "
                "Utána internet nélkül, a gépeden dolgozik, a zenéd nem megy "
                "fel sehová. Letöltöd most?", "Karaoke",
                wx.YES_NO | wx.ICON_QUESTION)
            try:
                if d.ShowModal() != wx.ID_YES:
                    return
            finally:
                d.Destroy()
            self._allapot("Letöltöm, aztán rögtön készül a karaoke. "
                          "A zene közben szól tovább.")
        else:
            self._allapot("Készül a karaoke. A zene közben szól tovább.")
        self._jelez("elkuldve")
        m.indit(s.ut, KT.hossz(s.ut))

    def _jelez(self, jel):
        self._jelzo.szol(jel, self._kimenet, self._hangero)

    def _karaoke_hiba(self, szoveg):
        if self._closing:
            return
        if self._kviz is None:
            self._jelez("hiba")
        self._allapot(szoveg)

    def _karaoke_be(self, kesz, elo=""):
        if not self._lejatszo.csere(kesz["kiseret"]):
            self._allapot("A karaoke kész. Áttűnés közben nem tudok váltani, "
                          "nyomd meg újra: Ctrl+Shift+K.")
            return
        self._karaoke_szol = True
        self._allapot(elo + ("Karaoke! Énekelj te!" if kesz["van_enek"] else
                             "Karaoke, de ebben a számban nem találtam éneket."))

    def _karaoke_kesz(self, ut, kesz):
        if self._closing or not kesz or self._kviz is not None:
            return
        self._jelez("kesz")
        self._karaoke_ido = time.monotonic()
        s = self._szolo_szam
        if (s is not None and s.ut == ut and not self._karaoke_szol
                and self._lejatszo is not None and self._lejatszo.szol()):
            self._karaoke_be(kesz)
        else:
            self._allapot("Elkészült a karaoke: " + KT.szam_utbol(ut).cim
                          + ". Indítsd el a számot, és Ctrl+Shift+K.")

    def _karaoke_halad(self, ut, szazalek):
        if self._closing or self._kviz is not None:
            return
        if szazalek:
            self._allapot(f"{szazalek} százalék.")
        else:
            self._allapot("A letöltés kész, készül a karaoke.")

    # ---- Találd ki! ---------------------------------------------------------

    def _kviz_indul(self):
        """Ctrl+J: zenekvíz a kvízmappából, vagy ha az nincs, a listából."""
        from . import kviz as KV
        if self._kviz is not None:
            return
        lista = list(self._szamok)

        def forras():                        # ⚠️ háttérszálon fut
            mappa, honnan = KT.kviz_mappa_betolt(), ""
            if mappa and os.path.isdir(mappa):
                szamok = KT.beolvas(mappa, self._megall)[0]
                honnan = f"Kvízmappa: {os.path.basename(mappa) or mappa}."
            else:
                szamok = lista
                if mappa:
                    honnan = ("A kvízmappa most nem érhető el, a lejátszó "
                              "listájából kérdezek.")
            if len(szamok) < 500:
                szamok = [s for s in szamok if os.path.isfile(s.ut)]
            return szamok, KAR.enekesek(szamok), honnan

        def valaszt(ablak):
            mappa = self._mappa_kerdez(ablak, "Kvízmappa kiválasztása",
                                       KT.kviz_mappa_betolt()
                                       or KT.gyoker_betolt())
            if mappa:
                KT.kviz_mappa_ment(mappa)
            return bool(mappa)

        def listara():
            volt = bool(KT.kviz_mappa_betolt())
            KT.kviz_mappa_ment("")
            return volt

        szolt = self._tenyleg_szol()
        if szolt:
            self._lejatszo.szunet_valt()

        def beallit(p):
            if self._kimenet:
                p.set_device(self._kimenet)
            p.set_audio_filter(HSZ.szuro(self._hangszin, self._hangszin_eros))

        self._kviz = d = KV.KvizAblak(
            self, forras, valaszt, listara,
            lambda sz: _mondd(self.main, sz), KT.hossz, self._hangero, beallit)
        self._media_frissit()
        try:
            d.ShowModal()
        finally:
            self._kviz = None
            d.lezar()
            d.Destroy()
            del d
            # a halott ablakot a FŐ szálon takarítsuk el, ne egy hangszálon
            wx.CallAfter(gc.collect)
        if self._closing:
            return
        if szolt and self._lejatszo.szol() and self._lejatszo.szunetel():
            self._lejatszo.szunet_valt()
        self._media_frissit()

    def _teker(self, delta):
        if self._lejatszo is None or not self._lejatszo.szol():
            return
        self._lejatszo.teker(delta)
        self._allapot(KT.ido_szoveg(self._lejatszo.pozicio()))

    def _hangero_allit(self, delta):
        self._hangero = max(0.0, min(1.0, self._hangero + delta))
        if self._lejatszo is not None:
            self._lejatszo.fo_hangero_allit(self._hangero)
        KT.hangero_ment(self._hangero)      # megmarad a következő indításra
        self._allapot("Hangerő %d százalék." % round(self._hangero * 100))

    def _ismetles_valt(self):
        self._ismetles = not self._ismetles
        self._allapot("Ismétlés bekapcsolva." if self._ismetles
                      else "Ismétlés kikapcsolva.")

    def _tovabb_valt(self):
        self._tovabb = not self._tovabb
        self._allapot("A szám végén megy a következőre." if self._tovabb
                      else "A szám végén megáll.")

    def _keres(self):
        d = wx.TextEntryDialog(
            self, "Mit keresel a számok nevében? Csak ezek maradnak a listában.",
            "Keresés", self._szuro)
        try:
            if d.ShowModal() != wx.ID_OK:
                return
            szo = d.GetValue().strip()
        finally:
            d.Destroy()
        if not szo:
            if self._szuro:
                self._szuro = ""
                self._nezet_frissit()
                self.lista.SetFocus()
            return
        self._szuro = szo
        self._nezet_frissit()
        self.lista.SetFocus()

    def _kovetkezo_talalat(self):
        if not self._szuro:
            self._keres()
            return
        self._talalat_keres(self.lista.GetSelection() + 1)

    def _talalat_keres(self, tol, elsotol=False):
        """A keresés KÖRBEFORDUL, és megmondja, hányadik találat.

        A találat csak kijelölődik. A lejátszás a nyílra vagy az Enterre marad."""
        minta = keres_minta(self._szuro)
        n = len(self._szamok)
        if not n:
            self._allapot("Nincs betöltve zene.")
            return
        kezdet = 0 if elsotol else max(0, tol)
        for eltolas in range(n):
            i = (kezdet + eltolas) % n
            if minta in keres_minta(self._szamok[i].cim):
                self._lista_ne_inditson = True
                try:
                    self.lista.SetSelection(i)
                finally:
                    self._lista_ne_inditson = False
                self.lista.SetFocus()
                self._allapot(
                    f"{i + 1}. a {n} találatból: {self._szamok[i].felirat()}. "
                    "Nem indul el.")
                return
        self._allapot(f"Nincs találat erre: {self._szuro}.")

    def _ugras_mappara(self):
        mappak = []
        for s in self._szamok:
            if not mappak or mappak[-1] != s.mappa:
                if s.mappa not in mappak:
                    mappak.append(s.mappa)
        if not mappak:
            self._allapot("Nincs betöltve zene.")
            return
        nevek = [m or "(a gyökérmappában)" for m in mappak]
        d = wx.SingleChoiceDialog(self, "Melyik mappára ugorjunk?",
                                  "Ugrás mappára", nevek)
        try:
            if d.ShowModal() != wx.ID_OK:
                return
            cel = mappak[d.GetSelection()]
        finally:
            d.Destroy()
        for i, s in enumerate(self._szamok):
            if s.mappa == cel:
                self._indit(i)
                self.lista.SetFocus()
                return

    def _veletlen(self):
        if not self._szamok:
            self._allapot("Nincs betöltve zene.")
            return
        if len(self._szamok) == 1:
            self._indit(0)
            return
        i = self._index
        while i == self._index:
            i = random.randrange(len(self._szamok))
        self._indit(i)
        self.lista.SetFocus()

    def _vagolapra(self):
        i = self.lista.GetSelection()
        s = self._szolo_szam or (self._szamok[i] if 0 <= i < len(self._szamok) else None)
        if s is None:
            self._allapot("Nincs kiválasztott szám.")
            return
        if wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(
                    f"{s.felirat()}\n{s.ut}"))
            finally:
                wx.TheClipboard.Close()
            self._allapot("A szám neve és útja a vágólapon.")
        else:
            self._allapot("A vágólap most nem érhető el.")

    def _intezoben(self):
        i = self.lista.GetSelection()
        s = self._szolo_szam or (self._szamok[i] if 0 <= i < len(self._szamok) else None)
        if s is None:
            self._allapot("Nincs kiválasztott szám.")
            return
        ut = s.ut
        try:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(ut)])
            self._allapot("A mappa megnyílt az Intézőben.")
        except Exception as ex:
            self._allapot(f"A mappát nem sikerült megnyitni. {ex}")

    def _hol_tartunk(self):
        if not self._szamok and self._szolo_szam is None:
            self._allapot("Nincs betöltve zene.")
            return
        reszek = []
        if 0 <= self._index < len(self._szamok):
            s = self._szamok[self._index]
            reszek.append(f"{self._index + 1}. a {len(self._szamok)}-ból: "
                          f"{s.felirat()}")
        elif self._szolo_szam is not None:
            reszek.append(self._szolo_szam.felirat())
        if self._sorban is not None:
            reszek.append(f"{len(self._sorban)} szám vár a lejátszási sorban")
        if self._lejatszo is not None and self._lejatszo.szol():
            h = self._lejatszo.hossz()
            p = KT.ido_szoveg(self._lejatszo.pozicio())
            reszek.append(p + (f", ebből {KT.ido_szoveg(h)}" if h else ""))
            if self._lejatszo.szunetel():
                reszek.append("szünetel")
        reszek.append("hangerő %d százalék" % round(self._hangero * 100))
        if self._mentett_lista is not None:
            reszek.append(f"Mentett lista: {self._mentett_lista[0]}, mentett sorrendben, "
                          "az utolsó szám után megáll")
        else:
            reszek.append("ismétlés be" if self._ismetles else "ismétlés ki")
            reszek.append("keverés be" if self._keveres else "keverés ki")
            reszek.append("a végén tovább" if self._tovabb else "a végén megáll")
            reszek.append("a kedvencek listája" if self._kedvenc_nezet
                          else "a teljes lista, %d kedvenccel" % len(self._kedvencek))
        if self._kimenet:
            try:
                from superdl.audioengine import eszkoz_nev
                reszek.append("hangkimenet: " + eszkoz_nev(self._kimenet))
            except Exception:
                pass
        # ⚠️ Csak akkor mondjuk, ha tényleg szűrünk: az „eredeti hang" minden
        # egyes Ctrl+I-nél fölösleges zaj lenne.
        if HSZ.szuro(self._hangszin, self._hangszin_eros):
            reszek.append("hangszín: "
                          + HSZ.mondat(self._hangszin,
                                       self._hangszin_eros).rstrip("."))
        if self._karaoke_szol:
            reszek.append("karaoke, az énekes nélkül")
        if self._alvas_vege:
            hatra = max(0, self._alvas_vege - time.time())
            reszek.append(f"elalvásig {KT.ido_szoveg(hatra)}")
        self._allapot(". ".join(reszek) + ".")

    # ---- elalvás ---------------------------------------------------------

    def _alvas_hatra_perc(self) -> int:
        if not self._alvas_vege:
            return 0
        return max(0, int((self._alvas_vege - time.time()) / 60) + 1)

    def _alvas_parbeszed(self):
        valasztek = ["Kikapcsolás"] + [f"{p} perc" for p in ALVAS_PERCEK]
        d = wx.SingleChoiceDialog(self, "Mennyi idő múlva álljon le a zene?",
                                  "Elalvás", valasztek)
        try:
            if d.ShowModal() != wx.ID_OK:
                return
            i = d.GetSelection()
        finally:
            d.Destroy()
        if i <= 0:
            self._alvas_vege = 0.0
            if self._lejatszo is not None:
                self._lejatszo.hangero(1.0)
            self._allapot("Az elalvás kikapcsolva.")
            return
        perc = ALVAS_PERCEK[i - 1]
        self._alvas_vege = time.time() + perc * 60
        if self._lejatszo is not None:
            self._lejatszo.hangero(1.0)
        self._allapot(f"Elalvás {perc} perc múlva.")

    def _on_ora(self, e):
        """Másodpercenként. CSAK bemondás és hangerő – ablakot NEM nyit.

        (4.6.7 tanulsága: időzítő-visszahívásból indított ablak vagy értesítés
        összeomlást okozott. Itt semmi ilyen nincs.)
        """
        if self._closing:
            return
        self._media_frissit()
        if not self._alvas_vege:
            return
        hatra = self._alvas_vege - time.time()
        if hatra <= 0:
            self._alvas_vege = 0.0
            if self._kviz is not None:
                self._kviz.leall()
            self._lejatszas_folyamatban = False
            if self._lejatszo is not None:
                self._lejatszo.leallit()
                self._lejatszo.hangero(1.0)
            wx.CallAfter(self._allapot, "Az elalvás ideje letelt, a zene leállt.")
            return
        if hatra <= ALVAS_HALKULAS_MP and self._lejatszo is not None:
            # lassú elhalkulás: kellemesebb, mint a hirtelen csend
            self._lejatszo.hangero(max(0.0, hatra / ALVAS_HALKULAS_MP))

    # ---- súgó, zárás ------------------------------------------------------

    def _sugo(self):
        d = wx.Dialog(self, title="Zene – súgó", size=(760, 620))
        v = wx.BoxSizer(wx.VERTICAL)
        t = wx.TextCtrl(d, value=SUGO,
                        style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        t.SetName("Zene súgó szövege")
        v.Add(t, 1, wx.EXPAND | wx.ALL, 8)
        v.Add(d.CreateStdDialogButtonSizer(wx.OK), 0,
              wx.ALIGN_CENTER | wx.ALL, 8)
        d.SetSizer(v)
        t.SetFocus()
        d.ShowModal()
        d.Destroy()

    def _on_close(self, e):
        self._closing = True
        self._media.bezar()
        self._karaoke_munka.megall.set()
        self._jelzo.bezar()
        self._megall.set()
        try:
            self._ora.Stop()
        except Exception:
            pass
        if self._lejatszo is not None:
            try:
                self._lejatszo.bezar()
            except Exception:
                pass
        e.Skip()
