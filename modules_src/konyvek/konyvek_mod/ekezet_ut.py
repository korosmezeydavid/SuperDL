"""Ékezetmentes út a hangmotoroknak.

⚠️ MIÉRT KELL. Az espeak-ng (a Piper Anna, Berta, Imre kiejtése), az MBROLA és
a MOSS nem tudja megnyitni a fájljait, ha az útban ékezet van – például
C:\\Users\\Szabó László. A Piper ilyenkor NEM hibát ad: az espeak-ng exit(1)-et
hív, és nyom nélkül bezárja az EGÉSZ SuperDL-t. [Szabó László, 2026-12-25]

Megoldás: a ProgramData alatt egy mappa-átjáró (junction) mutat az ékezetes
mappára. Nem másol semmit, és rendszergazdai jog sem kell hozzá.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
from pathlib import Path


def _alap() -> Path:
    return Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData") / "SuperDL" / "ut"


def _atjaro(cel: Path) -> Path:
    import _winapi
    nev = hashlib.sha256(os.path.normcase(str(cel)).encode("utf-8")).hexdigest()[:12]
    link = _alap() / nev
    if os.path.lexists(link):
        try:
            if os.path.samefile(link, cel):
                return link
        except OSError:
            pass
        os.rmdir(link)          # csak az átjárót (vagy üres mappát) törli
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        _winapi.CreateJunction(str(cel), str(link))
    except FileExistsError:     # közben egy másik szál elkészítette
        pass
    if not os.path.samefile(link, cel):
        raise OSError("Az átjáró nem a várt mappára mutat.")
    return link


def _rovid(ut: Path) -> Path:
    api = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    puffer = ctypes.create_unicode_buffer(32768)
    if not api(str(ut), puffer, len(puffer)):
        raise ctypes.WinError(ctypes.get_last_error())
    return Path(puffer.value)


def ekezetmentes(ut) -> Path:
    """Ugyanaz a fájl vagy mappa, csupa ASCII úton. Ha nem megy: RuntimeError."""
    ut = Path(os.path.abspath(ut))
    if str(ut).isascii():
        return ut
    reszek = ut.parts
    utolso = max(i for i, r in enumerate(reszek) if not r.isascii())
    mappa = Path(*reszek[:utolso + 1])
    for mod in (lambda: _atjaro(mappa).joinpath(*reszek[utolso + 1:]),
                lambda: _rovid(ut)):
        try:
            uj = mod()
            if str(uj).isascii() and uj.exists():
                return uj
        except OSError:
            continue
    raise RuntimeError(
        "Ez a hang nem tud ékezetes nevű mappából indulni, és az ékezetmentes "
        "átjárót nem sikerült létrehozni. Válassz Multivox vagy Supertonic hangot.")
