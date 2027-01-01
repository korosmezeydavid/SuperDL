"""Local non-secret Agora notification preferences."""
from superdl import store

# Minden értesítési fajta külön állítható. Az érték két kapcsoló összege:
BESZED, HANG = 1, 2
MODOK = ('Kikapcsolva', 'Csak beszéd', 'Csak hang', 'Beszéd és hang')
KATEGORIAK = {
    'belepes': ('Saját be- és kijelentkezésed', BESZED),
    'ismeros': ('Ismerőskérések és elfogadások', BESZED),
    'meghivas': ('Szobameghívások', BESZED),
    'gesztus': ('Kapott pacsi és puszi', BESZED),
    'privat': ('Új privát üzenet', BESZED),
    'kozos': ('Új üzenet a közös beszélgetésben', BESZED),
    'valasz': ('Ha valaki megszólít a közös beszélgetésben', BESZED),
    'szoba': ('Új üzenet a megnyitott szobában', BESZED),
    # Ehhez percenként lekérdezünk valakit, ezért csak kérésre.
    'profil': ('Ismerőseid új beceneve és bemutatkozása', 0),
}
UZENETEK = ('privat', 'kozos', 'valasz', 'szoba')


def _fajl():
    return store.CONFIG_DIR / 'superagora-settings.json'


def _regi(raw, kulcs, alap):
    """Az 1.0-s három jelölőnégyzet átvétele, hogy a frissítés ne állítson vissza semmit."""
    uzenet = kulcs in UZENETEK
    beszed = alap & BESZED
    if uzenet and raw.get('read_messages') is False:
        beszed = 0
    hang = alap and raw.get('message_sounds' if uzenet else 'notification_sounds') is True
    return beszed | (HANG if hang else 0)


def load():
    raw = store.load_json(_fajl(), {})
    if not isinstance(raw, dict):
        raw = {}
    mentett = raw.get('ertesitesek')
    mentett = mentett if isinstance(mentett, dict) else {}
    modok = {}
    for kulcs, (_, alap) in KATEGORIAK.items():
        mod = mentett.get(kulcs)
        jo = isinstance(mod, int) and not isinstance(mod, bool) and 0 <= mod <= 3
        modok[kulcs] = mod if jo else _regi(raw, kulcs, alap)
    return {'ertesitesek': modok, 'hatterben': raw.get('hatterben') is True}


def save(values):
    # The dedicated settings file never contains profile data or tokens.
    store.save_json(_fajl(), {
        'ertesitesek': {kulcs: int(values['ertesitesek'][kulcs]) for kulcs in KATEGORIAK},
        'hatterben': bool(values.get('hatterben'))})
