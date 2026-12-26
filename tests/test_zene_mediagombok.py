# -*- coding: utf-8 -*-
"""A bluetooth headset gombjai a zenelejátszóban (zene 1.3.5)."""
import sys
from collections import deque
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

GY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GY / "modules_src" / "zene"))
wx = pytest.importorskip("wx")

from zene_mod import mediagombok as MG            # noqa: E402
from zene_mod.zenewin import ZeneFrame            # noqa: E402


class Motor:
    def __init__(self, szol=True, szunet=False):
        self._szol, self._szunet = szol, szunet

    def szol(self):
        return self._szol

    def szunetel(self):
        return self._szunet


def ablak(motor=None, **k):
    naplo = []
    a = NS(_closing=False, _kviz=None, _lejatszo=motor, _sor_szerkesztes=False,
           _sorban=None, _keveres=False, _mentett_lista=None, _szamok=[1, 2],
           _szunet=lambda: naplo.append("valt"),
           _lep=lambda i: naplo.append(("lep", i)),
           _indit=lambda i: naplo.append(("indit", i)),
           _sor_leptet=lambda: naplo.append("sor"),
           _kovetkezo_index=lambda: 7)
    a.__dict__.update(k)
    a._tenyleg_szol = lambda: ZeneFrame._tenyleg_szol(a)
    return a, naplo


@pytest.mark.parametrize("motor,gomb,vart", [
    (Motor(), "szunet", ["valt"]),
    (Motor(), "stop", ["valt"]),
    (Motor(szunet=True), "szunet", []),        # a szünet szünet marad
    (Motor(szunet=True), "lejatszas", ["valt"]),
    (Motor(), "lejatszas", []),
    (Motor(), "kovetkezo", [("lep", 1)]),
    (Motor(), "elozo", [("lep", -1)]),
])
def test_gombok(motor, gomb, vart):
    a, naplo = ablak(motor)
    ZeneFrame._media_gomb(a, gomb)
    assert naplo == vart


def test_kovetkezo_a_sort_es_a_keverest_koveti():
    a, naplo = ablak(Motor(), _sorban=deque(["x"]), _keveres=True)
    ZeneFrame._media_gomb(a, "kovetkezo")
    a._sorban = None
    ZeneFrame._media_gomb(a, "kovetkezo")
    assert naplo == ["sor", ("indit", 7)]


def test_bezaras_utan_es_valogatas_kozben_nem_lep():
    a, naplo = ablak(Motor(), _closing=True)
    ZeneFrame._media_gomb(a, "kovetkezo")
    a, naplo2 = ablak(Motor(), _sor_szerkesztes=True)
    ZeneFrame._media_gomb(a, "kovetkezo")
    assert naplo == naplo2 == []


def test_az_esemenykezelo_azonositoja():
    assert MG._kezelo_iid() == "0557e996-7b23-5bae-aa81-ea0d671143a4"


@pytest.mark.skipif(sys.platform != "win32", reason="csak Windows")
def test_valodi_bejelentkezes_es_kijelentkezes():
    app = wx.App.Get() or wx.App()
    f = wx.Frame(None)
    m = MG.MediaGombok(f.GetHandle(), lambda g: None)
    try:
        assert m.el, m.hiba
        m.allapot(True, "Próba – árvíztűrő")
        ertek = MG.c_int(-1)
        MG._hiv(m._smtc, 6, (MG.c_void_p,), MG.byref(ertek))
        assert ertek.value == MG.LEJATSZIK and not m.hiba
    finally:
        m.bezar()
        m.bezar()                      # kétszer is ártalmatlan
        f.Destroy()
    del app


def test_ervenytelen_ablaknal_nem_szall_el():
    if sys.platform == "win32":
        m = MG.MediaGombok(0, lambda g: None)
        assert not m.el
        m.allapot(True, "x")
        m.bezar()
