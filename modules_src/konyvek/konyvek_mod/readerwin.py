"""Élő könyvolvasó ablak: a könyvet a programban olvastatja fel, és könyvenként
megjegyzi, hol tartottál (könyvjelző) – onnan folytatható.

Akadálymentes: logikus fókusz-sorrend, minden vezérlő gombbal ÉS billentyűvel
elérhető. A felolvasás Sherpa (a gépen lévő nyílt Piper és Supertonic hangok), SAPI
vagy Edge neurális hanggal, fájlba konvertálás nélkül szól.
"""

import logging
import os
import tempfile
import threading
import uuid

import wx

from superdl import audiobook, booktext, tts   # megosztott backend a Core-ból
from superdl.audioengine import Player
from .readengine import ReadEngine             # a felolvasó-motor a modulban van
from . import valaszto                         # beépített fájlválasztó

_log = logging.getLogger("superdl.module.konyvek")

_HANGMINTA = (
    "Ma szép idő van. "
    "A vessző után, ahogy most hallod, a hangsúly megáll egy pillanatra. "
    "Figyelj ide! "
    "Így szoktam kérdezni?"
)
from .magyar_catalog import ensure as ensure_magyar, home as magyar_home
ensure_magyar()
READ_ENGINE_KEYS = [k for k in ("sherpa", "magyar_helyi", "sapi", "edge") if k in tts.ENGINES]
WILDCARD = ("Könyvek|*.txt;*.docx;*.epub;*.pdf|Szöveg (*.txt)|*.txt|"
            "Word (*.docx)|*.docx|EPUB (*.epub)|*.epub|PDF (*.pdf)|*.pdf|"
            "Minden fájl|*.*")

HELP = """KÖNYVOLVASÓ (élő felolvasás)

MIRE VALÓ
Könyv (TXT, DOCX, EPUB, PDF) FELOLVASÁSA a programban, magyar hanggal,
könyvjelzővel (folytatható), alvás-időzítővel.

LÉPÉSRŐL LÉPÉSRE (vakon is)
1. „Könyv megnyitása” – válaszd ki a könyvet (vagy a könyvtárból Enterrel).
2. Válassz „Felolvasó”-t és „Hang”-ot (alapból magyar hangot kínál). A hang
   után a Tab a „Hang meghallgatása” gombra visz: pont, vessző, felkiáltójel
   és kérdőjel is elhangzik. Utána állítsd a tempót és a magasságot.
3. Felolvasás/folytatás: F5. Szünet: Ctrl+Szóköz. Leállítás: Esc.
4. Mondatlépés: Ctrl+bal / Ctrl+jobb nyíl. A program megjegyzi, hol tartottál –
   legközelebb onnan folytatja.
5. Alvás-időzítő: a végén lassan elhalkul és elalvási pontokat ment, amik közt
   később ugrálhatsz.

GYORSBILLENTYŰK
F1 – súgó.  F5 – felolvasás/folytatás.  Ctrl+Szóköz – szünet.  Esc – leállítás.
Ctrl+bal / Ctrl+jobb – előző/következő mondat.

TIPP
A magyar Edge hang szép és ingyenes (internet kell). Offline a gépeden lévő
Sherpa-hangok (Piper Anna, Berta, Imre és a Supertonic) és a SAPI magyar hang
is megy. A Sherpa-sorokban a készítő és a licenc is benne van."""


from .magyar_help import HANGOK_HELP
HELP += "\n\n" + HANGOK_HELP


class _BookmarkDialog(wx.Dialog):
    """Egy könyv nevesített könyvjelzői: ugrás vagy törlés. A kiválasztott (ugrás)
    a `valasztott` mezőben jön vissza, ha OK-val zárták."""

    def __init__(self, parent, store, book_path):
        super().__init__(parent, title="Könyvjelzők", size=(560, 420))
        self._store = store
        self._path = book_path
        self.valasztott = None
        p = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(wx.StaticText(p, label="&Könyvjelzők ehhez a könyvhöz (Enter: "
                            "ugrás, Delete: törlés):"), 0, wx.ALL, 8)
        self.lista = wx.ListBox(p)
        self.lista.SetName("Könyvjelzők")
        self.lista.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self._ugras())
        self.lista.Bind(wx.EVT_KEY_DOWN, self._on_key)
        v.Add(self.lista, 1, wx.EXPAND | wx.ALL, 8)
        s = wx.BoxSizer(wx.HORIZONTAL)
        b_ug = wx.Button(p, wx.ID_OK, label="&Ugrás ide")
        b_ug.Bind(wx.EVT_BUTTON, lambda e: self._ugras())
        b_tor = wx.Button(p, label="&Törlés")
        b_tor.Bind(wx.EVT_BUTTON, lambda e: self._torol())
        b_be = wx.Button(p, wx.ID_CANCEL, label="&Bezárás")
        s.Add(b_ug, 0, wx.RIGHT, 6)
        s.Add(b_tor, 0, wx.RIGHT, 6)
        s.Add(b_be, 0)
        v.Add(s, 0, wx.ALL, 8)
        p.SetSizer(v)
        self._frissit()
        wx.CallAfter(self.lista.SetFocus)

    def _frissit(self):
        self._items = self._store.for_book(self._path)
        self.lista.Clear()
        for b in self._items:
            cimke = (b.label + " – ") if b.label else ""
            elozetes = (b.preview or "").strip()[:50] or "(nincs előnézet)"
            self.lista.Append(f"{cimke}{elozetes}")
        if self._items:
            self.lista.SetSelection(0)

    def _on_key(self, e):
        kc = e.GetKeyCode()
        if kc in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self._ugras()
        elif kc == wx.WXK_DELETE:
            self._torol()
        else:
            e.Skip()

    def _ugras(self):
        i = self.lista.GetSelection()
        if 0 <= i < len(self._items):
            self.valasztott = self._items[i]
            self.EndModal(wx.ID_OK)

    def _torol(self):
        i = self.lista.GetSelection()
        if 0 <= i < len(self._items):
            b = self._items[i]
            self._store.remove(b.book, b.created)
            self._frissit()


class ReaderFrame(wx.Frame):
    def __init__(self, main, open_path: str = "", text: str = "", title=""):
        super().__init__(main, title="SuperDL – Könyvolvasó", size=(940, 720))
        self.main = main
        self._closing = False        # zárás alatt a háttér-callbackek kilépnek
        self.lib = main.library
        self.engine = ReadEngine(
            on_state=lambda d: wx.CallAfter(self._on_state, d))
        self._path = ""
        self._title = ""
        self._voices: list[tts.Voice] = []
        self.preview = Player()
        self._sherpa_offered = False
        self.sleep = None                       # az aktív SleepTimer
        self._sleep_points: list[int] = []      # elalvási pontok (char-pozíciók)

        self._build()
        self._reload_library()
        self.CreateStatusBar()
        self.SetStatusText("Nyiss meg egy könyvet, vagy válassz a könyvtárból. "
                           "Lejátszás/Folytatás: F5. Szünet: Ctrl+szóköz.")
        self.Bind(wx.EVT_CLOSE, self._on_close)

        self.save_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self._save_bookmark(), self.save_timer)
        self.save_timer.Start(8000)

        self._load_voices()
        if text:
            self._set_book(open_path or f"(beillesztett) {title}", text,
                           title or "Beillesztett szöveg")
        elif open_path:
            self._open_path(open_path)

    # ---- felépítés ----------------------------------------------------

    def _build(self):
        p = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)

        top = wx.BoxSizer(wx.HORIZONTAL)
        b_open = wx.Button(p, label="Könyv meg&nyitása…")
        b_open.Bind(wx.EVT_BUTTON, lambda e: self._on_open())
        self.title_lbl = wx.StaticText(p, label="Nincs megnyitott könyv.")
        self.clean_chk = wx.CheckBox(p, label="Felesleges sorok &tisztítása")
        self.clean_chk.SetName(
            "A felolvasás előtt összevonja a kettévágott szavakat és a kemény "
            "sortöréseket, és kihagyja az üres sorokat és oldalszámokat")
        self.clean_chk.SetValue(True)
        self.clean_chk.Bind(wx.EVT_CHECKBOX, lambda e: self._reapply_clean())
        top.Add(b_open, 0, wx.RIGHT, 8)
        top.Add(self.clean_chk, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        top.Add(self.title_lbl, 1, wx.ALIGN_CENTER_VERTICAL)
        v.Add(top, 0, wx.EXPAND | wx.ALL, 8)

        # felolvasó + hang
        eng = wx.BoxSizer(wx.HORIZONTAL)
        eng.Add(wx.StaticText(p, label="&Felolvasó:"), 0,
                wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.engine_ch = wx.Choice(
            p, choices=[tts.ENGINES[k].name for k in READ_ENGINE_KEYS])
        self.engine_ch.SetSelection(
            READ_ENGINE_KEYS.index("magyar_helyi") if magyar_home().joinpath("READY.json").is_file() else READ_ENGINE_KEYS.index("edge") if "edge" in READ_ENGINE_KEYS else 0)
        self.engine_ch.SetName("Felolvasó motor")
        self.engine_ch.Bind(wx.EVT_CHOICE, lambda e: self._load_voices())
        eng.Add(self.engine_ch, 0, wx.RIGHT, 10)
        eng.Add(wx.StaticText(p, label="&Hang:"), 0,
                wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.voice_ch = wx.Choice(p, choices=["(hangok betöltése…)"])
        self.voice_ch.SetName("Hang választása")
        self.voice_ch.Bind(wx.EVT_CHOICE, self._on_voice_pick)
        eng.Add(self.voice_ch, 1, wx.RIGHT, 6)
        b_hear = wx.Button(p, label="Hang meghallgatása")
        b_hear.SetName("Hang meghallgatása")
        b_hear.Bind(wx.EVT_BUTTON, lambda e: self._on_preview())
        eng.Add(b_hear, 0, wx.RIGHT, 6)
        self.b_download = wx.Button(p, label="Hangok letöltése")
        self.b_download.SetName("Hangok letöltése")
        self.b_download.Bind(wx.EVT_BUTTON, lambda e: self._download_voices())
        eng.Add(self.b_download, 0, wx.RIGHT, 10)
        b_remove = wx.Button(p, label="Sherpa hang &eltávolítása")
        b_remove.SetName("Sherpa hang eltávolítása")
        b_remove.Bind(wx.EVT_BUTTON, self._remove_sherpa_voice)
        eng.Add(b_remove, 0, wx.RIGHT, 6)
        b_magyar = wx.Button(p, label="Magyar hangok és fo&rrások…")
        b_magyar.SetName("Magyar hangok hozzáadása és forrásainak megismerése")
        b_magyar.Bind(wx.EVT_BUTTON, lambda e: self._magyar_hangok())
        eng.Add(wx.StaticText(p, label="&Tempó:"), 0,
                wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.rate_spin = wx.SpinCtrl(p, min=-10, max=10, initial=0, size=(60, -1))
        self.rate_spin.SetName("Beszédtempó mínusz tíztől plusz tízig")
        eng.Add(self.rate_spin, 0, wx.RIGHT, 10)
        eng.Add(wx.StaticText(p, label="Hangma&gasság:"), 0,
                wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.pitch_spin = wx.SpinCtrl(p, min=-10, max=10, initial=0, size=(60, -1))
        self.pitch_spin.SetName("Hangmagasság mínusz tíztől plusz tízig")
        eng.Add(self.pitch_spin, 0)
        v.Add(eng, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        v.Add(b_magyar, 0, wx.LEFT | wx.BOTTOM, 8)

        # vezérlők
        ctl = wx.BoxSizer(wx.HORIZONTAL)
        for label, fn in (
                ("&Folytatás / Lejátszás (F5)", lambda e: self._play_resume()),
                ("&Elölről", lambda e: self._play_from(0)),
                ("&Szünet (Ctrl+szóköz)", lambda e: self._toggle()),
                ("&Leállítás (Esc)", lambda e: self._stop()),
                ("Előző &mondat", lambda e: self.engine.skip(-1)),
                ("&Következő mondat", lambda e: self.engine.skip(1)),
                ("Köny&vjelző ide (Ctrl+B)", lambda e: self._add_bookmark()),
                ("Könyvj&elzők… (Ctrl+Shift+B)",
                 lambda e: self._show_bookmarks())):
            b = wx.Button(p, label=label)
            b.Bind(wx.EVT_BUTTON, fn)
            ctl.Add(b, 0, wx.RIGHT, 5)
        v.Add(ctl, 0, wx.LEFT | wx.BOTTOM, 8)

        self.now_lbl = wx.StaticText(p, label="")
        self.now_lbl.SetName("Most felolvasott mondat")
        v.Add(self.now_lbl, 0, wx.LEFT | wx.BOTTOM, 8)

        # alvás-időzítő: ennyi idő után lassan elhalkul és leáll; közben négy
        # „elalvási pontot" ment, amelyek közt reggel ugrálni lehet
        sl = wx.BoxSizer(wx.HORIZONTAL)
        sl.Add(wx.StaticText(p, label="&Alvás-időzítő:"), 0,
               wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.sleep_ch = wx.Choice(p, choices=[
            "Kikapcsolva", "15 perc", "30 perc", "45 perc", "60 perc",
            "90 perc"])
        self.sleep_ch.SetSelection(0)
        self.sleep_ch.SetName("Alvás-időzítő perc")
        self.sleep_ch.Bind(wx.EVT_CHOICE, lambda e: self._on_sleep_choice())
        sl.Add(self.sleep_ch, 0, wx.RIGHT, 10)
        b_sp_prev = wx.Button(p, label="Előző elalvási &pont")
        b_sp_prev.Bind(wx.EVT_BUTTON, lambda e: self._jump_sleep_point(-1))
        b_sp_next = wx.Button(p, label="Következő elalvási p&ont")
        b_sp_next.Bind(wx.EVT_BUTTON, lambda e: self._jump_sleep_point(1))
        sl.Add(b_sp_prev, 0, wx.RIGHT, 5)
        sl.Add(b_sp_next, 0)
        v.Add(sl, 0, wx.LEFT | wx.BOTTOM, 8)

        v.Add(wx.StaticText(p, label="Könyv s&zövege (csak olvasható):"),
              0, wx.LEFT, 8)
        self.text = wx.TextCtrl(
            p, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_BESTWRAP)
        self.text.SetName("Könyv szövege")
        v.Add(self.text, 3, wx.EXPAND | wx.ALL, 8)

        v.Add(wx.StaticText(p, label="Köny&vtár (Enter: megnyitás és "
              "folytatás, Delete: törlés):"), 0, wx.LEFT, 8)
        self.lib_list = wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.lib_list.SetName("Könyvtár")
        self.lib_list.InsertColumn(0, "Könyv", width=560)
        self.lib_list.InsertColumn(1, "Hol tartok", width=120)
        self.lib_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED,
                           lambda e: self._open_from_library())
        self.lib_list.Bind(wx.EVT_KEY_DOWN, self._on_lib_key)
        v.Add(self.lib_list, 2, wx.EXPAND | wx.ALL, 8)
        p.SetSizer(v)

        ids = {k: wx.NewIdRef() for k in
               ("play", "pause", "stop", "prev", "next", "help", "bm", "bmlist")}
        self.Bind(wx.EVT_MENU, lambda e: self._play_resume(), id=ids["play"])
        self.Bind(wx.EVT_MENU, lambda e: self._toggle(), id=ids["pause"])
        self.Bind(wx.EVT_MENU, lambda e: self._stop(), id=ids["stop"])
        self.Bind(wx.EVT_MENU, lambda e: self.engine.skip(-1), id=ids["prev"])
        self.Bind(wx.EVT_MENU, lambda e: self.engine.skip(1), id=ids["next"])
        self.Bind(wx.EVT_MENU, lambda e: self._help(), id=ids["help"])
        self.Bind(wx.EVT_MENU, lambda e: self._add_bookmark(), id=ids["bm"])
        self.Bind(wx.EVT_MENU, lambda e: self._show_bookmarks(), id=ids["bmlist"])
        self.SetAcceleratorTable(wx.AcceleratorTable([
            (wx.ACCEL_NORMAL, wx.WXK_F5, ids["play"]),
            (wx.ACCEL_CTRL, wx.WXK_SPACE, ids["pause"]),
            (wx.ACCEL_NORMAL, wx.WXK_ESCAPE, ids["stop"]),
            (wx.ACCEL_CTRL, wx.WXK_LEFT, ids["prev"]),
            (wx.ACCEL_CTRL, wx.WXK_RIGHT, ids["next"]),
            (wx.ACCEL_NORMAL, wx.WXK_F1, ids["help"]),
            (wx.ACCEL_CTRL, ord('B'), ids["bm"]),
            (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord('B'), ids["bmlist"]),
        ]))

    def _help(self):
        try:
            from superdl.helpdialog import show_help
            show_help(self, "Könyvolvasó", HELP)
        except Exception:
            wx.MessageBox(HELP, "Súgó – Könyvolvasó",
                          wx.OK | wx.ICON_INFORMATION, self)

    # ---- hangok -------------------------------------------------------

    def _engine_key(self) -> str:
        return READ_ENGINE_KEYS[self.engine_ch.GetSelection()]

    def _load_voices(self):
        key = self._engine_key()
        self.voice_ch.Set(["(hangok betöltése…)"])
        self.voice_ch.SetSelection(0)

        def work():
            try:
                vs = tts.ENGINES[key].voices("")
            except Exception as e:
                wx.CallAfter(self.SetStatusText, f"Hangok hiba: {e}")
                return
            wx.CallAfter(self._show_voices, key, vs)

        threading.Thread(target=work, daemon=True).start()

    def _show_voices(self, key, vs):
        if self._closing:
            return
        if key != self._engine_key():
            return
        self._voices = [v for v in vs if getattr(v, "playable", True)]
        self.voice_ch.Set([v.name for v in self._voices] or ["(nincs hang)"])
        # alapból egy magyar hangot választunk
        idx = next((i for i, v in enumerate(self._voices)
                    if v.lang.lower().startswith("hu")
                    or "hungar" in v.name.lower()
                    or "magyar" in v.name.lower()), 0)
        if self._voices:
            self.voice_ch.SetSelection(idx)
        elso = self._voices[idx] if self._voices else None
        forras = ""
        if elso and getattr(elso, "source", ""):
            forras = " " + elso.source
        if key == "sherpa" and not self._voices:
            self.SetStatusText(
                "Nincs Sherpa hang a gépen. A Hangok letöltése gomb Anna, "
                "Berta, Imre és a Supertonic hangot hozza le.")
            if not self._sherpa_offered:
                self._sherpa_offered = True
                wx.CallAfter(self._download_voices)
        else:
            self.SetStatusText(f"{len(self._voices)} hang betöltve.{forras}")

    def _on_voice_pick(self, _event):
        i = self.voice_ch.GetSelection()
        if 0 <= i < len(self._voices) and getattr(self._voices[i], "source", ""):
            self.SetStatusText(self._voices[i].source)

    def _voice_id(self) -> str:
        i = self.voice_ch.GetSelection()
        return self._voices[i].id if 0 <= i < len(self._voices) else ""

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
        i = self.voice_ch.GetSelection()
        if not (0 <= i < len(self._voices)):
            self.SetStatusText("Előbb válassz hangot.")
            return
        voice = self._voices[i]
        eng = tts.ENGINES[self._engine_key()]
        pitch, rate = self.pitch_spin.GetValue(), self.rate_spin.GetValue()
        self._stop_preview()
        self.SetStatusText("Hangminta készítése…")

        cancel = self._preview_cancel = threading.Event()

        def work():
            try:
                base = os.path.join(tempfile.gettempdir(),
                                    f"sdl_readtest_{os.getpid()}_"
                                    f"{uuid.uuid4().hex[:8]}")
                from .magyar_catalog import bind_cancel
                with bind_cancel(lambda: cancel.is_set() or self._closing):
                    path = eng.synth(getattr(tts, "PREVIEW_TEXT", _HANGMINTA),
                                     voice.id, base, pitch=pitch, rate=rate)
            except Exception as ex:
                wx.CallAfter(self._preview_error, cancel, f"Hang meghallgatása hiba: {ex}")
                return
            wx.CallAfter(self._play_preview, path, voice.name, cancel)

        threading.Thread(target=work, daemon=True).start()

    def _play_preview(self, path, name, cancel=None):
        if self._closing or (cancel is not None and cancel.is_set()):
            return
        self.SetStatusText(f"Hang meghallgatása: {name}")
        self.preview.play(path, title=name)

    # ---- könyv megnyitása ---------------------------------------------

    def _on_open(self):
        ut = valaszto.egy_fajl(self, "Könyv megnyitása",
                               valaszto.KONYV_KITERJESZTESEK,
                               wildcard=WILDCARD)
        if ut:
            self._open_path(ut)

    def open_file(self, path):
        """Fájltársításból: a könyv azonnal beolvasódik."""
        if path:
            self._open_path(path)

    def _open_path(self, path):
        self.SetStatusText(f"Könyv beolvasása: {os.path.basename(path)} …")

        def work():
            try:
                book = booktext.extract(path)
                text = book.text
                title = book.title or os.path.basename(path)
            except Exception as e:
                wx.CallAfter(self.SetStatusText, f"Nem olvasható: {e}")
                return
            wx.CallAfter(self._set_book, path, text, title)

        threading.Thread(target=work, daemon=True).start()

    def _reapply_clean(self):
        """A tisztítás-kapcsoló átállításakor a megnyitott könyvet újratölti a
        nyers szövegből (a kijelzés, a motor és a könyvjelző együtt marad)."""
        raw = getattr(self, "_raw_text", None)
        if raw is not None:
            self._set_book(self._path, raw, self._title)

    def _set_book(self, path, text, title):
        if self._closing:
            return
        elozo_ut = self._path                    # a prompt csak ÚJ könyvnél kell
        self.engine.stop()
        if self.sleep and self.sleep.active():   # új könyv → futó időzítő lemond
            self.sleep.cancel()
            self.sleep = None
            self.sleep_ch.SetSelection(0)
        self._path, self._title = path, title
        self._raw_text = text                    # nyers szöveg a kapcsoló újra-alkalmazásához
        if self.clean_chk.GetValue():
            text = audiobook.clean_for_speech(text)
        self.engine.load(text)
        self.title_lbl.SetLabel(f"Könyv: {title}  "
                                f"({self.engine.chunk_count()} mondat)")
        self.text.SetValue(text)
        self.text.SetInsertionPoint(0)
        bm = self.lib.get(path)
        self._sleep_points = list(bm.sleep_points) if bm else []
        if bm and bm.pos_char > 0:
            sp = (f" {len(self._sleep_points)} elalvási pont mentve."
                  if self._sleep_points else "")
            self.SetStatusText(f"„{title}” megnyitva. Korábban itt tartottál: "
                               f"kb. {bm.percent()}%. Folytatás: F5.{sp}")
            # a korábbi motor/hang/beállítás visszaállítása
            if bm.engine_key in READ_ENGINE_KEYS:
                self.engine_ch.SetSelection(READ_ENGINE_KEYS.index(bm.engine_key))
                self._load_voices()
            self.rate_spin.SetValue(bm.rate)
            self.pitch_spin.SetValue(bm.pitch)
        else:
            self.SetStatusText(f"„{title}” megnyitva, "
                               f"{self.engine.chunk_count()} mondat. "
                               "Lejátszás: F5.")
        if path != elozo_ut:
            wx.CallAfter(self._maybe_prompt_send_to_phone, path, title)

    # ---- vezérlés -----------------------------------------------------

    def _start_at(self, from_char):
        vid = self._voice_id()
        if not vid:
            self.SetStatusText("Még töltődnek a hangok – egy pillanat, "
                               "majd nyomd újra az F5-öt.")
            return
        self.engine.start(
            from_char=from_char, engine_key=self._engine_key(),
            voice_id=vid, rate=self.rate_spin.GetValue(),
            pitch=self.pitch_spin.GetValue())

    def _play_resume(self):
        if self.engine.is_active() and self.engine.is_paused():
            self.engine.resume()
            self.SetStatusText("Folytatás.")
            return
        if self.engine.is_active():
            return
        bm = self.lib.get(self._path) if self._path else None
        self._start_at(bm.pos_char if bm else 0)

    def _play_from(self, from_char):
        self._start_at(from_char)

    # ---- alvás-időzítő ------------------------------------------------

    SLEEP_MIN = [0, 15, 30, 45, 60, 90]

    def _on_sleep_choice(self):
        if self.sleep and self.sleep.active():
            self.sleep.cancel()
            self.sleep = None
        mins = self.SLEEP_MIN[self.sleep_ch.GetSelection()]
        if mins <= 0:
            self.SetStatusText("Alvás-időzítő kikapcsolva.")
            return
        from .sleeptimer import SleepTimer
        # A 0.0 hangerő ÉRVÉNYES érték: az `or 0.7` a szándékos némítást
        # 0,7-re állította vissza, és az alvás-időzítő után megszólalt a hang.
        # [Herman Tibi READ-P1-14]
        _v = getattr(self.engine.player, "volume", None)
        self._base_vol = 0.7 if _v is None else float(_v)
        self.sleep = SleepTimer(
            mins * 60,
            on_mark=lambda q: wx.CallAfter(self._sleep_mark, q),
            on_fade=lambda lv: self.engine.player.set_volume(self._base_vol * lv),
            on_finish=lambda: wx.CallAfter(self._sleep_finish),
            fade_s=25.0)
        self.sleep.start()
        self.SetStatusText(
            f"Alvás-időzítő bekapcsolva: {mins} perc. A vége előtt lassan "
            "elhalkul, és négy elalvási pontot ment, amelyek közt reggel "
            "ugrálhatsz.")

    def _sleep_mark(self, q):
        pos = self.engine.position_char()
        if pos not in self._sleep_points:
            self._sleep_points.append(pos)
        self._save_bookmark()                  # létrehozza/frissíti a könyvjelzőt
        bm = self.lib.get(self._path) if self._path else None
        if bm:
            bm.sleep_points = sorted(set(self._sleep_points))
            self.lib.save()
        pct = round(pos / max(1, self.engine.total_chars) * 100)
        self.SetStatusText(f"Elalvási pont {q} a négyből elmentve "
                           f"(kb. {pct}%).")

    def _sleep_finish(self):
        if self._closing:
            return
        self._save_bookmark()
        self.engine.stop()
        self.engine.player.set_volume(self._base_vol)   # vissza normál hangerőre
        self.sleep = None
        self.sleep_ch.SetSelection(0)
        self.SetStatusText(
            "Az alvás-időzítő letelt, a felolvasás leállt. Reggel ugyanezt a "
            "könyvet megnyitva az „Előző/Következő elalvási pont” gombbal "
            "ugrálhatsz a mentett pontok között.")

    def _jump_sleep_point(self, direction):
        pts = sorted(set(self._sleep_points))
        if not pts:
            self.SetStatusText("Ehhez a könyvhöz még nincsenek elalvási "
                               "pontok (az alvás-időzítő menti őket).")
            return
        cur = self.engine.position_char()
        if direction > 0:
            target = next((p for p in pts if p > cur + 5), pts[-1])
        else:
            target = next((p for p in reversed(pts) if p < cur - 5), pts[0])
        self._play_from(target)
        idx = pts.index(target) + 1
        pct = round(target / max(1, self.engine.total_chars) * 100)
        self.SetStatusText(f"Ugrás a(z) {idx}. elalvási pontra a "
                           f"{len(pts)}-ből (kb. {pct}%).")

    def _toggle(self):
        if not self.engine.is_active():
            return
        paused = self.engine.toggle_pause()
        self.SetStatusText("Szünet." if paused else "Folytatás.")
        if paused:
            self._save_bookmark()

    def _stop(self):
        self._stop_preview()
        if self.engine.is_active():
            self._save_bookmark()
            self.engine.stop()
            self.SetStatusText("Leállítva. A könyvjelző elmentve.")

    # ---- állapot / könyvjelző -----------------------------------------

    def _on_state(self, d):
        if self._closing:
            return
        if d.get("error"):
            self.SetStatusText(f"Felolvasási hiba: {d['error']}")
            return
        if d.get("done"):
            self.now_lbl.SetLabel("")
            self.SetStatusText("A könyv végére értem.")
            if self._path:
                self.lib.upsert(
                    self._path, title=self._title, engine_key=self._engine_key(),
                    voice_id=self._voice_id(), rate=self.rate_spin.GetValue(),
                    pitch=self.pitch_spin.GetValue(),
                    pos_char=self.engine.total_chars,
                    total_chars=self.engine.total_chars)
                self._reload_library()
            return
        if d.get("playing"):
            i, n, pct = d.get("idx", 0), d.get("total", 0), d.get("pct", 0)
            self.SetStatusText(f"Felolvasás: {i + 1} / {n} mondat, kb. {pct}%.")
            snippet = (d.get("text", "") or "")[:120]
            self.now_lbl.SetLabel(snippet)

    def _save_bookmark(self):
        if not self._path or not self.engine.chunk_count():
            return
        self.lib.upsert(
            self._path, title=self._title, engine_key=self._engine_key(),
            voice_id=self._voice_id(), rate=self.rate_spin.GetValue(),
            pitch=self.pitch_spin.GetValue(),
            pos_char=self.engine.position_char(),
            total_chars=self.engine.total_chars)

    # ---- nevesített, szinkronizálható könyvjelzők ---------------------

    def _bm_store(self):
        return getattr(self.main, "bookmarks", None)

    def _aktualis_pozicio(self):
        """A pillanatnyi olvasási hely (karakter). Ha még nem indult a felolvasás,
        a korábbi folytatási pozíció."""
        pos = self.engine.position_char() if self.engine.chunk_count() else 0
        if not pos and self._path:
            bm = self.lib.get(self._path)
            if bm:
                pos = bm.pos_char
        return max(0, int(pos or 0))

    def _preview_at(self, pos):
        t = self.text.GetValue()
        return t[pos:pos + 120].strip()

    def _add_bookmark(self):
        store = self._bm_store()
        if store is None or not self._path:
            self.SetStatusText("Nincs megnyitott könyv, vagy a könyvjelző-tár "
                               "nem érhető el.")
            return
        pos = self._aktualis_pozicio()
        prev = self._preview_at(pos)
        store.add(self._path, title=self._title, char=pos, preview=prev)
        total = max(1, self.engine.total_chars or len(self.text.GetValue()) or 1)
        self.SetStatusText(
            f"Könyvjelző elmentve kb. {round(pos / total * 100)}%-nál"
            + (f": „{prev[:40]}…”" if prev else ".")
            + " (Az Átjáróban szinkronizálhatod a telefonnal.)")

    def _show_bookmarks(self):
        store = self._bm_store()
        if store is None or not self._path:
            self.SetStatusText("Nincs megnyitott könyv.")
            return
        if not store.for_book(self._path):
            self.SetStatusText("Ehhez a könyvhöz még nincs könyvjelző – tegyél le "
                               "egyet a Ctrl+B-vel.")
            return
        dlg = _BookmarkDialog(self, store, self._path)
        valasztott = dlg.ShowModal()
        cel = dlg.valasztott
        dlg.Destroy()
        if valasztott == wx.ID_OK and cel is not None:
            self._jump_bookmark(cel)

    def _jump_bookmark(self, bm):
        """A könyvjelzőhöz ugrás: ELSŐSORBAN a preview-szöveg alapján keresi meg a
        helyet (ez eszközök közt is pontos), és csak végszükségből a char-offset."""
        t = self.text.GetValue()
        pos = -1
        kulcs = (bm.preview or "").strip()[:60]
        if kulcs:
            pos = t.find(kulcs)
        if pos < 0:
            pos = min(max(0, int(bm.char or 0)), max(0, len(t) - 1))
        self._play_from(pos)
        total = max(1, len(t))
        self.SetStatusText(f"Ugrás a könyvjelzőhöz, kb. {round(pos / total * 100)}%.")

    def _maybe_prompt_send_to_phone(self, path, title):
        """Ha az utolsó telefon-szinkron szerint ez a könyv NINCS a telefonon,
        felajánlja az átküldést az Átjáróval. Ha még sose szinkronizáltunk
        (üres a gyorsítótár), nem zavar."""
        if not path or path.startswith("(beillesztett)"):
            return
        # ⚠️ A `modules_src.…` útvonal CSAK a forrásfában létezik. A kiadott
        # programban a modulok a ~/.superdl/modules/<id>/ alá kerülnek, és a
        # modkit a belépési csomagot (itt: `atjaro_mod`) teszi a sys.path-ra.
        # Emiatt ez a felajánlás a kiadott programban SOHA nem futott le: a
        # néma `except` elnyelte az ImportErrort. Előbb a futásidejű nevet
        # próbáljuk, a forrásfás alak csak tartalék (fejlesztés, tesztek).
        try:
            try:
                from atjaro_mod import atjaro_core as AC
            except ImportError:
                from modules_src.atjaro.atjaro_mod import atjaro_core as AC
        except ImportError:
            return                     # az Átjáró modul nincs telepítve
        try:
            tel = AC.telefon_konyvek_betolt()
        except Exception:
            _log.exception("A telefon-könyvlista beolvasása nem sikerült")
            return
        if not tel:                                    # még nem szinkronizáltunk
            return
        if os.path.basename(path).lower() in tel:      # már a telefonon van
            return
        valasz = wx.MessageBox(
            f"Ez a könyv („{title}”) az utolsó szinkron szerint nincs a "
            "telefonodon. Átküldjem az Átjáróval, hogy ott is olvashasd és a "
            "könyvjelzők összeérjenek?",
            "Átküldés a telefonra?", wx.YES_NO | wx.ICON_QUESTION, self)
        if valasz == wx.YES:
            self._open_atjaro_send(path)

    def _open_atjaro_send(self, path):
        host = getattr(self.main, "_module_host", None)
        try:
            win = host.open_window("atjaro_module") if host else None
        except Exception:
            win = None
        if win is not None and hasattr(win, "konyv_kuldes_elokeszit"):
            win.konyv_kuldes_elokeszit(path)
        else:
            self.SetStatusText("Nyisd meg az Átjárót (Eszközök → Átjáró), és a "
                               "📖 Könyv küldése gombbal küldd át.")

    # ---- könyvtár -----------------------------------------------------

    def _reload_library(self):
        self._recent = self.lib.recent()
        self.lib_list.DeleteAllItems()
        for b in self._recent:
            i = self.lib_list.InsertItem(self.lib_list.GetItemCount(),
                                         b.title or b.path)
            self.lib_list.SetItem(i, 1, f"kb. {b.percent()}%")

    def _open_from_library(self):
        i = self.lib_list.GetFirstSelected()
        if 0 <= i < len(self._recent):
            b = self._recent[i]
            if os.path.isfile(b.path):
                self._open_path(b.path)
            else:
                self.SetStatusText(f"A fájl nem található: {b.path}")

    def _on_lib_key(self, e):
        if e.GetKeyCode() == wx.WXK_DELETE:
            i = self.lib_list.GetFirstSelected()
            if 0 <= i < len(self._recent):
                self.lib.remove(self._recent[i].path)
                self._reload_library()
        else:
            e.Skip()

    def _on_close(self, e):
        self._closing = True
        self.save_timer.Stop()
        if self.sleep and self.sleep.active():
            self.sleep.cancel()
        self._save_bookmark()
        try:
            self._stop_preview()
            self.engine.stop()
        except Exception:
            pass
        if getattr(self.main, "_reader_win", None) is self:
            self.main._reader_win = None
        e.Skip()
