from unittest.mock import patch

import pytest
import wx

from modules_src.superagora.superagora_mod import blog


KEY = 'abc01234' * 4
POST = dict(id='1', state='published', title='Cím', body='Sorok', publishedAt='2026-12-18')


def page(rows, cursor=None):
    return dict(blogKey=KEY, page=rows, continueCursor=cursor, isDone=cursor is None, canPublish=True)


class Inline:
    def __init__(self, target, daemon):
        self.start = target


def test_stable_url_and_private_fields():
    with patch.object(blog.client, 'call') as call:
        for nick in ('Régi', 'Új'):
            call.return_value = page([dict(POST, nickname=nick, email='secret', profile='hidden')])
            url, posts, cursor, allowed = blog.fetch({}, 'token')
            assert allowed
            assert url == 'https://super-dl.com/agora/blog/' + KEY
            assert set(posts[0]) == {'id', 'title', 'body', 'publishedAt'}
        call.return_value = page([dict(POST, state='draft')])
        with pytest.raises(ValueError):
            blog.fetch({}, 'token')
        for invalid in ('name@example.org', '../', KEY + '?x', None):
            with pytest.raises(ValueError):
                blog.blog_url(invalid)


def test_publication_requires_confirmation_and_preserves_draft():
    app = wx.App.Get() or wx.App(False)
    with patch.object(blog.client, 'call') as call, patch('threading.Thread', Inline), \
            patch.object(wx, 'CallAfter', lambda f, result: f(result)), \
            patch.object(wx, 'MessageBox', side_effect=[wx.NO, wx.YES, wx.YES]) as confirm:
        call.side_effect = [page([], 'next'), page([POST]), TimeoutError(),
                            dict(id='1', blogKey=KEY), page([POST])]
        d = blog.BlogDialog(None, {}, lambda: 'token')
        try:
            assert d.more.IsEnabled()
            d._load(True)
            assert call.call_args.args[3]['paginationOpts']['cursor'] == 'next'
            assert d.detail.GetValue() == 'Sorok'
            d.subject.ChangeValue('Cím')
            d.body.ChangeValue('Sorok')
            d._send(None)
            assert call.call_count == 2
            assert blog.WARNING in confirm.call_args.args[0]
            assert confirm.call_args.args[2] & wx.NO_DEFAULT
            d._send(None)
            assert d.body.GetValue() == 'Sorok'
            first = call.call_args
            assert first.args[2] == 'agora/blog:publish'
            assert first.kwargs['mutation']
            payload = first.args[3]
            assert set(payload) == {'title', 'body', 'blogKey', 'requestId', 'confirmPublic'}
            assert payload['confirmPublic'] is True
            d._send(None)
            assert first == call.call_args_list[-2]
            assert not d.body.GetValue() and not d.subject.GetValue()
        finally:
            d.Destroy()
            app.Yield()


def test_first_open_and_withdraw():
    app = wx.App.Get() or wx.App(False)
    with patch.object(blog.client, 'call') as call, patch('threading.Thread', Inline), \
            patch.object(wx, 'CallAfter', lambda f, result: f(result)), \
            patch.object(wx, 'MessageBox', side_effect=[wx.NO, wx.YES]) as confirm:
        call.side_effect = [dict(page([]), blogKey='', canPublish=False), {'blogKey': KEY},
                            page([POST]), {'changed': True}, page([])]
        d = blog.BlogDialog(None, {}, lambda: 'token')
        try:
            assert call.call_args_list[1].args[2:] == ('agora/blog:ensureMine', {})
            assert call.call_args_list[1].kwargs['mutation']
            assert d.address.GetValue() == blog.blog_url(KEY)
            d.body.ChangeValue('helyi')
            d._withdraw(None)
            assert call.call_count == 3 and confirm.call_args.args[2] & wx.NO_DEFAULT
            d._withdraw(None)
            assert call.call_args_list[3].args[2:] == ('agora/blog:withdraw',
                                                      {'postId': '1', 'confirmWithdraw': True})
            assert not d.posts and not d.withdraw.IsEnabled()
            assert d.body.GetValue() == 'helyi'
        finally:
            d.Destroy()
            app.Yield()


def test_no_invalid_writes():
    with patch.object(blog.client, 'call') as call:
        for title, body in [(' ', 'text'), ('ok', ''), ('x'*121, 'ok'), ('ok', 'x'*10001)]:
            with pytest.raises(ValueError):
                blog.publish({}, 'token', KEY, title, body, 'test')
        call.assert_not_called()
