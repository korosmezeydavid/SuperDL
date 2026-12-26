"""A SuperDL kezelési mintája a Super Agora ablakaiban (1.0.1)."""
import datetime
import time
import urllib.request
import threading
from unittest.mock import Mock, patch

import pytest
import wx

from modules_src.superagora.superagora_mod import auth, client, kozos
from modules_src.superagora.superagora_mod.blog import BlogDialog
from modules_src.superagora.superagora_mod.direct_messages import DirectMessagesDialog
from modules_src.superagora.superagora_mod.forum import ForumDialog
from modules_src.superagora.superagora_mod.friends import FriendsDialog
from modules_src.superagora.superagora_mod.members import MembersDialog
from modules_src.superagora.superagora_mod.notifications import NotificationsDialog
from modules_src.superagora.superagora_mod.own_profile import OwnProfileDialog
from modules_src.superagora.superagora_mod.profile_view import MemberProfileDialog
from modules_src.superagora.superagora_mod.rooms import (CreateRoomDialog, RoomInvitesDialog,
                                                         RoomPeopleDialog, RoomsDialog)
from modules_src.superagora.superagora_mod.window import AgoraFrame


@pytest.fixture
def app():
    a = wx.App.Get() or wx.App(False)
    yield a
    a.Yield()


@pytest.fixture
def keret(app, tmp_path):
    from superdl import store
    with patch.object(store, 'CONFIG_DIR', tmp_path):
        k = AgoraFrame()
        try:
            yield k
        finally:
            k.Close()


def nyit(osztaly, *args):
    with patch('threading.Thread'):       # semmilyen kérés nem indul
        return osztaly(*args)


ABLAKOK = [
    (BlogDialog, ()), (ForumDialog, ()), (ForumDialog, ({'id': 't', 'title': 'Téma'},)),
    (FriendsDialog, ()), (MembersDialog, ()), (NotificationsDialog, ()), (OwnProfileDialog, ()),
    (MemberProfileDialog, ('p', Mock())), (DirectMessagesDialog, (Mock(),)), (RoomsDialog, (Mock(),)),
    (RoomInvitesDialog, ()), (RoomPeopleDialog, ('r', 'members')),
]


def vezerlok(ablak):
    for gyerek in ablak.GetChildren():
        if not gyerek.IsTopLevel():
            yield gyerek
            yield from vezerlok(gyerek)


def nevtelenek(ablak):
    """Lista, szövegmező és választó előtt közvetlenül feliratnak kell állnia (Z-sorrend)."""
    rossz = []
    for szulo in [ablak, *vezerlok(ablak)]:
        testverek = [g for g in szulo.GetChildren() if not g.IsTopLevel()]
        for elozo, v in zip([None] + testverek, testverek):
            if isinstance(v, (wx.ListBox, wx.TextCtrl, wx.Choice)):
                if not isinstance(elozo, wx.StaticText) or isinstance(elozo, kozos.Allapot):
                    rossz.append(v.GetName())
    return rossz


def betuk(ablak):
    """Egyszerre látható gombok és jelölőnégyzetek Alt-betűi."""
    talalt = []
    for v in vezerlok(ablak):
        if isinstance(v, (wx.Button, wx.CheckBox)) and v.IsShown():
            felirat = v.GetLabel().replace('&&', '')
            if '&' in felirat:
                talalt.append(felirat[felirat.index('&') + 1].lower())
    return talalt


@pytest.mark.parametrize('osztaly,tovabbi', ABLAKOK)
def test_minden_mezonek_neve_van_es_nincs_utkozo_alt_betu(app, osztaly, tovabbi):
    d = nyit(osztaly, None, {}, lambda: 'x', *tovabbi)
    try:
        assert nevtelenek(d) == []
        b = betuk(d)
        assert len(b) == len(set(b)), b
        assert d.SUGO and d.GetTitle()
    finally:
        d.closed = True
        d.Destroy()


@pytest.mark.parametrize('bent', [False, True])
def test_foablak_nevek_betuk_es_nezet(keret, bent):
    if bent:
        keret.tokens = {'id_token': 'x'}
        keret._controls()
    assert nevtelenek(keret) == []
    b = betuk(keret) + ['a', 'g']       # az Agora és az Ugrás menü betűje
    assert len(b) == len(set(b)), b
    assert keret.login_button.IsShown() is not bent
    assert keret.history_list.IsShown() is bent
    assert keret.logout_button.IsShown() is bent


@pytest.mark.parametrize('osztaly,tovabbi', ABLAKOK)
def test_escape_bezar_f1_sugo_f5_frissit(app, osztaly, tovabbi):
    d = nyit(osztaly, None, {}, lambda: 'x', *tovabbi)
    try:
        def nyom(kod):
            e = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
            e.SetKeyCode(kod)
            with patch.object(wx.Window, 'FindFocus', return_value=None):
                d._key(e)
        with patch.object(d, 'Close') as zar, patch.object(kozos, 'sugo') as s, \
                patch.object(d, '_frissit') as f:
            nyom(wx.WXK_ESCAPE)
            nyom(wx.WXK_F1)
            nyom(wx.WXK_F5)
        zar.assert_called_once()
        s.assert_called_once()
        f.assert_called_once()
    finally:
        d.closed = True
        d.Destroy()


def test_ido_emberi_alakban():
    most = datetime.datetime(2026, 12, 26, 19, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))
    assert kozos.ido('2026-12-26T13:05:09.120Z', most) == 'ma 14:05'
    assert kozos.ido('2026-12-25T23:30:00Z', most) == 'ma 0:30'
    assert kozos.ido('2026-12-25T20:07:00Z', most) == 'tegnap 21:07'
    assert kozos.ido('2026-11-18T09:00:00Z', most) == 'november 18., 10:00'
    assert kozos.ido('2025-11-18T09:00:00Z', most) == '2025. november 18., 10:00'
    assert kozos.ido('now', most) == 'now' and kozos.ido('', most) == ''


def test_allapot_kimond_de_a_folyamatjelzo_nema(app):
    k = wx.Frame(None)
    s = kozos.Allapot(k, label='')
    with patch.object(kozos, 'mond') as mond:
        s.SetLabel('Betöltés…')
        mond.assert_not_called()
        s.SetLabel('Tom & Pál szobája')
        mond.assert_called_once()
    assert s.GetLabelText() == 'Tom & Pál szobája'
    k.Destroy()


def test_haterfrissites_nem_akadalyozza_a_kuldest(app):
    d = nyit(DirectMessagesDialog, None, {}, lambda: 'x', Mock())
    try:
        d.busy = False
        d.thread_id, d.can_send = 't', True
        d.draft.ChangeValue('szia')
        hivasok = []

        class Szal:
            def __init__(self, target, daemon):
                self.start = lambda: hivasok.append(target)
        with patch('threading.Thread', Szal), patch.object(wx, 'CallAfter', lambda f, *a: f(*a)), \
                patch.object(client, 'dm_send') as kuld, patch.object(d, '_load_history'):
            regi = Mock()
            d._run(lambda token: 'régi', regi, quiet=True)
            d._send(None)
            assert len(hivasok) == 2
            hivasok[0]()                       # a közben megjött frissítést eldobjuk
            regi.assert_not_called()
            assert d.busy
            hivasok[1]()
            kuld.assert_called_once()
        assert d.draft.GetValue() == '' and not d.busy
        assert d.timer.IsRunning()
    finally:
        d.closed = True
        d.timer.Stop()
        d.Destroy()


def test_valaszto_gyors_nyilazasa_az_utolso_listat_tolti(app):
    szalak = []

    class Szal:
        def __init__(self, target, daemon):
            self.start = lambda: szalak.append(target)
    lap = lambda nev: {'page': [{'profileId': nev, 'nickname': nev}], 'isDone': True, 'continueCursor': None}
    with patch('threading.Thread', Szal), patch.object(wx, 'CallAfter', lambda f, *a: f(*a)), \
            patch.object(client, 'friend_list', side_effect=lambda c, t, allapot, k: lap(allapot)):
        d = FriendsDialog(None, {}, lambda: 'x')
        try:
            for i in (1, 2):
                d.kind.SetSelection(i)
                d._change(None)
                assert d.kind.IsThisEnabled()
            for szal in reversed(szalak):
                szal()
            assert [x['profileId'] for x in d.items] == ['outgoing']
            assert d.cancel.IsThisEnabled() and not d.accept.IsThisEnabled()
        finally:
            d.closed = True
            d.Destroy()


def test_szerverkimaradas_nem_zarja_be_a_szobat():
    with patch.object(client, 'http_json', return_value=(503, {})):
        with pytest.raises(client.AgoraAtmeneti):
            client.call({'convex_url': 'https://x.invalid'}, 't', 'p')
    # A Convex saját, érdemi elutasítása továbbra sem átmeneti.
    with patch.object(client, 'http_json', return_value=(560, {'status': 'error'})):
        with pytest.raises(client.AgoraError) as hiba:
            client.call({'convex_url': 'https://x.invalid'}, 't', 'p')
    assert not isinstance(hiba.value, client.AgoraAtmeneti)


class Azonnal:
    def __init__(self, target, daemon=True):
        self.start = target


def test_net_nelkuli_megujitas_megorzi_a_belepest(keret):
    keret.saved_session = Mock()
    keret.remember_session = True
    keret.tokens, keret.claims = {'id_token': 'x', 'refresh_token': 'r'}, {'sub': 's', 'exp': 1}
    keret._controls()
    keret.draft.ChangeValue('félkész')
    with patch('threading.Thread', Azonnal), patch.object(wx, 'CallAfter', lambda f, *a: f(*a)), \
            patch.object(auth, 'discover', side_effect=auth.AuthError('nincs net')), \
            patch.object(auth, 'renew') as renew:
        assert keret._renew_if_due()
    renew.assert_not_called()
    keret.saved_session.clear.assert_not_called()
    assert keret.tokens['refresh_token'] == 'r' and keret.claims['sub'] == 's'
    assert keret.draft.GetValue() == 'félkész' and keret.history_list.IsShown()
    assert keret.refresh_timer.IsRunning()


def test_net_nelkuli_folytatas_nem_fogyasztja_el_a_mentett_belepest(keret):
    keret.saved_session = Mock()
    keret.saved_session.path.is_file.return_value = True
    with patch('threading.Thread', Azonnal), patch.object(wx, 'CallAfter', lambda f, *a: f(*a)), \
            patch.object(auth, 'discover', side_effect=auth.AuthError('A bejelentkezési szerver nem érhető el.')):
        keret._resume(None)
    keret.saved_session.take.assert_not_called()
    assert 'nem érhető el' in keret.status.GetValue()
    assert keret.resume_button.IsEnabled()


def test_megujitas_kozben_bezart_ablak_elmenti_a_belepest(keret):
    keret.saved_session = Mock()
    keret.remember_session = keret.closed = True
    with patch('threading.Thread', Azonnal), patch.object(wx, 'CallAfter', lambda f, *a: f(*a)):
        keret._worker(lambda: ({'refresh_token': 'uj'}, {}, {'sub': 's'}), Mock(), munkamenet=True)
    keret.saved_session.save.assert_called_once_with('uj', 's')
    keret.saved_session.release.assert_called_once()
    keret.closed = False


def test_friss_ertesites_nem_tunik_el_az_ot_masodperces_frissitestol(keret):
    keret.tokens = {'id_token': 'x'}
    keret.history_loaded = True
    keret.notification_counts = {'friends': 0}
    keret._update_notification_counts({'friends': 1})
    with patch('threading.Thread', Azonnal), patch.object(wx, 'CallAfter', lambda f, *a: f(*a)), \
            patch.object(client, 'profile', return_value={'nickname': 'Anna'}), \
            patch.object(client, 'history', return_value=[]):
        keret._auto_refresh(None)
        assert 'ismerőskérés' in keret.status.GetValue()
        keret._refresh(wx.CommandEvent())
        assert 'Anna' in keret.status.GetValue()


def test_szoba_urlap_hibas_nevnel_nyitva_marad(app):
    d = CreateRoomDialog(None)
    try:
        e = Mock()
        d.name.ChangeValue('x')
        d._ment(e)
        e.Skip.assert_not_called()
        assert '2–60' in d.status.GetLabel() and d.name.GetValue() == 'x'
        d.name.ChangeValue('Kocsma')
        d._ment(e)
        e.Skip.assert_called_once()
        assert nevtelenek(d) == []
    finally:
        d.Destroy()


def test_szobak_gombjai_a_bezaras_elott_jonnek(app):
    d = nyit(RoomsDialog, None, {}, lambda: 'x', Mock())
    try:
        gombok = [v for v in vezerlok(d) if isinstance(v, wx.Button)]
        assert gombok[-1] == d.close_button
    finally:
        d.closed = True
        d.timer.Stop()
        d.Destroy()


def test_bongeszo_lapja_magyarul_szol_es_a_kapu_kizarolagos():
    szerver = auth.CallbackServer(('127.0.0.1', 0), auth.Handler)
    szerver.done, szerver.expected_state = threading.Event(), 's'
    threading.Thread(target=szerver.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{szerver.server_port}/callback?code=c&state=s') as v:
            lap = v.read().decode('utf-8')
        assert "lang='hu'" in lap and 'térj vissza a Super Agora' in lap
        with pytest.raises(OSError):
            auth.CallbackServer(('127.0.0.1', szerver.server_port), auth.Handler)
    finally:
        szerver.shutdown()
        szerver.server_close()


def test_hosszu_uzenetsor_csak_az_utolsot_mondja(app):
    k = wx.Frame(None)
    ujak = [{'mine': False, 'nickname': 'A', 'body': str(i)} for i in range(5)]
    with patch.object(kozos, 'aktiv', return_value=True), patch.object(kozos, 'mond') as mond, \
            patch('modules_src.superagora.superagora_mod.settings.load', return_value={'read_messages': True}):
        kozos.uj_uzenetek(k, ujak)
    assert [h.args[1] for h in mond.call_args_list] == ['5 új üzenet. Az utolsó:', 'A: 4']
    k.Destroy()


def test_helyi_menu_a_kijelolt_uzenet_muveleteivel(app):
    d = nyit(DirectMessagesDialog, None, {}, lambda: 'x', Mock())
    try:
        d.busy, d.thread_id = False, 't'
        d.messages = [dict(id='1', nickname='Géza', body='Első\nMásodik', mine=False, sentAt='now')]
        d.history.Set(['x'])
        d.history.SetSelection(0)
        nyitott = []

        def felugrik(menu, hely):
            nyitott.extend((t.GetItemLabelText(), t.IsEnabled()) for t in menu.GetMenuItems())
            menu.ProcessEvent(wx.CommandEvent(wx.wxEVT_MENU, menu.GetMenuItems()[1].GetId()))
        with patch.object(d.history, 'PopupMenu', felugrik), patch.object(wx, 'CallAfter', lambda f: f()), \
                patch('modules_src.superagora.superagora_mod.direct_messages.masol') as masol:
            d._menu_mutat(d.history)
        assert nyitott == [('Teljes szöveg megnyitása', True), ('Üzenet másolása', True),
                           ('Küldő adatlapja', True), ('Régebbi üzenetek betöltése', False)]
        masol.assert_called_once_with(d, 'Első\nMásodik')
    finally:
        d.closed = True
        d.timer.Stop()
        d.Destroy()


def azonnal():
    return patch('threading.Thread', Azonnal), patch.object(wx, 'CallAfter', lambda f, *a: f(*a))


def test_szoba_letrehozasa_vegig_es_utana_az_uj_szoban_allunk(app):
    """Az 1.0.0-ban az űrlap a megjelenése előtt elszállt: senki nem tudott szobát létrehozni."""
    szobak, valasz = [], []

    def http(url, body, headers):
        import json
        keres = json.loads(body)
        nev, a = keres['path'], keres['args']
        if nev.endswith('createOwnRoom'):
            assert url.endswith('/api/mutation')
            assert a == {'title': 'Kocsma', 'description': 'Esti duma', 'visibility': 'private'}
            if valasz:
                return 560, {'status': 'error', 'errorMessage': 'titkos', 'errorData': {'code': valasz.pop()}}
            szobak.append({'key': 'k1', 'title': 'Kocsma', 'description': 'Esti duma',
                           'visibility': 'private', 'isOwner': True, 'ownerNickname': 'Én'})
            return 200, {'status': 'success', 'value': {'roomKey': 'k1'}}
        ertek = {'agora/rooms:listRooms': [{'key': 'legacy', 'title': 'Közösségi szoba'}],
                 'agora/userRooms:myRooms': list(szobak),
                 'agora/userRooms:listPublicRooms': {'page': [], 'isDone': True, 'continueCursor': None}}[nev]
        return 200, {'status': 'success', 'value': ertek}

    kitoltve = []

    def modal(urlap):
        kitoltve.append((urlap.name.GetValue(), urlap.description.GetValue(), urlap.visibility.GetSelection()))
        urlap.name.ChangeValue('Kocsma')
        urlap.description.ChangeValue('Esti duma')
        urlap.visibility.SetSelection(1)
        return wx.ID_OK
    szal, utana = azonnal()
    with szal, utana, patch.object(client, 'http_json', http), patch.object(CreateRoomDialog, 'ShowModal', modal):
        d = RoomsDialog(None, {'convex_url': 'https://x.invalid'}, lambda: 't', Mock())
        try:
            for kod, szoveg in (('CONFLICT', 'már létezik'), ('QUOTA_EXCEEDED', 'legfeljebb 5')):
                valasz.append(kod)
                d._create_room(None)
                assert szoveg in d.status.GetLabel() and 'titkos' not in d.status.GetLabel()
                assert len(d.threads) == 1
            d._create_room(None)
            assert kitoltve == [('', '', 0), ('Kocsma', 'Esti duma', 1), ('Kocsma', 'Esti duma', 1)]
            assert d.threads[d.list.GetSelection()]['threadId'] == 'k1'
            assert d.uj_szoba_piszkozat is None
        finally:
            d.closed = True
            d.timer.Stop()
            d.Destroy()


def test_ismeretlen_szerverkod_nem_jut_a_felhasznalohoz():
    with patch.object(client, 'http_json', return_value=(560, {'status': 'error', 'errorData': {'code': 'BELSO_TITOK'}})):
        with pytest.raises(client.AgoraError) as hiba:
            client.create_room({'convex_url': 'https://x.invalid'}, 't', 'Kocsma', '', False)
    assert hiba.value.indok is None and 'BELSO' not in str(hiba.value)


def test_megnyitott_beszelgetes_magatol_olvasott(app):
    uzenet = dict(id='1', nickname='Géza', body='Szia', mine=False, sentAt='2026-12-26T10:00:00Z')
    oldal = lambda sorok: {'page': sorok, 'isDone': True, 'continueCursor': None}
    szal, utana = azonnal()
    with szal, utana, patch.object(client, 'dm_list', return_value=oldal([{'threadId': 't', 'nickname': 'Géza', 'unread': True}])), \
            patch.object(client, 'dm_info', return_value={'canSend': True, 'nickname': 'Géza'}), \
            patch.object(client, 'dm_history', return_value=oldal([uzenet])) as elozmeny, \
            patch.object(client, 'dm_mark_read') as jel:
        d = DirectMessagesDialog(None, {}, lambda: 'x', Mock())
        try:
            assert 'olvasatlan' in d.list.GetString(0)
            jel.assert_not_called()
            d._select_thread(None)
            jel.assert_called_once_with({}, 'x', 't', '2026-12-26T10:00:00Z')
            assert d.list.GetString(0) == 'Géza'
            uj = dict(uzenet, id='2', sentAt='2026-12-26T11:00:00Z')
            elozmeny.return_value = oldal([uj, uzenet])
            with patch('modules_src.superagora.superagora_mod.direct_messages.aktiv', return_value=False):
                d._timer(None)
            assert jel.call_count == 1            # nem vagy az ablaknál: olvasatlan marad
            with patch('modules_src.superagora.superagora_mod.direct_messages.aktiv', return_value=True):
                d._timer(None)
                d._timer(None)
            assert jel.call_count == 2 and jel.call_args.args[3] == '2026-12-26T11:00:00Z'
        finally:
            d.closed = True
            d.timer.Stop()
            d.Destroy()
