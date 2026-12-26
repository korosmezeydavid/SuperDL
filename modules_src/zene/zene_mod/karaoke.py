# -*- coding: utf-8 -*-
"""Karaoke: az énekes leválasztása helyben futó mesterséges intelligenciával.

A modell a Deezer Spleeter két sávos változata (MIT), a futtató a sherpa-onnx
(Apache 2.0) – ugyanaz a motor és ugyanaz a mappa, amit a SuperDL letölthető
hangjai használnak. Aki azokat már letöltötte, annak csak a modell kell.
Semmi nem megy fel a netre. A primitív középkioltás szándékosan nincs itt.

Egy szám feldolgozása SZELETENKÉNT megy, átfedéssel: így nem eszi meg a
memóriát egy hosszú felvétel, van százalék, és félbehagyható.
"""

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import urllib.request
from pathlib import Path

GYOKER = Path.home() / ".superdl"
MOTOR_MAPPA = GYOKER / "sherpa" / "engine"
MODELL_MAPPA = GYOKER / "sherpa" / "enekbonto"
TAR = GYOKER / "karaoke"
TAR_MAX = 2 * 1024 ** 3             # a kész karaokék tárának felső határa

_ALAP = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
VERZIO = "1.13.4"                   # a DLL felülete ehhez van leírva
MOTOR = (_ALAP + "v1.13.4/sherpa-onnx-v1.13.4-win-x64-shared-MD-Release.tar.bz2",
         "d4dacc8be5afe03f22ade4d50cfd587c03a625eaca8c41f2d99a24d3db463eab", 20)
MODELL = (_ALAP + "source-separation-models/"
          "sherpa-onnx-spleeter-2stems-fp16.tar.bz2",
          "d54561979bd2e08a51e7dbd99ac36bb47564e089eefd403636dbca93e811bba2", 34)
DLLEK = ("sherpa-onnx-c-api.dll", "onnxruntime.dll",
         "onnxruntime_providers_shared.dll")
MODELLEK = ("vocals.fp16.onnx", "accompaniment.fp16.onnx")

RATA = 44100
SZELET_MP = 30
ATFEDES_MP = 1
CSUCS_MP = 8                        # ekkora ablakban keressük a legjobb éneket


class Megszakitva(Exception):
    pass


# ---- telepítés ---------------------------------------------------------

def _motor_kell() -> bool:
    return not all((MOTOR_MAPPA / n).is_file() for n in DLLEK[:2])


def _modell_kell() -> bool:
    return not all((MODELL_MAPPA / n).is_file() for n in MODELLEK)


def telepitve() -> bool:
    return not _motor_kell() and not _modell_kell()


def letoltes_mega() -> int:
    return ((MOTOR[2] if _motor_kell() else 0)
            + (MODELL[2] if _modell_kell() else 0))


def telepit(halad, megall) -> None:
    """A hiányzó részek letöltése. `halad(0..1)`; ellenőrzőösszeggel."""
    ossz = letoltes_mega() or 1
    kesz = 0
    for kell, (url, sha, mega), nevek, hova in (
            (_motor_kell(), MOTOR, DLLEK, MOTOR_MAPPA),
            (_modell_kell(), MODELL, MODELLEK, MODELL_MAPPA)):
        if not kell:
            continue
        with tempfile.TemporaryDirectory(prefix="superdl-karaoke-") as t:
            csomag = Path(t) / "csomag.tar.bz2"
            _letolt(url, sha, csomag, megall,
                    lambda r, k=kesz, m=mega: halad((k + r * m) / ossz))
            _kivesz(csomag, nevek, hova)
        kesz += mega
    try:
        (MODELL_MAPPA / "NOTICE.txt").write_text(
            "Spleeter 2 stems – Copyright (c) 2019-present, Deezer SA. "
            "MIT License.\nhttps://github.com/deezer/spleeter\n"
            "sherpa-onnx – Apache License 2.0.\n"
            "https://github.com/k2-fsa/sherpa-onnx\n", encoding="utf-8")
    except OSError:
        pass


def _letolt(url, sha, hova, megall, halad):
    keres = urllib.request.Request(url, headers={"User-Agent": "SuperDL"})
    h = hashlib.sha256()
    with urllib.request.urlopen(keres, timeout=60) as be, open(hova, "wb") as ki:
        ossz = int(be.headers.get("Content-Length") or 0)
        megvan = 0
        while True:
            if megall.is_set():
                raise Megszakitva()
            adat = be.read(256 * 1024)
            if not adat:
                break
            ki.write(adat)
            h.update(adat)
            megvan += len(adat)
            if ossz:
                halad(megvan / ossz)
    if h.hexdigest() != sha:
        raise RuntimeError("A letöltött csomag sérült, próbáld újra.")


def _kivesz(csomag, nevek, hova):
    """CSAK a név szerint várt fájlok, a csomagbeli útvonal nélkül."""
    hova.mkdir(parents=True, exist_ok=True)
    kell = set(nevek)
    with tarfile.open(csomag, "r:bz2") as t:
        for tag in t:
            nev = os.path.basename(tag.name)
            if not tag.isfile() or nev not in kell:
                continue
            kell.discard(nev)
            cel = hova / nev
            if cel.is_file() and cel.stat().st_size == tag.size:
                continue                     # lehet, hogy épp használják
            ideiglenes = hova / (nev + ".uj")
            with t.extractfile(tag) as be, open(ideiglenes, "wb") as ki:
                shutil.copyfileobj(be, ki)
            os.replace(ideiglenes, cel)
    if kell:
        raise RuntimeError("Hiányos csomag: " + ", ".join(sorted(kell)))


# ---- a motor (a C-felület leírása, 1.13.4) ------------------------------

class _Spleeter(ctypes.Structure):
    _fields_ = [("vocals", ctypes.c_char_p), ("accompaniment", ctypes.c_char_p)]


class _Uvr(ctypes.Structure):
    _fields_ = [("model", ctypes.c_char_p)]


class _Beallitas(ctypes.Structure):
    _fields_ = [("spleeter", _Spleeter), ("uvr", _Uvr),
                ("num_threads", ctypes.c_int32), ("debug", ctypes.c_int32),
                ("provider", ctypes.c_char_p)]


_FP = ctypes.POINTER(ctypes.c_float)


class _Sav(ctypes.Structure):
    _fields_ = [("samples", ctypes.POINTER(_FP)),
                ("num_channels", ctypes.c_int32), ("n", ctypes.c_int32)]


class _Kimenet(ctypes.Structure):
    _fields_ = [("stems", ctypes.POINTER(_Sav)), ("num_stems", ctypes.c_int32),
                ("sample_rate", ctypes.c_int32)]


class Bonto:
    """Egy betöltött modell. `bont(tömb[2, n])` → (ének, kíséret)."""

    def __init__(self):
        self._h = None
        # a hangok ugyanebből a mappából töltik be, tehát egy példány lesz
        self._mappa = os.add_dll_directory(str(MOTOR_MAPPA))
        # ⚠️ Az onnxruntime ELŐBB, teljes úttal: a Windows System32-ben lehet
        # egy RÉGI onnxruntime.dll, és azzal a motor elszállna.
        ctypes.CDLL(str(MOTOR_MAPPA / DLLEK[1]))
        d = self._d = ctypes.CDLL(str(MOTOR_MAPPA / DLLEK[0]))
        d.SherpaOnnxGetVersionStr.restype = ctypes.c_char_p
        v = d.SherpaOnnxGetVersionStr().decode("ascii", "replace")
        if v != VERZIO:
            # más verziónál a leírt szerkezet nem biztos, hogy illik
            raise RuntimeError(f"a hangmotor verziója {v}, {VERZIO} kellene")
        d.SherpaOnnxCreateOfflineSourceSeparation.restype = ctypes.c_void_p
        d.SherpaOnnxCreateOfflineSourceSeparation.argtypes = [
            ctypes.POINTER(_Beallitas)]
        d.SherpaOnnxDestroyOfflineSourceSeparation.argtypes = [ctypes.c_void_p]
        d.SherpaOnnxDestroyOfflineSourceSeparation.restype = None
        d.SherpaOnnxOfflineSourceSeparationProcess.restype = \
            ctypes.POINTER(_Kimenet)
        d.SherpaOnnxOfflineSourceSeparationProcess.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_FP), ctypes.c_int32,
            ctypes.c_int32, ctypes.c_int32]
        d.SherpaOnnxDestroySourceSeparationOutput.argtypes = [
            ctypes.POINTER(_Kimenet)]
        d.SherpaOnnxDestroySourceSeparationOutput.restype = None
        b = _Beallitas()
        b.spleeter.vocals = str(MODELL_MAPPA / MODELLEK[0]).encode("utf-8")
        b.spleeter.accompaniment = str(
            MODELL_MAPPA / MODELLEK[1]).encode("utf-8")
        # a fele processzor a zenéé és a képernyőolvasóé maradjon
        b.num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))
        b.provider = b"cpu"
        self._h = d.SherpaOnnxCreateOfflineSourceSeparation(ctypes.byref(b))
        if not self._h:
            raise RuntimeError("az énekleválasztó nem indult el")

    def bont(self, be):
        import numpy as np
        be = np.ascontiguousarray(be, dtype=np.float32)
        n = be.shape[1]
        mutatok = (_FP * 2)(*[be[c].ctypes.data_as(_FP) for c in (0, 1)])
        ki = self._d.SherpaOnnxOfflineSourceSeparationProcess(
            self._h, mutatok, 2, n, RATA)
        if not ki:
            raise RuntimeError("az énekleválasztás nem sikerült")
        try:
            k = ki.contents
            if k.num_stems < 2 or k.sample_rate != RATA:
                raise RuntimeError("váratlan kimenet az énekleválasztótól")
            savok = []
            for i in (0, 1):
                s = k.stems[i]
                t = np.zeros((2, n), dtype=np.float32)
                # a modell a legvégéről pár ezredmásodpercet elhagyhat
                m = min(n, s.n)
                for c in (0, 1):
                    t[c, :m] = np.ctypeslib.as_array(
                        s.samples[min(c, s.num_channels - 1)], (s.n,))[:m]
                savok.append(t)
            return savok[0], savok[1]
        finally:
            self._d.SherpaOnnxDestroySourceSeparationOutput(ki)

    def bezar(self):
        if self._h:
            self._d.SherpaOnnxDestroyOfflineSourceSeparation(self._h)
            self._h = None
        try:
            self._mappa.close()
        except Exception:
            pass


# ---- a kész karaokék tára -------------------------------------------------

def _kulcs(ut: str) -> str:
    st = os.stat(ut)
    azon = f"{os.path.normcase(os.path.abspath(ut))}|{st.st_size}|{int(st.st_mtime)}"
    return hashlib.sha1(azon.encode("utf-8", "surrogatepass")).hexdigest()


def kesz(ut: str) -> dict | None:
    """{'kiseret', 'enek', 'csucs', 'van_enek'} – vagy None, ha még nincs."""
    try:
        k = _kulcs(ut)
        d = json.loads((TAR / (k + ".json")).read_text(encoding="utf-8"))
        ki = {"kiseret": str(TAR / (k + "-kiseret.mp3")),
              "enek": str(TAR / (k + "-enek.mp3")),
              "csucs": float(d.get("csucs", 0.0)),
              "van_enek": bool(d.get("van_enek", True))}
        if os.path.isfile(ki["kiseret"]) and os.path.isfile(ki["enek"]):
            return ki
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def enekesek(szamok) -> list:
    """[(szám, énekfájl, kezdőpont)] a nehezített kvízhez."""
    # a TÁR felől megyünk: a lista több ezer szám, a tár pár tucat
    ut_szerint = {os.path.normcase(os.path.abspath(s.ut)): s for s in szamok}
    ki, latott = [], set()
    for f in sorted(TAR.glob("*.json")) if TAR.is_dir() else []:
        try:
            ut = str(json.loads(f.read_text(encoding="utf-8"))["ut"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        kulcs = os.path.normcase(os.path.abspath(ut))
        s = ut_szerint.get(kulcs)
        k = kesz(ut) if s is not None and kulcs not in latott else None
        if k and k["van_enek"]:
            latott.add(kulcs)
            ki.append((s, k["enek"], k["csucs"]))
    return ki


def takarit(maximum: int = TAR_MAX) -> None:
    """A legrégebbi karaokék törlése, ha a tár a határ fölé nőne."""
    csoport = {}
    try:
        for f in TAR.iterdir():
            st = f.stat()
            kulcs = f.name[:40]
            meret, ido = csoport.get(kulcs, (0, 0.0))
            csoport[kulcs] = (meret + st.st_size, max(ido, st.st_mtime))
    except OSError:
        return
    ossz = sum(m for m, _i in csoport.values())
    for kulcs, (meret, _ido) in sorted(csoport.items(), key=lambda x: x[1][1])[:-1]:
        if ossz <= maximum:
            break
        for f in TAR.glob(kulcs + "*"):
            try:
                f.unlink()
            except OSError:
                pass
        ossz -= meret


# ---- egy szám feldolgozása ------------------------------------------------

def szeletel(olvas, bont, kiir, megall):
    """Szeletenként bont, egyenes átúsztatással az átfedésben.

    `olvas(n)` → tömb[2, m≤n]; `kiir(ének, kíséret)`. wx- és ffmpeg-mentes."""
    import numpy as np
    atf = ATFEDES_MP * RATA
    lep = SZELET_MP * RATA
    elozo = None                    # az előző szelet átfedő vége (ének, kíséret)
    marad = np.zeros((2, 0), dtype=np.float32)
    fel = np.linspace(0.0, 1.0, atf, dtype=np.float32)
    while True:
        if megall.is_set():
            raise Megszakitva()
        uj = olvas(lep + atf - marad.shape[1])
        be = np.concatenate([marad, uj], axis=1)
        utolso = be.shape[1] < lep + atf
        if be.shape[1] == 0:
            return
        # a modellnek kell egy kis hossz; a rövid véget csenddel pótoljuk
        n = be.shape[1]
        bo = be if n >= RATA else np.pad(be, ((0, 0), (0, RATA - n)))
        savok = [s[:, :n].copy() for s in bont(bo)]
        if elozo is not None:
            m = min(atf, n)
            for s, e in zip(savok, elozo):
                s[:, :m] = s[:, :m] * fel[:m] + e[:, :m] * (1.0 - fel[:m])
        if utolso:
            kiir(*savok)
            return
        kiir(*[s[:, :lep] for s in savok])
        elozo = [s[:, lep:].copy() for s in savok]
        marad = be[:, lep:]


def legjobb_enek(energia) -> tuple:
    """Másodpercenkénti énekenergiából: (kezdőpont, van-e ének)."""
    if not energia:
        return 0.0, False
    ablak = min(CSUCS_MP, len(energia))
    osszeg = sum(energia[:ablak])
    legjobb, hol = osszeg, 0
    for i in range(ablak, len(energia)):
        osszeg += energia[i] - energia[i - ablak]
        if osszeg > legjobb:
            legjobb, hol = osszeg, i - ablak + 1
    return float(hol), (legjobb / ablak) > 1e-4         # kb. -40 dB


def keszit(ut: str, hossz: float, halad, megall) -> dict:
    """Karaoke egy számból. Háttérszálon hívd; `halad(0..1)`."""
    import numpy as np
    from superdl.audioengine import _ffmpeg_exe
    van = kesz(ut)
    if van:
        return van
    ff = _ffmpeg_exe()
    if not ff:
        raise RuntimeError("az ffmpeg nem érhető el")
    TAR.mkdir(parents=True, exist_ok=True)
    k = _kulcs(ut)
    vegleges = [TAR / (k + "-enek.mp3"), TAR / (k + "-kiseret.mp3")]
    felkesz = [TAR / (k + "-enek.felkesz"), TAR / (k + "-kiseret.felkesz")]
    zaszlo = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    bonto = Bonto()
    folyamatok = []
    try:
        be = subprocess.Popen(
            [ff, "-nostdin", "-v", "quiet", "-i", ut, "-map", "0:a:0",
             "-f", "f32le", "-ar", str(RATA), "-ac", "2", "-"],
            stdout=subprocess.PIPE, creationflags=zaszlo)
        folyamatok.append(be)
        kik = []
        for f in felkesz:
            p = subprocess.Popen(
                [ff, "-v", "quiet", "-y", "-f", "s16le", "-ar", str(RATA),
                 "-ac", "2", "-i", "-", "-c:a", "libmp3lame", "-b:a", "256k",
                 "-f", "mp3", str(f)],
                stdin=subprocess.PIPE, creationflags=zaszlo)
            folyamatok.append(p)
            kik.append(p)
        energia = []
        kiirt = [0]

        def olvas(n):
            adat = be.stdout.read(n * 8)          # a pipe-ot végigvárja
            adat = adat[:len(adat) - len(adat) % 8]
            return np.frombuffer(adat, dtype="<f4").reshape(-1, 2).T

        def kiir(enek, kiseret):
            for p, s in zip(kik, (enek, kiseret)):
                p.stdin.write((np.clip(s, -1.0, 1.0) * 32767.0)
                              .astype("<i2").T.tobytes())
            for i in range(0, enek.shape[1] - RATA + 1, RATA):
                energia.append(float(np.mean(enek[:, i:i + RATA] ** 2)))
            kiirt[0] += enek.shape[1]
            if hossz > 0:
                halad(min(1.0, kiirt[0] / RATA / hossz))

        szeletel(olvas, bonto.bont, kiir, megall)
        for p in kik:
            p.stdin.close()
            if p.wait(timeout=60) != 0:
                raise RuntimeError("a karaoke mentése nem sikerült")
        be.wait(timeout=10)
        if not kiirt[0] or be.returncode:
            raise RuntimeError("a fájl nem olvasható")
        for f, v in zip(felkesz, vegleges):
            os.replace(f, v)
        csucs, van_enek = legjobb_enek(energia)
        # a leíró UTOLJÁRA: amíg nincs meg, a félkész munka nem látszik késznek
        (TAR / (k + ".json")).write_text(
            json.dumps({"ut": ut, "csucs": csucs, "van_enek": van_enek},
                       ensure_ascii=False), encoding="utf-8")
    finally:
        for p in folyamatok:
            if p.poll() is None:
                p.kill()
                p.wait()
            for cso in (p.stdin, p.stdout):
                try:
                    if cso:
                        cso.close()
                except OSError:
                    pass
        bonto.bezar()
        for f in felkesz:
            try:
                f.unlink()
            except OSError:
                pass
    takarit()
    return kesz(ut)


class Munkas:
    """Egyszerre egy karaoke készül, háttérszálon.

    `on_kesz(út, eredmény)`, `on_hiba(szöveg)`, `on_halad(út, százalék)`
    HÁTTÉRSZÁLRÓL jönnek."""

    def __init__(self, on_kesz, on_hiba, on_halad):
        self._on_kesz, self._on_hiba, self._on_halad = on_kesz, on_hiba, on_halad
        self.megall = threading.Event()
        self.ut = ""                 # amin épp dolgozik; üres = szabad
        self.szazalek = 0
        self.letolt = False

    def indit(self, ut: str, hossz: float) -> None:
        self.ut, self.szazalek = ut, 0
        self.letolt = not telepitve()
        threading.Thread(target=self._fut, args=(ut, hossz),
                         daemon=True).start()

    def _halad(self, r):
        regi, self.szazalek = self.szazalek, int(r * 100)
        if regi // 25 != self.szazalek // 25 and self.szazalek < 100:
            self._on_halad(self.ut, self.szazalek)

    def _fut(self, ut, hossz):
        try:
            if self.letolt:
                telepit(self._halad, self.megall)
                self.letolt, self.szazalek = False, 0
                self._on_halad(ut, 0)
            eredmeny = keszit(ut, hossz, self._halad, self.megall)
        except Megszakitva:
            self.ut = ""
        except ImportError:
            self.ut = ""
            self._on_hiba("Ezen a gépen a karaoke nem tud futni.")
        except Exception as ex:
            self.ut = ""
            self._on_hiba(f"A karaoke nem készült el: {ex}")
        else:
            self.ut = ""
            self._on_kesz(ut, eredmeny)
