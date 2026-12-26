# -*- coding: utf-8 -*-
"""Találd ki! – zenekvíz a saját zenéidből, headsetről is játszható.

Megszólal pár másodperc egy véletlen szám közepéből, aztán csend. A FŐ GOMB
(Szóköz, vagy a headset lejátszás gombja) elárulja a címet, még egy fő gomb:
„eltaláltam". A KÖVETKEZŐ gomb továbblép pont nélkül, az ELŐZŐ gomb hosszabb
részletet ad, eggyel kevesebb pontért.

A játékmenet (`Jatek`) wx nélkül áll, hogy tesztelni lehessen.
"""

import os
import random
import threading

import wx

FELADVANY = 10
RESZLET_MP = 8.0
HOSSZABB_MP = 5.0
MIN_SZAM = 4
MAX_HOSSZ_MP = 900.0           # ami hosszabb, az műsor vagy hangoskönyv
MIN_HOSSZ_MP = 60.0            # ami rövidebb, az csengő, óra, effekt – nem dal
MIN_MERET = 400_000            # ennyi alatt meg sem kérdezzük a hosszát

HASZNALAT = (
    "Szóköz, vagy a headseten a lejátszás: megfejtés, aztán még egyszer: "
    "eltaláltam.\nJobbra nyíl, vagy a következő gomb: tovább, pont nélkül.\n"
    "Balra nyíl, vagy az előző gomb: hosszabb részlet, eggyel kevesebb "
    "pontért.\nCtrl+O: külön kvízmappa kiválasztása.\nEscape: kilépés.")


def ertekeles(pont: int, maximum: int) -> str:
    arany = pont / maximum if maximum else 0
    if arany >= 0.95:
        return "Te vagy a zenegép!"
    if arany >= 0.7:
        return "Remek fül! A szomszédok is büszkék rád."
    if arany >= 0.4:
        return "Szép munka, de van még mit hallgatni."
    if arany > 0:
        return "Biztos, hogy ezek a te zenéid?"
    return "Nulla pont. Ez is teljesítmény, ezt sem tudja mindenki!"


def dal_e(ut: str, hossz) -> bool:
    """Igazi szám-e, vagy csak egy rövid hang (óra, csengő, effekt)?

    Dávid zenemappájában a számok közt több ezer órabemondás is volt. A méret
    olcsó, ezért az dönt előbb; az ismeretlen hossz (0) maradhat."""
    try:
        if os.path.getsize(ut) < MIN_MERET:
            return False
    except OSError:
        return False
    mp = hossz(ut)
    return mp <= 0 or MIN_HOSSZ_MP <= mp <= MAX_HOSSZ_MP


class Jatek:
    """Egy tízes kör állása. Állapotok: kerdes, megfejtve, vege."""

    def __init__(self, tetelek, veletlen=None, jo=None):
        self._mind = list(tetelek)
        self._jo = jo               # csak húzáskor nézzük: a lista ezres is lehet
        self._megnezve = set()
        self._veletlen = veletlen or random
        self._zsak = []
        self.uj_kor()

    def uj_kor(self):
        self.sorszam = 0
        self.pont = 0
        self.talalat = 0
        self.allapot = "vege"
        self.tetel = None

    def kovetkezo(self) -> bool:
        """Új feladvány; hamis, ha vége a körnek."""
        if self.sorszam >= FELADVANY:
            self.allapot = "vege"
            return False
        self.sorszam += 1
        return self._huz()

    def ures(self) -> bool:
        return not self._mind

    def _huz(self) -> bool:
        """Egy jó feladvány; hamis, ha egy sincs."""
        while self._mind:
            self._kivesz()
            if self._jo is None or id(self.tetel) in self._megnezve:
                return True
            if self._jo(self.tetel):
                self._megnezve.add(id(self.tetel))
                return True
            self._mind = [t for t in self._mind if t is not self.tetel]
        self.allapot = "vege"
        return False

    def _kivesz(self):
        if not self._zsak:
            self._zsak = list(self._mind)
            self._veletlen.shuffle(self._zsak)
            # az új zsák ne ugyanazzal kezdje, amivel a régi végzett
            if len(self._zsak) > 1 and self._zsak[-1] is self.tetel:
                self._zsak.insert(0, self._zsak.pop())
        self.tetel = self._zsak.pop()
        self.ertek = 3
        self.hossz = RESZLET_MP
        self.allapot = "kerdes"

    def csere(self):
        """Lejátszhatatlan fájl helyett másik, ugyanazzal a sorszámmal."""
        self._mind = [t for t in self._mind if t is not self.tetel]
        return self._huz()

    def van_tetel(self) -> bool:
        return len(self._mind) > 1

    def hosszabb(self):
        self.hossz += HOSSZABB_MP
        self.ertek = max(1, self.ertek - 1)

    def megfejt(self):
        self.allapot = "megfejtve"

    def eltalalt(self):
        self.pont += self.ertek
        self.talalat += 1

    def zaras(self) -> str:
        return (f"Vége a körnek. {FELADVANY} feladványból {self.talalat} "
                f"találat, {self.pont} pont a {FELADVANY * 3}-ból. "
                + ertekeles(self.pont, FELADVANY * 3)
                + " Új kör: Szóköz vagy lejátszás. Kilépés: Escape.")


def kezdopont(hossz: float, veletlen=random) -> float:
    """Valahol a szám közepén; ismeretlen hossznál fél perctől."""
    if hossz <= 0:
        return 30.0
    return max(0.0, hossz * veletlen.uniform(0.25, 0.6))


class KvizAblak(wx.Dialog):
    """`forras()`: (számok, énekesek, honnan) – HÁTTÉRSZÁLON fut, mert egy
    nagy mappa bejárása másodpercekig tarthat. Az énekesek:
    [(szám, énekfájl, kezdőpont)] a nehezített játékhoz.
    `mappat_valaszt(ablak)` és `listara()`: igaz, ha változott a forrás.
    `mond(szöveg)`: bemondás. `hossz(út)`: a szám hossza."""

    def __init__(self, parent, forras, mappat_valaszt, listara, mond, hossz,
                 hangero, beallit=None):
        super().__init__(parent, title="Találd ki!", size=(640, 440),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        from superdl.audioengine import Player
        self._mond_ki = mond
        self._hossz = hossz
        self._hangero = hangero
        self._forras = forras
        self._mappat_valaszt = mappat_valaszt
        self._listara = listara
        self._sima, self._enekes = [], []
        self._toltes = 0             # hányadik betöltés; a régi eredmény elévül
        self._jatszhato = False
        self._lepes = 0              # ami régebbi, az az időzítés elévült
        self._zarva = False
        self._hibak = 0
        self._magyaraz = 2           # ennyiszer mondjuk el a gombokat
        self._kezdes = 0.0
        self._teendo = None
        self._idozito = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._lejart, self._idozito)
        self._p = Player()
        self._p.on_state = self._allapotjelzes
        if beallit:
            beallit(self._p)

        v = wx.BoxSizer(wx.VERTICAL)
        self.szoveg = wx.TextCtrl(
            self, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.szoveg.SetName("Találd ki!")
        v.Add(self.szoveg, 1, wx.EXPAND | wx.ALL, 8)
        sor = wx.BoxSizer(wx.HORIZONTAL)
        for cimke, fv in (("&Megfejtés, vagy eltaláltam", self.fo),
                          ("&Hosszabb részlet", self.hosszabb),
                          ("&Következő", self.kovetkezo)):
            b = wx.Button(self, label=cimke)
            b.Bind(wx.EVT_BUTTON, lambda _e, f=fv: f())
            sor.Add(b, 0, wx.RIGHT, 6)
        v.Add(sor, 0, wx.LEFT | wx.BOTTOM, 8)
        self.nehez = wx.CheckBox(
            self, label="&Nehezített: csak az énekes hangja, zene nélkül")
        self.nehez.Bind(wx.EVT_CHECKBOX, lambda _e: self._indul())
        v.Add(self.nehez, 0, wx.LEFT | wx.BOTTOM, 8)
        sor = wx.BoxSizer(wx.HORIZONTAL)
        b = wx.Button(self, label="Kvízma&ppa kiválasztása…  (Ctrl+O)")
        b.Bind(wx.EVT_BUTTON, lambda _e: self.mappa())
        sor.Add(b, 0, wx.RIGHT, 6)
        self.listabol = wx.Button(self, label="Inkább a &lejátszó listájából")
        self.listabol.Bind(wx.EVT_BUTTON, lambda _e: self.lista())
        sor.Add(self.listabol, 0)
        v.Add(sor, 0, wx.LEFT | wx.BOTTOM, 8)
        v.Add(wx.Button(self, wx.ID_CANCEL, "&Bezárás"), 0,
              wx.LEFT | wx.BOTTOM, 8)
        self.SetSizer(v)
        self.Bind(wx.EVT_CHAR_HOOK, self._billentyu)
        self.szoveg.SetFocus()
        self.jatek = self._uj_jatek(False)
        wx.CallAfter(self.betolt)

    # ---- honnan jönnek a számok --------------------------------------------

    def betolt(self):
        if self._zarva:
            return
        self.leall()
        self._jatszhato = False
        self._toltes += 1
        sorszam = self._toltes
        self._kozol("Válogatom a számokat…")

        def munka():
            try:
                eredmeny = self._forras()
            except Exception:
                eredmeny = ([], [], "")
            wx.CallAfter(self._betoltve, sorszam, *eredmeny)

        threading.Thread(target=munka, daemon=True).start()

    def _betoltve(self, sorszam, szamok, enekesek, honnan):
        if self._zarva or sorszam != self._toltes:
            return
        self._sima = [(s, s.ut, None) for s in szamok]
        self._enekes = list(enekesek)
        van = len(self._enekes) >= MIN_SZAM
        if not van:
            self.nehez.SetValue(False)
        self.nehez.SetLabel(
            "&Nehezített: csak az énekes hangja, zene nélkül" if van else
            f"&Nehezített: legalább {MIN_SZAM} számból kell hozzá karaoke, "
            f"most {len(self._enekes)} van")
        self.nehez.Enable(van)
        self._hibak = 0
        if len(szamok) < MIN_SZAM:
            self._kozol(f"{honnan} A játékhoz legalább {MIN_SZAM} szám kell. "
                        "Válassz kvízmappát: Ctrl+O.".strip())
            return
        self._jatszhato = True
        self._indul(True, honnan)

    def mappa(self):
        self.leall()
        volt, self._jatszhato = self._jatszhato, False
        if self._mappat_valaszt(self):
            self.betolt()
        else:
            self._jatszhato = volt
            if volt:                     # ahol abbamaradt
                self._folytat()
        self.szoveg.SetFocus()

    def _folytat(self):
        if self.jatek.allapot == "kerdes":
            self._kerdez()
        else:
            self._kozol("Folytathatod: Szóköz vagy következő.")

    def lista(self):
        if self._listara():
            self.betolt()
        else:
            self._mond_ki("Most is a lejátszó listájából kérdezek.")
        self.szoveg.SetFocus()

    # ---- időzítés és hang ------------------------------------------------

    def _kesobb(self, ms, fv):
        """Időzítés; az újabb kérés leváltja az előzőt.

        ⚠️ EGYETLEN, az ablakhoz tartozó időzítő. A wx.CallLater minden
        hívásnál új natív objektumot hagy maga után, amit a szemétgyűjtő egy
        hangszálon is felszabadíthatna."""
        self._lepes += 1
        self._teendo = fv
        self._idozito.StartOnce(max(1, int(ms)))

    def _lejart(self, _e):
        fv, self._teendo = self._teendo, None
        if fv is not None and not self._zarva:
            fv()

    def _kozol(self, szoveg, teljes=None):
        self.szoveg.SetValue(teljes or szoveg)
        self._mond_ki(szoveg)

    def _allapotjelzes(self, szoveg):           # ⚠️ háttérszálról
        if str(szoveg).startswith("hiba"):
            wx.CallAfter(self._hiba, self._lepes)

    def _hiba(self, lepes):
        if self._zarva or lepes != self._lepes \
                or self.jatek.allapot != "kerdes":
            return
        self._hibak += 1
        if self._hibak > 5 or not self.jatek.van_tetel():
            self.leall()
            self._kozol("Ezek a fájlok nem játszhatók le.")
            return
        if self.jatek.csere():
            self._kerdez()
        else:
            self._nincs_dal()

    def leall(self):
        self._lepes += 1
        self._teendo = None
        self._idozito.Stop()
        self._p.stop()

    # ---- játékmenet --------------------------------------------------------

    def _indul(self, elso=False, honnan=""):
        if self._zarva or not self._jatszhato:
            return
        self.leall()
        enekes = self.nehez.IsChecked()
        self.jatek = self._uj_jatek(enekes)
        elo = (honnan + " Találd ki, melyik szám ez! ").lstrip()
        if elso:
            elo += ("Lejátszás: megfejtés. Következő: tovább. "
                    "Előző: hosszabb részlet. ")
        elif enekes:
            elo += "Nehezített játék, csak az énekest hallod. "
        self._uj(elo)

    def _uj_jatek(self, enekes):
        if enekes:
            return Jatek(self._enekes)
        return Jatek(self._sima, jo=lambda t: dal_e(t[1], self._hossz))

    def _nincs_dal(self):
        self.leall()
        self._kozol("Ebben a listában nem találtam dalt, csak túl "
                    "rövid vagy túl hosszú felvételeket. Válassz másik "
                    "kvízmappát: Ctrl+O.")

    def _uj(self, elo=""):
        self._p.stop()
        if not self.jatek.kovetkezo():
            if self.jatek.ures():
                self._nincs_dal()
                return
            self.leall()
            self._kozol((elo + self.jatek.zaras()).strip())
            return
        self._kerdez(elo)

    def _kerdez(self, elo=""):
        self._p.stop()
        szam, ut, kezd = self.jatek.tetel
        self._kezdes = kezdopont(self._hossz(ut)) if kezd is None else kezd
        mondat = f"{elo}{self.jatek.sorszam}. feladvány."
        self._kozol(mondat, f"{mondat}\nEddig {self.jatek.pont} pont.\n\n"
                            + HASZNALAT)
        # a részlet csak a bemondás UTÁN szóljon, különben egymásra beszélnek
        self._kesobb(900 + 60 * len(mondat), self._reszlet)

    def _reszlet(self):
        self._p.set_volume(self._hangero)
        self._p.play(self.jatek.tetel[1], title="Találd ki!",
                     start=self._kezdes)
        self._kesobb(self.jatek.hossz * 1000 + 300, self._p.stop)

    def _megfejt(self):
        self.jatek.megfejt()
        self._p.stop()
        szam = self.jatek.tetel[0]
        mondat = f"{szam.felirat()}. Eltaláltad?"
        if self._magyaraz > 0:
            self._magyaraz -= 1
            mondat += (" Ha igen: Szóköz vagy lejátszás. "
                       "Ha nem: jobbra nyíl vagy következő.")
        self._kozol(mondat, mondat + "\n\n" + HASZNALAT)
        # a cím alatt halkan szól tovább – az eredeti, a nehezített játékban is
        self._p.set_volume(self._hangero * 0.25)
        self._p.play(szam.ut, title="Találd ki!", start=self._kezdes)
        self._kesobb(1500 + 65 * len(mondat),
                     lambda: self._p.set_volume(self._hangero))

    def fo(self):
        if self._zarva or not self._jatszhato:
            return
        if self.jatek.allapot == "kerdes":
            self._megfejt()
        elif self.jatek.allapot == "megfejtve":
            ertek = self.jatek.ertek
            self.jatek.eltalalt()
            self._uj(f"{ertek} pont! ")
        else:
            self.jatek.uj_kor()
            self._uj("Új kör! ")

    def kovetkezo(self):
        if self._zarva or not self._jatszhato:
            return
        if self.jatek.allapot == "kerdes":
            self._uj(f"Passz. Ez volt: {self.jatek.tetel[0].felirat()}. ")
        elif self.jatek.allapot == "megfejtve":
            self._uj()

    def hosszabb(self):
        if (self._zarva or not self._jatszhato
                or self.jatek.allapot != "kerdes"):
            return
        self.jatek.hosszabb()
        self._reszlet()

    def gomb(self, nev):
        """Headset- vagy médiagomb. A lejátszás és a szünet itt UGYANAZ: az
        egygombos headset azt küldi, amit épp jónak lát."""
        {"kovetkezo": self.kovetkezo,
         "elozo": self.hosszabb}.get(nev, self.fo)()

    def _billentyu(self, e):
        kod = e.GetKeyCode()
        vezerlo = isinstance(wx.Window.FindFocus(), (wx.Button, wx.CheckBox))
        if kod == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CANCEL)
        elif e.ControlDown() and kod in (ord("O"), ord("o")):
            self.mappa()
        elif kod in (wx.WXK_SPACE, wx.WXK_RETURN) and not vezerlo:
            self.fo()
        elif kod == wx.WXK_RIGHT:
            self.kovetkezo()
        elif kod == wx.WXK_LEFT:
            self.hosszabb()
        else:
            e.Skip()

    def lezar(self):
        self._zarva = True
        self._p.on_state = None
        self.leall()
