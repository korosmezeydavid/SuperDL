from unittest.mock import patch

import pytest
import wx

from modules_src.superagora.superagora_mod import forum


class Inline:
    def __init__(self, target, daemon):
        self.start = target


def page(rows, cursor=None):
    return dict(page=rows, continueCursor=cursor, isDone=cursor is None, canWrite=True)


def row(key):
    return dict(id=key, title='Cím', body='Sor\nKettő', nickname='Anna', createdAt='2026-12-18')


@pytest.mark.parametrize('topic', [None, row('t')])
def test_forum_workflow(topic):
    app = wx.App.Get() or wx.App(False)
    with patch.object(forum.client, 'call') as call, patch('threading.Thread', Inline), \
            patch.object(wx, 'CallAfter', lambda fn, value: fn(value)):
        call.side_effect = [page([row('a')], 'next'), page([row('a'), row('b')]),
                            OSError(), {'id': 'new'}, page([row('new')])]
        d = forum.ForumDialog(None, {}, lambda: 'token', topic)
        try:
            assert d.more.IsEnabled()
            d._load(True)
            assert call.call_args.args[3]['paginationOpts']['cursor'] == 'next'
            assert d.items.GetCount() == 2 and not d.more.IsEnabled()
            if topic:
                assert d.detail.GetValue() == 'Sor\nKettő'
            else:
                d.subject.ChangeValue('Cím')
            d.body.ChangeValue('Válasz')
            d._send(None)
            assert d.body.GetValue() == 'Válasz'
            first = call.call_args
            assert first.args[2] == 'agora/forum:' + ('reply' if topic else 'createTopic')
            assert first.kwargs['mutation']
            assert first.args[3].get('topicId') == ('t' if topic else None)
            d._send(None)
            assert first == call.call_args_list[-2]
            assert not d.body.GetValue() and d.rows[0]['id'] == 'new'
        finally:
            d.Destroy()
            app.Yield()


def test_invalid_forum_data():
    with patch.object(forum.client, 'call') as call:
        for title, body in [(' ', 'text'), ('a'*121, 'text'), ('ok', ' '), ('ok', 'a'*5001)]:
            with pytest.raises(ValueError):
                forum.publish({}, 'token', None, title, body, 'key')
        call.assert_not_called()
        call.return_value = page([], 'again')
        with pytest.raises(forum.client.AgoraError):
            forum.fetch({}, 'token', cursor='again')
        call.return_value = page([{'id': 'x'}])
        with pytest.raises(forum.client.AgoraError):
            forum.fetch({}, 'token')


def test_filtered_empty_page_and_cancel_close():
    app = wx.App.Get() or wx.App(False)
    with patch.object(forum.client, 'call', side_effect=[page([], 'next'), page([row('a')])]), \
            patch('threading.Thread', Inline), patch.object(wx, 'CallAfter', lambda f, v: f(v)), \
            patch.object(wx, 'MessageBox', return_value=wx.NO):
        d = forum.ForumDialog(None, {}, lambda: 'token')
        try:
            assert d.more.IsEnabled() and 'lapozz' in d.status.GetLabel()
            d._load(True)
            assert d.rows[0]['id'] == 'a'
            d.subject.ChangeValue('Piszkozat')
            e = wx.CloseEvent()
            d._close(e)
            assert not e.GetSkipped() and d.subject.GetValue() == 'Piszkozat'
        finally:
            d.Destroy()
            app.Yield()
