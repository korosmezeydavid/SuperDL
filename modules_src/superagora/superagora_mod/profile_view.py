"""Member profile and explicit social actions from chat messages."""
import wx
from . import client
from .figyelo import KAPCSOLAT
from .kozos import AgoraDialog, Allapot, allit
from .members import VALUES


class MemberProfileDialog(AgoraDialog):
    HIBA = 'A művelet nem sikerült. Ellenőrizd a kapcsolatot és a jogosultságot.'
    SUGO = ('Egy tag adatlapja. A szöveg nyíllal olvasható, Tabbal jönnek a műveletek: '
            'ismerősnek jelölés, privát beszélgetés, pacsi, puszi.')

    def __init__(self, parent, cfg, get_token, profile_id, play_sound):
        super().__init__(parent, title='Agora – tag adatlapja', size=(600, 500))
        self.cfg, self.get_token, self.profile_id, self.play_sound = cfg, get_token, profile_id, play_sound
        self.elso = True
        self.relation = None
        panel = wx.Panel(self)
        box = wx.BoxSizer(wx.VERTICAL)
        self.status = Allapot(panel, label='Adatlap betöltése…')
        box.Add(self.status, 0, wx.ALL, 6)
        box.Add(wx.StaticText(panel, label='Tag adatlapja:'), 0, wx.LEFT, 6)
        self.details = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details.SetName('Tag adatlapja')
        box.Add(self.details, 1, wx.EXPAND | wx.ALL, 6)
        self.request = wx.Button(panel, label='&Ismerősnek jelölés személyes üzenettel')
        self.request.Bind(wx.EVT_BUTTON, self._request)
        box.Add(self.request, 0, wx.ALL, 6)
        self.dm = wx.Button(panel, label='P&rivát beszélgetés')
        self.dm.Bind(wx.EVT_BUTTON, self._open_dm)
        box.Add(self.dm, 0, wx.ALL, 6)
        self.high_five = wx.Button(panel, label='&Pacsi küldése')
        self.high_five.Bind(wx.EVT_BUTTON, lambda e: self._gesture('highFive'))
        box.Add(self.high_five, 0, wx.ALL, 6)
        self.kiss = wx.Button(panel, label='P&uszi küldése')
        self.kiss.Bind(wx.EVT_BUTTON, lambda e: self._gesture('kiss'))
        box.Add(self.kiss, 0, wx.ALL, 6)
        close = wx.Button(panel, wx.ID_CLOSE, '&Bezárás')
        close.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        box.Add(close, 0, wx.ALL, 6)
        panel.SetSizer(box)
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_CHAR_HOOK, self._key)
        self._controls()
        self._load()

    def _controls(self):
        available = self.relation is not None and self.relation.get('status') == 'ok' and not self.relation.get('blockedByMe')
        allit(self.request, available and self.relation.get('relation') == 'none', self.details)
        allit(self.dm, available and self.relation.get('relation') == 'friend', self.details)
        allit(self.high_five, available, self.details)
        allit(self.kiss, available, self.details)

    def _frissit(self):
        self._load()

    def _load(self):
        def action(token):
            return (client.member_profile(self.cfg, token, self.profile_id),
                    client.friend_relation(self.cfg, token, self.profile_id))
        def done(result):
            profile, self.relation = result
            if not isinstance(profile, dict) or profile.get('status') != 'ok':
                self.relation = None
                self.details.ChangeValue('Az adatlap nem érhető el.')
                self.status.SetLabel('A tag nem érhető el.')
                return
            labels = {'nickname': 'Becenév', 'about': 'Bemutatkozás', 'heightCm': 'Magasság cm',
                      'build': 'Alkat', 'hairColor': 'Hajszín', 'hairLength': 'Hajhossz', 'hairTexture': 'Hajszerkezet'}
            lines = []
            for key, label in labels.items():
                value = profile.get(key)
                if value is not None and value != '':
                    lines.append(f'{label}: {VALUES.get(value, value) if isinstance(value, str) else value}')
            if len(lines) <= 1:
                lines.append('A tag nem osztott meg további adatokat.')
            allapot = 'blocked' if self.relation.get('blockedByMe') else self.relation.get('relation', 'none')
            if not profile.get('mine') and self.relation.get('status') == 'ok':
                lines.insert(1, 'Kapcsolat: ' + KAPCSOLAT.get(allapot, KAPCSOLAT['none']))
            self.details.ChangeValue('\n'.join(lines))
            self.status.csendben('Adatlap betöltve.')
            if self.elso:
                self.details.SetFocus()
            self.elso = False
        self._run(action, done, reading=True)

    def _request(self, event):
        if not self.request.IsEnabled():
            return
        dialog = wx.TextEntryDialog(self, 'Írj személyes üzenetet (1–300 karakter):', 'Ismerősnek jelölés')
        accepted = dialog.ShowModal() == wx.ID_OK
        note = dialog.GetValue().strip()
        dialog.Destroy()
        if not accepted:
            return
        if not 1 <= len(note) <= 300:
            self.status.SetLabel('A személyes üzenet 1–300 karakter legyen.')
            return
        def done(result):
            self.status.SetLabel('Ismerőskérés elküldve.')
            wx.CallAfter(self._load)
        self._run(lambda token: client.friend_request(self.cfg, token, self.profile_id, note), done)

    def _gesture(self, kind):
        if not self.high_five.IsEnabled():
            return
        self._run(lambda token: client.gesture_send(self.cfg, token, self.profile_id, kind),
                  lambda result: self.status.SetLabel('Pacsi elküldve.' if kind == 'highFive' else 'Puszi elküldve.'))

    def _open_dm(self, event):
        if not self.dm.IsEnabled():
            return
        from .direct_messages import DirectMessagesDialog
        dialog = DirectMessagesDialog(self, self.cfg, self.get_token, self.play_sound, self.profile_id)
        dialog.ShowModal()
        dialog.Destroy()
        if not self.closed:
            self.dm.SetFocus()
