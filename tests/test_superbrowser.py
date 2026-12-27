"""Super Browser: ablak nélkül futó tesztek."""
import json
import re
import urllib.request

import pytest

pytest.importorskip('wx.html2')
from modules_src.superbrowser.superbrowser_mod import window as b


@pytest.fixture
def allapot(tmp_path, monkeypatch):
    monkeypatch.setattr(b, 'BROWSING_STATE', tmp_path / 'state.json')
    monkeypatch.setattr(b, 'private_root', lambda: tmp_path / 'privat')
    return tmp_path


@pytest.mark.parametrize('url', [
    'https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s', 'https://pelda.hu/hir?id=12', 'https://pelda.hu/lap#resz',
    'https://pelda.hu/#/cikk/4', 'https://www.google.com/search?q=jelsz%C3%B3+token', 'https://pelda.hu/?product_code=7'])
def test_kerdojeles_cim_mentheto(url):
    assert b.remember_url(url)
    assert b.saved_bookmarks([{'name': 'x', 'url': url}])[0]['url'] == url


@pytest.mark.parametrize('url', [
    'https://pelda.hu/?token=a', 'https://pelda.hu/?access_token=a', 'https://pelda.hu/?accessToken=a',
    'https://pelda.hu/?a=1&code=x', 'https://pelda.hu/?session_id=1', 'https://pelda.hu/#access_token=a',
    'https://pelda.hu/#/x?token=a', 'https://pelda.hu/#/reset/abc', 'https://pelda.hu/login?x=1',
    'https://pelda.hu/?%74oken=a', 'https://pelda.hu/?api_key=1', 'https://a:b@pelda.hu/', 'file:///c:/x'])
def test_titkos_cim_nem_mentheto(url):
    assert not b.remember_url(url)


def test_ragozas():
    vart = {1: 'ből', 2: 'ből', 3: 'ból', 4: 'ből', 5: 'ből', 6: 'ból', 7: 'ből', 8: 'ból', 9: 'ből', 10: 'ből',
            20: 'ból', 30: 'ból', 40: 'ből', 60: 'ból', 80: 'ból', 90: 'ből', 100: 'ból', 1000: 'ből', 12: 'ből'}
    for szam, rag in vart.items():
        assert b.find_sentence(1, szam) == f'1 a {szam}-{rag}.'


def test_mezo_csak_a_fontosat_mondja():
    alap = {'kind': 'Űrlapmező', 'position': 1, 'total': 3, 'name': 'E-mail', 'fieldType': 'email'}
    assert b.quick_nav_sentence(alap) == '1. űrlapmező, összesen 3. Címke: E-mail. Típus: e-mail.'
    hibas = b.quick_nav_sentence(dict(alap, required=True, error='Üres'))
    assert 'Kötelező.' in hibas and 'Hiba: Üres.' in hibas


def test_beszed_sorrend(monkeypatch):
    mondta = []
    monkeypatch.setattr(b, '_speak_nvda', lambda t: False)
    monkeypatch.setattr(b, '_speak_jaws', lambda t: False)
    monkeypatch.setattr(b, '_speak_sapi', lambda t: mondta.append(t) or True)
    monkeypatch.setattr(b, 'reader_running', lambda: True)
    assert not b.speak_overview('a') and not mondta      # olvasó mellett nincs második hang
    monkeypatch.setattr(b, 'reader_running', lambda: False)
    assert b.speak_overview('b') and mondta == ['b']


def test_oldalankenti_beallitas_megmarad(allapot):
    adat = b.load_browsing_state()
    adat['quiet_hosts'].append('a.hu')
    adat['letters_off'].append('www.youtube.com')
    b.write_browsing_state(adat)
    uj = b.load_browsing_state()
    assert uj['quiet_hosts'] == ['a.hu'] and uj['letters_off'] == ['www.youtube.com']
    b.BROWSING_STATE.write_text(json.dumps({'quiet_hosts': 4, 'letters_off': [1, '', 'x']}))
    uj = b.load_browsing_state()
    assert uj['quiet_hosts'] == [] and uj['letters_off'] == ['x']


def test_suti_csak_a_sajat_webhelyere_megy():
    sor = {'name': 'belepve', 'value': 'igen', 'path': '/', 'secure': True}
    jar = b.cookie_jar([dict(sor, domain='bolt.hu'), dict(sor, name='tag', domain='.bolt.hu')])

    def fejlec(url):
        keres = urllib.request.Request(url)
        jar.add_cookie_header(keres)
        return keres.get_header('Cookie') or ''
    assert 'belepve' in fejlec('https://bolt.hu/x')
    assert fejlec('https://al.bolt.hu/x') == 'tag=igen'
    assert fejlec('https://idegen.hu/x') == '' and fejlec('http://bolt.hu/x') == ''


def test_privat_profil_torlodik_de_a_hasznalt_nem(allapot):
    profil = b.PrivateProfile()
    profil.windows = 1
    (profil.folder / 'adat').write_text('x')
    b.remove_stale_profiles()
    assert (profil.folder / 'adat').exists()             # zárolva van
    profil.lock.close()                                  # mint egy összeomlás után
    b.remove_stale_profiles()
    assert not profil.folder.exists()
    idegen = allapot / 'privat' / 'mas'
    idegen.mkdir()
    b.remove_stale_profiles()
    assert idegen.exists()


def test_hibas_oldal_mondata():
    mondat = b.failure_sentence('https://nincs.hu/x', b.web.WEBVIEW_NAV_ERR_CONNECTION)
    assert mondat.startswith('Az oldal betöltése nem sikerült. nincs.hu.') and 'kiszolgálót' in mondat


def test_nem_kinalunk_mukodeskeptelen_bovitmenyt():
    forras = open(b.__file__, encoding='utf-8').read()
    assert "('Bővítmények…'" not in forras
    assert not re.search(r'self\.ad_core', forras)       # a szűrő laponkénti


def test_segits_az_oldalon_reszszora_is_talal():
    sorok = [{'name': n, 'role': 'button'} for n in ('Bejelentkezés', 'Belépés és regisztráció', 'Keresés', 'Új üzenet írása')]

    def talal(szo):
        return [sorok[i]['name'] for i in b.find_macro_controls(sorok, szo)]
    assert talal('bejel') == ['Bejelentkezés']
    assert talal('KERESES') == ['Keresés']
    assert talal('belépést')[0].startswith('Belépés')
    assert talal('üzenet') == ['Új üzenet írása']
    assert talal('jelentk') == ['Bejelentkezés']
    assert talal('nincsilyen') == [] and talal('') == []


class _Motor:
    """A SuperDL letöltőjének utánzata."""
    HALOZATRA_VAR = 'várakozik a hálózatra'
    vege = ('kész', 'C:/x/film.mp4', '')

    def __init__(self, mappa, **kapcsolok):
        from types import SimpleNamespace as N
        assert kapcsolok['persist'] is False              # a felhasználó sorához nem nyúl
        self.pool = N(shutdown=lambda wait: None)
        self.job = N(progress=N(status=self.vege[0], filename=self.vege[1], error=self.vege[2]))

    def add(self, url, kind):
        self.kind = kind
        return self.job

    def stop(self, job):
        pass

    def close(self):
        pass


def test_letoltes_a_futo_superdl_lel(monkeypatch, tmp_path):
    import superdl.media
    monkeypatch.setattr(superdl.media, 'is_media_url', lambda url: True)
    assert b.core_downloader() is not None
    assert b.core_download(_Motor, 'https://a.hu/v?x=1', tmp_path, True, lambda: False) == ('Elkészült: film.mp4', True)
    hibas = type('Hibas', (_Motor,), {'vege': ('hiba', '', 'Ez a videó nem elérhető.')})
    assert b.core_download(hibas, 'https://a.hu/v', tmp_path, True, lambda: False) == ('Ez a videó nem elérhető.', False)
    fut = type('Fut', (_Motor,), {'vege': ('letöltés', '', '')})
    assert b.core_download(fut, 'https://a.hu/v', tmp_path, True, lambda: True)[1] is False


def test_kerdes_gombjai_bezarjak_az_ablakot():
    forras = open(b.__file__, encoding='utf-8').read()
    assert forras.count("wx.ID_YES, '&Igen')") == forras.count('answer_buttons(dialog, yes, no)') - 1


def test_patria_mp3():
    link = 'https://anchor.fm/s/186e581c/podcast/play/123/episode.mp3'
    item = f'<item><title>Diótörő</title><enclosure type="audio/mpeg" length="123" url="{link}"/></item>'
    def feed(items):
        return f'<rss><channel>{items}</channel></rss>'.encode()
    assert b.patria_enclosure(feed(item), ' Diótörő ') == (link, 123)
    for items in ('', item * 2, item.replace(link, 'https://example.org/a'), item.replace('audio/mpeg', 'text/html')):
        with pytest.raises(ValueError):
            b.patria_enclosure(feed(items), 'Diótörő')
    assert not b.patria_episode(None, 'https://example.org/')
