import os
from pathlib import Path
import subprocess
import wx
import wx.html2 as web

_item = None
_window = None


def launch_normal(opener):
    # Local opt-in only. Never change the Core's WebView environment.
    home = Path.home()
    if not (home / '.superdl' / 'superbrowser-standalone.flag').is_file():
        return opener()
    runtime = home / 'AppData/Local/Programs/Python/Python312/pythonw.exe'
    script = Path(__file__).resolve().with_name('window.py')
    env = os.environ.copy()
    for key in ('SUPERBROWSER_PRIVATE', 'SUPERBROWSER_PRIVATE_APP', 'WEBVIEW2_USER_DATA_FOLDER'):
        env.pop(key, None)
    try:
        if not script.is_file():
            raise FileNotFoundError(script)
        subprocess.Popen([str(runtime), '-E', '-P', str(script), '--diagnose'],
                         cwd=str(script.parent), env=env,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as exc:
        wx.MessageBox(f'A megszokott böngészőprofil nem indítható. Másik profilra nem váltottunk. {exc}',
                      'Super Browser', wx.OK | wx.ICON_ERROR)


def register(core):
    global _item
    from .window import Browser

    def factory(parent):
        global _window
        if not web.WebView.IsBackendAvailable(web.WebViewBackendEdge):
            raise RuntimeError('A Super Browserhez a Microsoft Edge WebView2 szükséges.')
        _window = Browser(parent)
        return _window

    opener = core.register_window('superbrowser', factory)
    menu = core.add_menu('&Eszközök')
    _item = core.add_menu_item(menu, 'Super &Browser…', lambda: launch_normal(opener),
                               help='Billentyűzettel kezelhető webböngésző')


def unregister(core):
    global _item, _window
    from .window import OPEN_WINDOWS
    for frame in list(OPEN_WINDOWS):
        if frame:
            frame.Close()
    if _window:
        _window.Close()
    _window = None
    if _item is not None:
        core.remove_menu_item(_item)
        _item = None
