"""Personal blog. Only explicitly confirmed posts leave the editor."""
import re
import uuid

import wx

from . import client
from .kozos import Allapot, ENTER, allit, ido, masol, mond
from .request_dialog import RequestDialog


WARNING = 'A bejegyzést bárki olvashatja az interneten, bejelentkezés nélkül is.'


def blog_url(key):
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key):
        raise ValueError('Érvénytelen blogazonosító.')
    return 'https://super-dl.com/agora/blog/' + key


def fetch(cfg, token, cursor=None):
    args = {'paginationOpts': {'numItems': 20, 'cursor': cursor}}
    data = client.call(cfg, token, 'agora/blog:mine', args)
    if (cursor is None and data.get('blogKey') == '' and data.get('page') == []
            and data.get('canPublish') is False):
        created = client.call(cfg, token, 'agora/blog:ensureMine', {}, mutation=True)
        expected = blog_url(created['blogKey'])
        data = client.call(cfg, token, 'agora/blog:mine', args)
        if blog_url(data['blogKey']) != expected:
            raise ValueError('A blogazonosító eltér.')
    url = blog_url(data['blogKey'])
    more = None if data['isDone'] else data['continueCursor']
    if not isinstance(data['isDone'], bool) or (not data['isDone'] and
            (not isinstance(more, str) or not more or more == cursor)):
        raise ValueError('Hibás lapozás.')
    posts = []
    for row in data['page']:
        if row.get('state') != 'published' or row.get('hidden', False) is not False:
            raise ValueError('Nem nyilvános tartalom.')
        post = {k: row[k] for k in ('id', 'title', 'body', 'publishedAt')}
        if not all(isinstance(v, str) and v for v in post.values()):
            raise ValueError('Hiányos bejegyzés.')
        posts.append(post)
    return url, posts, more, data.get('canPublish') is True


def publish(cfg, token, key, title, body, request_id):
    blog_url(key)
    if not 1 <= len(title.strip()) <= 120 or not 1 <= len(body.strip()) <= 10000:
        raise ValueError('Érvénytelen bejegyzés.')
    data = client.call(cfg, token, 'agora/blog:publish',
                       dict(blogKey=key, title=title.strip(), body=body.strip(),
                            requestId=request_id, confirmPublic=True), mutation=True)
    if data['blogKey'] != key or not isinstance(data['id'], str) or not data['id']:
        raise ValueError('Nem igazolt közzététel.')
    return data['id']


class BlogDialog(RequestDialog):
    SUGO = ('A saját, bárki által olvasható blogod.\n\n'
            'Új bejegyzéshez írj címet és szöveget. A listában a már közzétett bejegyzéseid vannak.\n'
            'Enter a listán: a bejegyzés szövege, Escape: vissza a listára.\n'
            'A szövegmezőben Ctrl+Enter: közzététel, előtte mindig rákérdezünk.')

    def __init__(self, parent, cfg, get_token):
        super().__init__(parent, title='Super Agora – Saját blogom', size=(680, 690),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.cfg, self.get_token = cfg, get_token
        self.busy, self.posts = False, []
        self.cursor = self.pending = self.url = None
        self.original_url = None
        self.can_publish = False
        panel = wx.ScrolledWindow(self, style=wx.TAB_TRAVERSAL | wx.VSCROLL)
        panel.SetScrollRate(0, 12)
        box = wx.BoxSizer(wx.VERTICAL)

        def add(widget, proportion=0):
            box.Add(widget, proportion, wx.EXPAND | wx.ALL, 4)
            return widget

        def field(name, style=0):
            add(wx.StaticText(panel, label=name))
            ctrl = add(wx.TextCtrl(panel, style=style), int(bool(style & wx.TE_MULTILINE)))
            ctrl.SetName(name)
            return ctrl

        def button(label, handler):
            ctrl = add(wx.Button(panel, label=label))
            ctrl.Bind(wx.EVT_BUTTON, handler)
            return ctrl

        self.status = add(Allapot(panel, label='Blog betöltése…'))
        self.address = field('A blog megosztható címe', wx.TE_READONLY)
        self.copy = button('Cím &másolása', self._copy)
        add(wx.StaticText(panel, label='Nyilvános bejegyzéseim:'))
        self.items = add(wx.ListBox(panel, size=(-1, 90)), 1)
        self.items.SetName('Nyilvános bejegyzéseim')
        self.items.Bind(wx.EVT_LISTBOX, self._read)
        self.detail = field('Kijelölt bejegyzés', wx.TE_READONLY | wx.TE_MULTILINE)
        self.withdraw = button('Kijelölt bejegyzés &visszavonása…', self._withdraw)
        self.more = button('&Régebbi bejegyzések', lambda e: self._load(True))
        self.refresh = button('&Frissítés', lambda e: self._load())
        self.subject = field('Új bejegyzés címe (1–120 karakter)')
        self.body = field('Bejegyzés szövege (1–10 000 karakter)', wx.TE_MULTILINE)
        add(wx.StaticText(panel, label=WARNING))
        self.send = button('Nyilvános &közzététel…', self._send)
        button('&Bezárás', lambda e: self.Close())
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self._menut_kap(self.items)
        self.subject.SetFocus()
        self._load()

    def _key(self, event):
        if event.GetKeyCode() in ENTER and event.ControlDown() and self.body.HasFocus():
            self._send(event)
        else:
            super()._key(event)

    def _enter(self, vezerlo):
        self.detail.SetFocus()
        return True

    def _masolando(self, lista):
        i = self.items.GetSelection()
        return self.posts[i]['body'] if i >= 0 else ''

    def _menu_tetelek(self, lista):
        van = self.items.GetSelection() >= 0
        return [('Bejegyzés szövege', self.detail.SetFocus, van),
                ('Másolás', lambda: masol(self, self._masolando(lista)), van),
                ('Visszavonás…', lambda: self._withdraw(None), van)]

    def _close(self, event):
        if self.subject.GetValue() or self.body.GetValue():
            if wx.MessageBox('A piszkozat bezáráskor elvész. Bezárod az ablakot?',
                             'Saját blogom', wx.YES_NO | wx.NO_DEFAULT, self) != wx.YES:
                return
        event.Skip()

    def _clear_view(self):
        self.can_publish = False
        self.url = self.cursor = None
        self.address.ChangeValue('')
        self.posts.clear()
        self.items.Clear()
        self.detail.ChangeValue('')

    def _controls(self):
        allit(self.copy, self.url, self.items)
        allit(self.more, self.cursor, self.items)
        allit(self.send, self.can_publish and self.url, self.body)
        allit(self.withdraw, self.posts, self.items)

    def _copy(self, event):
        if not self.url:
            return
        self.address.SelectAll()
        self.address.Copy()
        mond(self, 'A blog címe a vágólapra került.')

    def _read(self, event):
        i = self.items.GetSelection()
        self.detail.ChangeValue(self.posts[i]['body'] if i >= 0 else '')

    def _withdraw(self, event):
        index = self.items.GetSelection()
        if not 0 <= index < len(self.posts):
            return
        if self.busy:
            self._announce('Művelet folyamatban. Próbáld újra egy pillanat múlva.')
            return
        post = self.posts[index]
        if wx.MessageBox(f"A visszavonás végleges. Visszavonod ezt a bejegyzést?\n"
                         f"{post['title']} – {ido(post['publishedAt'])}", 'Végleges visszavonás',
                         wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
            return

        def action(token):
            result = client.call(self.cfg, token, 'agora/blog:withdraw',
                                 {'postId': post['id'], 'confirmWithdraw': True}, mutation=True)
            if not isinstance(result.get('changed'), bool):
                raise ValueError('Nem igazolt visszavonás.')
            return result['changed']

        def done(changed):
            self._clear_view()
            self._load(notice='Visszavonva. ' if changed else 'Nem történt változás. ')

        self._run(action, done, 'A visszavonás nem igazolt. Frissítsd a listát.')

    def _load(self, append=False, saved=None, notice=''):
        cursor = self.cursor if append else None
        prefix = 'Közzétéve. ' if saved else notice

        def done(result):
            url, page, self.cursor, self.can_publish = result
            if self.original_url and url != self.original_url:
                self._clear_view()
                self._announce('A blog címe megváltozott. Nyisd meg újra a blogot.')
                return
            self.original_url = self.url = url
            self.address.ChangeValue(url)
            index = self.items.GetSelection()
            selected = self.posts[index]['id'] if index >= 0 else None
            rows = {p['id']: p for p in self.posts} if append else {}
            rows.update((p['id'], p) for p in page)
            self.posts = list(rows.values())
            self.items.Set([p['title'] + ' – ' + ido(p['publishedAt']) for p in self.posts])
            if rows:
                key = saved or selected
                self.items.SetSelection(list(rows).index(key) if key in rows else 0)
            self._read(None)
            self._announce(prefix + f'{len(rows)} nyilvános bejegyzés betöltve.'
                           + ('' if self.can_publish else ' Közzététel nem engedélyezett.'))

        self._run(lambda t: fetch(self.cfg, t, cursor), done,
                  prefix + 'A blog jelenleg nem tölthető be.', reading=True)

    def _send(self, event):
        if self.busy or not self.url or not self.can_publish:
            self._announce('Most nem lehet közzétenni. A szöveg megmaradt; frissíts F5-tel, és próbáld újra.')
            return
        title, body = self.subject.GetValue(), self.body.GetValue()
        if not 1 <= len(title.strip()) <= 120 or not 1 <= len(body.strip()) <= 10000:
            self._announce('A cím 1–120, a szöveg 1–10 000 karakter legyen.')
            return
        if wx.MessageBox(f'{WARNING}\n\nKözzéteszed ezt a bejegyzést?\n{title}',
                         'Nyilvános közzététel', wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                         self) != wx.YES:
            return
        key = self.url.rsplit('/', 1)[1]
        if not self.pending or self.pending[:3] != (key, title, body):
            self.pending = key, title, body, uuid.uuid4().hex
        request = self.pending

        def done(saved):
            self.pending = None
            if (self.subject.GetValue(), self.body.GetValue()) == (title, body):
                self.subject.ChangeValue('')
                self.body.ChangeValue('')
            self._load(saved=saved)

        self._run(lambda t: publish(self.cfg, t, *request), done,
                  'A közzététel nem igazolt. A piszkozat megmaradt. Frissíts a következő próbálkozás előtt.')
