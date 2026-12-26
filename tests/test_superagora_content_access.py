import json
from unittest.mock import patch

import pytest
import wx

from modules_src.superagora.superagora_mod import blog, client, forum


class Inline:
    def __init__(self, target, daemon):
        self.start = target


def snapshot():
    row = dict(id='p', nickname='Anna', createdAt='now', title='Cím', body='Nyilvános',
               publishedAt='now', state='published', email='private')
    return dict(blogKey='a'*32, page=[row], isDone=True, continueCursor=None, canWrite=True, canPublish=True)


@pytest.mark.parametrize('kind', ['forum', 'blog'])
@pytest.mark.parametrize('failure', ['denied', 'hidden', 'expired', 'changed'])
def test_read_access_loss_clears_display_and_keeps_draft(kind, failure):
    app = wx.App.Get() or wx.App(False)
    session = ['local-only']
    requests = []

    def transport(url, body, headers):
        requests.append((url, json.loads(body), headers))
        value = snapshot()
        if len(requests) > 1:
            if failure == 'denied':
                return 403, {'status': 'error'}
            if failure == 'hidden':
                value['page'][0]['hidden'] = True
            if failure == 'changed':
                session[0] = 'new'
        return 200, {'status': 'success', 'value': value}

    with patch.object(client, 'http_json', transport), patch('threading.Thread', Inline), \
            patch.object(wx, 'CallAfter', lambda f, result: f(result)):
        args = None, {'convex_url': 'https://local.invalid'}, lambda: session[0]
        d = (blog.BlogDialog(*args) if kind == 'blog' else
             forum.ForumDialog(*args, topic={'id': 't', 'title': 'Cím'}))
        try:
            assert requests[0][0] == 'https://local.invalid/api/query'
            assert requests[0][2]['Authorization'] == 'Bearer local-only'
            assert requests[0][1]['path'] == ('agora/blog:mine' if kind == 'blog' else 'agora/forum:listPosts')
            assert d.detail.GetValue() == 'Nyilvános'
            assert d.send.IsEnabled()
            assert 'email' not in (d.posts if kind == 'blog' else d.rows)[0]
            d.body.ChangeValue('helyi piszkozat')
            if failure == 'expired':
                session[0] = None
            d._load(False)
            assert len(requests) == (1 if failure == 'expired' else 2)
            assert not d.items.GetCount() and not d.detail.GetValue()
            assert not d.send.IsEnabled()
            assert d.body.GetValue() == 'helyi piszkozat'
            if kind == 'blog':
                assert not d.address.GetValue() and not d.copy.IsEnabled()
        finally:
            d.Destroy()
            app.Yield()


@pytest.mark.parametrize('permission', [False, 'true', None])
def test_blog_publication_blocked(permission):
    app = wx.App.Get() or wx.App(False)
    data = snapshot()
    data['canPublish'] = permission
    with patch.object(client, 'call', return_value=data) as call, patch('threading.Thread', Inline), \
            patch.object(wx, 'CallAfter', lambda f, value: f(value)), patch.object(wx, 'MessageBox') as ask:
        d = blog.BlogDialog(None, {}, lambda: 'test')
        try:
            d.subject.ChangeValue('Cím')
            d.body.ChangeValue('Szöveg')
            d._send(None)
            assert not d.send.IsEnabled()
            ask.assert_not_called()
            call.assert_called_once()
        finally:
            d.Destroy()
            app.Yield()


@pytest.mark.parametrize('permission', [False, 'true', None])
def test_locked_topic_no_keyboard_send(permission):
    app = wx.App.Get() or wx.App(False)
    data = snapshot()
    data['canWrite'] = permission
    with patch.object(client, 'call', return_value=data) as call, patch('threading.Thread', Inline), \
            patch.object(wx, 'CallAfter', lambda f, value: f(value)):
        d = forum.ForumDialog(None, {}, lambda: 'test', {'id': 't', 'title': 'Téma'})
        try:
            assert not d.send.IsEnabled()
            d.body.ChangeValue('válasz')
            d._send(None)
            call.assert_called_once()
            assert d.detail.GetValue() == 'Nyilvános'
        finally:
            d.Destroy()
            app.Yield()
