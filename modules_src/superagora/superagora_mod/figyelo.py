"""Mi változott két lekérdezés között? Tiszta függvények, hálózat és ablak nélkül."""
import re

KAPCSOLAT = {'friend': 'ismerős', 'incoming': 'ismerősnek jelölt téged', 'outgoing': 'kérelem elküldve',
             'blocked': 'letiltottad', 'none': 'még nem ismerős', 'mine': 'te'}


def ujdonsagok(tetelek, ismert, kulcs, legfeljebb):
    """Az eddig nem látott tételek; az ismert halmaz közben frissül."""
    uj = [t for t in tetelek if isinstance(t.get(kulcs), str) and t[kulcs] not in ismert]
    ismert.update(t[kulcs] for t in uj)
    return uj[:max(0, legfeljebb)]


def kapcsolat_esemenyek(regi, uj):
    """(kategória, mondat) párok. Azt, hogy valaki törölt az ismerősei közül, nem
    mondjuk be: ilyesmit nem egy gép közöljön."""
    esemenyek = []
    for profil, most in uj.items():
        elobb = regi.get(profil)
        nev = most['nev']
        if most['allapot'] != 'friend' or not elobb:
            continue
        if elobb['allapot'] == 'outgoing':
            esemenyek.append(('ismeros', f'{nev} elfogadta az ismerőskérésedet.'))
        elif elobb['allapot'] == 'friend' and elobb['nev'] != nev:
            esemenyek.append(('profil', f"{elobb['nev']} új beceneve: {nev}."))
    return esemenyek


def megszolit(szoveg, becenev):
    """Szerepel-e a beceneved önálló szóként? (A szerver nem tárolja, mire válasz egy üzenet.)"""
    return bool(becenev) and re.search(r'(?<!\w)' + re.escape(becenev) + r'(?!\w)', szoveg, re.IGNORECASE) is not None
