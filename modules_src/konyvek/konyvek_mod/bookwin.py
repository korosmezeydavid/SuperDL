"""Hangoskönyv készítő ablak: könyv (TXT/DOCX/EPUB/PDF) → MP3, választható
TTS-motorral és hanggal, pitch/sebesség beállítással, hang-előhallgatással,
egyben vagy percenként darabolva.

Akadálymentes: minden vezérlő címkézett és billentyűzetről elérhető.
"""

import logging
import os
import tempfile
import uuid
import threading
from pathlib import Path

import wx

# ⚠️ Dr. Kiss István jelentése (2026-09-16): „hibaüzenettel megszakadt a
# könyvkészítés" — és a jelentésében SEMMI nyoma nem volt. Az ok: a készítés
# hibaága eddig csak a felhasználónak szólt (`_done`), a naplóba nem írt.
# A hibaüzenet így ott maradt a képernyőn, és a jelentésbe már csak annyi
# jutott, hogy „történt valami". Ugyanaz a minta, mint az alkalmazás-naplónál:
# nem rossz eszközünk volt, hanem NEM volt eszközünk.
_log = logging.getLogger("superdl.module.konyvek")

from superdl import audiobook, booktext, store, tts   # megosztott backend a Core-ból
from superdl.audioengine import Player                 # megosztott lejátszó a Core-ból

from . import kimenet, valaszto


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

_HANGMINTA = (
    "Ma szép idő van. "
    "A vessző után, ahogy most hallod, a hangsúly megáll egy pillanatra. "
    "Figyelj ide! "
    "Így szoktam kérdezni?"
)
from .magyar_catalog import ensure as ensure_magyar, home as magyar_home
ensure_magyar()
ENGINE_ORDER = [k for k in (("magyar_helyi", "sherpa", "sapi", "edge", "gemini", "cloud") if magyar_home().joinpath("READY.json").is_file() else ("sherpa", "magyar_helyi", "sapi", "edge", "gemini", "cloud"))
                if k in tts.ENGINES]

HELP = """HANGOSKÖNYV-KÉSZÍTŐ

MIRE VALÓ
Könyv (TXT, DOCX, EPUB, PDF) átalakítása MP3 hangoskönyvvé, magyar hanggal.

LÉPÉSRŐL LÉPÉSRE (vakon is)
1. „Tallózás” – válaszd ki a könyvet (vagy illeszd be a szöveget a mezőbe).
2. „Motor”: Sherpa a gépről (a letöltött Piper és Supertonic hangok, offline;
   minden sorban a készítő és a licenc), SAPI (offline), Edge (ingyenes
   magyar, kulcs nélkül), Gemini vagy Google Cloud (saját kulccsal).
3. „Hangok frissítése”, majd válassz „Hang”-ot. A lista után a Tab a
   „Hang meghallgatása” gombra visz: pont, vessző, felkiáltójel és kérdőjel
   is elhangzik. Utána állítsd a magasságot és a sebességet.
4. Válaszd: egyben vagy „Darabolás több MP3-ra” (bekapcsolva megjelenik a
   „Darab hossza percben” mező, és a fókusz rá is ugrik), majd a célmappát.
5. „Hangoskönyv készítése” – a végén fix bevezető és záró nyilatkozat is
   rákerül; a program bemondja, hova mentette.

HOVA MENTSE?
• „A kész hangoskönyv a könyv MELLÉ kerüljön”: oda készül, ahonnan a könyvet
  betallóztad. Beillesztett szövegnél vagy írásvédett mappánál a célmappába
  kerül – a program ezt ki is mondja.
• DARABOLÁSNÁL mindig a könyv címéről elnevezett ALMAPPÁBA kerülnek a részek,
  hogy ne szóródjon szét húsz fájl. Meglévő fájlt vagy mappát nem írunk felül.

HANGJELZÉS A VÉGÉN
A „Hangjelzés a végén” pipával a készítés végén rövid fanfár szól, hiba esetén
egy másik, jól megkülönböztethető jelzés – így a gép mellől is el lehet menni.
A beállítások (pipák, célmappa, darab-hossz) megjegyződnek.

GYORSBILLENTYŰK
F1 – súgó.  Tab / Shift+Tab – mozgás.  Enter vagy Szóköz – gomb.

TIPP
Hosszú könyvnél az Edge magyar hang szép és ingyenes (internet kell). Offline
a gépeden lévő Sherpa-hangok (Piper Anna, Berta, Imre és a Supertonic) és a
SAPI magyar hang is megy. A Sherpa-sorok nyílt hangok: a licencük a listában
és a hangoskönyv végén is elhangzik."""


class BookFrame(wx.Frame):
    def __init__(self, main):
        super().__init__(main, title="SuperDL – Hangoskönyv készítő",
                         size=(820, 640))
        self.main = main
        self.book: booktext.Book | None = None
        self.voices: list[tts.Voice] = []
        self.keys = store.load_tts_keys()
        self.preview = Player()
        self._sherpa_offered = False
        self._busy = False
        self._closing = False        # zárás alatt a háttér-callbackek ne nyúljanak hozzánk

        self._build()
        self._beallitasok_betolt()         # megjegyzett pipák és célmappa
        self.CreateStatusBar()
        self._on_engine()                  # induló motor beállítása
        self.SetStatusText("Válassz könyvet, motort és hangot, majd készítsd "
                           "el a hangoskönyvet. Súgó: F1.")
        self.Bind(wx.EVT_CLOSE, self._on_close)

    # ---- felépítés ----------------------------------------------------

    def _build(self):
        p = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)

        # könyv
        r1 = wx.BoxSizer(wx.HORIZONTAL)
        r1.Add(wx.StaticText(p, label="&Könyv:"), 0,
               wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.book_txt = wx.TextCtrl(p, style=wx.TE_READONLY)
        self.book_txt.SetName("A kiválasztott könyv")
        b_open = wx.Button(p, label="Tall&ózás…")
        b_open.Bind(wx.EVT_BUTTON, self._on_pick_book)
        r1.Add(self.book_txt, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        r1.Add(b_open, 0)
        v.Add(r1, 0, wx.EXPAND | wx.ALL, 8)
        self.info_lbl = wx.StaticText(p, label="Nincs könyv betöltve. "
                                      "Támogatott: TXT, DOCX, EPUB, PDF.")
        v.Add(self.info_lbl, 0, wx.LEFT | wx.BOTTOM, 8)

        # vagy beillesztett szöveg (ha van benne, ezt használja a fájl helyett)
        v.Add(wx.StaticText(p, label="Vagy &illeszd be a szöveget ide (ha "
              "ide írsz, ezt használja a betallózott fájl helyett):"), 0,
              wx.LEFT, 8)
        self.paste_txt = wx.TextCtrl(p, style=wx.TE_MULTILINE, size=(-1, 90))
        self.paste_txt.SetName("Beillesztett szöveg a hangoskönyvhöz")
        v.Add(self.paste_txt, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        rt = wx.BoxSizer(wx.HORIZONTAL)
        rt.Add(wx.StaticText(p, label="A beillesztett szöveg cí&me:"), 0,
               wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.paste_title = wx.TextCtrl(p)
        self.paste_title.SetName("A beillesztett szöveg címe")
        self.paste_title.SetHint("pl. Cikk, jegyzet")
        rt.Add(self.paste_title, 1)
        v.Add(rt, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # motor + kulcs
        r2 = wx.BoxSizer(wx.HORIZONTAL)
        r2.Add(wx.StaticText(p, label="&Motor:"), 0,
               wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.engine_ch = wx.Choice(
            p, choices=[self._engine_label(k) for k in ENGINE_ORDER])
        self.engine_ch.SetSelection(
            ENGINE_ORDER.index("magyar_helyi") if magyar_home().joinpath("READY.json").is_file() else ENGINE_ORDER.index("edge") if "edge" in ENGINE_ORDER else 0)
        self.engine_ch.SetName("TTS-motor")
        self.engine_ch.Bind(wx.EVT_CHOICE, lambda e: self._on_engine())
        r2.Add(self.engine_ch, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        v.Add(r2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self.key_lbl = wx.StaticText(p, label="API-&kulcs:")
        # JELSZÓMEZŐ: a kulcs se a képernyőn, se a képernyőolvasó
        # akadálymentességi fájában ne legyen olvasható. [Herman Tibi AB-P0-01]
        self.key_txt = wx.TextCtrl(p, style=wx.TE_PASSWORD)
        self.key_txt.SetName("API-kulcs (a Gemini és a Cloud motorhoz), rejtett mező")
        self.key_txt.Bind(wx.EVT_KILL_FOCUS, lambda e: (self._save_key(),
                                                        e.Skip()))
        rk = wx.BoxSizer(wx.HORIZONTAL)
        rk.Add(self.key_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        rk.Add(self.key_txt, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        b_voices = wx.Button(p, label="Hangok &frissítése")
        b_voices.Bind(wx.EVT_BUTTON, lambda e: self._load_voices())
        rk.Add(b_voices, 0)
        v.Add(rk, 0, wx.EXPAND | wx.ALL, 8)

        self.limit_lbl = wx.StaticText(p, label="")
        v.Add(self.limit_lbl, 0, wx.LEFT | wx.BOTTOM, 8)

        # hang
        v.Add(wx.StaticText(p, label="&Hang (a listából válassz):"), 0,
              wx.LEFT, 8)
        self.voice_list = wx.ListBox(p, style=wx.LB_SINGLE)
        self.voice_list.SetName("Választható hangok")
        self.voice_list.Bind(wx.EVT_LISTBOX, self._on_voice_pick)
        v.Add(self.voice_list, 1, wx.EXPAND | wx.ALL, 8)

        hear = wx.BoxSizer(wx.HORIZONTAL)
        b_hear = wx.Button(p, label="Hang meghallgatása")
        b_hear.SetName("Hang meghallgatása")
        b_hear.Bind(wx.EVT_BUTTON, lambda e: self._on_preview())
        b_pstop = wx.Button(p, label="Előhallgatás &leállítása")
        b_pstop.Bind(wx.EVT_BUTTON, lambda e: self._stop_preview())
        hear.Add(b_hear, 0, wx.RIGHT, 6)
        hear.Add(b_pstop, 0, wx.RIGHT, 6)
        self.b_download = wx.Button(p, label="Hangok letöltése")
        self.b_download.SetName("Hangok letöltése")
        self.b_download.Bind(wx.EVT_BUTTON, lambda e: self._download_voices())
        hear.Add(self.b_download, 0)
        b_remove = wx.Button(p, label="Sherpa hang &eltávolítása")
        b_remove.SetName("Sherpa hang eltávolítása")
        b_remove.Bind(wx.EVT_BUTTON, self._remove_sherpa_voice)
        hear.Add(b_remove, 0, wx.RIGHT, 6)
        b_magyar = wx.Button(p, label="Magyar hangok és fo&rrások…")
        b_magyar.SetName("Magyar hangok hozzáadása és forrásainak megismerése")
        b_magyar.Bind(wx.EVT_BUTTON, lambda e: self._magyar_hangok())
        hear.Add(b_magyar, 0, wx.LEFT, 6)
        v.Add(hear, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # pitch / rate
        r3 = wx.BoxSizer(wx.HORIZONTAL)
        r3.Add(wx.StaticText(p, label="Ma&gasság:"), 0,
               wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.pitch_sp = wx.SpinCtrl(p, min=-10, max=10, initial=0, size=(60, -1))
        self.pitch_sp.SetName("Hangmagasság, mínusz tíztől plusz tízig")
        r3.Add(self.pitch_sp, 0, wx.RIGHT, 12)
        r3.Add(wx.StaticText(p, label="Se&besség:"), 0,
               wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.rate_sp = wx.SpinCtrl(p, min=-10, max=10, initial=0, size=(60, -1))
        self.rate_sp.SetName("Sebesség, mínusz tíztől plusz tízig")
        r3.Add(self.rate_sp, 0)
        v.Add(r3, 0, wx.LEFT | wx.BOTTOM, 8)

        # szöveg-tisztítás (felesleges üres sorok és sortörések eltávolítása)
        self.clean_chk = wx.CheckBox(
            p, label="Felesleges üres sorok és sortörések &tisztítása")
        self.clean_chk.SetName(
            "A felolvasás előtt összevonja a kettévágott szavakat és a "
            "kemény sortöréseket, és kihagyja az üres sorokat és oldalszámokat")
        self.clean_chk.SetValue(True)
        v.Add(self.clean_chk, 0, wx.LEFT | wx.BOTTOM, 8)

        # kimenet
        r4 = wx.BoxSizer(wx.HORIZONTAL)
        self.split_chk = wx.CheckBox(p, label="&Darabolás több MP3-ra")
        self.split_chk.SetName("Több MP3-ra darabolja a hangoskönyvet; "
                               "bekapcsolva megjelenik a darab hossza mező")
        self.split_chk.Bind(wx.EVT_CHECKBOX, self._on_split_valt)
        self.split_lbl = wx.StaticText(p, label="Darab &hossza percben:")
        self.split_sp = wx.SpinCtrl(p, min=1, max=240, initial=30, size=(70, -1))
        self.split_sp.SetName("Darab hossza percben")
        # FEJEZETENKÉNT: csak akkor van értelme, ha a szövegben VAN
        # fejezetjelölő – ezért a betöltés után derül ki, látszik-e.
        self.fej_chk = wx.CheckBox(p, label="Fe&jezetenként darabolja")
        self.fej_chk.SetName("Percek helyett a szövegben lévő "
                             "fejezetjelölők mentén darabol")
        self.fej_chk.Bind(wx.EVT_CHECKBOX, self._on_fejezet_valt)
        r4.Add(self.split_chk, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        r4.Add(self.split_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        r4.Add(self.split_sp, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        r4.Add(self.fej_chk, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 16)
        r4.Add(wx.StaticText(p, label="Cél&mappa:"), 0,
               wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.out_txt = wx.TextCtrl(p, value=str(Path.home() / "Downloads"),
                                   size=(220, -1))
        self.out_txt.SetName("Célmappa")
        b_dir = wx.Button(p, label="…", size=(32, -1))
        b_dir.Bind(wx.EVT_BUTTON, self._on_pick_dir)
        r4.Add(self.out_txt, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        r4.Add(b_dir, 0)
        v.Add(r4, 0, wx.EXPAND | wx.ALL, 8)
        # A perc-mező NEM „szürke", hanem REJTETT, amíg nincs darabolás: a
        # letiltott vezérlőn a tabulátor sokszor akkor is megáll és a
        # képernyőolvasó felolvassa – rejtve viszont teljesen kiesik a
        # tab-sorrendből. (Felhasználói kérés: „feleslegesen zavaró tényező".)
        self._split_mezo_lathato(False)

        # ÚJ: a kész hangoskönyv a FORRÁSKÖNYV mellé kerüljön
        self.melle_chk = wx.CheckBox(
            p, label="A kész hangoskönyv a könyv &mellé kerüljön (oda, "
                     "ahonnan betallóztad)")
        self.melle_chk.SetName("A kész hangoskönyv az eredeti könyv mappájába "
                               "kerül; darabolásnál a könyv címéről elnevezett "
                               "almappába")
        self.melle_chk.Bind(wx.EVT_CHECKBOX, lambda e: (self._beallitas_ment(),
                                                        self._hova_mond()))
        v.Add(self.melle_chk, 0, wx.LEFT | wx.BOTTOM, 8)

        # ÚJ: hangjelzés a végén – hosszú könyvnél a gép mellől el lehessen menni
        self.hang_chk = wx.CheckBox(
            p, label="Hang&jelzés a végén (siker és hiba is)")
        self.hang_chk.SetName("A készítés végén rövid fanfár szól, hiba esetén "
                              "egy másik, jól megkülönböztethető jelzés")
        self.hang_chk.SetValue(True)
        self.hang_chk.Bind(wx.EVT_CHECKBOX, lambda e: self._beallitas_ment())
        v.Add(self.hang_chk, 0, wx.LEFT | wx.BOTTOM, 8)

        self.gauge = wx.Gauge(p, range=100)
        v.Add(self.gauge, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        mk = wx.BoxSizer(wx.HORIZONTAL)
        self.make_btn = wx.Button(p, label="Hangoskönyv &készítése")
        self.make_btn.Bind(wx.EVT_BUTTON, lambda e: self._on_make())
        mk.Add(self.make_btn, 0, wx.RIGHT, 6)
        # LEÁLLÍTÁS: a többórás (felhő-TTS-nél FIZETŐS) munka megszakítható
        # legyen. [Herman Tibi AB-P0-02]
        self.stop_btn = wx.Button(p, label="Készítés &leállítása")
        self.stop_btn.SetName("Hangoskönyv készítésének leállítása")
        self.stop_btn.Bind(wx.EVT_BUTTON, lambda e: self._on_stop_make())
        self.stop_btn.Disable()
        mk.Add(self.stop_btn, 0)
        v.Add(mk, 0, wx.ALL, 8)

        p.SetSizer(v)

        ids = {k: wx.NewIdRef() for k in ("help",)}
        self.Bind(wx.EVT_MENU, lambda e: self._help(), id=ids["help"])
        self.SetAcceleratorTable(wx.AcceleratorTable([
            (wx.ACCEL_NORMAL, wx.WXK_F1, ids["help"])]))

    # ---- motor / hangok ----------------------------------------------

    @staticmethod
    def _engine_label(k: str) -> str:
        e = tts.ENGINES[k]
        lim = ("nincs karakterkorlát" if not e.char_limit
               else f"max {e.char_limit} karakter/hívás")
        return f"{e.name} — {lim}"

    def _engine_key(self) -> str:
        return ENGINE_ORDER[self.engine_ch.GetSelection()]

    def _on_engine(self):
        eng = tts.ENGINES[self._engine_key()]
        lim = ("nincs gyakorlati korlát (automatikus darabolás)"
               if not eng.char_limit
               else f"{eng.char_limit} karakter / hívás (automatikus "
                    "darabolás)")
        self.limit_lbl.SetLabel(f"Karakterkorlát: {lim}.")
        # az állapotsorba is – így a képernyőolvasó felolvassa
        szoveg = (f"Motor: {eng.name.split(' (')[0]}. "
                  f"Karakterkorlát: {lim}.")
        if self._engine_key() == "sherpa":
            szoveg += (" Ezek a gépeden lévő nyílt hangok. Minden sorban ott "
                       "a készítő és a licenc.")
        self.SetStatusText(szoveg)
        need = eng.needs_key
        self.key_lbl.Show(need)
        self.key_txt.Show(need)
        if need:
            self.key_txt.SetValue(self.keys.get(self._engine_key(), ""))
        self.pitch_sp.Enable(eng.supports_pitch)
        self.rate_sp.Enable(eng.supports_rate)
        self.Layout()
        self._load_voices()

    def _save_key(self):
        eng = tts.ENGINES[self._engine_key()]
        if eng.needs_key:
            self.keys[self._engine_key()] = self.key_txt.GetValue().strip()
            try:
                store.save_tts_keys(self.keys)
            except store.SecretStoreError as e:
                wx.MessageBox(str(e), "Titkosítás nem érhető el",
                              wx.OK | wx.ICON_WARNING, self)

    def _load_voices(self):
        selected_key = self._engine_key()
        serial = self._voice_serial = getattr(self, "_voice_serial", 0) + 1
        eng = tts.ENGINES[self._engine_key()]
        key = self.keys.get(self._engine_key(), "")
        if eng.needs_key and not key:
            self.voice_list.Set(["(Adj meg API-kulcsot, majd „Hangok "
                                  "frissítése”.)"])
            self.voices = []
            return
        self.voice_list.Set(["Hangok betöltése…"])
        self.SetStatusText("Hangok betöltése…")

        def work():
            try:
                vs = eng.voices(api_key=key)
            except Exception as ex:
                wx.CallAfter(self._show_voices, None, str(ex), selected_key, serial)
                return
            wx.CallAfter(self._show_voices, vs, None, selected_key, serial)

        threading.Thread(target=work, daemon=True).start()

    def _show_voices(self, vs, err, selected_key=None, serial=None):
        if selected_key is not None and (selected_key != self._engine_key() or serial != self._voice_serial):
            return
        if self._closing:
            return
        if vs is None:
            self.voice_list.Set([f"(Hiba: {err})"])
            self.voices = []
            return
        self.voices = vs
        self.voice_list.Set([v.name for v in vs])
        if vs:
            self.voice_list.SetSelection(0)
        elso = ""
        if vs and getattr(vs[0], "source", ""):
            elso = " " + vs[0].source
        if self._engine_key() == "sherpa" and not vs:
            self.SetStatusText(
                "Nincs Sherpa hang a gépen. A Hangok letöltése gomb Anna, "
                "Berta, Imre és a Supertonic hangot hozza le.")
            if not self._sherpa_offered:
                self._sherpa_offered = True
                wx.CallAfter(self._download_voices)
        else:
            self.SetStatusText(f"{len(vs)} hang betöltve.{elso}")

    def _on_voice_pick(self, _event):
        voice = self._selected_voice()
        if voice and getattr(voice, "source", ""):
            self.SetStatusText(voice.source)

    def _selected_voice(self) -> tts.Voice | None:
        i = self.voice_list.GetSelection()
        return self.voices[i] if 0 <= i < len(self.voices) else None

    # ---- könyv --------------------------------------------------------

    def _on_pick_book(self, e):
        path = valaszto.egy_fajl(
            self, "Könyv kiválasztása", valaszto.KONYV_KITERJESZTESEK,
            wildcard="Könyvek (*.txt;*.docx;*.epub;*.pdf)|"
                     "*.txt;*.docx;*.epub;*.pdf|Minden fájl|*.*")
        if path:
            self.book_txt.SetValue(path)
            self.info_lbl.SetLabel("Könyv beolvasása…")

            def work():
                try:
                    bk = booktext.extract(path)
                except Exception as ex:
                    wx.CallAfter(self.info_lbl.SetLabel, f"Hiba: {ex}")
                    return
                wx.CallAfter(self._book_loaded, bk)

            threading.Thread(target=work, daemon=True).start()

    def _book_loaded(self, bk):
        self.book = bk
        # A fejezetjelölők megszámolása a BETÖLTÖTT könyvben – ebből derül ki,
        # felajánlhatjuk-e a fejezetenkénti darabolást.
        self._fejezet_allapot_frissit()
        fej = ("; %d fejezetjelölő" % self._fejezet_db
               if self._fejezet_db else "")
        self.info_lbl.SetLabel(
            f"„{bk.title}” – {len(bk.sections)} szakasz, "
            f"{bk.chars} karakter{fej}.")
        if self._fejezet_db:
            self._mond("Ebben a szövegben %d fejezetjelölő van, tehát "
                       "fejezetenként is darabolható." % self._fejezet_db)
        if self.melle_chk.GetValue():
            self._hova_mond()     # „a könyv mellé" módban rögtön hallja, hova megy

    def _on_pick_dir(self, e):
        mappa = valaszto.egy_mappa(self, "Célmappa", self.out_txt.GetValue())
        if mappa:
            self.out_txt.SetValue(mappa)

    # ---- darabolás / kimenet-beállítások -------------------------------

    #: hány fejezetjelölő van a betöltött könyvben (0 = nincs)
    _fejezet_db = 0

    def _split_mezo_lathato(self, latszik: bool) -> None:
        # A perc-mező akkor kell, ha darabolunk ÉS nem fejezetenként.
        fejezet_be = bool(getattr(self, "fej_chk", None)
                          and self.fej_chk.IsShown()
                          and self.fej_chk.GetValue())
        for w in (self.split_lbl, self.split_sp):
            w.Show(latszik and not fejezet_be)
        if getattr(self, "fej_chk", None) is not None:
            self.fej_chk.Show(latszik and self._fejezet_db > 0)
        self.Layout()

    def _fejezet_allapot_frissit(self):
        """Hány fejezetjelölő van a betöltött könyvben? Ebből derül ki, hogy
        felajánlhatjuk-e a fejezetenkénti darabolást.

        ⚠️ Felajánlani olyat, ami nem megy, rosszabb a hallgatásnál: ha nincs
        jelölő, a jelölőnégyzet NEM látszik, és a tab-sorrendből is kiesik.
        """
        try:
            self._fejezet_db = (audiobook.fejezet_szamlal(self.book)
                                if self.book else 0)
        except Exception:
            self._fejezet_db = 0
        if self._fejezet_db == 0 and getattr(self, "fej_chk", None) is not None:
            self.fej_chk.SetValue(False)
        self._split_mezo_lathato(self.split_chk.GetValue())

    def _on_fejezet_valt(self, e=None):
        be = self.fej_chk.GetValue()
        self._split_mezo_lathato(self.split_chk.GetValue())
        self._beallitas_ment()
        if be:
            self._mond("Fejezetenkénti darabolás bekapcsolva. %d fejezet van "
                       "a szövegben; ennyi fájl készül, a fejezet címével a "
                       "fájlnévben." % self._fejezet_db)
        else:
            self._mond("Fejezetenkénti darabolás kikapcsolva, a darabolás "
                       "percek szerint megy.")
            self.split_sp.SetFocus()
        self._hova_mond()

    def _on_split_valt(self, e=None):
        be = self.split_chk.GetValue()
        self._split_mezo_lathato(be)
        self._beallitas_ment()
        if be:
            # A megjelenő mezőre RÁ IS UGRUNK, különben vakon keresgélni
            # kellene, hová került az új vezérlő.
            if self.fej_chk.IsShown() and self.fej_chk.GetValue():
                self.fej_chk.SetFocus()
                self._mond("Darabolás bekapcsolva, fejezetenként: %d fejezet. "
                           "A részek külön mappába kerülnek."
                           % self._fejezet_db)
            else:
                self.split_sp.SetFocus()
                self._mond(
                    "Darabolás bekapcsolva. Darab hossza percben: %d. "
                    "A részek külön mappába kerülnek.%s"
                    % (self.split_sp.GetValue(),
                       " A szövegben %d fejezetjelölő van, ezért a "
                       "fejezetenkénti darabolás is választható."
                       % self._fejezet_db if self._fejezet_db else ""))
        else:
            self._mond("Darabolás kikapcsolva, egyetlen fájl készül.")
        self._hova_mond()

    def _beallitas_fajl(self):
        return Path.home() / ".superdl" / "konyvek_keszito.json"

    def _beallitasok_betolt(self):
        d = store.load_json(self._beallitas_fajl(), {}) or {}
        self.hang_chk.SetValue(bool(d.get("hangjelzes", True)))
        self.melle_chk.SetValue(bool(d.get("konyv_melle", False)))
        self.split_chk.SetValue(bool(d.get("darabolas", False)))
        self.fej_chk.SetValue(bool(d.get("fejezetenkent", False)))
        if d.get("darab_perc"):
            try:
                self.split_sp.SetValue(int(d["darab_perc"]))
            except Exception:
                pass
        if d.get("celmappa"):
            self.out_txt.SetValue(str(d["celmappa"]))
        self._split_mezo_lathato(self.split_chk.GetValue())

    def _beallitas_ment(self):
        try:
            store.save_json(self._beallitas_fajl(), {
                "hangjelzes": bool(self.hang_chk.GetValue()),
                "konyv_melle": bool(self.melle_chk.GetValue()),
                "darabolas": bool(self.split_chk.GetValue()),
                "fejezetenkent": bool(self.fej_chk.GetValue()),
                "darab_perc": int(self.split_sp.GetValue()),
                "celmappa": self.out_txt.GetValue()})
        except Exception:
            pass

    def _hova_keszul(self):
        """(kimeneti útvonal, mappa, üzenet) – a tényleges célhely. Egy helyen
        dől el, hogy a készítés és a bemondás UGYANAZT mondja."""
        forras = self.book_txt.GetValue().strip()
        mappa, uzenet = kimenet.celmappa(forras, self.out_txt.GetValue(),
                                         self.melle_chk.GetValue())
        cim = (self.book.title if self.book else
               (self.paste_title.GetValue().strip() or "hangoskonyv"))
        ut = kimenet.kimeneti_ut(mappa, cim, self.split_chk.GetValue())
        return ut, mappa, uzenet

    def _hova_mond(self):
        """Kimondja, hova fog kerülni a kész hangoskönyv – MIELŐTT elindul a
        munka, ne utólag derüljön ki."""
        try:
            ut, mappa, uzenet = self._hova_keszul()
        except Exception:
            return
        szoveg = "A hangoskönyv ide kerül: %s." % ut.parent
        if self.split_chk.GetValue():
            szoveg += " A részek ebbe az almappába."
        if uzenet:
            szoveg += " " + uzenet
        self.SetStatusText(szoveg)
        self._mond(szoveg)

    # ---- előhallgatás -------------------------------------------------

    def _remove_sherpa_voice(self, event):
        from .sherpa_letolt import remove
        if remove(self):
            self._load_voices()

    def _download_voices(self):
        if self._engine_key() != "sherpa":
            self.SetStatusText(
                "A Hangok letöltése a Sherpa felolvasóhoz való. "
                "Válaszd a Sherpa a gépről motort.")
            return
        from .sherpa_letolt import offer
        if offer(self):
            self._load_voices()

    def _magyar_hangok(self):
        from .magyar_hangok import show
        show(self)
        self._load_voices()

    def _stop_preview(self):
        previous = getattr(self, "_preview_cancel", None)
        if previous is not None:
            previous.set()
        self.preview.stop()

    def _preview_error(self, cancel, message):
        if not self._closing and not cancel.is_set():
            self.SetStatusText(message)

    def _on_preview(self):
        v = self._selected_voice()
        if not v:
            self.SetStatusText("Előbb válassz hangot.")
            return
        eng = tts.ENGINES[self._engine_key()]
        key = self.keys.get(self._engine_key(), "")
        pitch, rate = self.pitch_sp.GetValue(), self.rate_sp.GetValue()
        self._stop_preview()
        self.SetStatusText("Hangminta készítése…")

        cancel = self._preview_cancel = threading.Event()

        def work():
            try:
                # EGYEDI név: a fix „sdl_voicetest” miatt két gyors hangteszt
                # (vagy két ablak) egymás fájlját írta felül, és a régi worker
                # a RÉGI beállítású hangot játszotta le. [Herman Tibi AB-P1-08]
                base = os.path.join(tempfile.gettempdir(),
                                    f"sdl_voicetest_{os.getpid()}_"
                                    f"{uuid.uuid4().hex[:8]}")
                from .magyar_catalog import bind_cancel
                with bind_cancel(lambda: cancel.is_set() or self._closing):
                    path = eng.synth(
                        getattr(tts, "PREVIEW_TEXT", _HANGMINTA), v.id, base,
                        pitch=pitch, rate=rate, api_key=key)
            except Exception as ex:
                wx.CallAfter(self._preview_error, cancel, f"Hangteszt hiba: {ex}")
                return
            wx.CallAfter(self._play_preview, path, v.name, cancel)

        threading.Thread(target=work, daemon=True).start()

    def _play_preview(self, path, name, cancel=None):
        if self._closing or (cancel is not None and cancel.is_set()):
            return
        self.SetStatusText(f"Hangminta: {name}")
        self.preview.play(path, title=name)

    # ---- készítés -----------------------------------------------------

    def _on_make(self):
        if self._busy:
            return
        # forrás: a beillesztett szöveg elsőbbséget élvez a fájllal szemben
        paste = self.paste_txt.GetValue().strip()
        if paste:
            title = self.paste_title.GetValue().strip() or "Beillesztett szöveg"
            book = booktext.Book(title=title, sections=[paste])
        elif self.book:
            book = self.book
        else:
            self.SetStatusText("Előbb válassz könyvet, vagy illessz be szöveget.")
            return
        if self.clean_chk.GetValue():
            book = audiobook.clean_book(book)   # felesleges sorok/sortörések ki
        v = self._selected_voice()
        if not v:
            self.SetStatusText("Előbb válassz hangot.")
            return
        eng_key = self._engine_key()
        key = self.keys.get(eng_key, "")
        pitch, rate = self.pitch_sp.GetValue(), self.rate_sp.GetValue()
        # FEJEZETENKÉNT vagy percenként? A fejezetenkénti csak akkor él, ha a
        # jelölőnégyzet látszik (van jelölő a szövegben) ÉS be van kapcsolva.
        fejezetenkent = bool(self.split_chk.GetValue()
                             and self.fej_chk.IsShown()
                             and self.fej_chk.GetValue()
                             and audiobook.fejezet_szamlal(book) > 0)
        split = (0 if fejezetenkent
                 else (self.split_sp.GetValue()
                       if self.split_chk.GetValue() else 0))
        # HOVÁ: a könyv mellé vagy a célmappába; darabolásnál MINDIG almappába.
        forras = self.book_txt.GetValue().strip()
        mappa, uzenet = kimenet.celmappa(forras, self.out_txt.GetValue(),
                                         self.melle_chk.GetValue())
        out_ut = kimenet.kimeneti_ut(mappa, book.title,
                                     bool(split) or fejezetenkent)
        try:
            out_ut.parent.mkdir(parents=True, exist_ok=True)
        except Exception as ex:
            self.SetStatusText("A célmappa nem hozható létre: %s" % ex)
            self._mond("A célmappa nem hozható létre. %s" % ex)
            return
        out = str(out_ut)
        if uzenet:
            self._mond(uzenet)
        self._beallitas_ment()

        self._busy = True
        self._cancel = threading.Event()      # megszakítás-jelző [AB-P0-02]
        self.make_btn.Disable()
        self.stop_btn.Enable()
        self.SetStatusText("Hangoskönyv készítése… ez hosszabb könyvnél "
                           "eltarthat egy ideig.")

        def prog(done, total, state):
            if self._closing:
                return
            pct = int(done / total * 100) if total else 0
            wx.CallAfter(self.gauge.SetValue, pct)
            wx.CallAfter(self.SetStatusText,
                         f"{state}: {done}/{total} ({pct}%)")

        def work():
            try:
                from .magyar_catalog import bind_cancel
                with bind_cancel(self._cancel.is_set):
                    res = audiobook.build(
                        book, eng_key, v.id, out, pitch=pitch, rate=rate,
                        api_key=key, split_minutes=split,
                        fejezetenkent=fejezetenkent, progress=prog,
                        cancel=self._cancel)
            except Exception as ex:
                # A NAPLÓ ELŐBB, mint a felhasználónak szóló üzenet: ha a
                # `_done` bármi miatt elhasalna, a nyom akkor is megmarad.
                # A beállításokat is felírjuk — a hibajelentésből eddig nem
                # derült ki, hogy fejezetenként vagy percenként darabolt-e.
                _log.exception(
                    "A hangoskönyv készítése elhasalt "
                    "(motor=%s, fejezetenként=%s, perc=%s, kimenet=%s)",
                    eng_key, fejezetenkent, split, out)
                wx.CallAfter(self._done, None, str(ex))
                return
            wx.CallAfter(self._done, res, None)

        threading.Thread(target=work, daemon=True).start()

    def _on_stop_make(self):
        """A készítés megszakítása a legközelebbi biztonságos ponton."""
        ev = getattr(self, "_cancel", None)
        if ev is not None and not ev.is_set():
            ev.set()
            self.stop_btn.Disable()
            self.SetStatusText("Leállítás kérve – a program a következő "
                               "biztonságos ponton befejezi.")

    def _done(self, res, err):
        if self._closing:
            return
        self._busy = False
        self.make_btn.Enable()
        self.stop_btn.Disable()
        self.gauge.SetValue(0)
        if err:
            self.SetStatusText(f"Hiba a készítés során: {err}")
            # HANGJELZÉS hibánál is: hosszú könyvnél a felhasználó rég nem a gép
            # előtt ül – eddig a kudarc teljesen néma volt.
            if self.hang_chk.GetValue():
                kimenet.jelzes(False)
            self._mond("A hangoskönyv készítése nem sikerült. %s" % err)
            wx.MessageBox(f"Nem sikerült: {err}", "Hangoskönyv készítő",
                          wx.OK | wx.ICON_ERROR, self)
            return
        mappa = os.path.dirname(res[0])
        msg = (f"Kész! {len(res)} fájl: " + ", ".join(os.path.basename(r)
                                                      for r in res))
        self.SetStatusText(msg)
        if self.hang_chk.GetValue():
            kimenet.jelzes(True)          # rövid fanfár
        elif hasattr(self.main, "_sfx"):
            self.main._sfx("done")
        self._mond("Kész a hangoskönyv: %d fájl. Ide került: %s"
                   % (len(res), mappa))
        wx.MessageBox(msg + f"\n\nMappa: {mappa}",
                      "Hangoskönyv készítő", wx.OK | wx.ICON_INFORMATION, self)

    # ---- súgó / zárás -------------------------------------------------

    def _mond(self, szoveg):
        if not self._closing:
            _mondd(self.main, szoveg)

    def _help(self):
        try:
            from superdl.helpdialog import show_help
            show_help(self, "Hangoskönyv-készítő", HELP)
        except Exception:
            wx.MessageBox(HELP, "Súgó – Hangoskönyv-készítő",
                          wx.OK | wx.ICON_INFORMATION, self)

    def _on_close(self, e):
        # MEGERŐSÍTÉS folyó készítésnél: eddig az ablak bezárása után a
        # worker, a felhő-hívások és az ffmpeg TOVÁBB futottak (fizetős
        # munka, árva folyamatok). [Herman Tibi AB-P0-02]
        if self._busy and not self._closing:
            ans = wx.MessageBox(
                "A hangoskönyv készítése FOLYAMATBAN van. Ha most "
                "bezárod, a program leállítja és a félkész fájlok "
                "törlődnek.\n\nBiztosan bezárod?",
                "Hangoskönyv készítő – folyamatban",
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self)
            if ans != wx.YES:
                if e.CanVeto():
                    e.Veto()
                return
            ev = getattr(self, "_cancel", None)
            if ev is not None:
                ev.set()      # a worker a következő ponton kilép
        self._closing = True         # a folyó háttérfeladat callbackje már kilép
        try:
            self._stop_preview()
        except Exception:
            pass
        if getattr(self.main, "_book_win", None) is self:
            self.main._book_win = None
        e.Skip()
