# -*- coding: utf-8 -*-
"""A bluetooth headset (és a billentyűzet) médiagombjai – a Windowson át.

A Windows a headset gombjait NEM billentyűként adja oda annak, aki szól: csak
annak a programnak küldi, amelyik MÉDIALEJÁTSZÓKÉNT bejelentkezett nála
(SystemMediaTransportControls). A modul 1.3.4-ig ezt nem tette meg, ezért volt
süket a headsetre. A hangerőt nem itt kezeljük: azt a Windows maga állítja.

⚠️ CSAK ctypes. A modul a KÉSZ exében fut, ahová nem kerülhet új
Python-csomag (winrt), tehát a rendszerhívások itt kézzel vannak leírva.

⚠️ A gombnyomás IDEGEN SZÁLRÓL érkezik – a hívó `wx.CallAfter`-rel lépjen.
"""

import ctypes
import uuid
from ctypes import POINTER, byref, c_int, c_int64, c_long, c_uint32, c_void_p

LEJATSZIK, SZUNETEL = 3, 4               # MediaPlaybackStatus
GOMBOK = {0: "lejatszas", 1: "szunet", 2: "stop", 6: "kovetkezo", 7: "elozo"}

_OSZTALY = "Windows.Media.SystemMediaTransportControls"
_IID_INTEROP = "ddb0472d-c911-4a1f-86d9-dc3d71a95f5a"
_IID_SMTC = "99fa3ff4-1742-42a6-902e-087d41f965ec"
_IID_ZENE = "6bbf0c59-d0a0-4d26-92a0-f978e1d18e7b"
_IID_GOMB_ARGS = "b7f47116-a56f-4dc8-9e11-92031f4a87c2"
_IID_IUNKNOWN = "00000000-0000-0000-c000-000000000046"
_IID_IAGILE = "94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90"


def _kezelo_iid() -> str:
    """A TypedEventHandler<SMTC, ButtonPressedEventArgs> azonosítója.

    A WinRT a paraméteres típusok azonosítóját az aláírásukból SZÁMOLJA."""
    alairas = ("pinterface({9de1c534-6ae1-11e0-84e1-18a905bcc53f};"
               "rc(%s;{%s});rc(%sButtonPressedEventArgs;{%s}))"
               % (_OSZTALY, _IID_SMTC, _OSZTALY, _IID_GOMB_ARGS))
    return str(uuid.uuid5(uuid.UUID("11f47ad5-7b73-42c0-abae-878b1e16adee"),
                          alairas))


def _guid(szoveg: str):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(szoveg).bytes_le)


def _hiv(obj, index, tipusok, *args) -> None:
    """Egy COM-metódus hívása a táblázatbeli helye szerint."""
    tabla = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    fv = ctypes.WINFUNCTYPE(c_long, c_void_p, *tipusok)(tabla[index])
    hr = fv(obj, *args)
    if hr < 0:
        raise OSError("médiavezérlő hiba 0x%08X" % (hr & 0xFFFFFFFF))


def _elenged(obj) -> None:
    if obj:
        tabla = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(c_uint32, c_void_p)(tabla[2])(obj)


_QI = ctypes.WINFUNCTYPE(c_long, c_void_p, c_void_p, POINTER(c_void_p))
_REF = ctypes.WINFUNCTYPE(c_uint32, c_void_p)
_INVOKE = ctypes.WINFUNCTYPE(c_long, c_void_p, c_void_p, c_void_p)

# ⚠️ A kezelők a program végéig élnek: egy bezárás közben még úton lévő
# gombnyomás felszabadított memóriába hívna, és vinné az egész SuperDL-t.
_eletben = []


class _GombKezelo:
    """Apró COM-objektum, amit a Windows gombnyomáskor meghív."""

    def __init__(self, on_gomb):
        self._on_gomb = on_gomb
        self._ismert = {uuid.UUID(i).bytes_le for i in
                        (_IID_IUNKNOWN, _IID_IAGILE, _kezelo_iid())}
        self._fvk = (_QI(self._qi), _REF(lambda _t: 2), _REF(lambda _t: 1),
                     _INVOKE(self._invoke))
        self._tabla = (c_void_p * 4)(
            *[ctypes.cast(f, c_void_p).value for f in self._fvk])
        self._obj = (c_void_p * 1)(ctypes.addressof(self._tabla))
        self.cim = c_void_p(ctypes.addressof(self._obj))
        _eletben.append(self)

    def _qi(self, this, iid, ki):
        if ctypes.string_at(iid, 16) in self._ismert:
            ki[0] = this
            return 0
        ki[0] = None
        return -2147467262                  # E_NOINTERFACE

    def _invoke(self, _this, _kuldo, args):
        try:
            gomb = c_int(-1)
            _hiv(c_void_p(args), 6, (c_void_p,), byref(gomb))
            nev = GOMBOK.get(gomb.value)
            on_gomb = self._on_gomb
            if nev and on_gomb is not None:
                on_gomb(nev)
        except Exception:
            pass
        return 0

    def elnemit(self):
        self._on_gomb = None


class MediaGombok:
    """Bejelentkezés a Windowsnál médialejátszóként, egy ablak nevében.

    Ha nem megy (régi Windows), `el` False, és a zene ettől még szól."""

    def __init__(self, hwnd: int, on_gomb):
        self.el = False
        self.hiba = ""
        self._smtc = c_void_p()
        self._kijelzo = c_void_p()
        self._zene = c_void_p()
        self._jegy = c_int64(0)
        self._kezelo = None
        self._utolso = None
        try:
            self._nyit(int(hwnd), on_gomb)
            self.el = True
        except Exception as ex:
            self.hiba = str(ex)
            self.bezar()

    def _szoveg(self, szoveg: str):
        h = c_void_p()
        hossz = len(szoveg.encode("utf-16-le")) // 2
        if self._dll.WindowsCreateString(ctypes.c_wchar_p(szoveg),
                                         c_uint32(hossz), byref(h)) < 0:
            raise OSError("szöveg-hiba")
        return h

    def _nyit(self, hwnd, on_gomb):
        self._dll = ctypes.WinDLL("combase")
        self._dll.RoInitialize(0)           # ha már kész, az nem baj
        nev = self._szoveg(_OSZTALY)
        gyar = c_void_p()
        try:
            hr = self._dll.RoGetActivationFactory(
                nev, byref(_guid(_IID_INTEROP)), byref(gyar))
        finally:
            self._dll.WindowsDeleteString(nev)
        if hr < 0:
            raise OSError("nincs médiavezérlő 0x%08X" % (hr & 0xFFFFFFFF))
        try:
            _hiv(gyar, 6, (c_void_p, c_void_p, c_void_p), hwnd,
                 byref(_guid(_IID_SMTC)), byref(self._smtc))
        finally:
            _elenged(gyar)
        self._kezelo = _GombKezelo(on_gomb)
        _hiv(self._smtc, 32, (c_void_p, c_void_p), self._kezelo.cim,
             byref(self._jegy))
        # Play, Stop, Pause, Previous, Next – ezeket fogadjuk
        for index in (13, 15, 17, 25, 27):
            self._kapcsol(index, True)
        _hiv(self._smtc, 8, (c_void_p,), byref(self._kijelzo))
        _hiv(self._kijelzo, 7, (c_int,), 1)             # Type = Music
        _hiv(self._kijelzo, 12, (c_void_p,), byref(self._zene))
        self._kapcsol(11, True)                         # IsEnabled
        self.allapot(False)

    def _kapcsol(self, index, be):
        _hiv(self._smtc, index, (ctypes.c_ubyte,), 1 if be else 0)

    def allapot(self, szol: bool, cim: str = "") -> None:
        """Szól-e a zene, és mi. A Windows EBBŐL tudja, kié a headset gombja,
        és hogy az egygombos headset szünetet vagy folytatást kérjen."""
        if not self._smtc or self._utolso == (szol, cim):
            return
        try:
            if self._utolso is None or self._utolso[1] != cim:
                h = self._szoveg(cim or "SuperDL – Zene")
                try:
                    _hiv(self._zene, 7, (c_void_p,), h)
                finally:
                    self._dll.WindowsDeleteString(h)
                _hiv(self._kijelzo, 17, ())
            _hiv(self._smtc, 7, (c_int,), LEJATSZIK if szol else SZUNETEL)
            self._utolso = (szol, cim)
        except Exception as ex:
            self.hiba = str(ex)

    def bezar(self) -> None:
        """Kijelentkezés: utána a gombok megint másé lehetnek."""
        self.el = False
        if self._kezelo is not None:
            self._kezelo.elnemit()
        if self._smtc:
            for lepes in (lambda: self._kapcsol(11, False),
                          lambda: _hiv(self._smtc, 33, (c_int64,),
                                       self._jegy.value)):
                try:
                    lepes()
                except Exception:
                    pass
        for nev in ("_zene", "_kijelzo", "_smtc"):
            obj = getattr(self, nev)
            setattr(self, nev, c_void_p())
            try:
                _elenged(obj)
            except Exception:
                pass
