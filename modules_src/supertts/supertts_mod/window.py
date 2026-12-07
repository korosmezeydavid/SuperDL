import threading
import wx
from . import pack

INFO = '''A Super TTS 40 offline magyar hangprofilt ad a SuperDL könyvolvasójához és hangoskönyv-készítőjéhez.

Piper: Anna, Berta, Imre (3 profil).
Supertonic 3: tíz női és férfi profil.
Multivox: Márton, Mátyás, Miska, Melinda, Magda és Manci változatai (24 profil).
MOSS: Ava és Bella (2 profil).
MBROLA HU1: egy magyar hang.

A teljes csomag egyszeri letöltése 824 MB; telepítéséhez körülbelül 3 GB szabad hely ajánlott. A motorok és modellek benne vannak, Python nem szükséges. A telepítés a Könyvek modult is frissíti. Utána indítsd újra a SuperDL-t.

A meglévő saját FlexVoice Zita és Péter, illetve telefonos változataik automatikusan felismerhetők. A FlexVoice saját hangadatait ez a csomag nem terjeszti.

Ezek a hangok a SuperDL-ben használhatók, nem települnek Windows SAPI- vagy NVDA-hangként. A felolvasott szöveg helyben marad. A gyengébb gépekhez elsőként Piper vagy Multivox ajánlott; a MOSS lényegesen lassabb lehet.

Források: OHF-Voice/piper-voices; k2-fsa/sherpa-onnx; Supertone/supertonic; OpenMOSS; BME TTT Multivox 4; numediart/MBROLA és MBROLA-voices.
Az eredeti licencek, forrásmegjelölések és szükséges forráskódok a hangcsomagban vannak. A Supertonic modell OpenRAIL-M licencű. A Multivox eredeti, változatlan csomagját csak ingyenesen lehet továbbadni; az MBROLA HU1 külön licencfeltételei is megmaradnak. A csomag ingyenes terjesztésre készült.
'''


class TTSFrame(wx.Frame):
    def __init__(self, parent=None, *args, **kwargs):
        super().__init__(parent, title='Super TTS – magyar hangok', size=(740, 620))
        self.cancel = threading.Event()
        self.busy = False
        self.dead = False
        self.last_percent = -10
        panel = wx.Panel(self)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(wx.StaticText(panel, label='&Tudnivalók és hanglista:'), 0, wx.ALL, 8)
        info = wx.TextCtrl(panel, value=INFO, style=wx.TE_MULTILINE | wx.TE_READONLY)
        info.SetName('Tudnivalók és hanglista')
        box.Add(info, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.status = wx.TextCtrl(panel, value=('A hangcsomag már telepítve van.' if pack.ready() else 'A hangcsomag még nincs telepítve.'), style=wx.TE_READONLY)
        self.status.SetName('Telepítés állapota')
        box.Add(self.status, 0, wx.EXPAND | wx.ALL, 8)
        self.gauge = wx.Gauge(panel, range=100)
        self.gauge.SetName('Hangcsomag letöltése, százalék')
        box.Add(self.gauge, 0, wx.EXPAND | wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.install_btn = wx.Button(panel, label='Teljes hangcsomag &telepítése')
        self.cancel_btn = wx.Button(panel, label='Letöltés &megszakítása')
        self.cancel_btn.Disable()
        close = wx.Button(panel, wx.ID_CLOSE, '&Bezárás')
        for button in (self.install_btn, self.cancel_btn, close):
            row.Add(button, 0, wx.ALL, 5)
        box.Add(row)
        panel.SetSizer(box)
        self.install_btn.Bind(wx.EVT_BUTTON, self.start)
        self.cancel_btn.Bind(wx.EVT_BUTTON, lambda event: self.cancel.set())
        close.Bind(wx.EVT_BUTTON, lambda event: self.Close())
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.install_btn.SetFocus()

    def say(self, text):
        if self.dead:
            return
        self.status.SetValue(text)
        from superdl import screenreader
        screenreader.speak(text)
        if text.startswith('A 40 hangprofil'):
            self.cancel_btn.Disable()

    def progress(self, count, size):
        percent = int(count * 100 / size)
        if percent // 10 > self.last_percent // 10:
            self.last_percent = percent
            wx.CallAfter(self.update_progress, percent)

    def update_progress(self, percent):
        if not self.dead:
            self.gauge.SetValue(percent)
            self.say(f'Hangcsomag letöltése: {percent} százalék.')

    def start(self, event):
        if self.busy:
            return
        self.busy = True
        self.cancel.clear()
        self.last_percent = -10
        self.install_btn.Disable()
        self.cancel_btn.Enable()
        self.say('A teljes hangcsomag letöltése indul. A letöltés megszakítható.')
        def work():
            try:
                pack.install(self.cancel, self.progress, lambda text: wx.CallAfter(self.say, text))
                result = 'Kész! A 40 magyar hangprofil telepítve. Indítsd újra a SuperDL-t; a Könyvek menüben már használhatók lesznek.'
            except pack.Cancelled as error:
                result = str(error)
            except Exception as error:
                result = 'A telepítés nem sikerült: ' + str(error)
            wx.CallAfter(self.done, result)
        threading.Thread(target=work, daemon=True).start()

    def done(self, result):
        if not self.dead:
            self.busy = False
            self.install_btn.Enable()
            self.cancel_btn.Disable()
            self.say(result)

    def on_close(self, event):
        if self.busy:
            self.say('Előbb fejezd be a telepítést, vagy szakítsd meg a letöltést a Megszakítás gombbal.')
            if event.CanVeto():
                event.Veto()
                return
            self.cancel.set()
        self.dead = True
        event.Skip()
