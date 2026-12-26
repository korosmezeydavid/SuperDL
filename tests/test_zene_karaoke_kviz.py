# -*- coding: utf-8 -*-
"""Karaoke és Találd ki! (zene 1.4.0)."""
import io
import json
import random
import sys
import tarfile
import threading
from pathlib import Path

import pytest

GY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GY / "modules_src" / "zene"))
pytest.importorskip("wx")
np = pytest.importorskip("numpy")

from zene_mod import karaoke as K                 # noqa: E402
from zene_mod import kviz as KV                   # noqa: E402
from zene_mod.konyvtar import Szam                # noqa: E402


# ---- karaoke -------------------------------------------------------------

@pytest.mark.parametrize("mp", [0.3, 29.5, 30, 31, 61.2, 95])
def test_a_szeletelt_kimenet_hezagmentes(mp):
    """Ha a modell „ideális", a kimenet mintára egyezik a bemenettel."""
    n = int(mp * K.RATA)
    be = np.random.default_rng(1).uniform(-.5, .5, (2, n)).astype(np.float32)
    hol, ki = [0], []

    def olvas(m):
        r = be[:, hol[0]:hol[0] + m]
        hol[0] += r.shape[1]
        return r

    K.szeletel(olvas, lambda x: (x * 0.25, x * 0.75),
               lambda e, z: ki.append((e.copy(), z.copy())), threading.Event())
    enek = np.concatenate([e for e, _ in ki], axis=1)
    zene = np.concatenate([z for _, z in ki], axis=1)
    assert enek.shape == zene.shape == be.shape
    assert np.abs(enek + zene - be).max() < 1e-5


def test_a_megszakitas_megallit():
    e = threading.Event()
    e.set()
    with pytest.raises(K.Megszakitva):
        K.szeletel(lambda n: None, None, None, e)


def test_a_legjobb_enekresz():
    assert K.legjobb_enek([0.0] * 20 + [0.1] * 8 + [0.0] * 20) == (20.0, True)
    assert K.legjobb_enek([1e-7] * 60)[1] is False
    assert K.legjobb_enek([]) == (0.0, False)


def _csomag(ut, nevek):
    with tarfile.open(ut, "w:bz2") as t:
        for n in nevek:
            ti = tarfile.TarInfo(n)
            ti.size = 3
            t.addfile(ti, io.BytesIO(b"abc"))


def test_a_csomagbol_csak_a_vart_fajl_jon_ki(tmp_path):
    cs = tmp_path / "a.tar.bz2"
    _csomag(cs, ["x/../../gonosz.dll", "x/lib/jo.dll"])
    K._kivesz(cs, ("jo.dll",), tmp_path / "ki")
    assert [f.name for f in (tmp_path / "ki").iterdir()] == ["jo.dll"]
    assert not list(tmp_path.rglob("gonosz.dll"))
    with pytest.raises(RuntimeError):
        K._kivesz(cs, ("nincs.dll",), tmp_path / "ki2")


def _kesz(tar, zene, van_enek=True, mb=0):
    k = K._kulcs(str(zene))
    for v in ("-enek.mp3", "-kiseret.mp3"):
        (tar / (k + v)).write_bytes(b"x" * (mb or 1))
    (tar / (k + ".json")).write_text(json.dumps(
        {"ut": str(zene), "csucs": 12, "van_enek": van_enek}))


def test_a_tar_es_a_nehezitett_lista(tmp_path, monkeypatch):
    monkeypatch.setattr(K, "TAR", tmp_path / "tar")
    assert K.enekesek([]) == []
    K.TAR.mkdir()
    a, b, c = [tmp_path / n for n in ("a.mp3", "b.mp3", "c.mp3")]
    for f in (a, b, c):
        f.write_bytes(b"zene")
    _kesz(K.TAR, a)
    _kesz(K.TAR, b, van_enek=False)
    szamok = [Szam(str(f), f.stem, "") for f in (a, b, c)]
    assert [(s.cim, k) for s, _u, k in K.enekesek(szamok)] == [("a", 12.0)]
    assert K.kesz(str(c)) is None
    a.write_bytes(b"masik zene")           # kicserélt fájl: újra kell csinálni
    assert K.kesz(str(a)) is None
    assert K.kesz(str(tmp_path / "nincs.mp3")) is None


def test_a_takaritas_a_legregebbit_viszi(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(K, "TAR", tmp_path / "tar")
    K.TAR.mkdir()
    fajlok = []
    for i in range(3):
        f = tmp_path / f"{i}.mp3"
        f.write_bytes(b"z")
        _kesz(K.TAR, f, mb=1000)
        for t in K.TAR.glob(K._kulcs(str(f)) + "*"):
            os.utime(t, (1000 + i, 1000 + i))
        fajlok.append(str(f))
    K.takarit(4500)
    assert [K.kesz(f) is not None for f in fajlok] == [False, True, True]


# ---- kvíz ------------------------------------------------------------------

def test_egy_teljes_kor():
    j = KV.Jatek(range(20), random.Random(3))
    latott = []
    while j.kovetkezo():
        latott.append(j.tetel)
        if len(latott) == 1:
            j.hosszabb()
            j.hosszabb()
            j.hosszabb()
        j.megfejt()
        j.eltalalt()
    assert len(set(latott)) == KV.FELADVANY
    assert (j.pont, j.talalat, j.allapot) == (1 + 27, 10, "vege")
    assert "28 pont" in j.zaras()


def test_keves_szamnal_sincs_ketszer_egymas_utan():
    for mag in range(30):
        j = KV.Jatek([object() for _ in range(4)], random.Random(mag))
        elozo = None
        while j.kovetkezo():
            assert j.tetel is not elozo
            elozo = j.tetel


def test_a_rossz_fajl_kiesik():
    j = KV.Jatek(["a", "b", "c"], random.Random(0))
    j.kovetkezo()
    rossz = j.tetel
    j.csere()
    assert j.sorszam == 1 and j.tetel != rossz and rossz not in j._mind


def test_a_rovid_hangok_kimaradnak(tmp_path):
    """Dávid zenemappájában több ezer órabemondás volt a dalok közt."""
    kicsi, rovid, dal = [tmp_path / n for n in ("ora.wav", "r.wav", "d.mp3")]
    kicsi.write_bytes(b"x" * 1000)
    for f in (rovid, dal):
        f.write_bytes(b"x" * KV.MIN_MERET)
    hossz = {str(rovid): 5.0, str(dal): 200.0}.__getitem__   # a kicsit nem kérdi
    assert [KV.dal_e(str(f), hossz) for f in (kicsi, rovid, dal)] \
        == [False, False, True]
    assert KV.dal_e(str(dal), lambda u: 0.0) and not KV.dal_e(str(dal), lambda u: 6963.0)
    j = KV.Jatek(range(1000), random.Random(1), jo=lambda n: n % 100 == 0)
    latott = []
    while j.kovetkezo():
        latott.append(j.tetel)
    assert len(set(latott)) == 10 and all(n % 100 == 0 for n in latott)
    j = KV.Jatek(range(50), jo=lambda n: False)
    assert not j.kovetkezo() and j.ures()


def test_a_hangjelzesek():
    from zene_mod import jelzes as J
    hosszak = {j: len(J.minta(j)) / (J.RATA * 4) for j in J.JELEK}
    assert all(0.1 < h < 0.7 for h in hosszak.values())
    assert set(hosszak) == {"elkuldve", "dolgozik", "kesz", "hiba"}
    assert max(np.frombuffer(J.minta("kesz"), "<i2")) > 10000


def test_a_kvizmappa_a_tobbi_beallitast_megtartja(tmp_path, monkeypatch):
    from zene_mod import konyvtar as KT
    monkeypatch.setattr(KT, "BEALLITAS", tmp_path / "z.json")
    KT.gyoker_ment("C:/zene")
    KT.kviz_mappa_ment("D:/kviz")
    assert (KT.gyoker_betolt(), KT.kviz_mappa_betolt()) == ("C:/zene", "D:/kviz")
    KT.kviz_mappa_ment("")
    assert (KT.gyoker_betolt(), KT.kviz_mappa_betolt()) == ("C:/zene", "")


def test_kezdopont():
    for _ in range(50):
        assert 50 <= KV.kezdopont(200) <= 120
    assert KV.kezdopont(0) == 30.0


def test_az_ertekeles_minden_pontszamra_szol():
    assert len({KV.ertekeles(p, 30) for p in range(31)}) == 5
