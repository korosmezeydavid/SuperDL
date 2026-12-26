from unittest.mock import Mock, patch

import pytest
import wx

from modules_src.superagora.superagora_mod.direct_messages import DirectMessagesDialog
from modules_src.superagora.superagora_mod.rooms import RoomsDialog
from modules_src.superagora.superagora_mod.notifications import NotificationsDialog


@pytest.fixture(params=[DirectMessagesDialog, RoomsDialog])
def dialog(request):
    app = wx.App.Get() or wx.App(False)
    with patch.object(request.param, '_load_threads'):
        d = request.param(None, {}, lambda: 'test', Mock())
    d.thread_id, d.can_send = 'thread', True
    d.draft.ChangeValue('piszkozat')
    try:
        yield d
    finally:
        d.closed = True
        d.timer.Stop()
        d.Destroy()
        app.Yield()


def test_busy_send_reports_without_replay(dialog):
    dialog.busy = dialog.quiet_busy = True
    with patch.object(dialog, '_run') as run:
        dialog._send(None)
        run.assert_not_called()
    assert 'nem ment el' in dialog.status.GetLabel()
    assert dialog.draft.GetValue() == 'piszkozat'


def test_missing_token_rearms_poll(dialog):
    dialog.get_token = lambda: None
    dialog._timer(None)
    assert dialog.timer.IsRunning()
    dialog.timer.Stop()
    dialog.get_token = lambda: 'renewed'
    with patch.object(dialog, '_run') as run:
        dialog._timer(None)
        run.assert_called_once()


def page(numbers, done=True):
    return {'isDone': done, 'continueCursor': None if done else 'more',
            'page': [dict(id=i, nickname='A', body=str(i), mine=False, sentAt='now')
                     for i in numbers]}


def test_history_replacement_and_selection(dialog):
    apply = lambda p: dialog._apply_polled_history({'canSend': True}, p)
    apply(page(range(60, 0, -1)))
    dialog.history.SetSelection(2)
    dialog._select_message(None)
    apply(page([61] + [i for i in range(60, 10, -1) if i != 30], False))
    assert 30 not in [m['id'] for m in dialog.messages]
    assert dialog.history.GetSelection() == 2
    apply(page([61]))
    assert dialog.history.GetCount() == 1
    assert dialog._selected_id == 61
    apply(page([]))
    assert not dialog.messages and dialog.history_done
    assert dialog.draft.GetValue() == 'piszkozat'


def test_notification_page_keeps_position():
    app = wx.App.Get() or wx.App(False)
    with patch.object(NotificationsDialog, '_run') as run:
        d = NotificationsDialog(None, {}, lambda: 'test')
        try:
            run.call_args.args[1](page([4, 3], False))
            d.list.SetSelection(1)
            d._load(True)
            run.call_args.args[1](page([2, 1]))
            assert d.items[d.list.GetSelection()]['id'] == 3
        finally:
            d.Destroy()
            app.Yield()


def test_recovery_after_failed_refresh(dialog):
    class Inline:
        def __init__(self, target, daemon):
            self.start = target
    with patch('threading.Thread', Inline), patch.object(wx, 'CallAfter', lambda f: f()):
        dialog._run(Mock(side_effect=OSError()), Mock(), quiet=True)
        assert dialog.poll_warning
        dialog._run(lambda token: None, lambda result: None, quiet=True)
        assert 'helyreállt' in dialog.status.GetLabel()
        assert dialog.timer.IsRunning()
