"""Központi értesítés: minden esemény itt megy át, és a saját beállítása szerint
szólal meg (beszéd, hang, mindkettő vagy semmi). A napló a kikapcsoltakat is őrzi,
így semmi nem vész el, csak nem szakít félbe.
"""
import collections
import datetime
import threading

from . import settings
from .kozos import aktiv, ido, mond

NAPLO = collections.deque(maxlen=100)     # csak a memóriában, kijelentkezéskor ürül
csend = False                             # „Most ne szólj”: erre a futásra

# Fajtánként más dallam, hogy szó nélkül is tudd, mi történt.
DALLAMOK = {
    'belepes': ((523, 70), (784, 90)), 'ismeros': ((740, 75), (620, 75), (740, 75)),
    'meghivas': ((587, 75), (740, 75), (880, 75)), 'gesztus': ((988, 50), (1175, 70)),
    'privat': ((520, 80), (392, 80)), 'kozos': ((440, 60),),
    'valasz': ((660, 60), (660, 60), (880, 90)), 'szoba': ((494, 60),),
    'profil': ((349, 60), (392, 60)), 'elkuldve': ((660, 80), (880, 80)),
}


def hang(dallam):
    def szol():
        try:
            import winsound
            for magassag, hossz in DALLAMOK[dallam]:
                winsound.Beep(magassag, hossz)
        except (ImportError, RuntimeError):
            pass
    threading.Thread(target=szol, daemon=True).start()


def mod(kategoria):
    return 0 if csend else settings.load()['ertesitesek'][kategoria]


def naploz(kategoria, szoveg):
    NAPLO.append((datetime.datetime.now().astimezone(), kategoria, szoveg))


def jelez(ablak, kategoria, szoveg, *, csak_itt=False, mindig=False, hanggal=True):
    """csak_itt: csak akkor beszél, ha épp ebben az ablakban vagy."""
    naploz(kategoria, szoveg)
    hogyan = mod(kategoria)
    if hanggal and hogyan & settings.HANG:
        hang(kategoria)
    if hogyan & settings.BESZED:
        hatterben = mindig or settings.load()['hatterben']
        if hatterben or aktiv(ablak, csak_sajat=csak_itt):
            mond(ablak, szoveg, mindig=hatterben)


def hanguzenet(uzenet):
    """A szerver ma még nem küld ilyet; a megállapodott jelölést már felismerjük."""
    return uzenet.get('kind') == 'voice'


def uzenet_szoveg(uzenet):
    if hanguzenet(uzenet):
        return f"{uzenet['nickname']} hangüzenetet küldött, {ido(uzenet['sentAt'])}"
    return f"{uzenet['nickname']}: {uzenet['body']}"


def uj_uzenetek(ablak, uzenetek, kategoria, *, hanggal=True):
    """A nyitott beszélgetésbe most érkezett üzenetek, időrendben."""
    idegen = [m for m in uzenetek if not m.get('mine')]
    if not idegen:
        return
    if len(idegen) > 3:
        for m in idegen[:-1]:
            naploz(kategoria, uzenet_szoveg(m))
        jelez(ablak, kategoria, f'{len(idegen)} új üzenet. Az utolsó: {uzenet_szoveg(idegen[-1])}',
              csak_itt=True, hanggal=hanggal)
        return
    for i, m in enumerate(idegen):
        jelez(ablak, kategoria, uzenet_szoveg(m), csak_itt=True, hanggal=hanggal and not i)


def naplo_szoveg(legfeljebb=30):
    sorok = [f'{ido(mikor.isoformat())} – {" ".join(szoveg.split())}'
             for mikor, _, szoveg in reversed(NAPLO)][:legfeljebb]
    return '\n'.join(sorok) if sorok else 'Még nem történt semmi, mióta beléptél.'
