"""Szabó László, 2026-12-25: ékezetes felhasználói mappa + Edge-újrapróba."""
import os
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "modules_src" / "konyvek"))
from konyvek_mod import ekezet_ut  # noqa: E402
from superdl import audiobook  # noqa: E402


def test_sima_ut_valtozatlan(tmp_path):
    ut = Path(os.environ["WINDIR"])
    assert ekezet_ut.ekezetmentes(ut) == ut


def test_ekezetes_mappa_atjaron_at(tmp_path, monkeypatch):
    monkeypatch.setattr(ekezet_ut, "_alap", lambda: tmp_path / "ut")
    fajl = tmp_path / "Szabó László" / ".superdl" / "phontab"
    fajl.parent.mkdir(parents=True)
    fajl.write_text("x")
    for _ in range(2):                       # másodszor a meglévőt használja
        uj = ekezet_ut.ekezetmentes(fajl)
        assert str(uj).isascii() and os.path.samefile(uj, fajl)
    link = next((tmp_path / "ut").iterdir())
    os.rmdir(link)                           # az átjáró törlése nem bántja a célt
    assert fajl.is_file()


def test_ha_semmi_nem_megy_ertheto_hiba(tmp_path, monkeypatch):
    def nem(*a):
        raise OSError("nem")
    monkeypatch.setattr(ekezet_ut, "_atjaro", nem)
    monkeypatch.setattr(ekezet_ut, "_rovid", nem)
    with pytest.raises(RuntimeError, match="ékezetes"):
        ekezet_ut.ekezetmentes(tmp_path / "Szabó László")


class Motor:
    def __init__(self, hibak):
        self.hibak, self.db = hibak, 0

    def synth(self, *a, **k):
        self.db += 1
        if self.db <= self.hibak:
            raise RuntimeError("No audio was received")
        return "kesz.mp3"


def _hiv(motor, kulcs, cancel=None, ell=lambda: None):
    return audiobook._felolvas(motor, kulcs, "a", "h", "x", 0, 0, "", cancel, ell)


def test_edge_ujraprobal(monkeypatch):
    monkeypatch.setattr(audiobook, "EDGE_UJRAPROBA", (0, 0, 0))
    m = Motor(3)
    assert _hiv(m, "edge") == "kesz.mp3" and m.db == 4
    with pytest.raises(RuntimeError):
        _hiv(Motor(4), "edge")


def test_mas_motort_nem_probal_ujra():
    m = Motor(1)
    with pytest.raises(RuntimeError):
        _hiv(m, "gemini")
    assert m.db == 1


def test_megszakitas_varakozas_kozben():
    cancel = threading.Event()
    cancel.set()

    def ell():
        raise audiobook.AudiobookCancelled("megszakítva")
    m = Motor(9)
    with pytest.raises(audiobook.AudiobookCancelled):
        _hiv(m, "edge", cancel, ell)
    assert m.db == 1
