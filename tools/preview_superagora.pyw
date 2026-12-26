"""Local, unpublished Super Agora test window. No install, no Core changes."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import wx
from modules_src.superagora.superagora_mod.window import AgoraFrame

if __name__ == '__main__':
    app = wx.App(False)
    frame = AgoraFrame()
    frame.Show()
    app.MainLoop()
