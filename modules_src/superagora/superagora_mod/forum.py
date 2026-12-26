"""Windows forum client. Topics and posts belong to the shared Agora backend."""
import uuid

import wx

from . import client
from .kozos import Allapot, ENTER, allit, ido, masol
from .request_dialog import RequestDialog


def fetch(cfg, token, topic_id=None, cursor=None):
    args = {'paginationOpts': {'numItems': 30, 'cursor': cursor}}
    if topic_id:
        args['topicId'] = topic_id
    path = 'agora/forum:' + ('listPosts' if topic_id else 'listTopics')
    result = client.call(cfg, token, path, args)
    if not isinstance(result, dict) or not isinstance(result.get('page'), list):
        raise client.AgoraError('Hibás fórumválasz.')
    more = result.get('continueCursor')
    if not isinstance(result.get('isDone'), bool) or (not result['isDone'] and
            (not isinstance(more, str) or not more or more == cursor)):
        raise client.AgoraError('Hibás lapozás.')
    rows = []
    for row in result['page']:
        fields = ('id', 'nickname', 'createdAt', 'body' if topic_id else 'title')
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k] for k in fields):
            raise client.AgoraError('Hiányos fórumadat.')
        if row.get('hidden', False) is not False:
            raise client.AgoraError('Rejtett tartalom.')
        rows.append({k: row[k] for k in fields})
    return rows, None if result['isDone'] else more, result.get('canWrite') is True


def publish(cfg, token, topic_id, title, body, request_id):
    if not 1 <= len(body.strip()) <= 5000 or (not topic_id and not 1 <= len(title.strip()) <= 120):
        raise ValueError('Hibás cím vagy szöveg.')
    args = {'body': body.strip(), 'requestId': request_id}
    if topic_id:
        args['topicId'] = topic_id
    else:
        args['title'] = title.strip()
    path = 'agora/forum:' + ('reply' if topic_id else 'createTopic')
    result = client.call(cfg, token, path, args, mutation=True)
    if not isinstance(result, dict) or not isinstance(result.get('id'), str) or not result['id']:
        raise client.AgoraError('A mentést nem sikerült igazolni.')
    return result['id']


class ForumDialog(RequestDialog):
    SUGO = ('A közös szöveges fórum.\n\n'
            'Enter a témán: megnyitás. A témában Enter: a hozzászólás teljes szövege, Escape: vissza a listára.\n'
            'Hosszabb szöveget írsz, ezért itt az Enter új sor, és a Ctrl+Enter küld.')

    def __init__(self, parent, cfg, get_token, topic=None):
        super().__init__(parent, title='Super Agora – ' + (topic['title'] if topic else 'Fórumtémák'),
                         size=(670, 640), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.cfg, self.get_token = cfg, get_token
        self.topic_id = topic['id'] if topic else None
        self.rows, self.cursor, self.pending = [], None, None
        self.busy = False
        self.can_write = False
        panel = wx.ScrolledWindow(self, style=wx.TAB_TRAVERSAL | wx.VSCROLL)
        panel.SetScrollRate(0, 12)
        box = wx.BoxSizer(wx.VERTICAL)

        def add(widget, weight=0):
            box.Add(widget, weight, wx.ALL | wx.EXPAND, 4)
            return widget

        def button(label, handler):
            control = add(wx.Button(panel, label=label))
            control.Bind(wx.EVT_BUTTON, handler)
            return control

        self.status = add(Allapot(panel, label='Betöltés…'))
        add(wx.StaticText(panel, label='Hozzászólások:' if topic else 'Fórumtémák:'))
        self.items = add(wx.ListBox(panel, size=(-1, 120)), 1)
        self.items.SetName('Hozzászólások' if topic else 'Fórumtémák')
        self.items.Bind(wx.EVT_LISTBOX, self._read)
        self.items.Bind(wx.EVT_LISTBOX_DCLICK, self._open)
        self.open_button = button('Teljes &szöveg' if topic else 'Téma &megnyitása', self._open)
        self.more = button('&Korábbi hozzászólások' if topic else '&Régebbi témák', lambda e: self._load(True))
        self.refresh = button('&Frissítés', lambda e: self._load(False))
        if topic:
            add(wx.StaticText(panel, label='Kijelölt hozzászólás teljes szövege:'))
            self.detail = add(wx.TextCtrl(panel, style=wx.TE_READONLY | wx.TE_MULTILINE), 1)
            self.detail.SetName('Kijelölt hozzászólás teljes szövege')
        else:
            add(wx.StaticText(panel, label='Új téma címe (1–120 karakter)'))
            self.subject = add(wx.TextCtrl(panel))
            self.subject.SetName('Új téma címe')
        label = 'Válasz' if topic else 'Témaindító szöveg'
        add(wx.StaticText(panel, label=label + ' (1–5000 karakter, az Agora tagjai olvashatják)'))
        self.body = add(wx.TextCtrl(panel, style=wx.TE_MULTILINE), 1)
        self.body.SetName(label)
        self.send = button(('Válasz &elküldése' if topic else 'Téma &létrehozása') + ' (Ctrl+Enter)', self._send)
        button('&Bezárás', lambda e: self.Close())
        panel.SetSizer(box)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self.Bind(wx.EVT_CLOSE, self._close)
        self._menut_kap(self.items)
        self.items.SetFocus()
        self._load(False)

    def _close(self, event):
        if self.body.GetValue() or (not self.topic_id and self.subject.GetValue()):
            if wx.MessageBox('A piszkozat bezáráskor elvész. Bezárod a fórumablakot?',
                             'Fórum', wx.YES_NO | wx.NO_DEFAULT, self) != wx.YES:
                return
        event.Skip()

    def _key(self, event):
        if event.GetKeyCode() in ENTER and event.ControlDown() and self.body.HasFocus():
            self._send(event)
        else:
            super()._key(event)

    def _enter(self, vezerlo):
        self._open(None)
        return True

    def _masolando(self, lista):
        i = self.items.GetSelection()
        return self.rows[i]['body' if self.topic_id else 'title'] if i >= 0 else ''

    def _menu_tetelek(self, lista):
        van = self.items.GetSelection() >= 0
        return [(self.open_button.GetLabelText(), lambda: self._open(None), van),
                ('Másolás', lambda: masol(self, self._masolando(lista)), van),
                (self.more.GetLabelText(), lambda: self._load(True), self.cursor)]

    def _clear_view(self):
        self.rows.clear()
        self.items.Clear()
        self.cursor = None
        self.can_write = False
        if self.topic_id:
            self.detail.ChangeValue('')

    def _controls(self):
        # Művelet közben is élnek: a foglaltságot kimondjuk, a fókusz nem vész el.
        allit(self.open_button, self.rows, self.items)
        allit(self.more, self.cursor, self.items)
        allit(self.send, self.can_write, self.body)

    def _load(self, append, saved=None):
        cursor = self.cursor if append else None

        def done(result):
            page, self.cursor, self.can_write = result
            index = self.items.GetSelection()
            selected = self.rows[index]['id'] if index >= 0 else None
            rows = {r['id']: r for r in self.rows} if append else {}
            rows.update((r['id'], r) for r in page)
            self.rows = list(rows.values())
            self.items.Set([(f"{r['nickname']}: " + ' '.join(r['body'][:200].split()) if self.topic_id else
                             f"{r['title']} – {r['nickname']}") + f" – {ido(r['createdAt'])}"
                            for r in self.rows])
            if rows:
                key = saved if saved in rows else selected
                self.items.SetSelection(list(rows).index(key) if key in rows else 0)
            self._read(None)
            self._announce(('Mentve. ' if saved else '') + f'{len(rows)} elem betöltve.'
                           + (' További elemekért lapozz tovább.' if self.cursor else '')
                           + ('' if self.can_write else ' Csak olvasható.'))
            if saved:
                self.items.SetFocus()

        self._run(lambda t: fetch(self.cfg, t, self.topic_id, cursor), done,
                  ('Mentve. ' if saved else '') + 'A fórum nem tölthető be. Próbáld újra a Frissítéssel.',
                  reading=True)

    def _read(self, event):
        i = self.items.GetSelection()
        if self.topic_id:
            self.detail.ChangeValue(self.rows[i]['body'] if i >= 0 else '')

    def _open(self, event):
        i = self.items.GetSelection()
        if i < 0:
            return
        if self.topic_id:
            self.detail.SetFocus()
        else:
            with ForumDialog(self, self.cfg, self.get_token, self.rows[i]) as dialog:
                dialog.ShowModal()
            self.items.SetFocus()

    def _send(self, event):
        if not self.can_write:
            self._announce('Jelenleg nem lehet írni. Frissítsd a fórumot.')
            return
        title = '' if self.topic_id else self.subject.GetValue()
        body = self.body.GetValue()
        if not self.topic_id and not 1 <= len(title.strip()) <= 120:
            self._announce('A cím 1–120 karakter legyen.')
            self.subject.SetFocus()
            return
        if not 1 <= len(body.strip()) <= 5000:
            self._announce('A szöveg 1–5000 karakter legyen.')
            self.body.SetFocus()
            return
        if self.busy:
            self._announce('Az előző művelet még tart, ez a küldés nem indult el. Próbáld újra.')
            return
        if not self.pending or self.pending[:2] != (title, body):
            self.pending = title, body, uuid.uuid4().hex
        key = self.pending[2]

        def done(saved):
            self.pending = None
            if self.body.GetValue() == body and (self.topic_id or self.subject.GetValue() == title):
                self.body.ChangeValue('')
                if not self.topic_id:
                    self.subject.ChangeValue('')
            self._load(False, saved)

        self._run(lambda t: publish(self.cfg, t, self.topic_id, title, body, key), done,
                  'A mentés nem igazolt. A piszkozat megmaradt. Ellenőrizd a fórumot.')
